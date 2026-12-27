"""FastAPI application: the REST + SSE API from ``docs/API_CONTRACT.md``.

Run with ``uv run uvicorn heartbeat_console.app:app --host 127.0.0.1 --port 8787`` (or
``scripts/dev.sh`` from the repo root). All reads go through ``Sources``; responses that the UI
polls are memoised for ``Settings.cache_ttl`` seconds.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import __version__, approvals, chat_sessions, lane_actions, lanes, office, util, voice
from .cache import TTLCache
from .chat_runs import ChatBusy, RunFinished, RunHub, RunsUnsupported
from .config import Settings
from .events import EventHub, HerdrListener
from .orchestrator import (
    APPROVAL_CHOICES,
    ApprovalNotPending,
    ApprovalUnsupported,
    BridgeUnavailable,
    NullBridge,
    OrchestratorBridge,
    RunRefused,
    astream_chat,
    load_bridge,
)
from .sources.registry import SOURCE_NAMES, Sources, build_sources
from .sources.usage import USAGE_CACHE_TTL, UsageSource

logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


class ApprovalRequest(BaseModel):
    """An answer to an ``approval`` event of ``POST /api/chat/stream`` (its ``run_id``, plus its
    ``request_id`` / ``execution_generation`` when it carried them). ``choice`` is checked by the route
    (400), so a missing one reads as a bad choice."""

    run_id: str = Field(min_length=1)
    choice: str = ""
    request_id: str | None = None
    execution_generation: int | None = None


class RunRequest(BaseModel):
    """``POST /api/chat/runs``: the operator's message, and the chat it continues (none starts a new one)."""

    message: str = Field(min_length=1, max_length=20000)
    session_id: str | None = None


SESSIONS_API = ("list_sessions", "get_session", "session_messages")  # the bridge calls chat history needs


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _unsupported(what: str) -> JSONResponse:
    """501: the bridge (``hermes -z``, a chat-only bridge, an older gateway) lacks that orchestrator API; the UI
    falls back (``POST /api/chat/stream``) or hides the history."""
    return JSONResponse({"error": f"{what} unsupported", "reason": "unsupported"}, status_code=501)


def _event_id(value: str | None) -> int:
    """A reconnecting EventSource's ``Last-Event-ID`` (the last seq it got), else -1."""
    try:
        return max(int(value or ""), -1)
    except ValueError:
        return -1


def create_app(
    settings: Settings | None = None,
    *,
    sources: Sources | None = None,
    bridge: OrchestratorBridge | None = None,
    usage: UsageSource | None = None,
    herdr_app_ls: Callable[[], str] | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    sources = sources or build_sources(settings)
    bridge = bridge or load_bridge(os.environ.get("HEARTBEAT_CONSOLE_BRIDGE")) or NullBridge()
    usage = usage or UsageSource(
        settings.hermes_home, settings.claude_home, settings.codex_home, settings.hermes_bag_dir, antigravity_home=settings.antigravity_home
    )
    # `herdr-app ls` (the Herdr window's spaces, for /api/lanes); tests hand in a fake
    herdr_app_ls = herdr_app_ls or lanes.herdr_app_ls_runner(settings.herdr_app_bin)
    cache = TTLCache(ttl=settings.cache_ttl)
    usage_cache = TTLCache(ttl=USAGE_CACHE_TTL)
    hub = EventHub(poll_interval=settings.poll_interval)
    listener = HerdrListener(hub, sources.herdr.events) if settings.herdr_events else None
    # the chat turns run through the orchestrator gateway's Runs API; their events live here (chat_runs.py)
    chat_runs = RunHub(bridge, hub)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.bind_loop(asyncio.get_running_loop())
        if listener:
            listener.start()
        try:
            yield
        finally:
            if listener:
                listener.stop()

    app = FastAPI(title="Heartbeat Console", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.sources = sources
    app.state.bridge = bridge
    app.state.usage = usage
    app.state.cache = cache
    app.state.hub = hub
    app.state.chat_runs = chat_runs

    # ------------------------------------------------------------------ helpers
    def cached(key: str, compute):
        return cache.get_or_compute(key, compute)

    # ------------------------------------------------------------------ health
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        availability = cached("health", lambda: {**sources.availability(), "orchestrator": _bridge_available()})
        return {"ok": True, "version": __version__, "time": util.now_iso(), "sources": availability}

    def _bridge_available() -> bool:
        try:
            return bool(bridge.available())
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------ portfolio / projects
    @app.get("/api/portfolio")
    def portfolio() -> dict[str, Any]:
        return cached("portfolio", sources.heartbeat.portfolio)

    @app.get("/api/projects/{slug}")
    def project(slug: str):
        detail = sources.heartbeat.project(slug)
        if detail is None:
            return _error(404, "project not found")
        return detail

    @app.get("/api/projects/{slug}/context")
    def project_context(slug: str):
        ctx = sources.heartbeat.context(slug)
        if ctx is None:
            return _error(404, "project not found")
        return ctx

    # ------------------------------------------------------------------ agents
    def _agents_payload(limit: int) -> dict[str, Any]:
        return {
            "generated_at": util.now_iso(),
            "herdr": sources.herdr.agents(limit=limit),
            "hermes": {"available": sources.hermes.available(), "sessions": sources.hermes.sessions(limit=limit)},
            "claude_code": {"available": sources.claude_code.available(), "sessions": sources.claude_code.sessions(limit=limit)},
            "codex": {"available": sources.codex.available(), "sessions": sources.codex.sessions(limit=limit)},
            "antigravity": sources.antigravity.listing(limit=limit),  # {available, error, sessions}: one read
        }

    @app.get("/api/agents")
    def agents(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        return cached(f"agents:{limit}", lambda: _agents_payload(limit))

    @app.get("/api/office")
    def office_view() -> dict[str, Any]:
        """The company's office: the roster joined with staff jobs, live agents, the Console's chat runs and where
        each Herdr pane belongs (the cached lanes join), in office.py."""
        snapshot = cached("agents:200", lambda: _agents_payload(200))
        try:
            places = office.pane_places(_lanes(False))
        except Exception:  # noqa: BLE001 - without the join, panes are simply not placed
            logger.exception("office: the lanes join failed")
            places = {}
        return office.build_office(settings.company_dir, settings.dispatch_dir, snapshot, orchestrator_busy=chat_runs.any_active(),
                                   chat_runs=chat_runs.list(active_only=True), places=places)

    @app.get("/api/agents/{source}/{agent_id:path}")
    def agent_detail(source: str, agent_id: str):
        if source == "heartbeat" or source not in SOURCE_NAMES:
            return _error(404, "unknown source")
        lookup = {
            "herdr": sources.herdr.agent,
            "hermes": sources.hermes.session,
            "claude_code": sources.claude_code.session,
            "codex": sources.codex.session,
            "antigravity": sources.antigravity.session,
        }[source]
        detail = lookup(agent_id)
        if detail is None:
            return _error(404, "agent not found")
        return detail

    # ------------------------------------------------------------------ board
    @app.get("/api/board")
    def board() -> dict[str, Any]:
        def compute():
            payload = sources.hermes.board()
            homes = _project_homes()
            for task in payload.get("tasks", []):
                task["project_slug"] = _project_slug_for(task, homes)
                task.pop("_workspace_path", None)
                task.pop("_project_id", None)
            return {"generated_at": util.now_iso(), **payload}

        return cached("board", compute)

    def _project_homes() -> dict[str, str]:
        """slug -> home for every Heartbeat project (from the cached portfolio)."""
        try:
            projects = cached("portfolio", sources.heartbeat.portfolio).get("projects", [])
        except Exception:  # noqa: BLE001
            return {}
        return {p["slug"]: p["home"] for p in projects if p.get("home")}

    def _project_slug_for(task: dict[str, Any], homes: dict[str, str]) -> str | None:
        """Best-effort task -> Heartbeat project: workspace_path under a project home, else board slug == project slug."""
        path = task.get("_workspace_path")
        if isinstance(path, str) and path:
            norm = os.path.normpath(path)
            best: tuple[int, str] | None = None
            for slug, home in homes.items():
                h = os.path.normpath(home)
                if norm == h or norm.startswith(h + os.sep):
                    if best is None or len(h) > best[0]:
                        best = (len(h), slug)
            if best:
                return best[1]
        board_slug = task.get("board")
        if isinstance(board_slug, str) and board_slug in homes:
            return board_slug
        return None

    # ------------------------------------------------------------------ lanes
    def _lanes_payload() -> dict[str, Any]:
        """The lanes join (lanes.py), uncached: portfolio and board come from their own caches, while herdr-app,
        the checkpoints, the pins and the dispatch jobs are read now. A bug in the join is an errors note, not a 500."""
        inputs = lanes.gather(
            portfolio=lambda: cached("portfolio", sources.heartbeat.portfolio),
            board=board,  # the /api/board payload: tasks carry project_slug
            herdr_app_ls=herdr_app_ls,
            # when herdr-app is down: herdr-core's terminal list (terminal.list only; agents() would read every screen)
            hc_rows=getattr(sources.herdr, "_hc_rows", None),
            checkpoints_dir=settings.hermes_bag_dir / lanes.CHECKPOINTS_DIR,
            pins_file=settings.lanes_file,
            dispatch_dir=settings.dispatch_dir,
        )
        try:
            return lanes.build_lanes(inputs)
        except Exception as exc:  # noqa: BLE001
            logger.exception("lanes join failed")
            errors = [*inputs.errors, f"lanes: {type(exc).__name__}: {exc}"]
            return {"generated_at": util.now_iso(), "available": inputs.available, "errors": errors, "lanes": [], "spaces_unmatched": []}

    def _lanes(fresh: bool) -> dict[str, Any]:
        if fresh:
            cache.invalidate("lanes")  # recompute now, and keep the result for the next poll
        return cached("lanes", _lanes_payload)

    @app.get("/api/lanes")
    def lanes_overview(fresh: bool = Query(False)) -> dict[str, Any]:
        """Every lane joined to its Herdr space, checkpoint, open cards and open dispatch jobs."""
        return _lanes(fresh)

    @app.get("/api/lanes/{key}")
    def lane_detail(key: str, fresh: bool = Query(False)):
        """One lane by lane slug, project slug or name, or space name (``lanes.resolve_lane``)."""
        payload = _lanes(fresh)
        found = lanes.resolve_lane(payload["lanes"], key)
        if found.reason == "ambiguous":
            return JSONResponse({"error": "ambiguous lane", "reason": "ambiguous", "candidates": found.candidates}, status_code=409)
        if found.row is None:
            return JSONResponse({"error": "lane not found", "reason": "not_found", "candidates": found.candidates}, status_code=404)
        return {"generated_at": payload["generated_at"], "lane": found.row}

    @app.post("/api/lanes/{key}/resume")
    async def lane_resume(
        key: str, body: lane_actions.ResumeRequest | None = None, runner: lane_actions.Runner = Depends(lane_actions.get_runner)
    ) -> JSONResponse:
        """Show the lane's agent, or start Hermes in its space, through scripts/lanes.py (see lane_actions.py)."""
        try:
            return await lane_actions.resume(key, body or lane_actions.ResumeRequest(), _lanes_payload, runner)
        finally:
            cache.invalidate("lanes")  # the script may have opened a tab, created a space or pinned one

    # ------------------------------------------------------------------ usage
    @app.get("/api/usage")
    def usage_report(days: int = Query(7)) -> dict[str, Any]:
        """Tokens / estimated cost / rate limits over the last ``days`` local calendar days (clamped to 1..90, cached 30 s)."""
        window = max(1, min(days, 90))
        return usage_cache.get_or_compute(f"usage:{window}", lambda: usage.usage(days=window))

    # ------------------------------------------------------------------ events (SSE)
    @app.get("/api/events")
    async def events(request: Request, max_events: int | None = Query(None, ge=1, le=10_000)):
        async def generator():
            async for event in hub.stream(max_events=max_events):
                if await request.is_disconnected():
                    break
                yield {"event": event["event"], "data": util.json_dumps(event["data"])}

        return EventSourceResponse(generator(), ping=15)

    # ------------------------------------------------------------------ chat
    @app.post("/api/chat")
    def chat(body: ChatRequest):
        if not bridge.available():
            return _error(503, "orchestrator not configured")
        try:
            reply = bridge.chat(body.message, body.session_id)
        except BridgeUnavailable as exc:
            return _error(503, str(exc) or "orchestrator not configured")
        return {"reply": reply.get("reply", ""), "session_id": reply.get("session_id") or body.session_id or ""}

    @app.post("/api/chat/stream")
    async def chat_stream(body: ChatRequest):
        if not await run_in_threadpool(bridge.available):  # a health probe: keep it off the event loop
            return _error(503, "orchestrator not configured")

        async def generator():
            async for name, data in astream_chat(bridge, body.message, body.session_id):
                if name == "done":  # same reply/session-id handling as POST /api/chat
                    data = {"reply": data.get("reply", ""), "session_id": data.get("session_id") or body.session_id or ""}
                yield {"event": name, "data": util.json_dumps(data)}

        return EventSourceResponse(generator(), ping=15)

    @app.post("/api/chat/approval")
    def chat_approval(body: ApprovalRequest):
        """Answer the orchestrator's pending approval. A plain ``def``: the bridge call runs in the
        threadpool while the turn's ``POST /api/chat/stream`` keeps streaming."""
        if body.choice not in APPROVAL_CHOICES:
            return _error(400, "choice must be one of: " + ", ".join(APPROVAL_CHOICES))
        approve = getattr(bridge, "approve", None)
        if not callable(approve):
            return _error(503, "this chat bridge cannot answer approvals")
        try:
            return approve(body.run_id, body.choice, request_id=body.request_id, execution_generation=body.execution_generation)
        except ApprovalNotPending:
            return _error(409, "no pending approval (already answered or expired)")
        except ApprovalUnsupported as exc:
            return _error(503, str(exc) or "orchestrator not configured")
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")

    # ------------------------------------------------------------------ chat runs and history
    # The turns run on the gateway's Runs API and the hub keeps their events, so a reload or a second tab
    # re-attaches; the history is the gateway's own console- sessions (chat_runs.py, chat_sessions.py). The
    # bridge calls block, so those routes are plain ``def``s (threadpool); only the event stream is async.
    @app.post("/api/chat/runs", status_code=202)
    def chat_run_start(body: RunRequest):
        """Start a turn: 202 ChatRun; 409 while the chat works; 501 without the Runs API; 502 when the gateway
        is down or refuses (its own text); 503 not configured."""
        if isinstance(bridge, NullBridge):
            return _error(503, "orchestrator not configured")
        try:
            return chat_runs.start(body.message, body.session_id or None)
        except RunsUnsupported:
            return _unsupported("runs")
        except ChatBusy as exc:
            return JSONResponse({"error": "this chat is still working", "run_id": exc.run_id}, status_code=409)
        except RunRefused as exc:
            if exc.status == 404:  # an older gateway: no POST /v1/runs
                return _unsupported("runs")
            return _error(502, str(exc) or "the orchestrator refused the run")
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")

    @app.get("/api/chat/runs")
    def chat_run_list(active: bool = Query(False)) -> dict[str, Any]:
        return {"runs": chat_runs.list(active_only=active)}

    @app.get("/api/chat/runs/{run_id}")
    def chat_run_detail(run_id: str):
        detail = chat_runs.detail(run_id)
        return detail if detail is not None else _error(404, "run not found")

    @app.get("/api/chat/runs/{run_id}/events")
    async def chat_run_events(run_id: str, after: int = Query(-1, ge=-1), last_event_id: str | None = Header(None)):
        """The run's events with ``seq > after`` (a reconnecting EventSource's ``Last-Event-ID`` counts too): the
        replay, then the live ones, until ``done``. Each SSE ``id`` is its seq."""
        if chat_runs.detail(run_id) is None:
            return _error(404, "run not found")

        async def generator():
            async for name, data in chat_runs.subscribe(run_id, max(after, _event_id(last_event_id))):
                yield {"event": name, "id": str(data["seq"]), "data": util.json_dumps(data)}

        return EventSourceResponse(generator(), ping=15)

    @app.post("/api/chat/runs/{run_id}/stop", status_code=202)
    def chat_run_stop(run_id: str):
        """Ask Hermes to stop the run at its next safe point (it then ends ``cancelled``)."""
        try:
            return chat_runs.stop(run_id)
        except KeyError:
            return _error(404, "run not found")
        except RunFinished:
            return _error(409, "run already finished")
        except RunsUnsupported:
            return _unsupported("runs")
        except RunRefused as exc:
            return _error(404 if exc.status == 404 else 502, str(exc) or "the orchestrator refused to stop the run")
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")

    def _history_refusal() -> JSONResponse | None:
        """503 not configured, 501 for a bridge without the Sessions calls, else ``None``."""
        if isinstance(bridge, NullBridge):
            return _error(503, "orchestrator not configured")
        if not all(callable(getattr(bridge, name, None)) for name in SESSIONS_API):
            return _unsupported("chat history")
        return None

    @app.get("/api/chat/sessions")
    def chat_session_list(limit: int = Query(50, ge=1, le=200)):
        if (refusal := _history_refusal()) is not None:
            return refusal
        try:
            return {"sessions": chat_sessions.list_chats(bridge, chat_runs, limit)}
        except RunRefused as exc:
            if exc.status == 404:  # an older gateway: no GET /api/sessions
                return _unsupported("chat history")
            return _error(502, str(exc) or "the orchestrator refused to list its sessions")
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")

    @app.get("/api/chat/sessions/{session_id}")
    def chat_session_detail(session_id: str):
        if (refusal := _history_refusal()) is not None:
            return refusal
        try:
            # subject: the lane the chat is about, over the same cached join /api/lanes serves
            detail = chat_sessions.chat_detail(bridge, chat_runs, session_id, lanes=lambda: _lanes(False)["lanes"])
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")
        return detail if detail is not None else _error(404, "chat not found")

    # POST /api/agents/{terminal}/approval: answer a session's Hermes approval prompt in its hc
    # terminal via scripts/approve.py (the script the orchestrator runs too); see approvals.py.
    app.include_router(approvals.router)
    app.include_router(office.router)
    # /api/voice/*: talk with the Chief of Staff (listen with Whisper here, answer with a free voice); see voice.py.
    app.include_router(voice.router)

    # ------------------------------------------------------------------ root / static (mounted last)
    dist = Path(settings.frontend_dist)
    index = dist / "index.html"
    if dist.is_dir() and index.is_file():
        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return _error(404, "not found")
            candidate = (dist / full_path).resolve() if full_path else index
            if full_path and candidate.is_file() and str(candidate).startswith(str(dist.resolve())):
                return FileResponse(str(candidate))
            return FileResponse(str(index))

    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict[str, Any]:
            return {
                "ok": True,
                "message": f"Heartbeat Console backend is running; frontend build not found at {dist}. Build it with `cd frontend && npm run build`.",
                "api": "/api/health",
                "docs": "/api/docs",
            }

    return app


app = create_app()


def main() -> None:
    import uvicorn

    settings = app.state.settings
    uvicorn.run("heartbeat_console.app:app", host=settings.host, port=settings.port, log_level="info")

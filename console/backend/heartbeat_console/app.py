"""FastAPI application: the REST + SSE API from ``docs/API_CONTRACT.md``.

Run with ``uv run uvicorn heartbeat_console.app:app --host 127.0.0.1 --port 8787`` (or
``scripts/dev.sh`` from the repo root). All reads go through ``Sources``; responses that the UI
polls are memoised for ``Settings.cache_ttl`` seconds.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import __version__, approvals, background_agents, board_jobs, chat_sessions, lane_actions, lanes, office, progress, runs, themes, today, tool_calls, util, vault, voice
from . import today_overview
from . import usage_value
from . import checks
from . import briefing
from . import feed
from . import replay
from . import handoffs
from . import decisions
from . import vault_views
from . import wake_budget
from . import vault_write
from . import vault_note_write
from . import vault_note_new
from . import goals
from . import questions
from .cache import ForgetAfterChanges, SharedBuilds, TTLCache
from .chat_runs import ChatBusy, RunFinished, RunHub, RunsUnsupported
from .chat_store import RunStore
from .config import REPO_ROOT, Settings
from .events import EventHub, HerdrListener
from .guard import AgentGuard, HostOriginGuard, SecurityHeaders
from .orchestrator import (
    REDACTED,
    ApprovalNotPending,
    ApprovalUnsupported,
    BridgeUnavailable,
    NullBridge,
    OrchestratorBridge,
    RunRefused,
    astream_chat,
    load_bridge,
)
from .sources.hermes import log_error, masked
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


def _masked_row(row: dict[str, Any]) -> dict[str, Any]:
    """A copy of an agent's row with the secrets in its terminal's last rows and its status line masked. The status line
    of a prompt the page may answer stays as it is: the page sends it back as `expect`, and approve.py answers only the
    prompt the terminal shows. That is a blocked row of kind `permission` or of no kind (ApprovalControls.tsx)."""
    shown = dict(row)
    if row.get("last_output"):
        shown["last_output"] = [masked(line) for line in row["last_output"]]
    answerable = row.get("state") == "blocked" and (row.get("blocked_kind") or "permission") == "permission"
    if row.get("activity") and not answerable:
        shown["activity"] = masked(row["activity"])
    return shown


def create_app(
    settings: Settings | None = None,
    *,
    sources: Sources | None = None,
    bridge: OrchestratorBridge | None = None,
    usage: UsageSource | None = None,
    herdr_app_ls: Callable[[], str] | None = None,
    today_repo: Path = REPO_ROOT,  # whose merges on main GET /api/today lists
) -> FastAPI:
    settings = settings or Settings.from_env()
    sources = sources or build_sources(settings)
    bridge = bridge or load_bridge(os.environ.get("HEARTBEAT_CONSOLE_BRIDGE")) or NullBridge()
    usage = usage or UsageSource(
        settings.hermes_home, settings.claude_home, settings.codex_home, settings.hermes_bag_dir, antigravity_home=settings.antigravity_home,
        cache_file=settings.usage_cache_file,
    )
    # `herdr-app ls` (the Herdr window's spaces, for /api/lanes); tests hand in a fake
    herdr_app_ls = herdr_app_ls or lanes.herdr_app_ls_runner(settings.herdr_app_bin)
    cache = TTLCache(ttl=settings.cache_ttl)
    usage_cache = TTLCache(ttl=USAGE_CACHE_TTL)
    shared = SharedBuilds()  # the Office and the Board: one build for the requests that arrive together, nothing kept
    # the limits shell out for up to 10 s, so Today takes the last reading and refreshes it behind the request
    today_limits = today.LastKnown(lambda: usage.rate_limits())
    hub = EventHub(poll_interval=settings.poll_interval)
    listener = HerdrListener(hub, sources.herdr.events) if settings.herdr_events else None
    # the chat turns run through the orchestrator gateway's Runs API; their events live here (chat_runs.py)
    chat_runs = RunHub(bridge, hub, store=RunStore(settings.chat_runs_dir) if settings.chat_runs_dir else None)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.bind_loop(asyncio.get_running_loop())
        if listener:
            listener.start()
        chat_runs.recover()  # the turns of before a restart (here, not on import: it writes and starts threads)
        try:
            yield
        finally:
            chat_runs.close()
            if listener:
                listener.stop()

    app = FastAPI(title="Heartbeat Console", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    # Host and Origin checks before anything else (guard.py): a web page in his browser can neither drive the Console
    # with a cross-site POST nor read it through DNS rebinding. The lists come from the settings.
    app.add_middleware(ForgetAfterChanges, cache=cache)  # innermost: only what the guards let through
    app.add_middleware(AgentGuard)  # runs after the Host and Origin checks: the last one added runs first
    app.add_middleware(HostOriginGuard, hosts=settings.host_allowlist(), origins=settings.origin_allowlist())
    app.add_middleware(SecurityHeaders)  # outermost, so a refusal carries the header too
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

    # Texts of sessions, terminals and projects leave through tool_calls.without_gateway_key, at each route's return: the cached
    # snapshots stay as read, because the Office knows an escalated prompt by its hash. When the key's file is there but
    # cannot be read, any field may hold the key, so the whole answer is withheld and the page shows this reason. Only the
    # briefing and the checks stay, without their records' texts, and so does what became of an approval's answer.
    @app.exception_handler(tool_calls.RedactionUnavailable)
    def _withheld(_request: Request, exc: tool_calls.RedactionUnavailable) -> JSONResponse:
        return _error(503, str(exc))

    # ------------------------------------------------------------------ health
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        availability = cached("health", lambda: {
            **sources.availability(), "heartbeat": _heartbeat_read(), "orchestrator": _bridge_available()})
        return {"ok": True, "version": __version__, "time": util.now_iso(), "sources": availability}

    def _heartbeat_read() -> bool:
        """True only when the projects folder was listed and PROJECTS.md read: a file being there is not enough."""
        try:
            listed, errors = sources.heartbeat._read_check()
        except Exception as exc:  # noqa: BLE001 - health answers whatever a source does
            log_error(logger, "health: the Heartbeat workspace could not be checked", exc)
            return False
        return listed and not any(e.startswith("PROJECTS.md:") for e in errors)

    def _bridge_available() -> bool:
        try:
            return bool(bridge.available())
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------ portfolio / projects
    @app.get("/api/portfolio")
    def portfolio() -> dict[str, Any]:
        return tool_calls.without_gateway_key(cached("portfolio", sources.heartbeat.portfolio))

    def _no_project():
        """A slug that was not found is a 404 only when the list could be read; else nobody can say (503)."""
        listed, errors = sources.heartbeat._read_check()
        if listed:
            return _error(404, "project not found")
        return _error(503, tool_calls.without_gateway_key(f"the project list could not be read: {'; '.join(errors)}"))

    @app.get("/api/projects/{slug}")
    def project(slug: str):
        detail = sources.heartbeat.project(slug)
        if detail is None:
            return _no_project()
        return tool_calls.without_gateway_key(detail)

    @app.get("/api/projects/{slug}/context")
    def project_context(slug: str):
        ctx = sources.heartbeat.context(slug, cached("portfolio", sources.heartbeat.portfolio)["projects"])
        if ctx is None:  # the cached list can be a few seconds old: look once more before the 404
            ctx = sources.heartbeat.context(slug)
        if ctx is None:
            return _no_project()
        return tool_calls.without_gateway_key(ctx)

    # ------------------------------------------------------------------ agents
    def _agents_payload(limit: int) -> dict[str, Any]:
        herdr = sources.herdr.agents(limit=limit)
        # the rule the Today page uses: a Herdr that was never set up is not a failure to read it
        never_set_up = not herdr.get("available") and runs.herdr_never_set_up()
        # a session job's viewer tab is the job again, so it is not listed; without the job folders, nothing is dropped
        try:
            rows = [r for r in herdr.get("agents") or [] if isinstance(r, dict) and r.get("id")]
            viewers = office.viewer_terminals(office.company().list_jobs(settings.dispatch_dir), rows)
            if viewers:
                herdr = {**herdr, "agents": [r for r in herdr["agents"] if str(r.get("id")) not in viewers]}
        except Exception as exc:  # noqa: BLE001 - the list matters more than the tidying
            log_error(logger, "agents: the viewer tabs could not be told apart", exc)
        return {
            "generated_at": util.now_iso(),
            "herdr": {**herdr, "never_set_up": never_set_up},
            "hermes": {"available": sources.hermes.available(), "sessions": sources.hermes.sessions(limit=limit)},
            "claude_code": {"available": sources.claude_code.available(), "sessions": sources.claude_code.sessions(limit=limit)},
            "codex": {"available": sources.codex.available(), "sessions": sources.codex.sessions(limit=limit)},
            "antigravity": sources.antigravity.listing(limit=limit),  # {available, error, sessions}: one read
        }

    @app.get("/api/agents")
    def agents(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        shown = tool_calls.without_gateway_key(cached(f"agents:{limit}", lambda: _agents_payload(limit)))
        # masked as in the detail below; on copies, because without a key `shown` is the snapshot
        rows = [_masked_row(row) if isinstance(row, dict) else row for row in shown["herdr"].get("agents") or []]
        return {**shown, "herdr": {**shown["herdr"], "agents": rows}}

    @app.get("/api/office")
    def office_view() -> dict[str, Any]:
        """The company's office: the roster joined with staff jobs, live agents, the Console's chat runs and where
        each Herdr pane belongs (the cached lanes join), in office.py."""
        return shared.get("office", _office_payload)

    @office.read_once
    def _office_payload() -> dict[str, Any]:
        snapshot = cached("agents:200", lambda: _agents_payload(200))
        try:
            places = office.pane_places(_lanes(False))
        except Exception as exc:  # noqa: BLE001 - without the join, panes are simply not placed
            log_error(logger, "office: the lanes join failed", exc)
            places = {}
        merges = cached("office:merges", lambda: today.read_merges(today_repo))
        return tool_calls.without_gateway_key(office.build_office(
            settings.company_dir, settings.dispatch_dir, snapshot, orchestrator_busy=chat_runs.any_active(),
            chat_runs=chat_runs.list(active_only=True), places=places,
            background=_background_subagents(snapshot), tick_job=today.read_tick_job(settings.hermes_home),
            merged=lambda job: today.merged_into_main(job, merges)))

    @app.get("/api/runs")
    def runs_list() -> dict[str, Any]:
        """Every agent run in one list (runs.py)."""
        def compute():
            try:
                chats = [chat_runs.detail(r["run_id"]) or r if r["status"] in office.CHAT_ACTIVE else r
                         for r in chat_runs.list()]  # a running turn's detail carries its helper steps
            except Exception as exc:  # noqa: BLE001 - runs.py reports the chat source as unread
                log_error(logger, "runs: the chat runs could not be read", exc)
                chats = None
            return runs.build_runs(settings.company_dir, settings.dispatch_dir, settings.hermes_home,
                                   cached("agents:200", lambda: _agents_payload(200)), chats)

        return tool_calls.without_gateway_key(cached("runs", compute))

    def _background_subagents(snapshot: dict[str, Any]) -> dict[str, int]:
        """Terminal -> running background subagents, for Hermes panes whose turn has ended (cached briefly)."""
        block = snapshot.get("herdr") if isinstance(snapshot, dict) else None
        rows = block.get("agents") if isinstance(block, dict) else None
        ids = sorted(str(r["id"]) for r in rows or [] if isinstance(r, dict) and r.get("id")
                     and (r.get("program") or r.get("kind")) == "hermes" and r.get("state") in ("done", "idle", "unknown"))
        if not ids:
            return {}
        try:
            return cached("office:background:" + ",".join(ids),
                          lambda: background_agents.background_counts(ids, settings.hermes_home))
        except Exception as exc:  # noqa: BLE001 - background work is a hint, never an Office failure
            log_error(logger, "office: background subagent lookup failed", exc)
            return {}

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
        try:
            detail = tool_calls.without_gateway_key(lookup(agent_id))
        except tool_calls.RedactionUnavailable as exc:
            return _error(503, str(exc))
        if detail is None:
            return _error(404, "agent not found")
        if tail := detail.get("transcript_tail"):
            detail = {**detail, "transcript_tail": [{**entry, "text": masked(entry["text"])} for entry in tail]}
        return _masked_row(detail)  # a terminal's last rows and status line, which the panel shows beside the tail

    @app.get("/api/tool-calls")
    def tool_call_lanes(minutes: int = Query(15, ge=1, le=tool_calls.MAX_MINUTES), lane: str | None = None, call: str | None = None):
        """Every agent's recent tool calls, one lane each; with `lane` and `call`, that call with its input and output."""
        try:
            if lane is None and call is None:
                found = cached(f"tool-calls:{minutes}", lambda: tool_calls.build_tool_calls(sources, minutes, time.time()))
            else:
                found = tool_calls.find_tool_call(sources, lane or "", call or "", time.time())
            answer = JSONResponse(found) if found is not None else _error(404, "tool call not found")
        except tool_calls.RedactionUnavailable as exc:
            answer = _error(503, str(exc))
        answer.headers["Cache-Control"] = "no-store"  # transcripts stay out of the browser's cache
        return answer

    # ------------------------------------------------------------------ today
    @app.get("/api/today")
    def today_view() -> dict[str, Any]:
        """The home page: what needs the CEO, who is working, what got done and what is next (today.py)."""
        times = today.StageTimes()  # of the whole request: the waits before the build count too
        built = False

        def build() -> dict[str, Any]:
            nonlocal built
            built = True
            with ThreadPoolExecutor(max_workers=1) as pool:  # the gateway's answer and Herdr's are waited for side by side
                gateway = pool.submit(times.timed, "gateway", _bridge_available)
                herdr = times.timed("herdr", lambda: sources.herdr.agents(limit=200, screens=False))
            return today.build_today(settings, herdr, chat_runs=times.timed("chat runs", chat_runs.list),
                                     rate_limits=today_limits.get(), gateway=gateway.result(), repo=today_repo,
                                     times=times)

        document = cached("today", build)
        answer = times.timed("masking", lambda: tool_calls.without_gateway_key(document))
        if built:  # a request that took the kept document, or waited for another's build, has no stages to tell
            times.log_if_slow()
        return answer

    # ------------------------------------------------------------------ progress
    @app.get("/api/progress")
    def progress_view() -> dict[str, Any]:
        """How each project moves, from the plan folders' progress.json (progress.py)."""
        return tool_calls.without_gateway_key(cached("progress", lambda: progress.build_progress(settings)))

    # ------------------------------------------------------------------ board
    @app.get("/api/board")
    def board() -> dict[str, Any]:
        return shared.get("board", _joined_board)

    def _joined_board() -> dict[str, Any]:
        # staff dispatch jobs are joined on each read (board_jobs.py); lanes take _kanban_board(), without them
        kanban = _kanban_board()
        joined = board_jobs.join_board(kanban, settings.company_dir, settings.dispatch_dir,
                                       agents=lambda: cached("agents:200", lambda: _agents_payload(200)),
                                       repos={"console-": today_repo, "heartbeat-": settings.heartbeat_workspace})
        # the join starts its own errors list, so the unreadable boards are added after it
        # the `named-boards` entry stands for a folder, not for one board
        unread = []
        for b in kanban.get("boards", []):
            if "reason" in b:  # a name from board.json need not be text, so it is formatted, not added
                what = "the named boards" if b["slug"] == "named-boards" else f"the {b['name']} board"
                unread.append(f"kanban: {what} could not be read: {b['reason']}")
        # a staff card makes the board available, and then the page does not show `error`: it goes with the notes
        if joined["available"] and not kanban.get("boards") and kanban.get("error"):
            unread.append(f"board: {kanban['error']}")
        return tool_calls.without_gateway_key({**joined, "errors": [*unread, *joined["errors"]]})

    def _kanban_board() -> dict[str, Any]:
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
            board=_kanban_board,  # kanban tasks only (they carry project_slug): lanes count dispatch jobs themselves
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
            log_error(logger, "lanes join failed", exc)
            errors = [*inputs.errors, f"lanes: {util.safe_reason(exc)}"]
            return {"generated_at": util.now_iso(), "available": inputs.available, "errors": errors, "lanes": [], "spaces_unmatched": []}

    def _lanes(fresh: bool) -> dict[str, Any]:
        if fresh:
            cache.invalidate("lanes")  # recompute now, and keep the result for the next poll
        return cached("lanes", _lanes_payload)

    @app.get("/api/lanes")
    def lanes_overview(fresh: bool = Query(False)) -> dict[str, Any]:
        """Every lane joined to its Herdr space, checkpoint, open cards and open dispatch jobs."""
        return tool_calls.without_gateway_key(_lanes(fresh))

    @app.get("/api/lanes/{key}")
    def lane_detail(key: str, fresh: bool = Query(False)):
        """One lane by lane slug, project slug or name, or space name (``lanes.resolve_lane``)."""
        payload = tool_calls.without_gateway_key(_lanes(fresh))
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
    def chat_approval(body: ApprovalRequest, request: Request):
        """Answer the orchestrator's pending approval. A plain ``def``: the bridge call runs in the
        threadpool while the turn's ``POST /api/chat/stream`` keeps streaming. Who answered goes on record, and an
        agent may only deny, and nobody gets a standing yes here (approvals.record_chat_answer)."""
        if not approvals.is_answer(body.choice):
            return _error(400, approvals.BAD_CHOICE)
        approve = getattr(bridge, "approve", None)
        if not callable(approve):
            return _error(503, "this chat bridge cannot answer approvals")
        answer = {"run_id": body.run_id, "request_id": body.request_id, "choice": body.choice}
        try:
            return approvals.record_chat_answer(request, answer, lambda: approve(
                body.run_id, body.choice, request_id=body.request_id, execution_generation=body.execution_generation))
        except approvals.NotAllowed as exc:
            return _error(403, str(exc))
        except ApprovalNotPending:
            return _error(409, "no pending approval (already answered or expired)")
        except ApprovalUnsupported as exc:
            return _error(503, str(exc) or "orchestrator not configured")
        except BridgeUnavailable as exc:
            return _error(502, str(exc) or "orchestrator unreachable")
        except OSError as exc:
            return _error(500, str(exc))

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

    @app.post("/api/agents/{terminal}/approval")
    async def agent_approval(terminal: str, request: Request, body: approvals.ApprovalRequest | None = None,
                             runner: approvals.Runner = Depends(approvals.get_runner)) -> JSONResponse:
        """Answer a session's Hermes approval prompt in its hc terminal via scripts/approve.py (the script the orchestrator
        runs too; see approvals.py, whose router this stands for). Its result goes out without the chat gateway's key."""
        answer = await approvals.answer_approval(terminal, request, body, runner)
        result = json.loads(answer.body)
        if result.get("reason") == "expect_mismatch" and REDACTED in ((body and body.expect) or ""):
            # the page shows the prompt without the key, and sends that back: it never matches the one on the screen
            result["error"] = ("This prompt seems to hold the chat gateway's key, which the Console does not show, so it could "
                               "not be matched with the one on the screen. Nothing was sent: answer it in the terminal.")
        try:
            result = tool_calls.without_gateway_key(result)
        except tool_calls.KeyUnreadable:  # whether an answer went out is still said; only the error is free text
            if result.get("error"):
                result["error"] = f"The reason is withheld: {tool_calls.KEY_UNREADABLE}. Check the terminal."
        return JSONResponse(result, status_code=answer.status_code)

    app.include_router(office.router)
    # /api/voice/*: talk with the Chief of Staff (listen with Whisper here, answer with a free voice); see voice.py.
    app.include_router(voice.router)
    app.include_router(vault.router)  # GET /api/vault/*: read-only; see vault.py
    app.include_router(vault_write.router)  # /api/vault/task*: a task's status and undo, off by default; see vault_write.py
    app.include_router(vault_note_write.router)  # /api/vault/note/{edit,save}: a note's text, off by default; see vault_note_write.py
    app.include_router(vault_note_new.router)  # /api/vault/note/new{,/undo}: create a note, off by default; see vault_note_new.py
    app.include_router(questions.router)  # /api/questions: Master Control's questions and their answers; see questions.py
    app.include_router(themes.router)  # /api/themes: saved, imported and generated theme files; see themes.py
    app.include_router(vault_views.router)  # GET /api/obsidian/*: the vault's live views; see vault_views.py
    app.include_router(today_overview.router(settings, cache, today_repo))  # GET /api/today/overview
    app.include_router(usage_value.router(settings, usage, today_repo))  # GET /api/usage/value
    app.include_router(checks.router(settings))  # GET /api/health/checks: the standing checks' results
    app.include_router(briefing.router(settings, today_repo, today_view))  # GET /api/briefing
    app.include_router(feed.router(settings, cache, today_repo))  # GET /api/feed: the team feed; see feed.py
    app.include_router(wake_budget.router(settings, cache, today_repo))  # GET /api/wake-budget: the alert trial, read-only
    app.include_router(goals.router(settings))  # GET /api/goals: the private goals file, read-only; see goals.py
    app.include_router(replay.router(settings, cache, lambda: sources.herdr.agents(limit=200, screens=False), chat_runs.list))  # GET /api/replay
    app.include_router(handoffs.router(settings, cache, today_repo))  # GET /api/handoffs: who handed work to whom
    app.include_router(decisions.router(settings, cache))  # GET /api/decisions: what was decided without the CEO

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
            if full_path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
                return FileResponse(str(candidate))
            return FileResponse(str(index))

    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict[str, Any]:
            return {
                "ok": True,
                "message": f"Heartbeat Console backend is running; frontend build not found at {dist}. Build it with `cd frontend && npm run build`.",
                "api": "/api/health",
                "docs": "/api/openapi.json",
            }

    return app


app = create_app()


def main() -> None:
    import uvicorn

    settings = app.state.settings
    uvicorn.run("heartbeat_console.app:app", host=settings.host, port=settings.port, log_level="info")

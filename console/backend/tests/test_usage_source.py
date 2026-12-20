"""Usage source: token/cost aggregation across Hermes ``session_model_usage``, Claude Code and Codex
transcripts, plus hermes-bag rate limits. Synthetic ``state.db`` + JSONL fixtures under
``tests/fixtures/usage``; ``NOW`` is pinned to 2026-11-06 12:00 America/New_York."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from heartbeat_console.sources.usage import UsageSource

FIXTURES = Path(__file__).parent / "fixtures" / "usage"
NY = ZoneInfo("America/New_York")
NOW_DT = datetime(2026, 11, 6, 12, 0, tzinfo=NY)
NOW = NOW_DT.timestamp()
DAY = 86400.0

STATE_SCHEMA = """
CREATE TABLE sessions (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, model TEXT, parent_session_id TEXT, started_at REAL NOT NULL,
    ended_at REAL, message_count INTEGER DEFAULT 0, title TEXT, cwd TEXT, profile_name TEXT,
    archived INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE session_model_usage (
    session_id TEXT NOT NULL, model TEXT NOT NULL, billing_provider TEXT NOT NULL DEFAULT '',
    billing_base_url TEXT NOT NULL DEFAULT '', billing_mode TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '',
    api_call_count INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0, cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0, reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0, actual_cost_usd REAL NOT NULL DEFAULT 0,
    cost_status TEXT, cost_source TEXT, first_seen REAL, last_seen REAL,
    PRIMARY KEY (session_id, model, billing_provider, billing_base_url, billing_mode, task)
);
"""

# 2026-11-06T03:30Z is 2026-11-05 22:30 in New York: must land on the 5th, not the 6th.
TZ_EDGE = datetime(2026, 11, 6, 3, 30, tzinfo=timezone.utc).timestamp()

SESSIONS = [
    # id, source, model, started_at, title, profile_name
    ("sess-cli", "cli", "claude-fable-5-1", NOW - 7200, "Open heartbeat", "default"),
    ("sess-sub", "subagent", "claude-fable-5-1", NOW - DAY - 600, "Subagent: backend", "worker-a"),
    ("sess-matrix", "matrix", "gpt-5.5", NOW - 2 * DAY, "Phone lane", None),
    ("sess-old", "cli", "claude-fable-5-1", NOW - 10 * DAY, "Old", "default"),
    ("sess-local", "local", "hermes-4b-64k", NOW - 7300, "Local model", "default"),
    ("sess-tz", "cron", "claude-fable-5-1", TZ_EDGE - 60, "Nightly", "default"),
]

USAGE = [
    # session_id, model, provider, task, calls, in, out, cache_read, cache_write, reasoning, est_cost, cost_status, first_seen, last_seen
    ("sess-cli", "claude-fable-5-1", "anthropic", "", 10, 100, 2000, 50000, 8000, 0, 1.25, "estimated", NOW - 7000, NOW - 3600),
    ("sess-cli", "claude-fable-5-1", "anthropic", "title_generation", 1, 50, 20, 0, 0, 0, 0.01, "estimated", NOW - 6900, NOW - 6900),
    ("sess-sub", "claude-fable-5-1", "anthropic", "", 20, 10, 5000, 100000, 20000, 0, 3.50, "estimated", NOW - DAY - 500, NOW - DAY),
    ("sess-matrix", "gpt-5.5", "openai-codex", "", 5, 3000, 400, 20000, 0, 150, 0.0, "included", NOW - 2 * DAY, NOW - 2 * DAY + 60),
    ("sess-old", "claude-fable-5-1", "anthropic", "", 4, 40, 400, 4000, 400, 0, 9.99, "estimated", NOW - 10 * DAY, NOW - 10 * DAY + 100),
    ("sess-local", "hermes-4b-64k", "custom", "", 3, 1000, 200, 0, 0, 0, 0.0, "unknown", NOW - 7300, NOW - 7200),
    ("sess-tz", "claude-fable-5-1", "anthropic", "", 2, 10, 100, 0, 0, 0, 0.05, "estimated", TZ_EDGE - 30, TZ_EDGE),
]


def build_state_db(path: Path, sessions=SESSIONS, usage=USAGE) -> None:
    con = sqlite3.connect(path)
    con.executescript(STATE_SCHEMA)
    con.executemany("INSERT INTO sessions (id, source, model, started_at, title, profile_name) VALUES (?,?,?,?,?,?)", sessions)
    con.executemany(
        "INSERT INTO session_model_usage (session_id, model, billing_provider, task, api_call_count, input_tokens, output_tokens,"
        " cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, cost_status, first_seen, last_seen)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        usage,
    )
    con.commit()
    con.close()


@pytest.fixture
def hermes_usage_home(tmp_path: Path) -> Path:
    home = tmp_path / "hermes"
    home.mkdir()
    build_state_db(home / "state.db")
    return home


class FakeRunner:
    """Stand-in for the hermes-bag CLI: returns the fixture JSON per runtime, None = command failed."""

    def __init__(self, anthropic: str | None = "ok", codex: str | None = "ok") -> None:
        self.payloads = {
            "anthropic": (FIXTURES / "rate_limits" / "anthropic.json").read_text() if anthropic == "ok" else anthropic,
            "codex": (FIXTURES / "rate_limits" / "codex.json").read_text() if codex == "ok" else codex,
        }
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> str | None:
        self.calls.append(cmd)
        runtime = cmd[cmd.index("--runtime") + 1] if "--runtime" in cmd else "anthropic"
        return self.payloads[runtime]


def fake_runner(anthropic: str | None = "ok", codex: str | None = "ok") -> FakeRunner:
    return FakeRunner(anthropic, codex)


def make_source(hermes_home: Path, *, claude=FIXTURES / "claude", codex=FIXTURES / "codex", runner=None, now=NOW) -> UsageSource:
    return UsageSource(
        hermes_home=hermes_home,
        claude_home=claude,
        codex_home=codex,
        hermes_bag_dir=FIXTURES,  # only passed through to the runner
        runner=runner or fake_runner(),
        now=lambda: now,
        tz=NY,
    )


def by_model(report: dict, model: str, source: str) -> dict:
    rows = [r for r in report["by_model"] if r["model"] == model and r["source"] == source]
    assert len(rows) == 1, f"expected one {source}/{model} row, got {rows}"
    return rows[0]


# ----------------------------------------------------------------------------- hermes rows
def test_hermes_rows_aggregate_per_model_within_the_window(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)

    row = by_model(report, "claude-fable-5-1", "hermes")
    assert row["provider"] == "anthropic"
    assert row["sessions"] == 3  # sess-cli (two task rows), sess-sub, sess-tz; sess-old is 10 days back
    assert row["api_calls"] == 10 + 1 + 20 + 2
    assert row["tokens_in"] == 100 + 50 + 10 + 10
    assert row["tokens_out"] == 2000 + 20 + 5000 + 100
    assert row["cache_read"] == 50000 + 100000
    assert row["cache_write"] == 8000 + 20000
    assert row["reasoning"] == 0
    assert row["tokens_total"] == 170 + 7120 + 150000 + 28000
    assert row["estimated_cost_usd"] == pytest.approx(1.25 + 0.01 + 3.50 + 0.05)

    codex_row = by_model(report, "gpt-5.5", "hermes")
    assert codex_row["provider"] == "openai-codex"
    assert codex_row["reasoning"] == 150
    assert codex_row["estimated_cost_usd"] == 0.0  # subscription-included: a known zero, not unknown

    assert not [r for r in report["by_model"] if r["model"] == "claude-fable-5-1" and r["estimated_cost_usd"] == pytest.approx(9.99)]


# ----------------------------------------------------------------------------- claude code
def test_claude_code_usage_counted_once_per_message_id_and_subagents_fold_into_the_session(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)

    row = by_model(report, "claude-opus-5-5", "claude_code")
    assert row["provider"] == "anthropic"
    assert row["sessions"] == 1  # cc-1 + its subagents/agent-x1.jsonl; cc-old is outside the window
    assert row["api_calls"] == 3  # msg_1 appears twice (streamed text + tool_use lines) → once
    assert row["tokens_in"] == 5 + 2 + 1
    assert row["tokens_out"] == 300 + 150 + 50
    assert row["cache_read"] == 20000 + 25000 + 10000
    assert row["cache_write"] == 1000 + 500
    assert row["reasoning"] == 40
    assert row["estimated_cost_usd"] is None  # the store carries no pricing
    assert not [r for r in report["by_model"] if r["model"] in ("<synthetic>", "claude-opus-4-8")]


# ----------------------------------------------------------------------------- codex
def test_codex_total_token_usage_is_cumulative_so_the_last_snapshot_wins(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)

    row = by_model(report, "gpt-5.5", "codex")
    assert row["provider"] == "openai"
    assert row["sessions"] == 1
    assert row["tokens_total"] == 3120  # last snapshot; summing the three snapshots would give 7290
    assert row["tokens_in"] == 3000 - 2500  # Codex input_tokens includes the cached tokens
    assert row["cache_read"] == 2500
    assert row["tokens_out"] == 120
    assert row["reasoning"] == 30
    assert row["api_calls"] == 2  # the third snapshot repeats the totals (rate-limit update), the fourth has info=null
    assert row["estimated_cost_usd"] is None
    assert not [r for r in report["by_model"] if r["model"] == "gpt-6-sol"]  # cdx-old: 2026-10-01


# ----------------------------------------------------------------------------- days / timezone / totals
def test_by_day_buckets_on_the_local_date_not_utc(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)
    days = {(r["date"], r["model"]): r for r in report["by_day"]}

    nov5 = days[("2026-11-05", "claude-fable-5-1")]
    nov6 = days[("2026-11-06", "claude-fable-5-1")]
    # sess-sub (125010) + sess-tz (110, 03:30Z = 22:30 New York on the 5th) on the 5th; sess-cli rows (60100 + 70) on the 6th
    assert nov5["tokens_total"] == 125010 + 110
    assert nov6["tokens_total"] == 60100 + 70
    assert nov5["estimated_cost_usd"] == pytest.approx(3.55)
    assert nov6["estimated_cost_usd"] == pytest.approx(1.26)
    assert nov6["api_calls"] == 11
    assert days[("2026-11-05", "gpt-5.5")]["estimated_cost_usd"] is None  # codex store: no pricing
    assert [r["date"] for r in report["by_day"]] == sorted(r["date"] for r in report["by_day"])
    assert report["window_start"] == "2026-10-31" and report["window_end"] == "2026-11-06"
    assert report["timezone"] == "America/New_York"


def test_totals_sum_every_store_and_count_sessions_without_a_cost_estimate(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)
    t = report["totals"]
    assert t["sessions"] == 3 + 1 + 1 + 1 + 1  # hermes: cli/sub/tz, matrix, local · claude cc-1 · codex cdx-u1
    assert t["api_calls"] == 33 + 5 + 3 + 3 + 2
    assert t["tokens_in"] == 170 + 3000 + 1000 + 8 + 500
    assert t["tokens_out"] == 7120 + 400 + 200 + 500 + 120
    assert t["cache_read"] == 150000 + 20000 + 55000 + 2500
    assert t["cache_write"] == 28000 + 1500
    assert t["reasoning"] == 150 + 40 + 30
    assert t["tokens_total"] == t["tokens_in"] + t["tokens_out"] + t["cache_read"] + t["cache_write"]
    assert t["estimated_cost_usd"] == pytest.approx(4.81)  # hermes anthropic rows + the included 0.0
    assert t["sessions_without_cost"] == 3  # sess-local (unknown), cc-1, cdx-u1
    assert sum(r["share_pct"] for r in report["by_model"]) == pytest.approx(100.0, abs=0.5)


def test_by_source_keeps_hermes_platforms_apart_from_the_other_stores(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)
    rows = {r["source"]: r for r in report["by_source"]}
    assert set(rows) == {"hermes:cli", "hermes:subagent", "hermes:matrix", "hermes:local", "hermes:cron", "claude_code", "codex"}
    assert rows["hermes:subagent"] == {
        "source": "hermes:subagent",
        "store": "hermes",
        "sessions": 1,
        "api_calls": 20,
        "tokens_total": 125010,
        "estimated_cost_usd": 3.5,
        "share_pct": pytest.approx(100.0 * 125010 / report["totals"]["tokens_total"], abs=0.1),
    }
    assert rows["hermes:cli"]["sessions"] == 1 and rows["hermes:cli"]["estimated_cost_usd"] == pytest.approx(1.26)
    assert rows["claude_code"]["store"] == "claude_code" and rows["claude_code"]["estimated_cost_usd"] is None
    assert rows["codex"]["tokens_total"] == 3120
    assert [r["tokens_total"] for r in report["by_source"]] == sorted((r["tokens_total"] for r in report["by_source"]), reverse=True)


def test_by_profile_covers_hermes_sessions_only(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)
    rows = {r["profile"]: r for r in report["by_profile"]}
    assert set(rows) == {"default", "worker-a"}  # NULL profile_name → default; Claude Code/Codex have no profile
    assert rows["worker-a"]["sessions"] == 1 and rows["worker-a"]["tokens_total"] == 125010
    assert rows["default"]["sessions"] == 4  # sess-cli, sess-matrix, sess-local, sess-tz
    assert rows["default"]["estimated_cost_usd"] == pytest.approx(1.26 + 0.0 + 0.05)


@pytest.mark.parametrize(
    ("days", "expected_sessions", "note"),
    [
        (1, {("hermes", "sess-cli"), ("hermes", "sess-local"), ("claude_code", "cc-1")}, "today only"),
        (30, None, "sess-old (10 days back) joins the 7-day set"),
        (90, None, "cc-old / cdx-old (2026-10-01) join too"),
    ],
)
def test_window_days_selects_calendar_days_in_the_local_timezone(hermes_usage_home: Path, days: int, expected_sessions, note: str):
    report = make_source(hermes_usage_home).usage(days=days)
    assert report["window_days"] == days
    models = {(r["source"], r["model"]) for r in report["by_model"]}
    if days == 1:
        assert report["window_start"] == "2026-11-06"
        assert report["totals"]["sessions"] == len(expected_sessions), note
        assert ("hermes", "gpt-5.5") not in models and ("codex", "gpt-5.5") not in models
    elif days == 30:
        assert report["window_start"] == "2026-10-08"
        assert report["totals"]["sessions"] == 8, note
        assert by_model(report, "claude-fable-5-1", "hermes")["estimated_cost_usd"] == pytest.approx(4.81 + 9.99)
        assert ("claude_code", "claude-opus-4-8") not in models
    else:
        assert report["window_start"] == "2026-08-09"
        assert report["totals"]["sessions"] == 10, note
        assert ("claude_code", "claude-opus-4-8") in models and ("codex", "gpt-6-sol") in models


def test_days_are_clamped_to_1_and_90(hermes_usage_home: Path):
    src = make_source(hermes_usage_home)
    assert src.usage(days=0)["window_days"] == 1
    assert src.usage(days=500)["window_days"] == 90


# ----------------------------------------------------------------------------- missing stores
def test_missing_stores_give_an_empty_report_not_an_error(tmp_path: Path):
    src = UsageSource(tmp_path / "no-hermes", tmp_path / "no-claude", tmp_path / "no-codex", tmp_path / "no-bag", runner=fake_runner(None, None), now=lambda: NOW, tz=NY)
    assert src.available() is False
    report = src.usage(days=7)
    assert report["stores"] == {"hermes": False, "claude_code": False, "codex": False}
    assert report["totals"]["sessions"] == 0 and report["totals"]["tokens_total"] == 0
    assert report["totals"]["estimated_cost_usd"] is None
    assert report["by_model"] == [] and report["by_day"] == [] and report["by_source"] == [] and report["by_profile"] == []
    assert report["rate_limits"]["available"] is False


def test_unreadable_state_db_is_skipped(tmp_path: Path):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "state.db").write_bytes(b"not a database")
    report = make_source(home, claude=tmp_path / "nc", codex=tmp_path / "nx").usage(days=7)
    assert report["stores"]["hermes"] is True and report["totals"]["sessions"] == 0


# ----------------------------------------------------------------------------- rate limits
def test_rate_limits_normalise_both_runtimes_from_hermes_bag(hermes_usage_home: Path):
    runner = fake_runner()
    limits = make_source(hermes_usage_home, runner=runner).usage(days=7)["rate_limits"]
    assert limits["available"] is True
    anthropic = limits["anthropic"]
    assert anthropic["weekly_pct_used"] == 36.0
    # 14:00Z, rendered in the laptop's local zone (any zone: compare the instant, not the wall clock)
    assert datetime.fromisoformat(anthropic["resets_at"]) == datetime(2026, 11, 9, 14, 0, tzinfo=timezone.utc)
    assert anthropic["band"] == "normal" and anthropic["stale"] is False and anthropic["plan_type"] is None
    assert [w["name"] for w in anthropic["windows"]] == ["weekly"]
    codex = limits["codex"]
    assert codex["weekly_pct_used"] == 100.0 and codex["plan_type"] == "plus" and codex["stale"] is True and codex["band"] == "exhausted"
    assert [(w["name"], w["used_percent"], w["window_minutes"]) for w in codex["windows"]] == [("5h", 25.0, 300), ("weekly", 100.0, 10080)]
    assert codex["windows"][0]["resets_at"].startswith("2026-10-31T")  # epoch 1793459111 → ISO
    assert limits["raw"]["anthropic"]["provider"] == "anthropic" and limits["raw"]["codex"]["provider"] == "codex"
    assert limits["errors"] == {"anthropic": None, "codex": None}
    cmds = sorted(" ".join(c[1:]) for c in runner.calls)
    assert cmds == ["-m hermes_bag.cli usage --format json", "-m hermes_bag.cli usage --runtime codex --format json"]


def test_rate_limit_command_failure_is_tolerated(hermes_usage_home: Path):
    limits = make_source(hermes_usage_home, runner=fake_runner(None, "not json")).usage(days=7)["rate_limits"]
    assert limits["available"] is False
    assert limits["anthropic"] is None and limits["codex"] is None
    assert limits["errors"]["anthropic"] and limits["errors"]["codex"]
    assert limits["raw"] == {"anthropic": None, "codex": None}


def test_rate_limit_command_exception_is_tolerated(hermes_usage_home: Path):
    def boom(cmd):
        raise RuntimeError("no python")

    limits = make_source(hermes_usage_home, runner=boom).usage(days=7)["rate_limits"]
    assert limits["available"] is False and "no python" in limits["errors"]["anthropic"]


def test_rate_limits_are_memoised_for_30_seconds(hermes_usage_home: Path):
    clock = [NOW]
    runner = fake_runner()
    src = make_source(hermes_usage_home, runner=runner, now=NOW)
    src._now = lambda: clock[0]
    src.usage(days=7)
    src.usage(days=30)
    assert len(runner.calls) == 2  # one per runtime, shared across windows
    clock[0] += 31
    src.usage(days=7)
    assert len(runner.calls) == 4


# ----------------------------------------------------------------------------- timezone resolution
def test_system_timezone_prefers_a_named_zone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from heartbeat_console.sources.usage import system_timezone

    monkeypatch.setenv("TZ", "America/New_York")
    assert str(system_timezone()) == "America/New_York"  # a real ZoneInfo, so DST-era days bucket correctly
    monkeypatch.setenv("TZ", "Not/AZone")
    fallback = system_timezone()
    assert fallback is not None and datetime.now(fallback).utcoffset() is not None  # degrades to the fixed local offset
    monkeypatch.delenv("TZ")
    assert system_timezone() is not None


def test_usage_source_defaults_to_the_system_timezone(monkeypatch: pytest.MonkeyPatch, hermes_usage_home: Path):
    monkeypatch.setenv("TZ", "America/New_York")
    src = UsageSource(hermes_usage_home, FIXTURES / "claude", FIXTURES / "codex", FIXTURES, runner=fake_runner(), now=lambda: NOW)
    assert src.usage(days=1)["timezone"] == "America/New_York"


# ----------------------------------------------------------------------------- HTTP route
@pytest.fixture
def client(hermes_usage_home: Path, tmp_path: Path):
    from fastapi.testclient import TestClient

    from heartbeat_console.app import create_app
    from heartbeat_console.config import Settings

    settings = Settings(
        heartbeat_workspace=tmp_path / "no-ws",
        hermes_bag_dir=tmp_path / "no-bag",
        hermes_home=hermes_usage_home,
        claude_home=FIXTURES / "claude",
        codex_home=FIXTURES / "codex",
        antigravity_home=tmp_path / "no-agy",
        herdr_socket=tmp_path / "missing.sock",
        frontend_dist=tmp_path / "dist",
        herdr_events=False,
    )
    with TestClient(create_app(settings, usage=make_source(hermes_usage_home))) as c:
        yield c


def test_api_usage_default_window_and_shape(client):
    res = client.get("/api/usage")
    assert res.status_code == 200
    body = res.json()
    assert body["window_days"] == 7
    assert set(body) >= {"generated_at", "window_days", "totals", "by_model", "by_day", "by_source", "by_profile", "rate_limits"}
    assert set(body["totals"]) >= {"tokens_in", "tokens_out", "cache_read", "cache_write", "reasoning", "api_calls", "estimated_cost_usd", "sessions"}
    assert set(body["by_model"][0]) >= {"model", "provider", "source", "sessions", "api_calls", "tokens_in", "tokens_out", "cache_read", "cache_write", "reasoning", "estimated_cost_usd", "share_pct"}
    assert set(body["by_day"][0]) >= {"date", "model", "tokens_total", "estimated_cost_usd"}
    assert set(body["by_source"][0]) >= {"source", "sessions", "tokens_total", "estimated_cost_usd"}
    assert set(body["by_profile"][0]) >= {"profile", "sessions", "tokens_total", "estimated_cost_usd"}
    assert set(body["rate_limits"]) >= {"available", "anthropic", "codex", "raw"}
    assert body["totals"]["estimated_cost_usd"] == pytest.approx(4.81)


def test_api_usage_days_is_clamped_and_non_integers_are_422(client):
    assert client.get("/api/usage?days=500").json()["window_days"] == 90
    assert client.get("/api/usage?days=0").json()["window_days"] == 1
    assert client.get("/api/usage?days=30").json()["window_days"] == 30
    assert client.get("/api/usage?days=abc").status_code == 422


def test_api_usage_is_cached_per_window_for_30_seconds(client):
    first = client.get("/api/usage?days=7").json()
    again = client.get("/api/usage?days=7").json()
    other = client.get("/api/usage?days=1").json()
    assert again["generated_at"] == first["generated_at"]
    assert other["window_days"] == 1


# ----------------------------------------------------------------------------- antigravity (agy)
# agy's store has no token counts (steps are undecoded protobuf), so it gets its own block of sessions and
# steps per local day instead of rows in the token tables.
def _agy_usage_store(tmp_path: Path) -> Path:
    from .fixtures_antigravity import Conv, build_agy_store

    return build_agy_store(
        tmp_path / "antigravity-cli",
        [
            Conv("u-today", NOW - 3600, step_count=5),
            Conv("u-today-sub", NOW - 1800, step_count=20, agent_name="reviewer", parent="u-today", nesting_depth=1),
            Conv("u-tz", TZ_EDGE, step_count=7),  # 03:30Z on the 6th = 22:30 on the 5th in New York
            Conv("u-old", NOW - 10 * DAY, step_count=99),
        ],
    )


def test_antigravity_sessions_and_steps_per_local_day(hermes_usage_home: Path, tmp_path: Path):
    src = make_source(hermes_usage_home)
    src_agy = UsageSource(hermes_usage_home, FIXTURES / "claude", FIXTURES / "codex", FIXTURES, runner=fake_runner(), now=lambda: NOW, tz=NY,
                          antigravity_home=_agy_usage_store(tmp_path))
    report = src_agy.usage(days=7)
    agy = report["antigravity"]
    assert agy["available"] is True and agy["error"] is None
    assert agy["by_day"] == [{"date": "2026-11-05", "sessions": 1, "steps": 7}, {"date": "2026-11-06", "sessions": 2, "steps": 25}]
    assert agy["totals"] == {"sessions": 3, "steps": 32}  # u-old is 10 days back
    assert report["stores"]["antigravity"] is True
    wider = src_agy.usage(days=30)["antigravity"]
    assert wider["by_day"][0] == {"date": "2026-10-27", "sessions": 1, "steps": 99} and wider["totals"] == {"sessions": 4, "steps": 131}
    # no tokens from agy: the token tables are exactly what they are without it
    plain = src.usage(days=7)
    for key in ("totals", "by_model", "by_day", "by_source", "by_profile"):
        assert report[key] == plain[key], key


def test_antigravity_store_missing_or_unreadable_degrades_in_the_usage_report(hermes_usage_home: Path, tmp_path: Path):
    def report_for(home: Path) -> dict:
        return UsageSource(hermes_usage_home, FIXTURES / "claude", FIXTURES / "codex", FIXTURES, runner=fake_runner(), now=lambda: NOW, tz=NY,
                           antigravity_home=home).usage(days=7)

    missing = report_for(tmp_path / "no-agy")
    assert missing["stores"]["antigravity"] is False
    assert missing["antigravity"]["available"] is False and "conversation_summaries.db" in missing["antigravity"]["error"]
    assert missing["antigravity"]["by_day"] == [] and missing["antigravity"]["totals"] == {"sessions": 0, "steps": 0}
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "conversation_summaries.db").write_bytes(b"not sqlite " * 100)
    assert report_for(broken)["antigravity"]["available"] is False


def test_usage_without_an_antigravity_home_keeps_the_old_shape(hermes_usage_home: Path):
    report = make_source(hermes_usage_home).usage(days=7)
    assert "antigravity" not in report and "antigravity" not in report["stores"]


def test_the_app_passes_the_antigravity_home_to_the_usage_source(tmp_path: Path):
    from heartbeat_console.app import create_app
    from heartbeat_console.config import Settings

    settings = Settings(heartbeat_workspace=tmp_path / "no-ws", hermes_bag_dir=tmp_path / "no-bag", hermes_home=tmp_path / "h",
                        claude_home=tmp_path / "c", codex_home=tmp_path / "x", antigravity_home=tmp_path / "agy",
                        herdr_socket=tmp_path / "missing.sock", frontend_dist=tmp_path / "dist", herdr_events=False)
    assert create_app(settings).state.usage.antigravity_home == tmp_path / "agy"

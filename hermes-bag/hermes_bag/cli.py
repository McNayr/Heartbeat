from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import sys

from .checkpoint import Checkpoint, write_checkpoint
from .anthropic_usage import fetch_hermes_provider_usage
from .context_packet import DEFAULT_TOP, build_startup_packet, packet_to_compact_markdown, packet_to_markdown, portfolio_lanes
from .context_metrics import (
    M1_TARGET_TOKENS,
    analyze_context_costs,
    context_metrics_to_dict,
    format_context_metrics_markdown,
    format_startup_markdown,
    startup_log_paths,
    startup_metrics,
    session_start_times,
)
from .doc_gardening import consolidate_doc, consolidation_to_dict, format_consolidation_markdown
from .failures import record_failure
from .handoff import AUDIENCES, COMPACT_FORMATS, build_compact_block, build_handoff
from .index import build_index, query_index
from .lint_docs import format_lint_markdown, lint_workspace
from .log_analyzer import analysis_to_dict, analyze_log_paths, default_log_paths, format_log_analysis_markdown
from .manifest import build_manifest, render_manifest_markdown
from .prime import build_portfolio_prime, build_prime
from .status import build_status_report, format_status_markdown, status_to_dict
from .usage_budget import (
    find_best_usage_snapshot,
    find_latest_codex_usage,
    format_usage_markdown,
    snapshot_to_dict,
)

# Kit layout: this package lives in <kit>/hermes-bag/hermes_bag; HEARTBEAT_HOME overrides the kit root.
BAG_HOME = str(Path(__file__).resolve().parents[1])
KIT_HOME = os.environ.get("HEARTBEAT_HOME") or str(Path(BAG_HOME).parent)


def cmd_packet(args: argparse.Namespace) -> int:
    packet = build_startup_packet(
        args.workspace,
        project=args.project,
        mode=args.mode,
        budget=args.budget,
        checkpoints=args.checkpoints,
        lane=args.lane,
    )
    if args.format == "json":
        print(json.dumps(packet, indent=2))
    elif args.compact and not args.project:
        print(packet_to_compact_markdown(packet, portfolio_lanes(args.checkpoints)), end="")
    else:
        print(packet_to_markdown(packet), end="")
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    if args.manifest:
        manifest = build_manifest(args.workspace, max_headings=args.max_headings)
        if args.out:
            out = Path(args.out).expanduser()
            out.parent.mkdir(parents=True, exist_ok=True)
            if args.format == "json" or out.suffix == ".json":
                out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                print(f"Wrote manifest JSON: {out}")
            else:
                out.write_text(render_manifest_markdown(manifest), encoding="utf-8")
                json_out = out.with_suffix(".json")
                json_out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                print(f"Wrote manifest: {out}")
                print(f"Wrote manifest JSON: {json_out}")
            return 0
        if args.format == "json":
            print(json.dumps(manifest, indent=2))
        else:
            print(render_manifest_markdown(manifest), end="")
        return 0
    index = build_index(args.workspace)
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(index, indent=2), encoding="utf-8")
        print(f"Wrote index: {out}")
    else:
        print(json.dumps(index, indent=2))
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    if args.index:
        index = json.loads(Path(args.index).expanduser().read_text(encoding="utf-8"))
    else:
        index = build_index(args.workspace)
    results = query_index(index, args.q, limit=args.limit, tier=args.tier)
    if args.format == "json":
        print(json.dumps(results, indent=2))
    else:
        for result in results:
            tier = result.get("tier", "unknown")
            print(f"{result['score']:>2}  [{tier}]  {result['relative_path']}  — {result['title']}")
            if result.get("summary"):
                print(f"    {result['summary']}")
    return 0


def _load_checkpoint_args(args: argparse.Namespace) -> Checkpoint:
    if args.json:
        data = json.loads(Path(args.json).expanduser().read_text(encoding="utf-8"))
        return Checkpoint.from_mapping(data)
    return Checkpoint(
        active_task=args.active_task or "",
        completed=args.completed or [],
        modified_files=args.modified_file or [],
        verification=args.verification or [],
        blockers=args.blocker or [],
        next_files=args.next_file or [],
        next_step=args.next_step or "",
    )


def cmd_consolidate(args: argparse.Namespace) -> int:
    reports = [
        consolidate_doc(doc, archive_dir=args.archive_dir, apply=args.apply, threshold=args.threshold)
        for doc in args.doc
    ]
    if args.format == "json":
        print(json.dumps([consolidation_to_dict(report) for report in reports], indent=2))
    else:
        print(format_consolidation_markdown(reports), end="")
    return 0


def cmd_handoff(args: argparse.Namespace) -> int:
    try:
        text = build_handoff(args.target, args.lane, audience=args.audience, session_id=args.session_id, hermes_home=args.hermes_home)
    except FileNotFoundError as exc:
        print(f"hermes-bag handoff: {exc}")
        return 1
    print(text, end="")
    return 0


def cmd_lint_docs(args: argparse.Namespace) -> int:
    report = lint_workspace(args.workspace, threshold=args.threshold)
    if args.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(format_lint_markdown(report), end="")
    return 1 if report["total_ruts"] else 0


def cmd_compact_block(args: argparse.Namespace) -> int:
    try:
        text = build_compact_block(args.target, args.lane, fmt=args.format)
    except FileNotFoundError as exc:
        print(f"hermes-bag compact-block: {exc}")
        return 1
    print(text, end="")
    return 0


def cmd_checkpoint(args: argparse.Namespace) -> int:
    if args.failed:
        ledger = record_failure(args.target, args.failed, lane=args.lane)
        print(f"Recorded failure: {ledger}")
        if not (args.json or args.active_task or args.next_step):
            return 0
    checkpoint = _load_checkpoint_args(args)
    out = write_checkpoint(args.target, checkpoint, filename=args.filename, lane=args.lane)
    print(f"Wrote checkpoint: {out}")
    if out.name != args.filename:
        index = Path(args.target).expanduser().resolve() / args.filename
        print(f"Updated lane index: {index} (lane `{checkpoint.lane}`)")
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    if args.runtime != "codex":
        snapshot = fetch_hermes_provider_usage(args.runtime, hermes_bin=args.hermes_bin)
        if snapshot is None:
            print(f"No {args.runtime} usage available from `{args.hermes_bin} usage --provider {args.runtime} --json`")
            return 1
        if args.format == "json":
            print(json.dumps(snapshot_to_dict(snapshot), indent=2))
        else:
            print(format_usage_markdown(snapshot), end="")
        return 0
    snapshot = find_latest_codex_usage(args.codex_home)
    if snapshot is None:
        print(f"No Codex usage events found under {Path(args.codex_home).expanduser()}")
        return 1
    if args.format == "json":
        print(json.dumps(snapshot_to_dict(snapshot), indent=2))
    else:
        print(format_usage_markdown(snapshot), end="")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    paths = [Path(path).expanduser() for path in args.log] if args.log else default_log_paths(args.hermes_home)
    analysis = analyze_log_paths(paths, since=_since_from_args(args))
    if args.format == "json":
        print(json.dumps(analysis_to_dict(analysis), indent=2))
    else:
        print(format_log_analysis_markdown(analysis), end="")
    return 0 if analysis.scanned_files else 1


def _load_usage_for_status(args: argparse.Namespace, source: str | None = None):
    return find_latest_codex_usage(args.codex_home)


def cmd_status(args: argparse.Namespace) -> int:
    codex_source = args.source
    if args.primary_runtime != "codex" and args.source == "auto":
        codex_source = "local"
    read_codex = args.primary_runtime == "codex" or args.advisory == "codex"
    usage_snapshot = None if (args.skip_usage or not read_codex) else _load_usage_for_status(args, source=codex_source)
    primary_snapshot = None
    if not args.skip_usage and args.primary_runtime != "codex":
        primary_snapshot = fetch_hermes_provider_usage(args.primary_runtime, hermes_bin=args.hermes_bin)
    log_paths = [Path(path).expanduser() for path in args.log] if args.log else default_log_paths(args.hermes_home)
    log_analysis = None if args.skip_logs else analyze_log_paths(log_paths, since=_since_from_args(args))
    report = build_status_report(
        usage_snapshot=usage_snapshot,
        log_analysis=log_analysis,
        primary_runtime=args.primary_runtime,
        primary_snapshot=primary_snapshot,
        scarce_runtimes=("codex",) if args.advisory == "codex" else (),
    )
    if args.format == "json":
        print(json.dumps(status_to_dict(report), indent=2))
    else:
        print(format_status_markdown(report), end="")
    return 0


def cmd_prime(args: argparse.Namespace) -> int:
    status = None
    if not args.mode:
        primary_snapshot = None if args.skip_usage else fetch_hermes_provider_usage(args.primary_runtime, hermes_bin=args.hermes_bin)
        log_analysis = None if args.skip_logs else analyze_log_paths(default_log_paths(args.hermes_home), since=_since_from_args(args))
        status = build_status_report(usage_snapshot=None, log_analysis=log_analysis, primary_runtime=args.primary_runtime, primary_snapshot=primary_snapshot, scarce_runtimes=())
    if not args.project:
        print(
            build_portfolio_prime(
                args.workspace,
                target=args.target,
                checkpoints=args.checkpoints,
                mode=args.mode,
                status=status,
                top=args.top,
                max_bytes=args.max_bytes,
                primary_runtime=args.primary_runtime,
            ),
            end="",
        )
        return 0
    print(
        build_prime(
            args.workspace,
            args.project,
            target=args.target,
            lane=args.lane,
            mode=args.mode,
            status=status,
            checkpoints=args.checkpoints,
            max_bytes=args.max_bytes,
            primary_runtime=args.primary_runtime,
        ),
        end="",
    )
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    paths = [Path(path).expanduser() for path in args.log] if args.log else default_log_paths(args.hermes_home)
    if args.title_like is not None and not args.startup:
        print("hermes-bag: --title-like needs --startup", file=sys.stderr)
        return 2
    if args.startup:
        if not args.log:
            paths = startup_log_paths(args.hermes_home)
        state_db = args.state_db or str(Path(args.hermes_home).expanduser() / "state.db")
        try:
            starts = session_start_times(state_db, args.title_like)
        except sqlite3.Error as exc:
            if args.title_like is not None:
                print(f"hermes-bag: cannot read session titles from {state_db}: {exc}", file=sys.stderr)
                return 2
            print(f"hermes-bag: no session start times from {state_db} ({exc}); logs only, so a turn 1 that rotated out of the oldest log can pass as complete", file=sys.stderr)
            starts = None
        sessions = set(starts or ()) if args.title_like is not None else None
        report = startup_metrics(paths, since=_since_from_args(args), sessions=sessions, started_at=starts)
        if args.format == "json":
            print(json.dumps(report, indent=2))
        else:
            print(format_startup_markdown(report), end="")
        return 0 if report["scanned_files"] else 1
    metrics = analyze_context_costs(paths, since=_since_from_args(args))
    if args.format == "json":
        print(json.dumps(context_metrics_to_dict(metrics), indent=2))
    else:
        print(format_context_metrics_markdown(metrics), end="")
    return 0 if metrics.scanned_files else 1


def _since_from_args(args: argparse.Namespace) -> datetime | None:
    hours = getattr(args, "since_hours", None)
    if hours is None or hours <= 0:
        return None
    return datetime.now() - timedelta(hours=hours)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hermes-bag", description="Hermes bag context acceleration CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    packet = sub.add_parser("packet", help="Generate a compact Heartbeat/Pulse context packet")
    packet.add_argument("--workspace", default=KIT_HOME)
    packet.add_argument("--project")
    packet.add_argument("--mode", choices=["SAFE_HANDOFF", "CONSERVE", "CAUTION", "NORMAL"])
    packet.add_argument("--budget", action="store_true", help="Append a Budget section: estimated tokens (bytes/4) of the packet plus its open-first files versus the mode limit, with a warning when over")
    packet.add_argument("--checkpoints", help="Directory of lane checkpoints to recite from (default: this repo's checkpoints/)")
    packet.add_argument("--lane", help="Lane whose `## Recite` block ends a focused packet (default: the --project slug)")
    packet.add_argument("--compact", action="store_true", help="Portfolio markdown with one line per active project (top 6 of PROJECTS.md `## Priority Order` plus projects with a lane checkpoint from the last 7 days, lane next step or brief state/next) and the rest by name; ignored with --project or --format json")
    packet.add_argument("--format", choices=["markdown", "json"], default="markdown")
    packet.set_defaults(func=cmd_packet)

    index = sub.add_parser("index", help="Build a deterministic markdown file index, or a navigation manifest with --manifest")
    index.add_argument("--workspace", default=KIT_HOME)
    index.add_argument("--out", help="Write the JSON index here; with --manifest, write CONTEXT_MANIFEST-style markdown here plus a sibling .json")
    index.add_argument("--manifest", action="store_true", help="Emit a one-line-per-doc navigation manifest (size, date, when-to-open hint, top H2s; archives collapsed) instead of the raw index")
    index.add_argument("--max-headings", type=int, default=4, help="H2 headings listed per doc in the manifest")
    index.add_argument("--format", choices=["markdown", "json"], default="markdown", help="manifest output format (the raw index is always JSON)")
    index.set_defaults(func=cmd_index)

    query = sub.add_parser("query", help="Query an existing or freshly-built markdown index")
    query.add_argument("q")
    query.add_argument("--workspace", default=KIT_HOME)
    query.add_argument("--index")
    query.add_argument("--limit", type=int, default=10)
    query.add_argument("--tier", choices=["root-policy", "registry", "project-brief", "reference"], help="Restrict results to one source tier")
    query.add_argument("--format", choices=["markdown", "json"], default="markdown")
    query.set_defaults(func=cmd_query)

    consolidate = sub.add_parser(
        "consolidate",
        help="Archive repetitive dated run-log blocks out of live docs (dry run unless --apply)",
    )
    consolidate.add_argument("--doc", action="append", required=True, help="Markdown doc to garden (repeatable)")
    consolidate.add_argument("--archive-dir", help="Archive directory (default: <doc dir>/archive)")
    consolidate.add_argument("--threshold", type=int, default=3, help="Minimum stock-phrase matches per block")
    consolidate.add_argument("--apply", action="store_true", help="Write the archive and pointer lines")
    consolidate.add_argument("--format", choices=["markdown", "json"], default="markdown")
    consolidate.set_defaults(func=cmd_consolidate)

    handoff = sub.add_parser("handoff", help="Paste-ready brief from a lane checkpoint + failure ledger + open TODO (for /new, a subagent, or a one-shot Codex run)")
    handoff.add_argument("--target", default=".", help="Repo holding checkpoints/<lane>.md and docs/FAILURES.md")
    handoff.add_argument("--lane", required=True, help="Lane slug whose checkpoint to brief from")
    handoff.add_argument("--for", dest="audience", choices=list(AUDIENCES), default="new", help="new: adds the Hermes session id + session_search anchors; subagent: adds the report-back contract; codex: no Hermes-specific lines")
    handoff.add_argument("--session-id", help="Previous Hermes session id (default: newest local session in the target repo from ~/.hermes/state.db)")
    handoff.add_argument("--hermes-home", default="~/.hermes")
    handoff.set_defaults(func=cmd_handoff)

    lint = sub.add_parser("lint-docs", help="Anti-rut check: exit 1 when any live markdown doc has N+ near-identical blocks in a row (archives, scratch and runtime dirs skipped)")
    lint.add_argument("--workspace", default=BAG_HOME)
    lint.add_argument("--threshold", type=int, default=3, help="Blocks in a row that count as a rut")
    lint.add_argument("--format", choices=["markdown", "json"], default="markdown")
    lint.set_defaults(func=cmd_lint_docs)

    compact = sub.add_parser("compact-block", help="Generated compaction contract for a lane: what any summarizer must preserve (markdown for CLAUDE.md/AGENTS.md, or a one-paragraph focus string)")
    compact.add_argument("--target", default=".", help="Repo holding checkpoints/<lane>.md")
    compact.add_argument("--lane", required=True)
    compact.add_argument("--format", choices=list(COMPACT_FORMATS), default="markdown")
    compact.set_defaults(func=cmd_compact_block)

    checkpoint = sub.add_parser("checkpoint", help="Write a compact SESSION_CONTEXT_CHECKPOINT.md (per-lane with --lane)")
    checkpoint.add_argument("--target", default=".", help="Directory to receive the checkpoint file")
    checkpoint.add_argument("--filename", default="SESSION_CONTEXT_CHECKPOINT.md")
    checkpoint.add_argument("--lane", help="Lane slug (e.g. hermes-bag): write checkpoints/<lane>.md and keep the main file as a lane index so concurrent sessions never overwrite each other")
    checkpoint.add_argument("--failed", metavar="MESSAGE", help="Record a failure in <target>/docs/FAILURES.md (newest first, capped, identical messages counted) and exit unless checkpoint fields are also given")
    checkpoint.add_argument("--json", help="Read checkpoint fields from a JSON file")
    checkpoint.add_argument("--active-task")
    checkpoint.add_argument("--completed", action="append")
    checkpoint.add_argument("--modified-file", action="append")
    checkpoint.add_argument("--verification", action="append")
    checkpoint.add_argument("--blocker", action="append")
    checkpoint.add_argument("--next-file", action="append")
    checkpoint.add_argument("--next-step")
    checkpoint.set_defaults(func=cmd_checkpoint)

    usage = sub.add_parser("usage", help="Read the latest usage snapshot for a runtime (default: the primary Anthropic runtime via `hermes usage`) and recommend an operating mode")
    usage.add_argument("--runtime", choices=["anthropic", "codex"], default="anthropic", help="anthropic reads `hermes usage --provider anthropic --json`; codex reads local Codex session logs")
    usage.add_argument("--hermes-bin", default="hermes", help="Hermes CLI used for the anthropic runtime")
    usage.add_argument("--source", choices=["auto", "local"], default="auto", help="codex only: local Codex session logs (this kit has no live Codex meter)")
    usage.add_argument("--codex-home", default="~/.codex")
    usage.add_argument("--hermes-home", default="~/.hermes")
    usage.add_argument("--format", choices=["markdown", "json"], default="markdown")
    usage.set_defaults(func=cmd_usage)

    logs = sub.add_parser("logs", help="Analyze Hermes logs for recent compression timeout and rate-limit risk")
    logs.add_argument("--hermes-home", default="~/.hermes")
    logs.add_argument("--log", action="append", help="Log file to scan; defaults to ~/.hermes/logs/agent.log and errors.log")
    logs.add_argument("--since-hours", type=float, default=24, help="Only count timestamped log lines from the last N hours; pass 0 for full history")
    logs.add_argument("--format", choices=["markdown", "json"], default="markdown")
    logs.set_defaults(func=cmd_logs)

    prime = sub.add_parser("prime", help="One startup read: identity, lane task + next step, open-first + selected brief, then mode / budget / recent failures / Recite (3h band order, capped)")
    prime.add_argument("--workspace", default=KIT_HOME)
    prime.add_argument("--project", help="Project display name or slug from PROJECTS.md (omit for the portfolio prime: active projects, other lanes, the rest by name)")
    prime.add_argument("--top", type=int, default=DEFAULT_TOP, help="Portfolio prime: how many of PROJECTS.md `## Priority Order` are always active (projects with a lane checkpoint from the last 7 days are added)")
    prime.add_argument("--target", default=BAG_HOME, help="Repo holding checkpoints/<lane>.md and docs/FAILURES.md")
    prime.add_argument("--lane", help="Lane slug (default: the project)")
    prime.add_argument("--checkpoints", help="Checkpoints dir (default: <target>/checkpoints)")
    prime.add_argument("--mode", choices=["SAFE_HANDOFF", "CONSERVE", "CAUTION", "NORMAL"], help="Skip the usage/log read and use this mode")
    prime.add_argument("--max-bytes", type=int, default=6000)
    prime.add_argument("--primary-runtime", choices=["anthropic", "codex"], default=os.environ.get("HERMES_BAG_PRIMARY_RUNTIME", "anthropic"))
    prime.add_argument("--hermes-bin", default="hermes")
    prime.add_argument("--hermes-home", default="~/.hermes")
    prime.add_argument("--since-hours", type=float, default=24)
    prime.add_argument("--skip-usage", action="store_true")
    prime.add_argument("--skip-logs", action="store_true")
    prime.set_defaults(func=cmd_prime)

    status = sub.add_parser("status", help="Combined startup/status policy from the primary runtime's usage budget and log risk")
    status.add_argument("--primary-runtime", choices=["anthropic", "codex"], default=os.environ.get("HERMES_BAG_PRIMARY_RUNTIME", "anthropic"), help="runtime whose usage band sets the global mode (env HERMES_BAG_PRIMARY_RUNTIME); other runtimes become advisory lines")
    status.add_argument("--hermes-bin", default="hermes", help="Hermes CLI used to read anthropic usage")
    status.add_argument("--advisory", choices=["none", "codex"], default="none", help="also read scarce-runtime telemetry for an advisory eligibility line (codex scans ~/.codex/sessions, several seconds)")
    status.add_argument("--source", choices=["auto", "local"], default="auto", help="codex usage source: local Codex session logs (advisory unless --primary-runtime codex)")
    status.add_argument("--codex-home", default="~/.codex")
    status.add_argument("--hermes-home", default="~/.hermes")
    status.add_argument("--log", action="append", help="Log file to scan; defaults to ~/.hermes/logs/agent.log and errors.log")
    status.add_argument("--since-hours", type=float, default=24, help="Only count timestamped log lines from the last N hours; pass 0 for full history")
    status.add_argument("--skip-usage", action="store_true", help="Do not fetch usage telemetry")
    status.add_argument("--skip-logs", action="store_true", help="Do not scan Hermes logs")
    status.add_argument("--format", choices=["markdown", "json"], default="markdown")
    status.set_defaults(func=cmd_status)

    metrics = sub.add_parser("metrics", help="Analyze recent context token growth and repeated file/search tool costs")
    metrics.add_argument("--hermes-home", default="~/.hermes")
    metrics.add_argument("--log", action="append", help="Log file to scan; defaults to ~/.hermes/logs/agent.log and errors.log")
    metrics.add_argument("--since-hours", type=float, default=24, help="Only count timestamped log lines from the last N hours; pass 0 for full history")
    metrics.add_argument("--startup", action="store_true", help=f"Per-session startup report instead: first-call floor, M1 turn-1 context growth (target <= {M1_TARGET_TOKENS}), peak input (M3), turns; one row per session")
    metrics.add_argument("--title-like", help="With --startup: only sessions whose Hermes title matches this SQL LIKE pattern, e.g. 'Open heartbeat%%'; the M1 summary then counts all of them")
    metrics.add_argument("--state-db", help="Hermes state DB, opened read-only, for session start times and --title-like (default: <hermes-home>/state.db)")
    metrics.add_argument("--format", choices=["markdown", "json"], default="markdown")
    metrics.set_defaults(func=cmd_metrics)

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())


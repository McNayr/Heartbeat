"""`lint-docs`: fail when a markdown doc contains a run of near-identical blocks.

Improvement Plan 2026-11, Phase 3g (metric M5). The anti-rut rule: any writer —
human, agent or cron — rolls identical outcomes into one counter line instead of
appending the same block again. `hermes_bag/failures.py` is the reference
implementation (`(xN, first ...)`); `consolidate` is the repair tool for docs
that already drifted. This linter is the detector that keeps it that way.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Sequence

from .doc_gardening import POINTER_MARK, split_blocks
from .index import build_index
from .manifest import EXCLUDED_DIRS, _archive_group

DEFAULT_RUT_THRESHOLD = 3
MIN_BLOCK_CHARS = 80  # average; shorter same-shaped lines are a list or a template placeholder, not a rut
_TS_RE = re.compile(r"20\d\d-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
_HEX_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
_WS_RE = re.compile(r"\s+")
_RUNTIME_DIRS = {"checkpoints", ".hermes-bag"}
_ARCHIVE_NAME_RE = re.compile(r"(?:^|[_-])archive(?:[_-]|$)", re.IGNORECASE)


def normalize_block(text: str) -> str:
    """Shape of a block with its volatile parts removed: timestamps, numbers, hashes, list markers, case, spacing."""
    lines = [_LIST_MARKER_RE.sub("", line) for line in text.splitlines()]
    flat = " ".join(lines)
    flat = _TS_RE.sub("", flat)
    flat = _HEX_RE.sub("#", flat)
    flat = _NUM_RE.sub("#", flat)
    return _WS_RE.sub(" ", flat).strip().lower()


def _is_pointer(text: str) -> bool:
    return POINTER_MARK in text and "consolidate" in text


def find_ruts(lines: Sequence[str], threshold: int = DEFAULT_RUT_THRESHOLD) -> list[dict[str, Any]]:
    """Consecutive non-heading blocks with the same normalized shape, `threshold` or more in a row."""
    ruts: list[dict[str, Any]] = []
    run: list[Any] = []
    run_shape = ""

    def flush() -> None:
        chars = sum(len(block.text) for block in run)
        if len(run) >= threshold and chars >= MIN_BLOCK_CHARS * len(run):
            ruts.append(
                {
                    "line": run[0].start + 1,
                    "count": len(run),
                    "chars": chars,
                    "sample": run[0].lines[0].strip(),
                }
            )

    for block in split_blocks(list(lines)):
        shape = "" if block.kind == "heading" or _is_pointer(block.text) else normalize_block(block.text)
        if shape and shape == run_shape:
            run.append(block)
            continue
        flush()
        run, run_shape = ([block], shape) if shape else ([], "")
    flush()
    return ruts


def _skip(rel: str) -> bool:
    """Archives (dirs or `*_ARCHIVE_*` files), scratch and runtime dirs are verbatim history, not live docs."""
    segments = rel.replace("\\", "/").split("/")
    parts, name = segments[:-1], segments[-1]
    if any(part in EXCLUDED_DIRS or part in _RUNTIME_DIRS for part in parts):
        return True
    return _archive_group(rel) is not None or _ARCHIVE_NAME_RE.search(Path(name).stem) is not None


def lint_workspace(workspace: str | Path, threshold: int = DEFAULT_RUT_THRESHOLD) -> dict[str, Any]:
    root = Path(workspace).expanduser().resolve()
    files: list[dict[str, Any]] = []
    scanned = 0
    for item in build_index(root).get("files", []):
        rel = str(item.get("relative_path", "")).replace("\\", "/")
        if not rel or _skip(rel):
            continue
        scanned += 1
        text = Path(item["path"]).read_text(encoding="utf-8", errors="replace")
        ruts = find_ruts(text.splitlines(), threshold)
        if ruts:
            files.append({"relative_path": rel, "path": item["path"], "ruts": ruts})
    files.sort(key=lambda entry: entry["relative_path"])
    return {
        "workspace": str(root),
        "threshold": threshold,
        "scanned_files": scanned,
        "files": files,
        "total_ruts": sum(len(entry["ruts"]) for entry in files),
    }


def format_lint_markdown(report: dict[str, Any]) -> str:
    total = report["total_ruts"]
    lines = ["# Doc lint (anti-rut)", "", f"Workspace: `{report['workspace']}`; threshold: {report['threshold']} near-identical blocks in a row", ""]
    for entry in report["files"]:
        for rut in entry["ruts"]:
            sample = rut["sample"] if len(rut["sample"]) <= 100 else rut["sample"][:99] + "…"
            lines.append(
                f"- `{entry['relative_path']}:{rut['line']}` — {rut['count']} near-identical blocks ({rut['chars']} chars): `{sample}` "
                f"→ roll them into one counter line (`... (xN, first <date>)`); `consolidate --doc <file> --apply` archives AFK/cron runs it recognizes"
            )
    if report["files"]:
        lines.append("")
    verdict = "PASS" if total == 0 else "FAIL"
    noun = "rut" if total == 1 else "ruts"
    lines.append(f"Result: {verdict} ({total} {noun} in {report['scanned_files']} files)")
    return "\n".join(lines) + "\n"

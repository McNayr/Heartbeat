"""Deterministic doc gardening: archive repetitive dated blocks out of live docs.

Why: automated runs (AFK cron loops) appended near-identical status
paragraphs to CURRENT_STATE / SESSION_SAVE / TODO / CHRONOLOGY hundreds of
times, so reading a project cost ~250K chars. This module moves such blocks
verbatim into a dated archive file and leaves one pointer line per run. It
never rewrites or summarizes live text (an LLM rewrite collapses context;
see docs/research/2026-11-06-context-engineering-techniques.md, ACE), and it
archives rather than deletes (restorable compression).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

# Stock phrases that only the automated run-log blocks use together. A block
# must match at least ``threshold`` of them (default 3) and carry a timestamp.
SIGNATURES: tuple[str, ...] = (
    r"AFK cron",
    r"\bstatus\b[^.\n]{0,40}\b(?:remained|stayed|moved|improved|regressed|still reports|reports)\b",
    r"packet[^.\n]{0,30}\bworked\b",
    r"\bcompileall\b",
    r"No public Pulse",
    r"context-engine activation",
    r"Risk: (?:WATCH|CRITICAL|UNKNOWN)",
    r"repeated file/search",
    r"Checkpoint now",
)
_SIGNATURE_RES = tuple(re.compile(pattern, re.IGNORECASE) for pattern in SIGNATURES)
TIMESTAMP_RE = re.compile(r"20\d\d-\d\d-\d\d(?:T\d\d:\d\d(?::\d\d)?)?")
_LIST_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")
DEFAULT_THRESHOLD = 3
DEFAULT_LABEL = "repetitive AFK/cron run entries"
POINTER_MARK = "Archived "


@dataclass
class Block:
    start: int  # first line index (inclusive)
    end: int  # last line index (exclusive)
    lines: list[str]
    kind: str  # "heading" | "item" | "paragraph"

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def indent(self) -> str:
        match = _LIST_ITEM_RE.match(self.lines[0])
        return match.group(1) if match else ""


def split_blocks(lines: list[str]) -> list[Block]:
    """Split lines into headings, list items (with continuation lines) and paragraphs.

    Blank lines are block boundaries and are never part of a block, so
    replacing a block's line range leaves surrounding formatting untouched.
    """
    blocks: list[Block] = []
    current: Block | None = None

    def close() -> None:
        nonlocal current
        if current is not None:
            blocks.append(current)
            current = None

    for index, line in enumerate(lines):
        if not line.strip():
            close()
            continue
        if line.startswith("#"):
            close()
            blocks.append(Block(index, index + 1, [line], "heading"))
            continue
        if _LIST_ITEM_RE.match(line):
            close()
            current = Block(index, index + 1, [line], "item")
            continue
        if current is None:
            current = Block(index, index + 1, [line], "paragraph")
        else:
            current.lines.append(line)
            current.end = index + 1
    close()
    return blocks


def signature_score(text: str) -> int:
    return sum(1 for pattern in _SIGNATURE_RES if pattern.search(text))


def timestamps(text: str) -> list[str]:
    return TIMESTAMP_RE.findall(text)


def is_boilerplate(block: Block, threshold: int = DEFAULT_THRESHOLD) -> bool:
    if block.kind == "heading":
        return False
    text = block.text
    if POINTER_MARK in text and "consolidate" in text:
        return False  # our own pointer line
    if not timestamps(text):
        return False
    # Only automated-run blocks: they name the AFK lane or are "Partially
    # completed" progress stamps. Phase notes that merely quote status stay.
    if not (re.search(r"\bAFK\b", text, re.IGNORECASE) or re.match(r"^\s*-\s+Partially completed", text)):
        return False
    score = signature_score(text)
    if score >= threshold:
        return True
    return score >= 2 and re.search(r"AFK cron", text, re.IGNORECASE) is not None


@dataclass
class Run:
    blocks: list[Block] = field(default_factory=list)

    @property
    def start(self) -> int:
        return self.blocks[0].start

    @property
    def end(self) -> int:
        return self.blocks[-1].end

    @property
    def chars(self) -> int:
        return sum(len(block.text) for block in self.blocks)

    @property
    def first_timestamp(self) -> str:
        return min(ts for block in self.blocks for ts in timestamps(block.text))

    @property
    def last_timestamp(self) -> str:
        return max(ts for block in self.blocks for ts in timestamps(block.text))

    @property
    def indent(self) -> str:
        return self.blocks[0].indent

    @property
    def kind(self) -> str:
        return self.blocks[0].kind


def find_runs(blocks: list[Block], threshold: int = DEFAULT_THRESHOLD) -> list[Run]:
    """Group consecutive boilerplate blocks; any other block ends the run."""
    runs: list[Run] = []
    current: Run | None = None
    for block in blocks:
        if is_boilerplate(block, threshold):
            if current is None:
                current = Run()
            current.blocks.append(block)
        else:
            if current is not None:
                runs.append(current)
                current = None
    if current is not None:
        runs.append(current)
    return runs


@dataclass
class ConsolidationReport:
    source: Path
    archive: Path
    runs: list[Run]
    before_chars: int
    after_chars: int
    applied: bool
    threshold: int

    @property
    def archived_blocks(self) -> int:
        return sum(len(run.blocks) for run in self.runs)

    @property
    def archived_chars(self) -> int:
        return sum(run.chars for run in self.runs)


def _pointer_line(run: Run, archive_rel: str, today: str, label: str) -> str:
    body = (
        f"{POINTER_MARK}{len(run.blocks)} {label} "
        f"({run.first_timestamp} .. {run.last_timestamp}) to `{archive_rel}` "
        f"on {today} via `python -m hermes_bag.cli consolidate`."
    )
    if run.kind == "item":
        return f"{run.indent}- {body}"
    return body


def _archive_header(source: Path, today: str) -> str:
    return (
        f"# {source.name} consolidated archive ({today})\n\n"
        f"Source: `{source}`. Blocks were moved here verbatim by "
        f"`python -m hermes_bag.cli consolidate`; the source keeps one pointer "
        f"line per run. Append-only; do not edit.\n"
    )


def _archive_section(run_number: int, run: Run) -> str:
    header = (
        f"\n## Run {run_number}: {len(run.blocks)} entries "
        f"({run.first_timestamp} .. {run.last_timestamp}), source lines {run.start + 1}-{run.end}\n\n"
    )
    return header + "\n\n".join(block.text for block in run.blocks) + "\n"


def consolidate_doc(
    source: str | Path,
    archive_dir: str | Path | None = None,
    *,
    apply: bool = False,
    threshold: int = DEFAULT_THRESHOLD,
    today: str | None = None,
    label: str = DEFAULT_LABEL,
) -> ConsolidationReport:
    source_path = Path(source).expanduser().resolve()
    today = today or date.today().isoformat()
    archive_root = Path(archive_dir).expanduser().resolve() if archive_dir else source_path.parent / "archive"
    archive_path = archive_root / f"{source_path.stem}_consolidated_{today}.md"

    text = source_path.read_text(encoding="utf-8")
    lines = text.split("\n")
    runs = find_runs(split_blocks(lines), threshold)
    try:
        archive_rel = archive_path.relative_to(source_path.parent).as_posix()
    except ValueError:
        archive_rel = str(archive_path)

    new_lines: list[str] = []
    cursor = 0
    archive_sections: list[str] = []
    existing_runs = 0
    if archive_path.exists():
        existing_runs = len(re.findall(r"^## Run \d+:", archive_path.read_text(encoding="utf-8"), re.MULTILINE))
    for number, run in enumerate(runs, start=existing_runs + 1):
        new_lines.extend(lines[cursor : run.start])
        new_lines.append(_pointer_line(run, archive_rel, today, label))
        archive_sections.append(_archive_section(number, run))
        cursor = run.end
    new_lines.extend(lines[cursor:])
    new_text = "\n".join(new_lines)

    report = ConsolidationReport(
        source=source_path,
        archive=archive_path,
        runs=runs,
        before_chars=len(text),
        after_chars=len(new_text),
        applied=False,
        threshold=threshold,
    )
    if apply and runs:
        archive_root.mkdir(parents=True, exist_ok=True)
        with archive_path.open("a", encoding="utf-8") as handle:
            if existing_runs == 0 and archive_path.stat().st_size == 0:
                handle.write(_archive_header(source_path, today))
            handle.write("".join(archive_sections))
        source_path.write_text(new_text, encoding="utf-8")
        report.applied = True
    return report


def consolidation_to_dict(report: ConsolidationReport) -> dict[str, Any]:
    return {
        "source": str(report.source),
        "archive": str(report.archive),
        "applied": report.applied,
        "threshold": report.threshold,
        "before_chars": report.before_chars,
        "after_chars": report.after_chars,
        "archived_blocks": report.archived_blocks,
        "archived_chars": report.archived_chars,
        "runs": [
            {
                "blocks": len(run.blocks),
                "chars": run.chars,
                "first": run.first_timestamp,
                "last": run.last_timestamp,
                "source_lines": [run.start + 1, run.end],
            }
            for run in report.runs
        ],
    }


def format_consolidation_markdown(reports: list[ConsolidationReport]) -> str:
    lines = ["# Doc Consolidation", ""]
    for report in reports:
        mode = "APPLIED" if report.applied else "DRY RUN"
        pct = (report.archived_chars * 100 // report.before_chars) if report.before_chars else 0
        lines.append(f"## {report.source.name} ({mode})")
        lines.append("")
        lines.append(f"- Archive: `{report.archive}`")
        lines.append(
            f"- Blocks: {report.archived_blocks} in {len(report.runs)} run(s); "
            f"chars {report.before_chars:,} -> {report.after_chars:,} ({pct}% archived)"
        )
        for number, run in enumerate(report.runs, start=1):
            lines.append(
                f"  - run {number}: {len(run.blocks)} blocks, {run.chars:,} chars, "
                f"{run.first_timestamp} .. {run.last_timestamp}, lines {run.start + 1}-{run.end}"
            )
        if not report.runs:
            lines.append("- Nothing to consolidate.")
        lines.append("")
    if any(not report.applied and report.runs for report in reports):
        lines.append("Dry run: re-run with `--apply` to write the archive and pointer lines.")
        lines.append("")
    return "\n".join(lines)

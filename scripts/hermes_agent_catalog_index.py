#!/usr/bin/env python3
"""Build a compact Hermes-friendly index from Codex agent TOMLs.

The full Codex catalog is useful to Heartbeat, but too large to load into every
Hermes context. This script emits compact routing metadata and keeps full
`developer_instructions` lazy-loaded from the original TOML files.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_SOURCE = Path("~/.codex/agents").expanduser()
BLOCKED_MODELS = {"gpt-5.3-codex-spark"}
# Model identifiers that passed a fresh Codex invocation on this account.
# This records model reachability, not full custom-agent configuration validation.
SUPPORTED_MODELS = {"gpt-5.4", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"}

BUCKET_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("eval", ("eval", "evaluation", "regression", "hallucination", "observability", "prompt")),
    ("govern", ("governance", "risk", "guardrail", "responsible", "compliance", "policy", "privacy", "gdpr", "hipaa")),
    ("platform", ("platform", "golden", "idp", "backstage", "developer portal")),
    ("debug", ("debug", "error", "incident", "failure", "trace", "browser-debugger")),
    ("review", ("review", "auditor", "security", "quality", "architect-reviewer")),
    ("docs", ("doc", "readme", "writer", "technical-writer", "api-documenter")),
    ("orchestrate", ("orchestr", "coordinator", "distributor", "organizer", "workflow")),
    ("map", ("map", "search", "research", "analyst", "discovery", "investigate", "assumption")),
    ("build", ("developer", "engineer", "specialist", "architect", "pro", "frontend", "backend", "fullstack", "cli")),
]

CORE_BUCKET_OVERRIDES = {
    "research-analyst": "map",
    "code-mapper": "map",
    "search-specialist": "map",
    "docs-researcher": "map",
    "backend-developer": "build",
    "frontend-developer": "build",
    "fullstack-developer": "build",
    "debugger": "debug",
    "browser-debugger": "debug",
    "error-detective": "debug",
    "incident-responder": "debug",
    "reviewer": "review",
    "code-reviewer": "review",
    "architect-reviewer": "review",
    "security-auditor": "review",
    "documentation-engineer": "docs",
    "technical-writer": "docs",
    "api-documenter": "docs",
    "knowledge-synthesizer": "orchestrate",
    "task-distributor": "orchestrate",
    "multi-agent-coordinator": "orchestrate",
    "workflow-orchestrator": "orchestrate",
    "eval-engineer": "eval",
    "prompt-regression-tester": "eval",
    "hallucination-investigator": "eval",
    "ai-observability-engineer": "eval",
    "ai-governance-auditor": "govern",
    "model-risk-manager": "govern",
    "policy-guardrail-designer": "govern",
    "responsible-ai-reviewer": "govern",
    "golden-path-designer": "platform",
    "idp-architect": "platform",
    "platform-product-manager": "platform",
    "backstage-specialist": "platform",
}


def compact_tags(name: str, description: str, bucket: str) -> list[str]:
    text = f"{name} {description}".lower()
    raw = re.findall(r"[a-z][a-z0-9]+", text.replace("-", " "))
    stop = {
        "when", "task", "needs", "agent", "subagent", "with", "that", "this", "use",
        "for", "and", "the", "into", "from", "focused", "specialist", "developer",
    }
    tags = [bucket]
    for word in raw:
        if len(word) < 3 or word in stop:
            continue
        if word not in tags:
            tags.append(word)
        if len(tags) >= 8:
            break
    return tags


def bucket_for(name: str, description: str) -> str:
    if name in CORE_BUCKET_OVERRIDES:
        return CORE_BUCKET_OVERRIDES[name]
    haystack = f"{name} {description}".lower()
    for bucket, keywords in BUCKET_KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return bucket
    return "specialist"


def compatibility_for(model: str, mcp_servers: list[str]) -> str:
    if model in BLOCKED_MODELS:
        return "blocked"
    if mcp_servers:
        return "degraded"
    if model in SUPPORTED_MODELS:
        return "supported"
    return "unknown"


def read_agents(source: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    agents: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for path in sorted(source.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text())
        except Exception as exc:  # pragma: no cover - diagnostic path
            errors.append({"file": path.name, "error": str(exc)})
            continue
        name = str(data.get("name") or path.stem)
        description = str(data.get("description") or "")
        model = str(data.get("model") or "")
        sandbox = str(data.get("sandbox_mode") or "")
        mcp_servers = data.get("mcp_servers") or []
        if isinstance(mcp_servers, str):
            mcp_servers = [mcp_servers]
        bucket = bucket_for(name, description)
        agents.append(
            {
                "id": name,
                "file": path.name,
                "bucket": bucket,
                "tags": compact_tags(name, description, bucket),
                "description": description,
                "model": model,
                "compatibility": compatibility_for(model, list(mcp_servers)),
                "sandbox": sandbox,
                "mcp": list(mcp_servers),
                "load_policy": "lazy_full_prompt",
            }
        )
    return agents, errors


def build_index(source: Path) -> dict[str, Any]:
    agents, errors = read_agents(source)
    stats: dict[str, Any] = {
        "total_agents": len(agents),
        "parse_errors": len(errors),
        "models": {},
        "sandbox_modes": {},
        "compatibility": {},
    }
    buckets: dict[str, list[str]] = {}
    for agent in agents:
        stats["models"][agent["model"]] = stats["models"].get(agent["model"], 0) + 1
        stats["sandbox_modes"][agent["sandbox"]] = stats["sandbox_modes"].get(agent["sandbox"], 0) + 1
        stats["compatibility"][agent["compatibility"]] = stats["compatibility"].get(agent["compatibility"], 0) + 1
        buckets.setdefault(agent["bucket"], []).append(agent["id"])
    return {
        "version": 1,
        "source": str(source),
        "generated_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "stats": stats,
        "compatibility_rules": {
            "blocked_models": sorted(BLOCKED_MODELS),
            "supported_models": sorted(SUPPORTED_MODELS),
            "mcp_is_requirement_not_guarantee": True,
        },
        "buckets": {key: sorted(value) for key, value in sorted(buckets.items())},
        "agents": sorted(agents, key=lambda item: (item["bucket"], item["id"])),
        "errors": errors,
    }


def render_markdown(index: dict[str, Any]) -> str:
    lines = [
        "# Hermes Codex Agent Index",
        "",
        f"Generated: `{index['generated_at']}`",
        f"Source: `{index['source']}`",
        "",
        "## Stats",
        "",
        f"- Agents: `{index['stats']['total_agents']}`",
        f"- Parse errors: `{index['stats']['parse_errors']}`",
        f"- Blocked default models: `{', '.join(sorted({agent['model'] for agent in index['agents'] if agent['compatibility'] == 'blocked'})) or 'none'}`",
        "",
        "### Models",
        "",
    ]
    for model, count in sorted(index["stats"]["models"].items()):
        lines.append(f"- `{model}`: `{count}`")
    lines.extend(["", "### Compatibility", ""])
    for compat, count in sorted(index["stats"]["compatibility"].items()):
        lines.append(f"- `{compat}`: `{count}`")
    lines.extend([
        "",
        "## Routing Rule",
        "",
        "Load this compact index first. Load the full TOML only after selecting a final candidate role.",
        "",
    ])
    agents_by_bucket: dict[str, list[dict[str, Any]]] = {}
    for agent in index["agents"]:
        agents_by_bucket.setdefault(agent["bucket"], []).append(agent)
    for bucket in sorted(agents_by_bucket):
        lines.extend([f"## {bucket}", "", "| agent | compat | sandbox | tags | use when |", "| --- | --- | --- | --- | --- |"])
        for agent in agents_by_bucket[bucket]:
            tags = ", ".join(agent["tags"][:6])
            desc = agent["description"].replace("|", "-")
            lines.append(f"| `{agent['id']}` | `{agent['compatibility']}` | `{agent['sandbox']}` | {tags} | {desc} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build compact Hermes routing index from Codex agent TOMLs.")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="Codex agent TOML directory")
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    parser.add_argument("--output", help="Write output to file instead of stdout")
    args = parser.parse_args()

    source = Path(args.source).expanduser()
    if not source.is_dir():
        print(f"source directory not found: {source}", file=sys.stderr)
        return 2

    index = build_index(source)
    rendered = json.dumps(index, indent=2, sort_keys=True) + "\n" if args.format == "json" else render_markdown(index)
    if args.output:
        Path(args.output).write_text(rendered)
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

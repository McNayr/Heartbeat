#!/usr/bin/env python3
"""Score a business opportunity against the Side Gigs rubric (8 criteria, /40).

Ported from side-gigs/docs/OPPORTUNITY_RUBRIC.md (2026-11-04). Bands:
32+ validate now, 24-31 watchlist, <24 drop (keep the row). Any legal/ethical
doubt vetoes regardless of score.

Usage (run with python3, from anywhere):
  python3 score.py --scores 5,4,4,5,4,3,4,4 [--name NAME] [--veto] [--json]
      order = demand, gap, buildability, distribution, monetization,
              low_maintenance, low_risk, first_dollar   (the ledger's order)
  python3 score.py candidate.json [--json]      # or '-' to read JSON from stdin
      {"name": "...", "scores": {"demand": 5, ...}, "legal_ethical_doubt": false}

Exit codes: 0 scored (even when dropped or vetoed), 2 bad input.
"""
import argparse
import json
import sys

CRITERIA = (
    "demand", "gap", "buildability", "distribution",
    "monetization", "low_maintenance", "low_risk", "first_dollar",
)

VALIDATE_AT = 32   # 32+  -> validate now
WATCHLIST_AT = 24  # 24-31 -> watchlist with a cheap evidence check; <24 drop

DECISIONS = {
    "validate": "Validate now: run the smallest test (anything public is operator-gated).",
    "watchlist": "Watchlist: schedule one cheap evidence check; re-score after it.",
    "drop": "Drop: keep the row in the ledger and note why.",
}
VETO_DECISION = (
    "Drop (VETO): legal/ethical doubt vetoes regardless of score. "
    "Keep the row in the ledger and note the risk found."
)


def band_for(total):
    if total >= VALIDATE_AT:
        return "validate"
    if total >= WATCHLIST_AT:
        return "watchlist"
    return "drop"


class ScoreError(ValueError):
    """Bad input: a criterion is missing, non-integer, or outside 1-5."""


def validate(scores):
    missing = [c for c in CRITERIA if c not in scores]
    if missing:
        raise ScoreError(f"missing criteria: {', '.join(missing)}")
    for c in CRITERIA:
        v = scores[c]
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 5:
            raise ScoreError(f"{c} must be an integer 1-5, got {v!r}")


def evaluate(scores, legal_ethical_doubt=False):
    """Return the rubric verdict for a dict of the eight 1-5 criterion scores.

    The veto fires on an explicit `legal_ethical_doubt` flag or on a `low_risk`
    score of 1 (the rubric's anchor for 1 is "ToS gray areas, scraped data,
    trademarks, regulated domain" — that is documented doubt, not a trade-off).
    """
    validate(scores)
    total = sum(scores[c] for c in CRITERIA)
    vetoed = bool(legal_ethical_doubt) or scores["low_risk"] <= 1
    band = "drop" if vetoed else band_for(total)
    decision = VETO_DECISION if vetoed else DECISIONS[band]
    return {"total": total, "band": band, "vetoed": vetoed, "decision": decision}


# ---------------------------------------------------------------- CLI ----

def parse_shorthand(text):
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != len(CRITERIA):
        raise ScoreError(f"--scores needs eight comma-separated values, got {len(parts)}")
    try:
        values = [int(p) for p in parts]
    except ValueError as exc:
        raise ScoreError(f"--scores values must be integers 1-5: {exc}") from None
    return dict(zip(CRITERIA, values))


def load_json(path):
    raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ScoreError(f"invalid JSON: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("scores"), dict):
        raise ScoreError('JSON must be an object with a "scores" object of the eight criteria')
    return data


def render_text(name, scores, result):
    lines = [f"{name}: {result['total']}/40 -> {result['band']}"]
    width = max(len(c) for c in CRITERIA)
    for c in CRITERIA:
        lines.append(f"  {c.ljust(width)} {scores[c]}")
    if result["vetoed"]:
        lines.append("  VETO: legal/ethical doubt (flag set or low_risk = 1)")
    lines.append(result["decision"])
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", help="JSON file with name/scores/legal_ethical_doubt, or '-' for stdin")
    ap.add_argument("--scores", help="eight comma-separated 1-5 scores in ledger order")
    ap.add_argument("--name", default=None, help="candidate name (text output)")
    ap.add_argument("--veto", action="store_true", help="legal/ethical doubt found: veto regardless of score")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = ap.parse_args(argv)

    try:
        if args.scores and args.path:
            raise ScoreError("give either --scores or a JSON path, not both")
        if args.scores:
            scores, name, doubt = parse_shorthand(args.scores), args.name or "candidate", args.veto
        elif args.path:
            data = load_json(args.path)
            scores = data["scores"]
            name = args.name or data.get("name") or "candidate"
            doubt = args.veto or bool(data.get("legal_ethical_doubt", False))
        else:
            raise ScoreError("nothing to score: pass --scores a,b,c,d,e,f,g,h or a JSON path")
        result = evaluate(scores, legal_ethical_doubt=doubt)
    except ScoreError as exc:
        print(f"score.py: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"name": name, "scores": {c: scores[c] for c in CRITERIA}, **result}, indent=2))
    else:
        print(render_text(name, scores, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

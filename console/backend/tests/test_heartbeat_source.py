"""Heartbeat portfolio source: PROJECTS.md / AUTONOMY.md / briefs / handoff packs / git."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from heartbeat_console.sources import heartbeat as hb

HERMES_BAG_DIR = Path("/home/fakeuser/Projects/hermes-bag")


def test_slugify_is_lowercase_kebab_of_brief_filename():
    assert hb.slugify("Beta Two.md") == "beta-two"
    assert hb.slugify("Beta-Two.md") == "beta-two"
    assert hb.slugify("MeridianTechnicalNOC.md") == "meridiantechnicalnoc"
    assert hb.slugify("heartbeat-console") == "heartbeat-console"
    assert hb.slugify("ID_0861 (old).md") == "id-0861-old"


def test_parse_registry_splits_priority_unranked_and_paused(workspace: Path, homes: Path):
    reg = hb.parse_registry((workspace / "PROJECTS.md").read_text())
    assert reg.priority == ["alpha.md", "Beta-Two.md"]
    assert reg.unranked == ["gamma-tool.md"]
    assert reg.paused == ["delta.md"]
    assert reg.homes["Beta Two"] == str(homes / "beta")
    assert reg.status_of("alpha.md") == ("active", 1)
    assert reg.status_of("Beta-Two.md") == ("active", 2)
    assert reg.status_of("gamma-tool.md") == ("unranked", None)
    assert reg.status_of("delta.md") == ("paused", None)
    assert reg.status_of("unknown.md") == ("unranked", None)


def test_parse_autonomy_register_levels_fall_back_to_all_others(workspace: Path):
    levels = hb.parse_autonomy((workspace / "AUTONOMY.md").read_text())
    assert levels.level_for("Alpha") == 3
    assert levels.level_for("beta two") == 2
    assert levels.level_for("Gamma Tool") == 1  # 'all others' row
    assert hb.parse_autonomy("no table here").level_for("Alpha") is None


def test_parse_brief_reads_header_fields_and_sections(workspace: Path, homes: Path):
    brief = hb.parse_brief((workspace / "projects" / "alpha.md").read_text())
    assert brief.root == str(homes / "alpha")
    assert brief.last_review == "2026-11-05"
    assert brief.mission.startswith("Keep the alpha fixture honest")
    assert brief.state.startswith("- Fixture created")
    assert brief.resume_steps == ["README.md", "CURRENT_STATE.md", "SESSION_SAVE.md"]
    assert brief.next_moves == ["Add a second next move.", "Verify the first next move."]
    assert brief.do_not_assume == [
        "That the fixture home has a git remote.",
        "That alpha is deployed anywhere.",
    ]


def test_bullets_strip_code_spans_links_and_checkboxes():
    text = (
        "# X\n\n## Resume From\n\n"
        "1. `README.md`\n"
        "2. `docs/CHRONOLOGY.md` (latest window)\n"
        "3. [Plan](../plans/plan.md) then `scripts/x.sh --flag`\n"
        "- [ ] unchecked `TODO.md`\n"
    )
    brief = hb.parse_brief(text)
    assert brief.resume_steps == [
        "README.md",
        "docs/CHRONOLOGY.md (latest window)",
        "Plan then scripts/x.sh --flag",
        "unchecked TODO.md",
    ]


def test_parse_brief_accepts_legacy_headings_and_inline_mission(workspace: Path):
    brief = hb.parse_brief((workspace / "projects" / "Beta-Two.md").read_text())
    assert brief.mission.startswith("Exercise the docs/ handoff-pack layout")
    assert brief.state.startswith("Beta uses the legacy heading names")
    assert brief.resume_steps == ["README.md", "CURRENT_STATE.md", "TODO.md"]
    assert brief.next_moves == ["Confirm the chronology tail renders."]
    assert brief.do_not_assume == []
    assert brief.last_review == "2026-10-29"


def test_find_handoff_pack_accepts_root_docs_todo_and_chronology_dirs(homes: Path):
    alpha = hb.find_handoff_pack(homes / "alpha")
    assert alpha == {
        "readme": str(homes / "alpha" / "README.md"),
        "current_state": str(homes / "alpha" / "CURRENT_STATE.md"),
        "session_save": str(homes / "alpha" / "SESSION_SAVE.md"),
        "todo": str(homes / "alpha" / "TODO.md"),
        "chronology": str(homes / "alpha" / "CHRONOLOGY.md"),
    }
    beta = hb.find_handoff_pack(homes / "beta")
    assert beta["current_state"] == str(homes / "beta" / "docs" / "CURRENT_STATE.md")
    assert beta["todo"] == str(homes / "beta" / "todo" / "TODO.md")
    assert beta["chronology"] == str(homes / "beta" / "chronology" / "CHRONOLOGY.md")
    missing = hb.find_handoff_pack(homes / "does-not-exist")
    assert missing == {k: None for k in ("readme", "current_state", "session_save", "todo", "chronology")}


def test_git_info_reports_branch_dirty_and_last_commit(homes: Path):
    info = hb.git_info(homes / "alpha")
    assert info["branch"] == "main"
    assert info["dirty"] is True
    assert info["last_commit_at"].startswith("20")
    assert hb.git_info(homes / "beta") is None
    assert hb.git_info(homes / "nope") is None


def test_git_context_lists_recent_commits(homes: Path):
    ctx = hb.git_context(homes / "alpha")
    assert ctx["branch"] == "main"
    assert ctx["dirty"] is True
    assert [c["subject"] for c in ctx["last_commits"]] == ["fixture: second commit", "fixture: initial"]
    assert all(set(c) == {"hash", "date", "subject"} for c in ctx["last_commits"])
    assert hb.git_context(homes / "beta") is None


def test_build_packet_from_briefs_matches_hermes_bag_shape(workspace: Path):
    packet = hb.build_packet_from_briefs(workspace)
    assert packet["kind"] == "hermes_bag_context_packet"
    assert [p["name"] for p in packet["projects"]] == ["alpha", "beta-two", "gamma-tool", "delta"]
    assert packet["open_first"] == ["MISSION_BOARD.md", "PROJECTS.md"]
    beta = packet["projects"][1]
    assert beta["display_name"] == "Beta Two"
    assert beta["mission"].startswith("Exercise")


@pytest.mark.skipif(not HERMES_BAG_DIR.exists(), reason="hermes-bag checkout not present")
def test_hermes_bag_packet_runs_against_fixture_workspace(workspace: Path):
    packet = hb.load_packet_via_hermes_bag(workspace, hermes_bag_dir=HERMES_BAG_DIR)
    assert packet is not None
    assert packet["kind"] == "hermes_bag_context_packet"
    assert [p["name"] for p in packet["projects"]] == ["alpha", "beta-two", "gamma-tool", "delta"]


def test_hermes_bag_loader_returns_none_when_checkout_missing(workspace: Path, tmp_path: Path):
    assert hb.load_packet_via_hermes_bag(workspace, hermes_bag_dir=tmp_path / "missing") is None


def test_portfolio_combines_registry_autonomy_briefs_and_git(workspace: Path, homes: Path):
    src = hb.HeartbeatSource(workspace, packet_loader=hb.build_packet_from_briefs)
    port = src.portfolio()
    assert port["workspace"] == str(workspace)
    assert port["mode"] == "NORMAL"
    assert port["open_first"] == ["MISSION_BOARD.md", "PROJECTS.md"]
    assert "generated_at" in port
    by_slug = {p["slug"]: p for p in port["projects"]}
    assert list(by_slug) == ["alpha", "beta-two", "gamma-tool", "delta"]

    alpha = by_slug["alpha"]
    assert alpha["name"] == "Alpha"
    assert alpha["priority"] == 1
    assert alpha["status"] == "active"
    assert alpha["home"] == str(homes / "alpha")
    assert alpha["brief_path"] == str(workspace / "projects" / "alpha.md")
    assert alpha["mission"].startswith("Keep the alpha fixture honest")
    assert alpha["state_summary"].startswith("- Fixture created")
    assert alpha["resume_steps"] == ["README.md", "CURRENT_STATE.md", "SESSION_SAVE.md"]
    assert alpha["next_moves"] == ["Add a second next move.", "Verify the first next move."]
    assert alpha["do_not_assume"][0] == "That the fixture home has a git remote."
    assert alpha["last_review"] == "2026-11-05"
    assert alpha["autonomy_level"] == 3
    assert alpha["git"]["branch"] == "main" and alpha["git"]["dirty"] is True

    beta = by_slug["beta-two"]
    assert beta["priority"] == 2 and beta["autonomy_level"] == 2 and beta["git"] is None

    gamma = by_slug["gamma-tool"]
    assert gamma["status"] == "unranked" and gamma["priority"] is None
    assert gamma["autonomy_level"] == 1 and gamma["last_review"] is None and gamma["git"] is None

    assert by_slug["delta"]["status"] == "paused"


def test_project_detail_adds_handoff_paths(workspace: Path, homes: Path):
    src = hb.HeartbeatSource(workspace, packet_loader=hb.build_packet_from_briefs)
    detail = src.project("beta-two")
    assert detail["slug"] == "beta-two"
    assert detail["handoff"]["readme"] == str(homes / "beta" / "README.md")
    assert detail["handoff"]["current_state"] == str(homes / "beta" / "docs" / "CURRENT_STATE.md")
    assert detail["handoff"]["chronology"] == str(homes / "beta" / "chronology" / "CHRONOLOGY.md")
    assert src.project("nope") is None


def test_context_returns_markdown_bodies_and_nulls_for_missing_files(workspace: Path, homes: Path):
    src = hb.HeartbeatSource(workspace, packet_loader=hb.build_packet_from_briefs)
    ctx = src.context("alpha")
    assert ctx["slug"] == "alpha"
    assert ctx["brief_md"].startswith("# Alpha")
    assert ctx["readme_md"].startswith("# Alpha")
    assert ctx["current_state_md"].startswith("# Current State")
    assert ctx["session_save_md"].startswith("# Session Save")
    assert ctx["todo_md"].startswith("# TODO")
    # 80 entries + header: only the tail is returned
    tail_lines = ctx["chronology_tail_md"].splitlines()
    assert len(tail_lines) <= 60
    assert tail_lines[-1] == "- 2026-10-80 entry 80"
    assert ctx["git"]["branch"] == "main"
    assert len(ctx["git"]["last_commits"]) == 2

    gamma = src.context("gamma-tool")
    assert gamma["brief_md"].startswith("# Gamma Tool")
    assert gamma["readme_md"] is None
    assert gamma["current_state_md"] is None
    assert gamma["chronology_tail_md"] is None
    assert gamma["git"] is None
    assert src.context("nope") is None


def test_portfolio_falls_back_to_brief_parser_when_packet_loader_fails(workspace: Path):
    def broken_loader(ws):  # noqa: ARG001
        return None

    src = hb.HeartbeatSource(workspace, packet_loader=broken_loader)
    assert [p["slug"] for p in src.portfolio()["projects"]] == ["alpha", "beta-two", "gamma-tool", "delta"]


def _clipping_loader(workspace: Path) -> dict:
    """Mimics ``hermes_bag.cli packet``: sections are clipped (current_state 500, others 500/350)."""
    packet = hb.build_packet_from_briefs(workspace)
    for project in packet["projects"]:
        project["mission"] = project["mission"][:350]
        project["current_summary"] = project["current_summary"][:700]
        project["current_state"] = project["current_state"][:500]
        project["resume_from"] = project["resume_from"][:500]
        project["next_moves"] = project["next_moves"][:500]
    return packet


def test_state_summary_and_next_moves_come_from_the_full_brief_not_the_clipped_packet(workspace: Path):
    long_bullet = "- Architecture decided: " + " ".join(f"detail{i}" for i in range(120)) + " end-of-state."
    next_bullets = [f"- Next move number {i} with enough words to push the section past the packet limit." for i in range(8)]
    brief = workspace / "projects" / "alpha.md"
    text = brief.read_text()
    text = text.replace("- Nothing is running.\n", f"- Nothing is running.\n{long_bullet}\n")
    text = text.replace("- Verify the first next move.\n", "- Verify the first next move.\n" + "\n".join(next_bullets) + "\n")
    brief.write_text(text)
    assert len(long_bullet) > 500  # the packet's current_state cap

    src = hb.HeartbeatSource(workspace, packet_loader=_clipping_loader)
    alpha = next(p for p in src.portfolio()["projects"] if p["slug"] == "alpha")
    assert alpha["state_summary"].endswith("end-of-state.")
    assert alpha["state_summary"] == f"- Fixture created for backend tests.\n- Nothing is running.\n{long_bullet}"
    assert alpha["next_moves"] == ["Add a second next move.", "Verify the first next move."] + [b[2:] for b in next_bullets]
    # Packet still drives ordering/mode/open_first.
    assert [p["slug"] for p in src.portfolio()["projects"]] == ["alpha", "beta-two", "gamma-tool", "delta"]


def test_source_unavailable_when_workspace_missing(tmp_path: Path):
    src = hb.HeartbeatSource(tmp_path / "missing", packet_loader=hb.build_packet_from_briefs)
    assert src.available() is False
    assert src.portfolio()["projects"] == []
    assert json.dumps(src.portfolio())  # serialisable

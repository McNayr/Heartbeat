#!/usr/bin/env python3
"""Tests for vault_brain.py (temporary vaults only): python3 scripts/vault_brain_test.py -v"""
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_spec = importlib.util.spec_from_file_location("vault_brain", Path(__file__).with_name("vault_brain.py"))
assert _spec is not None and _spec.loader is not None
vb = importlib.util.module_from_spec(_spec)
sys.modules["vault_brain"] = vb
_spec.loader.exec_module(vb)

TZ = timezone(timedelta(hours=-4))
NOW = datetime(2026, 12, 9, 20, 45, tzinfo=TZ)
TASKNOTES = {
    "tasksFolder": "TaskNotes/Tasks", "taskTag": "task", "taskIdentificationMethod": "tag",
    "storeTitleInFilename": True, "defaultTaskStatus": "open", "defaultTaskPriority": "normal",
    "customStatuses": [{"value": v, "label": v, "isCompleted": v == "done"} for v in ("none", "open", "in-progress", "done")],
    "customPriorities": [{"value": v, "label": v, "weight": w} for w, v in enumerate(("none", "low", "normal", "high"))],
    "fieldMapping": {k: k for k in ("title", "status", "priority", "due", "scheduled", "contexts", "projects",
                                    "completedDate", "dateCreated", "dateModified")},
}
POWER = ("# Power\n\nIntro text.\n\n## GPU cap after wake\n\n"
         "The GPU power cap stays at 30 W after wake from sleep.\nRun gpu-power-kick to reset the cap.\n\n"
         "## Fans\n\nFan curve notes.\n")


class VaultCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.projects = base / "Projects"
        self.vault = self.projects / "Vault"               # inside the projects root, like Vault
        (self.projects / "Alpha" / "docs").mkdir(parents=True)
        (self.projects / "Beta").mkdir(parents=True)
        self.write("Projects/Alpha/docs/power.md", POWER)
        self.write("Projects/Alpha/TODO.md", "# TODO\n\n- [ ] check wake\n")
        self.write("Projects/Beta/notes.md", "# Beta notes\n\nSleep schedule for the team.\n")
        self.write("Projects/Heartbeat/projects/SRV07.md", "# SRV07\n")
        self.write("Templates/Daily note.md", "# Day planner\n\n# Hermes log\n")
        self.write("_mdbase/types/task.md", "gpu power cap wake " * 30)
        self.write(".obsidian/plugins/tasknotes/data.json", json.dumps(TASKNOTES))
        self.write(".obsidian/daily-notes.json", json.dumps(
            {"folder": "Daily", "format": "YYYY-MM-DD", "template": "Templates/Daily note"}))
        self.cfg = base / "config.json"
        self.cfg.write_text(json.dumps({"vault": str(self.vault), "projects_root": str(self.projects),
                                        "vault_subdir": "Projects"}))
        self.brain = vb.Brain.from_config(self.cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def read(self, rel):
        return (self.vault / rel).read_text(encoding="utf-8")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = vb.main(["--config", str(self.cfg), *argv])
        return code, out.getvalue(), err.getvalue()

    def smart_index(self, todo_stale=False):
        """Four-dimension vectors: power [1,0,0,0], notes [0,1,0,0], TODO [0.9,0.1,0,0]."""
        env = self.vault / ".smart-env"
        (env / "embedding_models").mkdir(parents=True)
        (env / "smart_sources").mkdir()
        (env / "smart_blocks").mkdir()
        (env / "embedding_models" / "embedding_models.ajson").write_text(
            '"embedding_models:t#1": {"model_key":"test-model","dims":4},\n')
        now_ms = time.time() * 1000 + 60000

        def rec(path, i, blocks, mtime=now_ms):
            ref = {"mf_t": {"file": "mf_t", "file_i": i, "read_hash": "h"}}
            bd = {key: {"lines": [line, line + 2], "embedding": {"default": {"mf_t": {"file": "mf_t", "file_i": bi}}}}
                  for key, line, bi in blocks}
            return json.dumps({"path": path, "embedding": {"history": [], "default": ref},
                               "last_import": {"mtime": mtime, "hash": "h"}, "blocks_data": bd})
        lines = [
            f'"smart_sources:Projects/Alpha/docs/power.md": {rec("Projects/Alpha/docs/power.md", 0, [("#Power#GPU cap after wake", 5, 0)])},',
            f'"smart_sources:Projects/Beta/notes.md": {rec("Projects/Beta/notes.md", 3, [])},',
            '"smart_sources:Gone.md": {"path": "Gone.md"},',
            f'"smart_sources:Projects/Alpha/TODO.md": {rec("Projects/Alpha/TODO.md", 2, [("#TODO", 1, 2)], 1000 if todo_stale else now_ms)},',
            f'"smart_sources:Projects/Beta/notes.md": {rec("Projects/Beta/notes.md", 1, [("#Beta notes", 1, 1)])},',
            '"smart_sources:Gone.md": null,',
        ]
        (env / "smart_sources" / "smart_sources.ajson").write_text("\n".join(lines) + "\n")
        vecs = [[1, 0, 0, 0], [0, 1, 0, 0], [0.9, 0.1, 0, 0], [0, 0, 1, 0]]
        data = b"".join(struct.pack("<4f", *v) for v in vecs)
        (env / "smart_sources" / "mf_t").write_bytes(data)
        (env / "smart_blocks" / "mf_t").write_bytes(data[: 3 * 16])


class SearchTests(VaultCase):
    def test_section_with_every_term_ranks_first_and_prints_repo_path(self):
        hits = vb.search(self.brain, "GPU power cap after wake")
        top = hits[0]
        self.assertEqual(top["rel"], "Projects/Alpha/docs/power.md")
        self.assertEqual(top["heading"], "GPU cap after wake")
        self.assertEqual(top["line"], 7)
        self.assertEqual(top["path"], str(self.projects / "Alpha" / "docs" / "power.md"))
        self.assertNotIn("_mdbase/types/task.md", [h["rel"] for h in hits])

    def test_project_filter_and_vault_only_paths(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n- sleep schedule reviewed\n")
        hits = vb.search(self.brain, "sleep schedule", prefix="Projects/Beta")
        self.assertEqual({h["rel"] for h in hits}, {"Projects/Beta/notes.md"})
        everywhere = {h["path"] for h in vb.search(self.brain, "sleep schedule")}
        self.assertIn("vault:Daily/2026-12-09.md", everywhere)

    def test_per_file_cap(self):
        hits = vb.search(self.brain, "power fan cap notes", per_file=1)
        rels = [h["rel"] for h in hits]
        self.assertEqual(len(rels), len(set(rels)))

    def test_old_copies_rank_below_the_live_doc(self):
        self.write("Projects/Alpha/backups/2026-11/power.md", POWER + "\nGPU power cap after wake, again.\n")
        hits = vb.search(self.brain, "GPU power cap after wake")
        self.assertEqual(hits[0]["rel"], "Projects/Alpha/docs/power.md")
        old = [h for h in hits if h["rel"].startswith("Projects/Alpha/backups/")]
        self.assertTrue(old and all(h["old"] for h in old))
        self.assertFalse(hits[0]["old"])

    def test_cli_json(self):
        code, out, _ = self.cli("--json", "search", "gpu cap")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["hits"][0]["path"].endswith("Alpha/docs/power.md"))

    def test_code_fence_lines_are_not_headings(self):
        self.write("Hermes/fenced.md", "# Real\n\n```bash\n# not a heading quartz\n```\n")
        hit = vb.search(self.brain, "quartz")[0]
        self.assertEqual(hit["heading"], "Real")

    def test_path_mapping(self):
        self.assertEqual(self.brain.rel(str(self.projects / "Alpha/docs/power.md")), "Projects/Alpha/docs/power.md")
        self.assertEqual(self.brain.rel(str(self.vault / "Daily/x.md")), "Daily/x.md")
        self.assertEqual(self.brain.rel("vault:Daily/x.md"), "Daily/x.md")
        with self.assertRaises(vb.BrainError):
            self.brain.rel("/etc/passwd")


class SmartConnectionsTests(VaultCase):
    def test_ajson_last_line_wins_and_null_deletes(self):
        self.smart_index()
        recs = vb.read_ajson(self.vault / ".smart-env/smart_sources/smart_sources.ajson", "smart_sources:")
        self.assertNotIn("Gone.md", recs)
        self.assertEqual(recs["Projects/Beta/notes.md"]["embedding"]["default"]["mf_t"]["file_i"], 1)

    def test_related_notes_by_cosine(self):
        self.smart_index()
        hits = vb.related(self.brain, str(self.projects / "Alpha/docs/power.md"))
        self.assertEqual([h["rel"] for h in hits], ["Projects/Alpha/TODO.md", "Projects/Beta/notes.md"])
        self.assertAlmostEqual(hits[0]["score"], 0.994, places=3)

    def test_related_sections_skip_the_query_note(self):
        self.smart_index()
        hits = vb.related(self.brain, "Projects/Alpha/docs/power.md", blocks=True)
        self.assertEqual(hits[0]["rel"], "Projects/Alpha/TODO.md")
        self.assertEqual(hits[0]["heading"], "TODO")
        self.assertEqual(hits[0]["line"], 1)
        self.assertNotIn("Projects/Alpha/docs/power.md", [h["rel"] for h in hits])

    def test_changed_notes_are_marked(self):
        self.smart_index(todo_stale=True)
        hits = vb.related(self.brain, "Projects/Alpha/docs/power.md")
        self.assertTrue(hits[0]["stale"])
        self.assertFalse(hits[1]["stale"])

    def test_note_without_embedding(self):
        self.smart_index()
        self.write("Hermes/new.md", "# New\n")
        with self.assertRaisesRegex(vb.BrainError, "no embedding yet"):
            vb.related(self.brain, "vault:Hermes/new.md")

    def test_no_index(self):
        with self.assertRaisesRegex(vb.BrainError, "no Smart Connections index"):
            vb.related(self.brain, "Projects/Alpha/docs/power.md")

    def test_search_related_excludes_hits(self):
        self.smart_index()
        hits = vb.search(self.brain, "gpu power cap")
        rel = vb.related_to_hits(self.brain, hits, 5)
        self.assertTrue(rel)
        self.assertFalse({h["rel"] for h in rel} & {h["rel"] for h in hits})


class FrontmatterTests(unittest.TestCase):
    def test_lists_quotes_and_nested_maps(self):
        text = ("---\ntags: [task, \"x, y\"]\ncontexts:\n  - operator\n- second\ntitle: 'It''s'\n"
                "flag: true\nnote: plain # comment\nreminders:\n  first: a\n  second: b\nempty:\n---\nbody\n")
        d = vb.parse_frontmatter(text)
        self.assertEqual(d["tags"], ["task", "x, y"])
        self.assertEqual(d["contexts"], ["operator", "second"])
        self.assertEqual(d["title"], "It's")
        self.assertIs(d["flag"], True)
        self.assertEqual(d["note"], "plain")
        self.assertEqual(d["reminders"], {})
        self.assertEqual(d["empty"], [])

    def test_yaml_quoting(self):
        self.assertEqual(vb.yq("operator"), "operator")
        self.assertEqual(vb.yq("[[A|B]]"), '"[[A|B]]"')
        self.assertEqual(vb.yq("yes"), '"yes"')
        self.assertEqual(vb.yq("a: b"), '"a: b"')


class TaskTests(VaultCase):
    def add(self, title="Toggle Local REST API: Vault", **kw):
        kw.setdefault("now", NOW)
        return vb.task_add(self.brain, title, **kw)

    def test_operator_task_matches_tasknotes_format(self):
        res = self.add(priority="high", due="2026-12-10", contexts=["@operator"], projects=["SRV07"],
                       lane="srv07", body="Why: the REST API never bound.", task_id="t-1")
        self.assertEqual(res, {"result": "created", "rel": "TaskNotes/Tasks/Toggle Local REST API Vault.md",
                               "id": "t-1"})
        self.assertEqual(self.read(res["rel"]), (
            "---\nid: t-1\nstatus: open\npriority: high\ndue: 2026-12-10\ncontexts:\n  - operator\n"
            "projects:\n  - \"[[Projects/Heartbeat/projects/SRV07|SRV07]]\"\n"
            "dateCreated: 2026-12-09T20:45:00-04:00\ndateModified: 2026-12-09T20:45:00-04:00\n"
            "tags:\n  - task\nhermes_lane: srv07\n---\n\nWhy: the REST API never bound.\n"))
        self.assertEqual([p.name for p in (self.vault / "TaskNotes/Tasks").iterdir()],
                         ["Toggle Local REST API Vault.md"])

    def test_ids_are_unique_and_found_after_a_rename(self):
        a, b = self.add(title="One")["id"], self.add(title="Two")["id"]
        self.assertNotEqual(a, b)
        (self.vault / "TaskNotes/Tasks/One.md").rename(self.vault / "TaskNotes/Tasks/One renamed.md")
        rel = vb.task_set(self.brain, f"id:{a}", status="in-progress", now=NOW)
        self.assertEqual(rel, "TaskNotes/Tasks/One renamed.md")
        renamed = [t for t in vb.list_tasks(self.brain, status="all") if t["title"] == "One renamed"][0]
        self.assertEqual((renamed["id"], renamed["status"]), (a, "in-progress"))
        with self.assertRaisesRegex(vb.BrainError, "no task with id"):
            vb.task_set(self.brain, "id:missing", status="done")

    def test_never_overwrites(self):
        first = self.add(task_id="t-9")
        with self.assertRaises(vb.Exists):
            self.add()
        self.assertEqual(self.add(if_absent=True), {"result": "exists", "rel": first["rel"], "id": "t-9"})
        code, _, err = self.cli("task-add", "Toggle Local REST API: Vault")
        self.assertEqual(code, 3)
        self.assertIn("already exists", err)

    def test_dry_run_writes_nothing(self):
        res = self.add(dry_run=True, task_id="t-2")
        self.assertEqual(res["result"], "dry-run")
        self.assertIn("id: t-2\n", res["content"])
        self.assertFalse((self.vault / "TaskNotes").exists())

    def test_validation(self):
        with self.assertRaisesRegex(vb.BrainError, "priority"):
            self.add(priority="urgent")
        with self.assertRaisesRegex(vb.BrainError, "YYYY-MM-DD"):
            self.add(due="tomorrow")
        self.assertFalse((self.vault / "TaskNotes").exists())

    def test_title_in_frontmatter_when_the_vault_says_so(self):
        cfg = dict(TASKNOTES, storeTitleInFilename=False)
        self.write(".obsidian/plugins/tasknotes/data.json", json.dumps(cfg))
        res = self.add(title="Check: sync")
        self.assertEqual(res["rel"], "TaskNotes/Tasks/261209204500.md")
        self.assertIn('title: "Check: sync"\n', self.read(res["rel"]))

    def test_list_filters(self):
        self.add(contexts=["operator"], lane="srv07", due="2026-12-10")
        self.add(title="Hermes follow-up", projects=["SRV07"])
        done = self.add(title="Old item", contexts=["operator"])["rel"]
        vb.task_set(self.brain, "vault:" + done, status="done", now=NOW)
        self.assertEqual([t["title"] for t in vb.list_tasks(self.brain, context="operator")],
                         ["Toggle Local REST API Vault"])
        self.assertEqual([t["title"] for t in vb.list_tasks(self.brain, status="done")], ["Old item"])
        self.assertEqual([t["title"] for t in vb.list_tasks(self.brain, lane="srv07")],
                         ["Toggle Local REST API Vault"])
        self.assertEqual(vb.list_tasks(self.brain, project="srv07")[0]["projects"], ["SRV07"])
        self.assertEqual(len(vb.list_tasks(self.brain, status="all")), 3)

    def test_set_done_then_reopen_keeps_everything_else(self):
        rel = self.add(contexts=["operator"], body="Body stays.")["rel"]
        later = NOW + timedelta(hours=1)
        vb.task_set(self.brain, "vault:" + rel, status="done", now=later)
        text = self.read(rel)
        self.assertIn("status: done\n", text)
        self.assertIn("completedDate: 2026-12-09\n", text)
        self.assertIn("dateModified: 2026-12-09T21:45:00-04:00\n", text)
        self.assertIn("contexts:\n  - operator\n", text)
        self.assertTrue(text.endswith("---\n\nBody stays.\n"))
        vb.task_set(self.brain, "vault:" + rel, status="open", now=later)
        self.assertNotIn("completedDate", self.read(rel))

    def test_set_refuses_plain_notes_and_unknown_status(self):
        with self.assertRaisesRegex(vb.BrainError, "not a TaskNotes task"):
            vb.task_set(self.brain, "Projects/Alpha/TODO.md", status="done")
        rel = self.add()["rel"]
        with self.assertRaisesRegex(vb.BrainError, "status"):
            vb.task_set(self.brain, "vault:" + rel, status="finished")

    def test_guard_refuses_a_file_changed_meanwhile(self):
        p = self.write("Hermes/guard.md", "one\n")
        stat0 = p.stat()
        p.write_text("someone else typed here\n", encoding="utf-8")
        with self.assertRaises(vb.Exists):
            vb.replace_guarded(p, "hermes text\n", stat0)
        self.assertEqual(p.read_text(), "someone else typed here\n")
        self.assertEqual([x.name for x in p.parent.iterdir()], ["guard.md"])


class LogTests(VaultCase):
    def test_creates_the_daily_note_from_its_template(self):
        res = vb.log_line(self.brain, "Built the vault brain", lane="srv07", now=NOW, use_api=False)
        self.assertEqual(res[:2], ("created", "Daily/2026-12-09.md"))
        self.assertEqual(self.read(res[1]), "# Day planner\n\n# Hermes log\n- srv07 (20:45): Built the vault brain\n")

    def test_dry_run_writes_nothing(self):
        res = vb.log_line(self.brain, "preview", lane="x", now=NOW, dry_run=True)
        self.assertEqual(res, ("would create", "Daily/2026-12-09.md", "- x (20:45): preview"))
        self.assertFalse((self.vault / "Daily").exists())

    def test_appends_at_the_end_of_its_section(self):
        self.write("Daily/2026-12-09.md", "# Day planner\n\n- [ ] 09:00 - 09:30 Call\n\n# Hermes log\n"
                                          "- a (10:00): first\n\n# Notes\n\nmine\n")
        vb.log_line(self.brain, "second", lane="b", now=NOW, use_api=False)
        self.assertEqual(self.read("Daily/2026-12-09.md"), (
            "# Day planner\n\n- [ ] 09:00 - 09:30 Call\n\n# Hermes log\n- a (10:00): first\n"
            "- b (20:45): second\n\n# Notes\n\nmine\n"))

    def test_same_line_twice_is_logged_once(self):
        vb.log_line(self.brain, "one   thing", lane="x", now=NOW, use_api=False)
        res = vb.log_line(self.brain, "one thing", lane="x", now=NOW + timedelta(minutes=5), use_api=False)
        self.assertEqual(res[0], "already logged")
        self.assertEqual(self.read("Daily/2026-12-09.md").count("one thing"), 1)

    def test_adds_the_heading_when_missing(self):
        self.write("Daily/2026-12-09.md", "# My day\n\ntext")
        vb.log_line(self.brain, "hello", now=NOW, use_api=False)
        self.assertEqual(self.read("Daily/2026-12-09.md"), "# My day\n\ntext\n\n# Hermes log\n- (20:45): hello\n")

    def test_default_daily_settings(self):
        (self.vault / ".obsidian/daily-notes.json").unlink()
        self.assertEqual(vb.log_line(self.brain, "x", now=NOW, use_api=False)[1], "2026-12-09.md")

    def test_moment_formats(self):
        d = date(2026, 12, 9)
        self.assertEqual(vb.moment("YYYY/MM/YYYY-MM-DD", d), "2026/12/2026-12-09")
        self.assertEqual(vb.moment("[Week] YY.M.D", d), "Week 26.12.9")
        self.assertEqual(vb.moment("dddd", d), "Wednesday")
        with self.assertRaises(vb.BrainError):
            vb.moment("gggg-[W]ww", d)

    def test_template_placeholders(self):
        out = vb.render_template("{{title}} {{date}} {{date:YYYY}} {{time}} {{date:Q}}", date(2026, 12, 9), NOW, "T")
        self.assertEqual(out, "T 2026-12-09 2026 20:45 {{date:Q}}")

    def test_tidy_log_joins_entries_but_keeps_paragraphs_and_other_sections(self):
        text = "# Hermes log\n- a\n\n- b\n\nA paragraph.\n\n- c\n\n# Notes\n\n- x\n\n- y\n"
        self.assertEqual(vb.tidy_log(text), "# Hermes log\n- a\n- b\n\nA paragraph.\n\n- c\n\n# Notes\n\n- x\n\n- y\n")

    def test_file_append_also_closes_a_loose_log(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n- a (10:00): one\n\n- a (11:00): two\n")
        vb.log_line(self.brain, "three", lane="b", now=NOW, use_api=False)
        self.assertEqual(self.read("Daily/2026-12-09.md"),
                         "# Hermes log\n- a (10:00): one\n- a (11:00): two\n- b (20:45): three\n")


# Stands in for obsidian-control's obsidian_api.py: read prints the note and its
# version on stderr; write --if-match refuses (exit 3) when the note changed. A
# race.txt beside the vault is appended to the note between read and write, the
# way the operator's typing would land.
FAKE_API = r'''
import hashlib, os, sys
from pathlib import Path
vault = Path(os.environ["OBSIDIAN_VAULT_PATH"])
cmd, rel = sys.argv[1], sys.argv[2]
p = vault / rel
with open(vault.parent / "api.log", "a", encoding="utf-8") as fh:
    fh.write(f"{cmd} {rel}\n")
ver = lambda t: hashlib.sha1(t.encode()).hexdigest()[:12]
if os.environ.get("FAKE_API_DOWN") or not p.is_file():
    print("error: HTTP 404: Not Found", file=sys.stderr)
    sys.exit(1)
if cmd == "read":
    t = p.read_text(encoding="utf-8")
    sys.stdout.write(t)
    print(f"\nversion={ver(t)}", file=sys.stderr)
    sys.exit(0)
if cmd == "write":
    want = sys.argv[sys.argv.index("--if-match") + 1]
    new = sys.stdin.read()
    race = vault.parent / "race.txt"
    if race.exists():
        p.write_text(p.read_text(encoding="utf-8") + race.read_text(encoding="utf-8"), encoding="utf-8")
        race.unlink()
    if ver(p.read_text(encoding="utf-8")) != want:
        print("error: HTTP 412", file=sys.stderr)
        sys.exit(3)
    p.write_text(new, encoding="utf-8")
    print("written version=x")
    sys.exit(0)
sys.exit(2)
'''


class RestApiTests(VaultCase):
    """With Obsidian's REST API serving, edits to existing notes go through it, version-checked."""

    def setUp(self):
        super().setUp()
        helper = Path(self.tmp.name) / "fake_api.py"
        helper.write_text(FAKE_API, encoding="utf-8")
        self.write(".obsidian/plugins/obsidian-local-rest-api/data.json", json.dumps({"port": 27199}))
        for name, value in (("API_HELPER", helper), ("port_open", lambda port: True)):
            self.addCleanup(setattr, vb, name, getattr(vb, name))
            setattr(vb, name, value)
        self.api_log = self.projects / "api.log"

    def calls(self):
        return self.api_log.read_text(encoding="utf-8").splitlines() if self.api_log.exists() else []

    def test_log_goes_through_the_api_and_closes_the_loose_list(self):
        self.write("Daily/2026-12-09.md", "# Day planner\n\n# Hermes log\n- a (10:00): one\n\n- a (11:00): two\n\n"
                                          "# Notes\nmine\n")
        res = vb.log_line(self.brain, "three", lane="b", now=NOW)
        self.assertEqual(res[0], "appended (REST API)")
        self.assertEqual(self.read("Daily/2026-12-09.md"), "# Day planner\n\n# Hermes log\n- a (10:00): one\n"
                                                         "- a (11:00): two\n- b (20:45): three\n\n# Notes\nmine\n")
        self.assertEqual(self.calls(), ["read Daily/2026-12-09.md", "write Daily/2026-12-09.md"])

    def test_log_rereads_and_keeps_what_the_operator_typed_meanwhile(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n- a (10:00): one\n")
        (self.projects / "race.txt").write_text("typed by him\n", encoding="utf-8")
        self.assertEqual(vb.log_line(self.brain, "two", lane="b", now=NOW)[0], "appended (REST API)")
        self.assertEqual(self.read("Daily/2026-12-09.md"), "# Hermes log\n- a (10:00): one\ntyped by him\n- b (20:45): two\n")
        self.assertEqual([c.split()[0] for c in self.calls()], ["read", "write", "read", "write"])

    def test_log_already_there_reads_only(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n- b (20:40): same\n")
        self.assertEqual(vb.log_line(self.brain, "same", lane="b", now=NOW)[0], "already logged")
        self.assertEqual(self.calls(), ["read Daily/2026-12-09.md"])

    def test_falls_back_to_a_guarded_file_write_when_the_api_cannot_read(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n")
        os.environ["FAKE_API_DOWN"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_API_DOWN", None)
        self.assertEqual(vb.log_line(self.brain, "x", lane="b", now=NOW)[0], "appended")
        self.assertEqual(self.read("Daily/2026-12-09.md"), "# Hermes log\n- b (20:45): x\n")

    def test_no_api_flag_skips_the_api(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n")
        code, out, _ = self.cli("log", "x", "--lane", "b", "--no-api", "--date", "2026-12-09")
        self.assertEqual((code, self.calls()), (0, []))
        self.assertTrue(out.startswith("appended: vault:Daily/"))

    def test_task_set_goes_through_the_api(self):
        rel = vb.task_add(self.brain, "Ask", contexts=["operator"], now=NOW, task_id="t-1")["rel"]
        self.assertEqual(vb.task_set(self.brain, "id:t-1", status="done", now=NOW), rel)
        text = self.read(rel)
        self.assertIn("status: done\n", text)
        self.assertIn("completedDate: 2026-12-09\n", text)
        self.assertEqual(self.calls(), [f"read {rel}", f"write {rel}"])

    def test_gives_up_with_exit_3_when_the_note_keeps_changing(self):
        self.write("Daily/2026-12-09.md", "# Hermes log\n")
        calls = []

        def busy(brain, *args, stdin=None):
            calls.append(args[0])
            text = (self.vault / args[1]).read_text(encoding="utf-8")
            if args[0] == "read":
                return vb.subprocess.CompletedProcess(args, 0, text, f"\nversion=v{len(calls)}\n")
            return vb.subprocess.CompletedProcess(args, 3, "", "error: HTTP 412")
        self.addCleanup(setattr, vb, "_api", vb._api)
        setattr(vb, "_api", busy)
        with self.assertRaises(vb.Exists):
            vb.log_line(self.brain, "x", lane="b", now=NOW)
        self.assertEqual(calls, ["read", "write"] * 3)
        self.assertEqual(self.read("Daily/2026-12-09.md"), "# Hermes log\n")


class ObsidianProcessTests(VaultCase):
    def test_only_the_operators_main_process_counts(self):
        self.assertTrue(vb._operator_obsidian("/usr/lib/electron43/electron -disable-gpu --enable-wayland-ime "
                                              "/usr/lib/obsidian/app.asar "))
        self.assertFalse(vb._operator_obsidian("/usr/lib/electron43/electron --type=renderer "
                                               "--user-data-dir=/home/u/.config/obsidian /usr/lib/obsidian/app.asar"))
        self.assertFalse(vb._operator_obsidian("/usr/lib/electron43/electron --user-data-dir=/tmp/rc/xdg/obsidian "
                                               "--ozone-platform=headless /usr/lib/obsidian/app.asar"))
        self.assertFalse(vb._operator_obsidian("timeout 300 env XDG_CONFIG_HOME=/tmp/rc electron43 "
                                               "/usr/lib/obsidian/app.asar --user-data-dir=/tmp/rc/xdg/obsidian"))

    def test_settings_written_after_launch_are_listed(self):
        started = datetime.now().astimezone() - timedelta(hours=1)
        self.write(".obsidian/plugins/tasknotes/main.js", "this.onExternalSettingsChange=()=>{}")
        self.write(".obsidian/plugins/dataview/main.js", "no reload hook")
        own, tool = started.timestamp() + 30, started.timestamp() + 600       # Obsidian's startup write, a tool's
        for rel, t in ((".obsidian/core-plugins.json", own), (".obsidian/daily-notes.json", tool),
                       (".obsidian/workspace.json", tool), (".obsidian/plugins/tasknotes/data.json", tool),
                       (".obsidian/plugins/dataview/data.json", tool)):
            p = self.vault / rel
            if not p.exists():
                self.write(rel, "{}")
            os.utime(p, (t, t))
        self.assertEqual(vb.settings_changed_since(self.brain, started),
                         ["daily-notes.json", "plugins/dataview/data.json", "plugins/tasknotes/data.json (reloads itself)"])
        later = datetime.fromtimestamp(tool + 1).astimezone()                  # restarted after the edits
        self.assertEqual(vb.settings_changed_since(self.brain, later), [])

    def test_status_reports_the_start_and_unloaded_settings(self):
        started = datetime.now().astimezone() - timedelta(hours=1)
        self.addCleanup(setattr, vb, "obsidian_started", vb.obsidian_started)
        setattr(vb, "obsidian_started", lambda: started)
        st = vb.status(self.brain)
        self.assertEqual(st["obsidian"], f"running since {started:%Y-%m-%d %H:%M:%S}")
        self.assertIn("daily-notes.json", st["settings_written_since_start"])
        setattr(vb, "obsidian_started", lambda: None)
        self.assertNotIn("settings_written_since_start", vb.status(self.brain))

    def test_task_note_adds_one_dated_remark(self):
        rel = vb.task_add(self.brain, "Restart Obsidian", contexts=["operator"], body="Why: settings.", now=NOW,
                          task_id="t-5")["rel"]
        self.assertEqual(vb.task_note(self.brain, "id:t-5", "verified  after\nthe restart", now=NOW, use_api=False), rel)
        vb.task_note(self.brain, "id:t-5", "verified after the restart", now=NOW, use_api=False)
        self.assertTrue(self.read(rel).endswith("Why: settings.\n\n> Hermes (2026-12-09 20:45): verified after the restart\n"))
        self.assertEqual(self.read(rel).count("> Hermes"), 1)


class StatusTests(VaultCase):
    def test_status_summary(self):
        self.smart_index(todo_stale=True)
        vb.task_add(self.brain, "Ask", contexts=["operator"], now=NOW)
        st = vb.status(self.brain)
        self.assertEqual(st["smart_connections"]["notes_embedded"], 3)
        self.assertEqual(st["smart_connections"]["sections_embedded"], 3)
        self.assertEqual(st["smart_connections"]["changed_since_embedding"], 1)
        self.assertEqual(st["tasknotes"]["open_for_operator"], 1)
        self.assertEqual(st["rest_api"], "not set up")
        self.assertFalse(st["home"])


QSET = """---
status: open
created: 2026-12-10
topic: Game - design questions
---

# 01 - Design questions

## Q1. Keep the curve?

Context.

- (a) keep
- (b) change

**Answer:**

b, but softer

> Hermes: a remark that is not an answer

## Q2. DECISION - Store name?

**Answer:**



## Resolved

## Q0. Old one

**Answer:** done long ago
"""


class QuestionTests(VaultCase):
    def test_ask_writes_one_note_he_answers_in_the_answer_property(self):
        res = vb.ask(self.brain, "Remove the stale walker hook?", options=["Remove it", "Keep it"],
                     suggest="1: Walker is gone.", until="Updates print one error.", context="Why: details.",
                     priority="high", due="2026-12-11", project="SRV07", lane="srv07", now=NOW, qid="q-1")
        self.assertEqual(res, {"result": "created", "rel": "Hermes/Questions/Remove the stale walker hook.md", "id": "q-1"})
        self.assertEqual(self.read(res["rel"]), (
            "---\ntype: question\nstatus: open\npriority: high\ndue: 2026-12-11\n"
            "project: \"[[Projects/Heartbeat/projects/SRV07|SRV07]]\"\nlane: srv07\n"
            "asked: 2026-12-09T20:45:00-04:00\nid: q-1\nanswer: \"\"\ntags:\n  - question\n---\n\n"
            "Remove the stale walker hook?\n\nWhy: details.\n\n"
            "**Options:** type the number, or your own words, in `answer` at the top.\n\n1. Remove it\n2. Keep it\n\n"
            "**Hermes suggests:** 1: Walker is gone.\n\n**Until you answer:** Updates print one error.\n"))
        with self.assertRaises(vb.Exists):
            vb.ask(self.brain, "Remove the stale walker hook?", now=NOW)
        self.assertEqual(vb.ask(self.brain, "Remove the stale walker hook?", if_absent=True, now=NOW)["id"], "q-1")
        self.assertEqual(vb.ask(self.brain, "x" * 3, dry_run=True, now=NOW)["result"], "dry-run")
        self.assertFalse((self.vault / "Hermes/Questions/xxx.md").exists())

    def test_answer_slots_skip_resolved_and_hermes_remarks(self):
        self.assertEqual(vb.answer_slots(QSET), [("Q1. Keep the curve?", "b, but softer"),
                                                 ("Q2. DECISION - Store name?", "")])

    def test_states_and_order(self):
        vb.ask(self.brain, "Waiting normal?", project="SRV07", lane="srv07", now=NOW, qid="w")
        vb.ask(self.brain, "Waiting pressing?", priority="high", lane="srv07", now=NOW, qid="p")
        rel = vb.ask(self.brain, "Answered?", lane="srv07", now=NOW, qid="a")["rel"]
        self.write(rel, self.read(rel).replace('answer: ""', "answer: 2"))
        self.write("Hermes/Questions/Game 2026-12/01 Design questions.md", QSET)
        self.write("Hermes/Questions/Game 2026-12/00 Start here.md", "---\nstatus: open\n---\n\n| # | Note |\n")
        self.write("Hermes/Questions/Game 2026-12/02 Untouched.md", "---\nstatus: open\n---\n\n## Q1. Why?\n\n**Answer:**\n")
        done = vb.ask(self.brain, "Old?", now=NOW, qid="d")["rel"]
        self.write(done, self.read(done).replace("status: open", "status: resolved"))
        got = [(q["title"], q["state"]) for q in vb.list_questions(self.brain)]
        self.assertEqual(got, [("Answered", "answered"), ("01 Design questions", "answered"),
                               ("Waiting pressing", "waiting"), ("02 Untouched", "waiting"), ("Waiting normal", "waiting")])
        qs = {q["title"]: q for q in vb.list_questions(self.brain, "all")}
        self.assertEqual((qs["01 Design questions"]["answered"], qs["01 Design questions"]["questions"]), (1, 2))
        self.assertEqual((qs["Answered"]["answer"], qs["Old"]["state"], qs["Waiting normal"]["project"]), ("2", "closed", "SRV07"))
        self.assertEqual([q["title"] for q in vb.list_questions(self.brain, "waiting", lane="srv07")],
                         ["Waiting pressing", "Waiting normal"])
        self.assertEqual(vb.status(self.brain)["questions"], {"folder": "Hermes/Questions", "waiting": 3, "answered": 2})
        self.assertEqual(vb.questions_brief(vb.list_questions(self.brain)),
                         "Questions: 2 answered (no lane 1, srv07 1), 3 waiting on him (1 pressing; no lane 1, srv07 2)."
                         " List: vault_brain.py questions")
        self.assertEqual(vb.questions_brief([]), "Questions: 0 answered, 0 waiting on him. List: vault_brain.py questions")

    def test_close_and_set_touch_only_frontmatter_and_add_one_remark(self):
        rel = vb.ask(self.brain, "Keep the cache?", lane="srv07", now=NOW, qid="c")["rel"]
        self.write(rel, self.read(rel).replace('answer: ""', "answer: keep it a month"))
        body = self.read(rel).split("---\n", 2)[2]
        vb.question_set(self.brain, "id:c", project="SRV07", priority="high", due="2026-12-12", use_api=False)
        for _ in range(2):
            vb.question_close(self.brain, "id:c", "Recorded in SRV07 TODO; cache stays until 2027-01.",
                              now=NOW, use_api=False)
        text = self.read(rel)
        fm = vb.parse_frontmatter(text)
        self.assertEqual((fm["status"], fm["resolved"], fm["priority"], fm["due"], fm["answer"]),
                         ("resolved", "2026-12-09", "high", "2026-12-12", "keep it a month"))
        self.assertEqual(fm["project"], "[[Projects/Heartbeat/projects/SRV07|SRV07]]")
        self.assertEqual(text.split("---\n", 2)[2], body + "\n> Hermes (2026-12-09 20:45): "
                         "Recorded in SRV07 TODO; cache stays until 2027-01.\n")
        self.assertEqual(vb.list_questions(self.brain, "closed")[0]["id"], "c")

    def test_set_adds_metadata_to_a_lane_made_set_note(self):
        rel = "Hermes/Questions/Game 2026-12/01 Design questions.md"
        self.write(rel, QSET)
        vb.question_set(self.brain, "vault:" + rel, project="SRV07", lane="game", priority="high", use_api=False)
        text = self.read(rel)
        self.assertTrue(text.startswith("---\nstatus: open\ncreated: 2026-12-10\ntopic: Game - design questions\n"
                                        "project: \"[[Projects/Heartbeat/projects/SRV07|SRV07]]\"\n"
                                        "lane: game\npriority: high\n---\n"))
        self.assertEqual(text.split("---\n", 2)[2], QSET.split("---\n", 2)[2])
        with self.assertRaises(vb.BrainError):
            vb.question_set(self.brain, "vault:Home.md", lane="x", use_api=False)

    def test_cli_ask_and_questions(self):
        code, out, _ = self.cli("ask", "Pick a name?", "--option", "Alpha", "--option", "Beta",
                                "--project", "SRV07", "--lane", "srv07", "--priority", "high")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("created: vault:Hermes/Questions/Pick a name.md  id:"))
        code, out, _ = self.cli("questions", "--lane", "srv07")
        self.assertEqual(code, 0)
        self.assertIn("waiting  high", out)
        self.assertIn("Pick a name  [vault:Hermes/Questions/Pick a name.md]  +SRV07 lane:srv07 id:", out)
        self.assertEqual(self.cli("question-close", "vault:Hermes/Questions/Pick a name.md", "--note", " ")[0], 1)


if __name__ == "__main__":
    unittest.main()

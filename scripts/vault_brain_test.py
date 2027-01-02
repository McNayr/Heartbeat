#!/usr/bin/env python3
"""Tests for vault_brain.py (temporary vaults only): python3 scripts/vault_brain_test.py -v"""
import errno
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import signal
import struct
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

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
HOLDS = {"holds": [{"id": "h-1", "source": "made up for the tests", "paths": ["Projects/Orchard/**", "Notes/Sealed.md"],
                    "words": ["lease", "e-kite", "batería"]}]}
# the pattern before 2027-01: the right titles, but slow on a long run of spaces
OLD_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")


def old_flow_items(inner):
    """_flow_items before 2027-01: the right answers, but it copies its buffer at every opening quote."""
    items, buf, quote = [], "", ""
    for ch in inner:
        if quote:
            buf += ch
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote, buf = ch, buf + ch
        elif ch == ",":
            items.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        items.append(buf)
    return [vb._scalar(x) for x in items]


def old_tidy_body(body):
    """The loop of tidy_log before 2027-01: the right answers, but every blank line rescans the others."""
    out = []
    for i, line in enumerate(body):
        if not line.strip():
            prev = next((x for x in reversed(out) if x.strip()), "")
            nxt = next((x for x in body[i + 1:] if x.strip()), "")
            if prev.lstrip().startswith("- ") and nxt.lstrip().startswith("- "):
                continue
        out.append(line)
    return out


@contextmanager
def time_limit(seconds):
    """Fail instead of hanging: Python's re lets a signal handler stop a running match."""
    def stop(_signum, _frame):
        raise AssertionError(f"still running after {seconds} s")
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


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

    def hold_list(self, data=None):
        """Point vault_brain at a hold list of this test's own (made-up path and word)."""
        path = Path(self.tmp.name) / "vault_write.json"
        path.write_text(json.dumps(HOLDS if data is None else data), encoding="utf-8")
        patcher = mock.patch.object(vb, "HOLD_LIST", path, create=True)   # create: main has none yet
        patcher.start()
        self.addCleanup(patcher.stop)
        return path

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


class HeadingTests(VaultCase):
    def test_ordinary_headings_keep_their_titles(self):
        for line, title in (("# Title", "Title"), ("## Title ##", "Title"), ("# Title #  ", "Title"),
                            ("# Title#", "Title"), ("# C#", "C"), ("# C# notes", "C# notes"), ("# a # b", "a # b"),
                            ("# # #", "#"), ("# ###", ""), ("# ", ""), ("#\tTabs\t#\t", "Tabs"),
                            ("###### Six", "Six"), ("# Title #\u00a0", "Title #")):
            with self.subTest(line=line):
                self.assertEqual(vb.split_sections(line), [(title, 1, [line])])
        for line in ("#", "#Title", "####### Seven", " # indented", "text # x"):
            with self.subTest(line=line):
                self.assertIsNone(vb.HEADING.match(line))

    def test_every_short_heading_reads_as_with_the_old_pattern(self):
        for n in range(7):
            for chars in itertools.product("# \tx\u00a0", repeat=n):
                line = "#" + "".join(chars)
                old, new = OLD_HEADING.match(line), vb.HEADING.match(line)
                self.assertEqual(new and (new.group(1), vb.heading_title(new)),
                                 old and (old.group(1), old.group(2).strip()), repr(line))

    def test_hostile_headings_do_not_freeze_search_or_questions(self):
        for name, filler in (("spaces", " " * 200_000), ("marks", "#" * 200_000), ("both", " #" * 100_000)):
            title = f"Q1 quartz{filler}x"
            self.write("Hermes/Questions/slow.md", f"## {title}\n\n**Answer:** yes\n")
            with self.subTest(name), time_limit(5):
                self.assertEqual(vb.search(self.brain, "quartz")[0]["heading"], title)
                self.assertEqual(vb.list_questions(self.brain)[0]["answered"], 1)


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

    def test_ordinary_flow_lists(self):
        for inner, want in (("", []), ("a", ["a"]), ("a, b", ["a", "b"]), ("a,", ["a"]), ("a,,b", ["a", "", "b"]),
                            ('"x, y", z', ["x, y", "z"]), ("'it''s', b", ["it's", "b"]), ("true, null", [True, None]),
                            ('a"b,c"d, e', ['a"b,c"d', "e"]), ('"open, b', ["open, b"])):
            with self.subTest(inner=inner):
                self.assertEqual(vb._flow_items(inner), want)

    def test_every_short_flow_list_reads_as_with_the_old_code(self):
        for n in range(7):
            for chars in itertools.product("\"', a#\\", repeat=n):
                inner = "".join(chars)
                self.assertEqual(vb._flow_items(inner), old_flow_items(inner), repr(inner))

    def test_hostile_flow_lists_do_not_freeze_a_note_read(self):
        n = 1_000_000
        for name, inner, want in (("escaped quotes", '"' + '\\"' * n, [('\\"' * n)[:-1]]),
                                  ("quotes", "'" * n, ["'" * (n // 2 - 1)]),
                                  ("items", "a," * n, ["a"] * n)):
            # assertTrue, not assertEqual: a diff of two values this long could itself take minutes
            with self.subTest(name), time_limit(5):
                self.assertTrue(vb.parse_frontmatter(f"---\nk: [{inner}]\n---\n")["k"] == want)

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
        out = vb.render_template("{{ title }} {{ date:YYYY }} {{date:}} {{time }}", date(2026, 12, 9), NOW, "T")
        self.assertEqual(out, "T 2026  2026-12-09 20:45")

    def test_hostile_template_does_not_freeze_the_log(self):
        for name, text in (("never closed", "{{date:" * 50_000), ("spaces", "{{date:" + " " * 200_000 + "}"),
                           ("long format", "{{date:" + "[" * 200_000 + "}}")):
            with self.subTest(name), time_limit(5):
                self.assertEqual(vb.render_template(text, date(2026, 12, 9), NOW, "T"), text)

    def test_very_long_date_format_is_refused(self):
        self.assertEqual(vb.moment("[[YYYY", date(2026, 12, 9)), "[[2026")
        with time_limit(5), self.assertRaisesRegex(vb.BrainError, "longer than 200"):
            vb.moment("[" * 300_000, date(2026, 12, 9))

    def test_date_format_limit_is_exactly_200_characters(self):
        d = date(2026, 12, 9)
        longest, too_long = "YYYY" + "-" * 196, "YYYY" + "-" * 197
        self.assertEqual((len(longest), len(too_long)), (200, 201))
        self.assertEqual(vb.moment(longest, d), "2026" + "-" * 196)
        with self.assertRaisesRegex(vb.BrainError, "longer than 200"):
            vb.moment(too_long, d)
        self.assertEqual(vb.render_template("{{date:" + longest + "}}", d, NOW, "T"), "2026" + "-" * 196)
        self.assertEqual(vb.render_template("{{date:" + too_long + "}}", d, NOW, "T"), "{{date:" + too_long + "}}")

    def test_every_short_log_is_tidied_as_with_the_old_code(self):
        for n in range(7):
            for body in itertools.product(("", " \t", "- a", "  - b", "text"), repeat=n):
                for tail in ([], ["# Notes", "- x", "", "- y"]):
                    got = vb.tidy_log("\n".join(["before", "", vb.LOG_HEADING, *body, *tail]))
                    want = "\n".join(["before", "", vb.LOG_HEADING, *old_tidy_body(list(body)), *tail])
                    self.assertEqual(got, want, repr(body))

    def test_blank_lines_do_not_freeze_the_log(self):
        blanks = "\n" * 100_000
        for name, last, want in (("entry", "- b", "# Hermes log\n- a\n- b\n"),
                                 ("paragraph", "text", f"# Hermes log\n- a\n{blanks}text\n"),
                                 ("nothing", "", f"# Hermes log\n- a\n{blanks}\n")):
            with self.subTest(name), time_limit(5):
                self.assertTrue(vb.tidy_log(f"# Hermes log\n- a\n{blanks}{last}\n") == want)
        self.write("Daily/2026-12-09.md", f"# Hermes log\n- a (10:00): one\n{blanks}- a (11:00): two\n")
        with time_limit(5):
            vb.log_line(self.brain, "three", lane="b", now=NOW, use_api=False)
        self.assertTrue(self.read("Daily/2026-12-09.md")
                        == "# Hermes log\n- a (10:00): one\n- a (11:00): two\n- b (20:45): three\n")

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

    def test_answer_goes_through_the_api_and_keeps_what_he_typed_meanwhile(self):
        self.hold_list()
        rel = "Hermes/Questions/Q.md"
        self.write(rel, QNOTE)
        (self.projects / "race.txt").write_text("typed by him\n", encoding="utf-8")
        self.assertEqual(vb.answer(self.brain, "id:q-x", "yes: do it")["result"], "saved")
        self.assertEqual(self.read(rel), QNOTE.replace('answer: ""', 'answer: "yes: do it"') + "typed by him\n")
        self.assertEqual([c.split()[0] for c in self.calls()], ["read", "write", "read", "write"])

    def test_answer_with_a_version_is_refused_when_the_note_changes_under_the_api(self):
        self.hold_list()
        rel = "Hermes/Questions/Q.md"
        self.write(rel, QNOTE)
        version = vb.answer(self.brain, "id:q-x")["version"]
        (self.projects / "race.txt").write_text("typed by him\n", encoding="utf-8")
        with self.assertRaisesRegex(vb.Exists, "changed since version"):
            vb.answer(self.brain, "id:q-x", "yes", version=version)
        self.assertEqual(self.read(rel), QNOTE + "typed by him\n")

    def test_refused_answers_never_reach_the_api(self):
        self.hold_list()
        self.write("Hermes/Questions/Q.md", QNOTE + "About the lease.\n")
        with self.assertRaisesRegex(vb.BrainError, "records hold"):
            vb.answer(self.brain, "id:q-x", "yes")
        self.assertEqual(self.calls(), [])

    def test_refused_paths_never_reach_the_api(self):
        (self.projects / "victim.md").write_text("---\ntags: [task]\n---\n", encoding="utf-8")
        self.assertEqual(self.cli("task-set", "vault:../victim.md", "--status", "done")[0], 1)
        with self.assertRaisesRegex(vb.BrainError, "refused"):
            vb.rest_rewrite(self.brain, "../victim.md", lambda text: text + "x")
        self.assertEqual(self.calls(), [])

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


# Invented `ps -A -ww -o etime= -o args=` output of a Mac with Obsidian open; nobody has run one.
MAC_PS = """\
 3-04:05:06 /sbin/launchd
      59:59 /Applications/Obsidian.app/Contents/Frameworks/Obsidian Helper (Renderer).app/Contents/MacOS/Obsidian Helper (Renderer) --type=renderer
 1-02:03:04 /Applications/Obsidian.app/Contents/MacOS/Obsidian
      00:00 ps -A -ww -o etime= -o args=
"""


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

    def without_proc(self, stdout="", code=0, error=None):
        """A machine without /proc whose ps gives this invented answer; returns the commands asked."""
        asked = []

        def run(cmd, **kwargs):
            asked.append(cmd)
            if error:
                raise error
            return vb.subprocess.CompletedProcess(cmd, code, stdout, "")
        for patcher in (mock.patch.object(vb, "PROC", Path(self.tmp.name) / "no-proc", create=True),
                        mock.patch.object(vb.subprocess, "run", run)):
            patcher.start()
            self.addCleanup(patcher.stop)
        return asked

    def assert_started(self, ago):
        before = datetime.now().astimezone()
        started = vb.obsidian_started()
        after = datetime.now().astimezone()
        self.assertIsNotNone(started)
        self.assertTrue(before - ago <= started <= after - ago, started)

    def test_without_proc_ps_finds_the_mac_app(self):
        asked = self.without_proc(MAC_PS)
        self.assert_started(timedelta(days=1, hours=2, minutes=3, seconds=4))      # the main process, not a helper
        self.assertTrue(vb.obsidian_running())
        self.assertEqual(asked[0], ["ps", "-A", "-ww", "-o", "etime=", "-o", "args="])

    def test_without_proc_every_form_of_elapsed_time_is_read(self):
        for etime, ago in (("00:07", timedelta(seconds=7)), ("12:00", timedelta(minutes=12)),
                           ("03:00:09", timedelta(hours=3, seconds=9)), ("120-00:00:00", timedelta(days=120))):
            with self.subTest(etime=etime):
                self.without_proc(f"  {etime} /Applications/Obsidian.app/Contents/MacOS/Obsidian\n")
                self.assert_started(ago)

    def test_without_proc_the_earliest_main_process_counts(self):
        app = "/Applications/Obsidian.app/Contents/MacOS/Obsidian"
        self.without_proc(f"   05:00 {app}\n01:00:00 {app}\n   00:30 {app}\n")
        self.assert_started(timedelta(hours=1))

    def test_without_proc_a_readable_list_without_obsidian_is_closed(self):
        self.without_proc("2-10:00:00 /sbin/launchd\n"
                          "      10:00 /Applications/Obsidian.app/Contents/Frameworks/Obsidian Helper.app/Contents/MacOS/"
                          "Obsidian Helper --type=renderer\n"
                          "      00:00 ps -A -ww -o etime= -o args=\n")
        self.assertIsNone(vb.obsidian_started())
        self.assertFalse(vb.obsidian_running())
        self.assertEqual(vb.status(self.brain)["obsidian"], "closed")

    def test_without_proc_a_ps_that_fails_or_cannot_be_read_is_not_known(self):
        cases = {"exit 1": {"stdout": "  00:10 /sbin/launchd\n", "code": 1},
                 "no ps": {"error": FileNotFoundError("ps")},
                 "timed out": {"error": vb.subprocess.TimeoutExpired("ps", 10)},
                 "no output": {"stdout": ""},
                 "blank output": {"stdout": "\n  \n"},
                 "not a process list": {"stdout": "ps: illegal option\n"},
                 "one line unread": {"stdout": "  00:10 /sbin/launchd\n- /Applications/Obsidian.app/Contents/MacOS/Obsidian\n"}}
        for name, answer in cases.items():
            with self.subTest(name):
                self.without_proc(**answer)
                with self.assertRaises(vb.ProcessesUnknown):
                    vb.obsidian_started()
                self.assertTrue(vb.obsidian_running())                              # careful: as if open
                st = vb.status(self.brain)
                self.assertEqual(st["obsidian"], "not known (ps failed or could not be read): treat it as open")
                self.assertEqual(st["settings_written_since_start"], "not known")

    def test_a_capital_name_counts_only_where_ps_is_asked(self):
        self.assertFalse(vb._operator_obsidian("/Applications/Obsidian.app/Contents/MacOS/Obsidian"))

    @unittest.skipUnless(Path("/proc/stat").is_file(), "needs /proc")
    def test_with_proc_ps_is_not_asked(self):
        with mock.patch.object(vb.subprocess, "run", side_effect=AssertionError("ps asked")) as run:
            vb.obsidian_started()
        run.assert_not_called()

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


TASK = "---\nid: t-x\nstatus: open\ntags:\n  - task\n---\n\nBody quartz.\n"
QNOTE = "---\ntype: question\nstatus: open\nid: q-x\nanswer: \"\"\n---\n\nReally?\n"


class AnswerTests(VaultCase):
    """His answer lands where he would type it, and nothing that is there is lost without being shown."""

    ONE, SET = "Hermes/Questions/Q.md", "Hermes/Questions/Game/01 Design.md"

    def setUp(self):
        super().setUp()
        self.hold_list()
        self.write(self.ONE, QNOTE)
        self.write(self.SET, QSET)

    def save(self, rel, text, **kw):
        return vb.answer(self.brain, "vault:" + rel, text, use_api=False, **kw)

    def refused(self, error, why, rel, text="new", **kw):
        """Refused with this reason, and the note keeps every byte."""
        before = (self.vault / rel).read_bytes()
        with self.assertRaisesRegex(error, why) as caught:
            self.save(rel, text, **kw)
        self.assertEqual((self.vault / rel).read_bytes(), before)
        return str(caught.exception)

    def test_a_single_question_changes_only_its_answer_line(self):
        res = self.save(self.ONE, "2")
        self.assertEqual((res["result"], res["answers"]), ("saved", {"": "2"}))
        self.assertEqual(self.read(self.ONE), QNOTE.replace('answer: ""', "answer: 2"))
        self.assertEqual(res["version"], hashlib.sha256((self.vault / self.ONE).read_bytes()).hexdigest())
        self.assertEqual([q["answer"] for q in vb.list_questions(self.brain, "answered") if q["id"] == "q-x"], ["2"])
        self.assertEqual(self.save(self.ONE, "2")["result"], "unchanged")

    def test_a_slot_of_a_set_changes_only_that_slot(self):
        res = self.save(self.SET, "Harbor", slot="q2")
        self.assertEqual(res["answers"], {"Q1": "b, but softer", "Q2": "Harbor"})
        self.assertEqual(self.read(self.SET), QSET.replace("**Answer:**\n\n\n\n## Resolved",
                                                           "**Answer:**\n\nHarbor\n\n## Resolved"))

    def test_answers_of_several_lines_in_both_formats(self):
        text = "First: keep \"it\"\n\n- one\n- two #2\n### Small heading\n```\n# code\n```\nlast"
        self.save(self.ONE, f"\n{text}\r\n")
        self.save(self.SET, text, slot="Q2")
        self.assertEqual(vb.parse_frontmatter(self.read(self.ONE))["answer"], text)
        self.assertEqual(self.read(self.ONE).split("---\n", 2)[2], QNOTE.split("---\n", 2)[2])
        self.assertEqual(vb.answer_slots(self.read(self.SET))[1], ("Q2. DECISION - Store name?", text))
        self.assertTrue(self.read(self.SET).endswith(QSET[QSET.index("## Resolved"):]))

    def test_no_silent_overwrite(self):
        self.save(self.ONE, "keep it")
        for rel, slot, old in ((self.ONE, None, "keep it"), (self.SET, "Q1", "b, but softer")):
            with self.subTest(rel=rel):
                version = self.save(rel, None)["version"]
                for kw in ({}, {"version": version}):
                    said = self.refused(vb.Exists, "already answered", rel, slot=slot, **kw)
                    self.assertIn(old, said)
                    self.assertIn(version, said)
                self.refused(vb.BrainError, "pass the version", rel, slot=slot, replace=True)
                res = self.save(rel, "new", slot=slot, replace=True, version=version)
                self.assertEqual((res["result"], res["before"], res["answers"][slot or ""]), ("saved", old, "new"))
        self.assertEqual(self.read(self.SET), QSET.replace("b, but softer", "new"))   # the remark stays too

    def test_an_answer_on_the_answer_line_is_replaced(self):
        self.write(self.SET, "## Q1. Why?\n\n**Answer:** old words\nand more\n")
        version = self.save(self.SET, None)["version"]
        res = self.save(self.SET, "new", slot="Q1", replace=True, version=version)
        self.assertEqual(res["before"], "old words\nand more")
        self.assertEqual(self.read(self.SET), "## Q1. Why?\n\n**Answer:**\n\nnew\n")

    def test_a_long_answer_typed_in_obsidian_is_shown_whole(self):
        for value, want in (("|-\n  one\n  two", "one\ntwo"), ("\n  - one\n  - two", "- one\n- two"),
                            ("one\n  two", "one\ntwo"), ("false", "false"), ("null", ""), ("[]", "")):
            with self.subTest(value=value):
                self.write(self.ONE, QNOTE.replace('answer: ""', f"answer: {value}"))
                self.assertEqual(self.save(self.ONE, None)["answers"], {"": want})
                if want:
                    self.assertIn(want, self.refused(vb.Exists, "already answered", self.ONE))
        text = QNOTE.replace('answer: ""\n', "answer: |-\n  one\n  two\nlane: x\n")
        self.write(self.ONE, text)
        self.save(self.ONE, "new", replace=True, version=self.save(self.ONE, None)["version"])
        self.assertEqual(self.read(self.ONE), QNOTE.replace('answer: ""\n', "answer: new\nlane: x\n"))

    def test_a_stale_version_is_refused(self):
        for rel, slot in ((self.ONE, None), (self.SET, "Q2")):
            with self.subTest(rel=rel):
                old = self.save(rel, None)["version"]
                self.write(rel, self.read(rel) + "\nhe typed this\n")
                for replace in (False, True):
                    said = self.refused(vb.Exists, "changed since version", rel, slot=slot, version=old, replace=replace)
                    self.assertIn(self.save(rel, None)["version"], said)

    def test_a_change_between_reading_and_writing_is_refused(self):
        real = vb.replace_guarded

        def race(path, content, stat0):
            path.write_text("he typed this\n", encoding="utf-8")
            real(path, content, stat0)
        with mock.patch.object(vb, "replace_guarded", race), self.assertRaises(vb.Exists):
            self.save(self.ONE, "new")
        self.assertEqual(self.read(self.ONE), "he typed this\n")

    def test_a_held_note_is_refused(self):
        for more in ("The LEASE.", "my_lease_2", "An e-kite.", "Una bateria.", "See [[Projects/Orchard/docs/a|a]].",
                     "See [[Notes/Sealed]].", "See [a](../../Projects/orchard/b%20c.md)."):
            with self.subTest(more=more):
                self.write(self.ONE, QNOTE + more + "\n")
                self.refused(vb.BrainError, "records hold", self.ONE)
        self.write(self.ONE, QNOTE + "The release, please. See [[Projects/Orchards/a]].\n")
        self.assertEqual(self.save(self.ONE, "new")["result"], "saved")

    def test_a_note_or_an_answer_with_a_token_is_refused_without_repeating_it(self):
        token = "ghp_" + "a1B2" * 10
        self.write(self.ONE, QNOTE.replace('answer: ""', f"answer: {token}"))
        for text in ("new", None):
            self.assertNotIn(token, self.refused(vb.BrainError, "key or token", self.ONE, text))
        self.assertNotIn(token, self.refused(vb.BrainError, "key or token", self.SET, token, slot="Q2"))

    def test_check_writable_has_four_answers(self):
        def check(text, rel="TaskNotes/Tasks/T.md"):
            return vb.check_writable(self.brain, rel, text.encode("utf-8"))
        token = "ghp_" + "a1B2" * 10
        self.assertEqual([check("plain"), check("a lease"), check(token), check(f"a lease {token}")],
                         ["ok", "hold", "secret", "hold"])
        self.assertEqual([check("x", rel) for rel in ("Projects/Orchard/a/b.md", "Notes/Sealed.md", "The lease.md",
                                                      "Notes/Sealed.md.md", "Notes/Other.md")],
                         ["hold", "hold", "hold", "ok", "ok"])

    def test_without_a_whole_hold_list_or_the_patterns_nothing_is_written(self):
        hold = HOLDS["holds"][0]
        bad = [{}, [], {"holds": []}, {"holds": "x"}, dict(HOLDS, more=1), {"holds": [dict(hold, lifted=True)]},
               {"holds": [{k: v for k, v in hold.items() if k != "source"}]}]
        bad += [{"holds": [dict(hold, **{key: value})]} for key, value in (
            ("paths", []), ("words", []), ("words", "lease"), ("words", ["-"]), ("words", [1]), ("paths", ["/**"]),
            ("paths", ["Projects/*/a"]), ("paths", ["/Projects/a"]), ("paths", ["Projects/a/"]), ("id", " "))]
        for data in bad:
            with self.subTest(data=data):
                self.hold_list(data)
                self.assertEqual(vb.check_writable(self.brain, self.ONE, b"x"), "hold_list")
                self.refused(vb.BrainError, "hold list", self.ONE)
        path = self.hold_list()
        self.assertEqual(vb.check_writable(self.brain, self.ONE, b"x"), "ok")     # read anew each time
        with mock.patch.object(vb, "SYNC_SCRIPT", path.with_name("gone.py")):
            self.assertEqual(vb.check_writable(self.brain, self.ONE, b"x"), "hold_list")
        path.unlink()
        self.refused(vb.BrainError, "hold list", self.ONE)

    def test_answers_that_would_not_read_back_are_refused(self):
        for text in ("# Big", "fine\n## Q3. Mine?", "## Resolved", "```\nopen", "a\n> Hermes: me"):
            with self.subTest(text=text):
                self.refused(vb.BrainError, "read back", self.SET, text, slot="Q2")
        for text in ("", " \n", "a\x00b", "a\rb"):
            with self.subTest(text=text):
                self.refused(vb.BrainError, "empty answer|control character", self.ONE, text)

    def test_notes_it_cannot_answer_safely_are_refused(self):
        self.refused(vb.BrainError, r"pass --slot \(Q1, Q2\)", self.SET)
        self.refused(vb.BrainError, "has no Q0", self.SET, slot="Q0")              # only under Resolved
        for why, text in (("is closed", QNOTE.replace("status: open", "status: resolved")),
                          ("there twice", QNOTE.replace('answer: ""', 'answer: a\nanswer: ""')),
                          ("in quotes", QNOTE.replace("answer:", '"answer":')),
                          ("holds no question", "# Notes\n"),
                          ("line endings", QNOTE.replace("\n", "\r\n")), ("byte order mark", "\ufeff" + QNOTE)):
            with self.subTest(why=why):
                (self.vault / self.ONE).write_bytes(text.encode("utf-8"))
                self.refused(vb.BrainError, why, self.ONE)
        self.write(self.SET, "## Q1. A?\n\n**Answer:**\n\n## Q1. B?\n\n**Answer:**\n")
        self.refused(vb.BrainError, "two Q1 sections", self.SET, slot="Q1")
        self.write(self.SET, "## Q1. A?\n\n## Q2. B?\n\n**Answer:**\n")
        self.refused(vb.BrainError, "no \\*\\*Answer:\\*\\* line", self.SET, slot="Q1")
        self.write("Home.md", QNOTE)
        self.refused(vb.BrainError, "is not under Hermes/Questions/", "Home.md")

    def test_cli(self):
        target = "vault:" + self.ONE
        long = Path(self.tmp.name) / "answer.txt"
        long.write_text("one\ntwo\n", encoding="utf-8")
        code, out, _ = self.cli("answer", target)
        self.assertEqual((code, out.splitlines()[1]), (0, "answer: (none)"))
        self.assertEqual(self.read(self.ONE), QNOTE)
        self.assertEqual(self.cli("answer", target, "x", "--text-file", str(long), "--no-api")[0], 1)
        self.assertEqual(self.cli("answer", target, "--text-file", str(long), "--no-api")[0], 0)
        code, _, err = self.cli("answer", target, "other", "--no-api")
        self.assertEqual(code, 3)
        self.assertIn("one\ntwo", err)
        version = json.loads(self.cli("--json", "answer", target)[1])["version"]
        code, out, _ = self.cli("answer", target, "other", "--replace", "--version", version, "--no-api")
        self.assertEqual(code, 0)
        self.assertIn("it replaced:\none\ntwo\n", out)
        self.assertIn("answer: other\n", self.read(self.ONE))
        code, out, _ = self.cli("answer", "vault:" + self.SET, "Harbor", "--slot", "Q2", "--no-api")
        self.assertEqual((code, out.startswith("saved: vault:")), (0, True))


class PathGuardTests(VaultCase):
    """Nothing outside the vault, behind a symlink or in a dot-folder is read or written."""

    def setUp(self):
        super().setUp()
        self.outside = self.projects / "outside"            # beside the vault, not in it
        self.outside.mkdir()
        self.victim = self.outside / "victim.md"
        self.victim.write_text(TASK, encoding="utf-8")

    def refused(self, why, *argv):
        """The command exits 1, says why on one line and leaves the outside folder as it was."""
        code, out, err = self.cli(*argv)
        self.assertEqual((code, out), (1, ""), argv)
        self.assertRegex(err, r"\Avault_brain: .*" + why + r".*\n\Z")
        self.assertEqual([p.name for p in self.outside.iterdir()], ["victim.md"])
        self.assertEqual(self.victim.read_text(encoding="utf-8"), TASK)

    def test_dotdot_cannot_edit_a_file_outside_the_vault(self):
        for target in ("vault:../outside/victim.md", "../outside/victim.md", "Projects/../../outside/victim.md",
                       str(self.vault) + "/../outside/victim.md"):
            with self.subTest(target=target):
                self.refused(r"'\.\.' is not allowed", "task-set", target, "--status", "done", "--no-api")
                self.refused(r"'\.\.' is not allowed", "task-note", target, "hello", "--no-api")

    def test_dotdot_is_refused_even_when_it_stays_inside(self):
        self.write("TaskNotes/Tasks/T.md", TASK)
        self.refused(r"'\.\.' is not allowed", "task-set", "TaskNotes/../TaskNotes/Tasks/T.md", "--status", "done")

    def test_dotdot_cannot_search_outside_the_vault(self):
        self.refused(r"'\.\.' is not allowed", "search", "quartz", "--path", "../outside")
        self.refused(r"'\.\.' is not allowed", "search", "quartz", "--project", "../../outside")

    def test_absolute_path_outside(self):
        self.refused("is outside the vault", "task-set", "/etc/passwd", "--status", "done", "--no-api")
        self.write("TaskNotes/Tasks/T.md", TASK)
        alias = Path(self.tmp.name) / "alias.md"            # outside, pointing at a real task in the vault
        alias.symlink_to(self.vault / "TaskNotes/Tasks/T.md")
        self.refused("is outside the vault", "task-set", str(alias), "--status", "done", "--no-api")
        self.assertEqual(self.read("TaskNotes/Tasks/T.md"), TASK)

    def test_symlinked_note_pointing_out(self):
        link = self.vault / "Link.md"
        link.symlink_to(self.victim)
        self.refused("'Link.md' is a symlink", "task-set", "vault:Link.md", "--status", "done", "--no-api")
        self.refused("'Link.md' is a symlink", "task-note", "Link.md", "hello", "--no-api")
        self.assertTrue(link.is_symlink())

    def test_symlink_to_a_note_inside_is_refused_too(self):
        self.write("TaskNotes/Tasks/T.md", TASK)
        link = self.vault / "Link.md"
        link.symlink_to(self.vault / "TaskNotes/Tasks/T.md")
        self.refused("'Link.md' is a symlink", "task-set", str(link), "--status", "done", "--no-api")
        self.assertEqual(self.read("TaskNotes/Tasks/T.md"), TASK)

    def test_symlinked_folder(self):
        (self.vault / "Linked").symlink_to(self.outside, target_is_directory=True)
        self.refused("'Linked' is a symlink", "task-set", "vault:Linked/victim.md", "--status", "done", "--no-api")
        self.refused("'Linked' is a symlink", "search", "quartz", "--path", "Linked")

    def test_new_notes_do_not_follow_a_symlinked_folder(self):
        for folder in ("TaskNotes", "Hermes", "Daily"):
            (self.vault / folder).symlink_to(self.outside, target_is_directory=True)
        self.refused("'TaskNotes' is a symlink", "task-add", "New task")
        self.refused("'Hermes' is a symlink", "ask", "New question?")
        self.refused("'Daily' is a symlink", "log", "New line", "--no-api")

    def test_dot_folders(self):
        for folder in (".obsidian", ".smart-env", ".git", ".trash", "Projects/.git"):
            with self.subTest(folder=folder):
                self.write(f"{folder}/T.md", TASK)
                self.refused("is a dot-folder", "task-set", f"vault:{folder}/T.md", "--status", "done", "--no-api")
                self.refused("is a dot-folder", "search", "quartz", "--path", folder)
                self.assertEqual(self.read(f"{folder}/T.md"), TASK)

    def test_question_folder_is_a_real_path_test(self):
        sibling = "Hermes/Questions-old/Q.md"
        self.write("Hermes/Questions/Real.md", QNOTE)
        self.write(sibling, QNOTE)
        self.write("Home.md", "# Home\n")
        for target, why in ((sibling, "is not under Hermes/Questions/"),
                            ("Hermes/Questions", "is not under Hermes/Questions/"),
                            ("Hermes/Questions/../Questions-old/Q.md", r"'\.\.' is not allowed"),
                            ("Hermes/Questions/../../Home.md", r"'\.\.' is not allowed")):
            with self.subTest(target=target):
                self.refused(why, "question-set", "vault:" + target, "--lane", "x", "--no-api")
                self.refused(why, "question-close", "vault:" + target, "--note", "x", "--no-api")
        self.assertEqual((self.read(sibling), self.read("Home.md")), (QNOTE, "# Home\n"))

    def test_folders_from_plugin_settings_are_checked(self):
        self.write(".obsidian/plugins/tasknotes/data.json", json.dumps(dict(TASKNOTES, tasksFolder="../outside")))
        self.refused(r"'\.\.' is not allowed", "task-add", "New task")
        self.write(".obsidian/daily-notes.json", json.dumps({"folder": "../outside"}))
        self.refused(r"'\.\.' is not allowed", "log", "New line", "--no-api")
        self.write(".obsidian/daily-notes.json", json.dumps({"folder": "Daily", "template": "../outside/victim"}))
        self.refused(r"'\.\.' is not allowed", "log", "New line", "--no-api")
        self.assertFalse((self.vault / "Daily").exists())

    def test_file_names_in_the_smart_index_are_checked(self):
        vectors = Path(self.tmp.name) / "vectors"
        vectors.write_bytes(struct.pack("<4f", 1, 0, 0, 0))
        self.smart_index()
        idx = vb.SmartIndex(self.vault, dims=4)
        for name in ("../../../../vectors", str(vectors)):
            with self.subTest(name=name), self.assertRaisesRegex(vb.BrainError, "refused"):
                idx.vector("smart_sources", ("file", name, 0, None))

    def test_ordinary_paths_still_work(self):
        self.write("TaskNotes/Tasks/Wait..what v1.2.md", TASK)
        self.write("Projects/Alpha/task.md", TASK)
        for target in ("vault:TaskNotes/Tasks/Wait..what v1.2.md", "./TaskNotes/Tasks/Wait..what v1.2.md",
                       str(self.vault / "TaskNotes/Tasks/Wait..what v1.2.md"),
                       str(self.projects / "Alpha/task.md")):
            with self.subTest(target=target):
                code, _, err = self.cli("task-set", target, "--status", "in-progress", "--no-api")
                self.assertEqual((code, err), (0, ""))
        self.assertIn("status: in-progress\n", self.read("Projects/Alpha/task.md"))
        self.write("Hermes/Questions/Set/Q.md", QNOTE)
        self.assertEqual(self.cli("question-set", "Hermes/Questions/Set/Q.md", "--lane", "x", "--no-api")[0], 0)
        for folder in ("TaskNotes", "TaskNotes/", str(self.vault / "TaskNotes")):
            code, out, _ = self.cli("search", "quartz", "--path", folder)
            self.assertEqual(code, 0)
            self.assertIn("vault:TaskNotes/Tasks/Wait..what v1.2.md", out)

    def test_the_vault_folder_itself_may_be_a_symlink(self):
        link = Path(self.tmp.name) / "VaultLink"
        link.symlink_to(self.vault, target_is_directory=True)
        brain = vb.Brain(link, self.projects)
        self.assertEqual(vb.task_add(brain, "One", now=NOW)["result"], "created")
        for root in (link, self.vault.resolve()):
            self.assertEqual(brain.rel(str(root / "TaskNotes/Tasks/One.md")), "TaskNotes/Tasks/One.md")


class UnreadFolderTests(VaultCase):
    """A folder that cannot be listed is reported, never taken for an empty one."""

    SECRET_NAMED = "Projects/Beta/requirepass dummy"

    @contextmanager
    def locked(self, *rels, error=errno.EACCES):
        """Listing these folders ('' is the vault itself) fails; simulated, so that it also works as root."""
        real, shut = os.scandir, {str(self.vault / rel) for rel in rels}

        def scandir(path="."):
            if str(path) in shut:
                raise OSError(error, os.strerror(error), str(path))
            return real(path)
        with mock.patch.object(os, "scandir", scandir):
            yield

    def test_the_start_folder_raises(self):
        for prefix in ("", "Projects/Alpha"):
            with self.subTest(prefix=prefix), self.locked(prefix), self.assertRaises(PermissionError):
                list(self.brain.iter_notes(prefix))
        self.assertEqual(self.brain.unread, set())

    def test_a_folder_below_is_left_out_and_listed_in_unread(self):
        everything = list(self.brain.iter_notes())
        self.assertEqual(self.brain.unread, set())
        with self.locked("Projects/Alpha/docs"):
            got = list(self.brain.iter_notes())
        self.assertEqual(got, [(rel, p) for rel, p in everything if rel != "Projects/Alpha/docs/power.md"])
        self.assertEqual(len(got), len(everything) - 1)
        self.assertEqual(self.brain.unread, {"Projects/Alpha/docs"})
        self.assertNotIn("Projects/Alpha/docs", repr(self.brain))

    def test_skipped_folders_are_never_counted(self):
        self.write("Projects/.git/x.md", "x\n")
        everything = list(self.brain.iter_notes())
        with self.locked(".obsidian", "Projects/.git", "_mdbase", "Templates"):
            self.assertEqual(list(self.brain.iter_notes()), everything)
        self.assertEqual(self.brain.unread, set())

    def test_a_folder_deleted_during_the_walk_is_not_unread(self):
        with self.locked("Projects/Alpha/docs", error=errno.ENOENT):
            self.assertTrue(list(self.brain.iter_notes()))
        self.assertEqual(self.brain.unread, set())

    def test_search_needs_only_iter_notes_and_show(self):
        """The Console hands search() a stand-in with just these two."""
        brain = self.brain

        class StandIn:
            def iter_notes(self, prefix=""):
                yield from brain.iter_notes(prefix)

            def show(self, rel):
                return brain.show(rel)
        with self.locked("Projects/Beta"):
            self.assertEqual(vb.search(StandIn(), "gpu cap")[0]["rel"], "Projects/Alpha/docs/power.md")
        self.assertEqual(brain.unread, {"Projects/Beta"})

    def test_cli_fails_when_the_vault_cannot_be_listed(self):
        for argv in (("search", "gpu cap"), ("tasks",), ("status",)):
            with self.subTest(argv=argv), self.locked(""):
                code, out, err = self.cli(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertRegex(err, r"\Avault_brain: .*Permission denied.*\n\Z")

    def test_cli_counts_unread_folders_without_naming_them(self):
        self.write(self.SECRET_NAMED + "/a.md", "gpu cap\n")
        self.write("Hermes/Questions/Set/Q.md", QNOTE)
        two = "vault_brain: 2 folders in the vault could not be read; any notes in them were left out\n"
        one = "vault_brain: 1 folder in the vault could not be read; any notes in it were left out\n"
        with self.locked(self.SECRET_NAMED, "Hermes/Questions/Set"):
            for argv, want in ((("search", "gpu cap"), two), (("tasks",), two), (("status",), two),
                               (("questions",), one), (("questions", "--brief"), one)):
                with self.subTest(argv=argv):
                    code, out, err = self.cli(*argv)
                    self.assertEqual((code, err), (0, want))
                    self.assertNotIn(self.SECRET_NAMED, out)
            code, out, err = self.cli("--json", "search", "gpu cap")
            self.assertEqual((code, err, len(json.loads(out)["hits"]) > 0), (0, two, True))
            code, out, err = self.cli("task-set", "id:none", "--status", "done", "--no-api")
            self.assertEqual((code, out, err), (1, "", "vault_brain: no task with id none\n" + two))
        self.assertEqual(self.cli("search", "gpu cap")[2], "")

    def test_a_missing_folder_is_still_just_missing(self):
        self.assertEqual(vb.list_questions(self.brain), [])
        with self.assertRaisesRegex(vb.BrainError, "no folder 'Nowhere'"):
            list(self.brain.iter_notes("Nowhere"))

    @unittest.skipIf(os.geteuid() == 0, "root can list every folder")
    def test_a_really_locked_folder(self):
        self.write("Hermes/Questions/Q.md", QNOTE)
        folder = self.vault / "Hermes"
        folder.chmod(0)
        try:
            self.assertNotIn("Hermes/Questions/Q.md", [rel for rel, _ in self.brain.iter_notes()])
            self.assertEqual(self.brain.unread, {"Hermes"})
            # a start folder inside the locked one: neither "no folder" nor "no questions"
            with self.assertRaises(PermissionError):
                list(self.brain.iter_notes("Hermes/Questions"))
            with self.assertRaises(PermissionError):
                vb.list_questions(self.brain)
        finally:
            folder.chmod(0o700)


if __name__ == "__main__":
    unittest.main()

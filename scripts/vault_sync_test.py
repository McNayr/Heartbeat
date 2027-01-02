#!/usr/bin/env python3
"""Tests for vault_sync.py: run `python3 scripts/vault_sync_test.py -v`."""
from __future__ import annotations

import importlib.util
import json
import os
import random
import re
import shutil
import signal
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("vault_sync", HERE / "vault_sync.py")
assert _spec is not None and _spec.loader is not None
vs = importlib.util.module_from_spec(_spec)
sys.modules["vault_sync"] = vs  # dataclasses look the module up while the class is built
_spec.loader.exec_module(vs)

FAKE_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5  # assembled so no scanner sees a token in this file
FAKE_SSN = "-".join(["123", "45", "6789"])
EYJ = "ey" + "J"
FAKE_JWT = ".".join([EYJ + "A1b2" * 6, EYJ + "C3d4" * 4, "E5f6" * 4])
JWT = dict(vs.HOLD_PATTERNS)["JSON web token"]
# the pattern before 2027-01: right about what a token is, but slow on a long run of 'eyJ-'
OLD_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")


@contextmanager
def time_limit(seconds: float):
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


def put(path: Path, text: str, age: float = 30) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


class Env:
    def __init__(self, tmp: Path, **overrides):
        self.tmp = tmp
        self.root = tmp / "Projects"
        self.vault = self.root / "Vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        put(self.root / "Heartbeat" / "PROJECTS.md",
            f"# Projects\n\n- Home: `{self.root / 'alpha'}`\n- Home: `/elsewhere/beta`\n")
        (self.root / "alpha").mkdir()
        self.state = tmp / "state"
        self.settings = {
            "projects_root": str(self.root), "vault": str(self.vault), "vault_subdir": "Projects",
            "registry": "Heartbeat/PROJECTS.md", "always": ["Heartbeat"],
            "extra_projects": ["Vault"], "suffixes": [".md"], "skip_dir_names": ["node_modules"],
            "skip_nested_repos": True, "max_deletes": 25, "settle_seconds": 0,
            "state_dir": str(self.state),
        }
        self.settings.update(overrides)
        self.write_config()

    def write_config(self):
        self.cfg_path = self.tmp / "cfg.json"
        self.cfg_path.write_text(json.dumps(self.settings), encoding="utf-8")

    def run(self, **kwargs):
        return vs.run_once(vs.load_config(self.cfg_path), **kwargs)

    def repo(self, rel: str, project: str = "alpha") -> Path:
        return self.root / project / rel

    def vlt(self, rel: str, project: str = "alpha") -> Path:
        return self.vault / "Projects" / project / rel

    def trash_files(self):
        return sorted(p for p in (self.state / "trash").rglob("*") if p.is_file())


class VaultSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vault-sync-test-"))
        self.env = Env(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def seed(self):
        put(self.env.repo("a.md"), "alpha a\n")
        put(self.env.repo("sub/b.md"), "alpha b\n")
        runner = self.env.run()
        self.assertEqual(runner.errors, [])
        return runner

    def test_project_suffixes_extend_one_project_only(self):
        env = self.env
        env.settings["project_suffixes"] = {"alpha": [".PNG", ".base"]}
        env.write_config()
        put(env.repo("pic.png"), "png bytes\n")
        put(env.repo("views/Sources.base"), "filters: {}\n")
        put(env.repo("note.md"), "n\n")
        put(env.repo("pic.png", project="Heartbeat"), "png\n")
        self.assertEqual(env.run().errors, [])
        self.assertTrue(env.vlt("pic.png").is_file())
        self.assertTrue(env.vlt("views/Sources.base").is_file())
        self.assertTrue(env.vlt("note.md").is_file())
        self.assertFalse(env.vlt("pic.png", project="Heartbeat").exists())
        put(env.vlt("views/Sources.base"), "filters: {and: []}\n", age=5)
        self.assertEqual(env.run().errors, [])
        self.assertEqual(env.repo("views/Sources.base").read_text(encoding="utf-8"), "filters: {and: []}\n")

    def test_initial_copy_filters_and_idempotence(self):
        env = self.env
        put(env.repo("a.md"), "a\n")
        put(env.repo("sub/b.MD"), "b\n")
        put(env.repo("code.py"), "print(1)\n")
        put(env.repo(".hidden/c.md"), "c\n")
        put(env.repo("node_modules/pkg/d.md"), "d\n")
        (env.repo("nested") / ".git").mkdir(parents=True)
        put(env.repo("nested/e.md"), "e\n")
        os.symlink(env.repo("a.md"), env.repo("link.md"))
        runner = env.run()
        self.assertEqual(runner.errors, [])
        copied = sorted(str(p.relative_to(env.vault / "Projects")) for p in (env.vault / "Projects").rglob("*") if p.is_file())
        self.assertEqual(copied, ["Heartbeat/PROJECTS.md", "alpha/a.md", "alpha/sub/b.MD"])
        self.assertFalse((env.vault / "Projects" / "Vault").exists(), "the vault must never sync into itself")
        again = env.run()
        self.assertEqual(dict(again.counts), {})

    def test_repo_edit_reaches_vault_and_old_copy_goes_to_trash(self):
        self.seed()
        put(self.env.repo("a.md"), "alpha a v2\n", age=5)
        runner = self.env.run()
        self.assertEqual(runner.counts["to_vault"], 1)
        self.assertEqual(self.env.vlt("a.md").read_text(), "alpha a v2\n")
        self.assertEqual([p.read_text() for p in self.env.trash_files()], ["alpha a\n"])

    def test_vault_edit_and_new_vault_note_reach_repo_other_types_stay(self):
        self.seed()
        put(self.env.vlt("a.md"), "edited on the phone\n", age=5)
        put(self.env.vlt("new/idea.md"), "new idea\n", age=5)
        put(self.env.vlt("pic.png"), "png", age=5)
        runner = self.env.run()
        self.assertEqual(runner.counts["to_repo"], 2)
        self.assertEqual(self.env.repo("a.md").read_text(), "edited on the phone\n")
        self.assertEqual(self.env.repo("new/idea.md").read_text(), "new idea\n")
        self.assertFalse(self.env.repo("pic.png").exists())

    def test_deletes_propagate_both_ways_with_trash_copies(self):
        self.seed()
        self.env.vlt("a.md").unlink()
        self.env.repo("sub/b.md").unlink()
        runner = self.env.run()
        self.assertEqual((runner.counts["del_repo"], runner.counts["del_vault"]), (1, 1))
        self.assertFalse(self.env.repo("a.md").exists())
        self.assertFalse(self.env.vlt("sub").exists(), "emptied folder is pruned")
        self.assertEqual(sorted(p.read_text() for p in self.env.trash_files()), ["alpha a\n", "alpha b\n"])

    def test_conflict_newer_wins_and_other_version_is_kept(self):
        self.seed()
        put(self.env.repo("a.md"), "repo edit\n", age=10)
        put(self.env.vlt("a.md"), "vault edit\n", age=5)
        runner = self.env.run()
        self.assertEqual(runner.counts["conflicts"], 1)
        self.assertEqual(self.env.repo("a.md").read_text(), "vault edit\n")
        self.assertEqual(self.env.vlt("a.md").read_text(), "vault edit\n")
        for side in (self.env.repo("."), self.env.vlt(".")):
            copies = list(Path(side).glob("a.conflict-*-repo.md"))
            self.assertEqual([p.read_text() for p in copies], ["repo edit\n"])
        self.assertEqual(dict(self.env.run().counts), {})

    def test_edit_beats_delete(self):
        self.seed()
        self.env.vlt("a.md").unlink()
        put(self.env.repo("a.md"), "repo kept editing\n", age=5)
        self.env.run()
        self.assertEqual(self.env.vlt("a.md").read_text(), "repo kept editing\n")
        self.assertTrue(self.env.repo("a.md").exists())

    def test_delete_limit_refuses_then_allows(self):
        self.env.settings["max_deletes"] = 2
        self.env.write_config()
        for i in range(5):
            put(self.env.repo(f"n{i}.md"), f"{i}\n")
        self.env.run()
        for i in range(5):
            self.env.vlt(f"n{i}.md").unlink()
        runner = self.env.run()
        self.assertTrue(any("refused" in e for e in runner.errors))
        self.assertEqual(len(list(self.env.repo(".").glob("n*.md"))), 5)
        runner = self.env.run(only=["alpha"], allow_deletes=["alpha"])
        self.assertEqual(runner.counts["del_repo"], 5)

    def test_missing_vault_folder_is_refused(self):
        self.seed()
        shutil.rmtree(self.env.vlt("."))
        runner = self.env.run()
        self.assertTrue(any("vault folder" in e for e in runner.errors))
        self.assertTrue(self.env.repo("a.md").exists())
        self.assertTrue(self.env.repo("sub/b.md").exists())

    def test_secret_or_id_number_is_held_back_until_allowed(self):
        put(self.env.repo("keys.md"), f"token {FAKE_TOKEN}\n")
        put(self.env.repo("ids.md"), f"ssn {FAKE_SSN}\n")
        put(self.env.repo("ok.md"), "fine\n")
        runner = self.env.run()
        self.assertEqual(sorted(h.split(" ")[0] for h in runner.held), ["alpha/ids.md", "alpha/keys.md"])
        self.assertFalse(self.env.vlt("keys.md").exists())
        self.assertFalse(self.env.vlt("ids.md").exists())
        self.assertTrue(self.env.vlt("ok.md").exists())
        status = json.loads((self.env.state / "status.json").read_text())
        self.assertEqual(len(status["held"]), 2)
        self.env.settings["allow_held"] = ["alpha/ids.md"]
        self.env.write_config()
        self.env.run()
        self.assertTrue(self.env.vlt("ids.md").exists())
        self.assertFalse(self.env.vlt("keys.md").exists())

    def test_recent_writes_wait_to_settle(self):
        self.env.settings["settle_seconds"] = 60
        self.env.write_config()
        put(self.env.repo("busy.md"), "typing\n", age=0)
        runner = self.env.run()
        self.assertFalse(self.env.vlt("busy.md").exists())
        self.assertGreaterEqual(runner.deferred, 1)

    def test_never_writes_through_a_symlinked_folder(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        os.symlink(outside, self.env.repo("docs"))
        put(self.env.vlt("docs/x.md"), "from the vault\n")
        runner = self.env.run()
        self.assertTrue(any("symlink" in e for e in runner.errors))
        self.assertEqual(list(outside.iterdir()), [])

    def test_lost_state_cannot_delete(self):
        self.seed()
        (self.env.state / "state.json").unlink()
        self.env.vlt("a.md").unlink()
        self.env.run()
        self.assertTrue(self.env.repo("a.md").exists())
        self.assertEqual(self.env.vlt("a.md").read_text(), "alpha a\n")

    def test_dry_run_changes_nothing(self):
        put(self.env.repo("a.md"), "a\n")
        self.env.run(dry_run=True)
        self.assertFalse((self.env.vault / "Projects").exists())
        self.assertFalse((self.env.state / "state.json").exists())

    def test_web_token_is_held_back(self):
        put(self.env.repo("jwt.md"), f"see x-{FAKE_JWT}\n")
        self.assertEqual([h.split(" ")[0] for h in self.env.run().held], ["alpha/jwt.md"])
        self.assertFalse(self.env.vlt("jwt.md").exists())

    def test_note_full_of_token_starts_does_not_stall_the_sync(self):
        put(self.env.repo("slow.md"), (EYJ + "-") * 500_000)
        with time_limit(10):
            runner = self.env.run()
        self.assertEqual((runner.errors, runner.held), ([], []))
        self.assertTrue(self.env.vlt("slow.md").exists())


class HoldPatternTest(unittest.TestCase):
    def test_web_tokens_are_still_found(self):
        shortest = ".".join([EYJ + "a" * 20, EYJ + "b" * 10, "c" * 10])
        for token in (FAKE_JWT, shortest):
            for before in ("", "Bearer ", "token=", '"', "/", ".", "é ", "a.b."):
                with self.subTest(before=before):
                    found = JWT.search(before + token + " after")
                    self.assertEqual(found and found.group(0), token)
            for prefix in ("x-", "-", "my-note-", EYJ + "-", "é-"):   # the run's own prefix is masked too
                with self.subTest(prefix=prefix):
                    self.assertEqual(JWT.sub("#", f"see {prefix}{token} after").replace("é", ""), "see # after")
        self.assertEqual(JWT.sub("#", f"{FAKE_JWT} and x-{FAKE_JWT}\n{FAKE_JWT}"), "# and #\n#")

    def test_what_was_no_web_token_still_is_none(self):
        for text in ("x" + FAKE_JWT, "_" + FAKE_JWT, FAKE_JWT.rsplit(".", 1)[0],
                     ".".join([EYJ + "a" * 19, EYJ + "b" * 10, "c" * 10]),
                     ".".join([EYJ + "a" * 20, EYJ + "b" * 9, "c" * 10]),
                     ".".join([EYJ + "a" * 20, EYJ + "b" * 10, "c" * 9])):
            with self.subTest(text=text):
                self.assertIsNone(OLD_JWT.search(text))
                self.assertIsNone(JWT.search(text))

    def test_web_token_pattern_agrees_with_the_old_one(self):
        rng = random.Random(1)

        def part():
            return (rng.choice(["", "", "", "x-", "x", "-", "_", "é", "é-", EYJ + "-"]) + rng.choice([EYJ, EYJ, ""])
                    + "a" * rng.choice([9, 10, 19, 20, 25]))
        matches = 0
        for _ in range(20_000):
            text = " ".join(".".join(part() for _ in range(rng.randint(2, 6))) for _ in range(rng.randint(1, 3)))
            old, new = list(OLD_JWT.finditer(text)), list(JWT.finditer(text))
            self.assertEqual([m.end() for m in new], [m.end() for m in old], text)
            for a, b in zip(old, new):
                self.assertLessEqual(b.start(), a.start(), text)
                self.assertRegex(text[b.start():a.start()], r"\A[A-Za-z0-9_-]*\Z")
            matches += len(old)
        self.assertGreater(matches, 100, "the random texts must contain tokens")

    def test_web_token_pattern_is_fast_on_hostile_text(self):
        run = (EYJ + "-") * 500_000
        for name, text in (("no dot", run), ("no third part", run + "." + EYJ + "a" * 30),
                           ("long second part", EYJ + "a" * 30 + "." + run), ("no start", "a-" * 1_000_000),
                           ("many short runs", (EYJ + "a" * 30 + ". ") * 60_000)):
            with self.subTest(name), time_limit(5):
                self.assertIsNone(JWT.search(text))

    def test_every_hold_pattern_is_fast_on_its_own_start_repeated(self):
        starts = ("-----BEGIN ", "-----BEGIN " + "PRIVATE KEY" * 20, "AKIA", "gh" + "p_", "github" + "_pat_",
                  "gl" + "pat-", "xox" + "b-", "sk" + "-", "sk" + "-ant-", "syt" + "_", "AIza", "hf" + "_",
                  "npm" + "_", EYJ + "-", "123-45-", "1", " ")
        for start in starts:
            text = start * (1_000_000 // len(start))
            for label, pattern in vs.HOLD_PATTERNS:
                with self.subTest(start=start[:20], label=label), time_limit(5):
                    pattern.sub("", text)


if __name__ == "__main__":
    unittest.main()

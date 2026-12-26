#!/usr/bin/env python3
"""Tests for vault_sync.py: run `python3 scripts/vault_sync_test.py -v`."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("vault_sync", HERE / "vault_sync.py")
assert _spec is not None and _spec.loader is not None
vs = importlib.util.module_from_spec(_spec)
sys.modules["vault_sync"] = vs  # dataclasses look the module up while the class is built
_spec.loader.exec_module(vs)

FAKE_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5  # assembled so no scanner sees a token in this file
FAKE_SSN = "-".join(["123", "45", "6789"])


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


if __name__ == "__main__":
    unittest.main()

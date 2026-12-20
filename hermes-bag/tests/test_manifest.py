"""Phase 3a: `index --manifest` — navigate the docs instead of reading them."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hermes_bag.cli import main
from hermes_bag.manifest import build_manifest, render_manifest_markdown, when_to_open


def make_workspace(root: Path) -> Path:
    (root / "README.md").write_text(
        "# Repo\n\n## Mission\n\ntext\n\n## Active CLI\n\n```bash\n## not a heading\n```\n\n## A\n\n## B\n\n## C\n\n## D\n",
        encoding="utf-8",
    )
    (root / "docs").mkdir()
    (root / "docs" / "CURRENT_STATE.md").write_text("# State\n\n## Status\n\nnow\n", encoding="utf-8")
    (root / "docs" / "TODO.md").write_text("# TODO\n\n## Now\n\n- [ ] thing\n", encoding="utf-8")
    (root / "docs" / "IMPROVEMENT_PLAN_2026_11.md").write_text("# Plan\n\n## Phases\n\n### Phase 1\n", encoding="utf-8")
    (root / "docs" / "archive").mkdir()
    (root / "docs" / "archive" / "OLD_consolidated.md").write_text("# Old\n\n" + ("history line\n" * 2000), encoding="utf-8")
    (root / "docs" / "archive" / "OLD2.md").write_text("# Old 2\n\n" + ("more history\n" * 1000), encoding="utf-8")
    (root / "projects").mkdir()
    (root / "projects" / "hermes-bag.md").write_text("# Hermes bag Brief\n\n## Mission\n\nsandbox\n", encoding="utf-8")
    (root / "tmp").mkdir()
    (root / "tmp" / "scratch.md").write_text("# scratch\n", encoding="utf-8")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "secret.md").write_text("# hidden\n", encoding="utf-8")
    return root


class WhenToOpenTests(unittest.TestCase):
    def test_hints_follow_filename_and_directory_conventions(self):
        self.assertTrue(when_to_open("README.md", "reference").startswith("mission and map"))
        self.assertTrue(when_to_open("docs/CURRENT_STATE.md", "reference").startswith("live state"))
        self.assertIn("## Now", when_to_open("docs/TODO.md", "reference"))
        self.assertTrue(when_to_open("docs/CHRONOLOGY.md", "reference").startswith("append-only history"))
        self.assertTrue(when_to_open("projects/cove.md", "project-brief").startswith("project brief"))
        self.assertTrue(when_to_open("archive/old/thing.md", "reference").startswith("verbatim archive"))
        self.assertTrue(when_to_open("docs/research/2026-11-06-report.md", "reference").startswith("cited research"))
        self.assertTrue(when_to_open("docs/IMPROVEMENT_PLAN_2026_11.md", "reference").startswith("plan"))
        self.assertTrue(when_to_open("START_HERE.md", "root-policy").startswith("entry point"))
        self.assertTrue(when_to_open("TOKEN_EFFICIENCY.md", "root-policy").startswith("root policy"))
        self.assertTrue(when_to_open("docs/HERMES_CONTEXT_ENGINE_NOTES.md", "reference").startswith("reference"))


class ManifestTests(unittest.TestCase):
    def test_manifest_lists_live_docs_with_hints_and_headings_and_collapses_archives(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            manifest = build_manifest(workspace)

            paths = [entry["relative_path"] for entry in manifest["files"]]
            self.assertEqual(paths, sorted(paths))
            self.assertIn("README.md", paths)
            self.assertIn("docs/CURRENT_STATE.md", paths)
            self.assertIn("projects/hermes-bag.md", paths)
            self.assertNotIn("docs/archive/OLD_consolidated.md", paths)
            self.assertNotIn("tmp/scratch.md", paths)
            self.assertNotIn(".hidden/secret.md", paths)

            readme = next(entry for entry in manifest["files"] if entry["relative_path"] == "README.md")
            self.assertEqual(readme["headings"], ["Mission", "Active CLI", "A", "B"])
            self.assertEqual(readme["heading_count"], 6)
            self.assertTrue(readme["hint"].startswith("mission and map"))
            self.assertEqual(readme["title"], "Repo")
            self.assertGreater(readme["size"], 0)
            self.assertRegex(readme["modified"], r"^\d{4}-\d{2}-\d{2}$")

            self.assertEqual(len(manifest["archives"]), 1)
            archive = manifest["archives"][0]
            self.assertEqual(archive["relative_dir"], "docs/archive/")
            self.assertEqual(archive["count"], 2)
            expected_bytes = sum(path.stat().st_size for path in (workspace / "docs" / "archive").glob("*.md"))
            self.assertEqual(archive["size"], expected_bytes)
            self.assertTrue(archive["hint"].startswith("verbatim archive"))

            self.assertEqual(manifest["totals"]["files"], len(paths))
            self.assertEqual(manifest["totals"]["archived_files"], 2)
            self.assertEqual(manifest["totals"]["archived_bytes"], expected_bytes)

    def test_markdown_is_one_line_per_doc_with_a_stable_prefix_and_is_smaller_than_the_docs(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            manifest = build_manifest(workspace)

            markdown = render_manifest_markdown(manifest)

            lines = markdown.splitlines()
            rows = [line for line in lines if line.startswith("- `")]
            self.assertEqual(len(rows), len(manifest["files"]) + len(manifest["archives"]))
            self.assertEqual(lines[0], "# Context Manifest")
            self.assertNotIn("Generated", "\n".join(lines[:5]))
            self.assertIn("Generated", [line for line in lines if line.strip()][-1])
            self.assertIn("+2 more", markdown)
            self.assertIn("docs/archive/", markdown)
            self.assertIn("open the `## Now` section", markdown)
            total_doc_bytes = manifest["totals"]["bytes"] + manifest["totals"]["archived_bytes"]
            self.assertLess(len(markdown.encode("utf-8")), total_doc_bytes)

    def test_cli_index_manifest_writes_markdown_and_json(self):
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            workspace.mkdir()
            make_workspace(workspace)
            out = Path(tmp) / "gen" / "CONTEXT_MANIFEST.md"
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["index", "--workspace", str(workspace), "--manifest", "--out", str(out)])

            self.assertEqual(exit_code, 0)
            self.assertTrue(out.exists())
            self.assertTrue(out.with_suffix(".json").exists())
            self.assertIn("# Context Manifest", out.read_text(encoding="utf-8"))
            data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertIn("files", data)
            self.assertIn("archives", data)
            self.assertTrue(all("hint" in entry for entry in data["files"]))
            self.assertIn(str(out), stdout.getvalue())

    def test_cli_index_manifest_prints_json_to_stdout(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["index", "--workspace", str(workspace), "--manifest", "--format", "json", "--max-headings", "2"])

            self.assertEqual(exit_code, 0)
            data = json.loads(stdout.getvalue())
            readme = next(entry for entry in data["files"] if entry["relative_path"] == "README.md")
            self.assertEqual(readme["headings"], ["Mission", "Active CLI"])
            self.assertEqual(readme["heading_count"], 6)


if __name__ == "__main__":
    unittest.main()


class StablePrefixTests(unittest.TestCase):
    """Phase 3h: totals and the timestamp are footer-only, so one doc edit changes one row, not the header."""

    def test_one_doc_edit_changes_one_row_and_the_footer_but_not_the_header(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            before = render_manifest_markdown(build_manifest(workspace))
            todo = workspace / "docs" / "TODO.md"
            todo.write_text(todo.read_text(encoding="utf-8") + "\n- [ ] one more item\n" * 20, encoding="utf-8")
            after = render_manifest_markdown(build_manifest(workspace))

        b, a = before.splitlines(), after.splitlines()
        self.assertEqual(b[:4], a[:4], "header must not carry totals")
        self.assertNotIn("Docs:", "\n".join(b[:4]))
        changed = [i for i, (x, y) in enumerate(zip(b, a)) if x != y]
        self.assertEqual(len(changed), 2, f"expected the TODO row + footer to change, got lines {changed}")
        self.assertIn("TODO.md", b[changed[0]])
        self.assertIn("Docs:", a[changed[1]])
        self.assertIn("Generated:", a[changed[1]])

#!/usr/bin/env python3
"""Make a print-ready PDF of an Obsidian note without LaTeX.

Usage: python note_to_pdf.py 'Folder/Note.md' OUT.pdf [--paper Letter|A4]

Reads the note through the Local REST API (vault_edits.get) and turns Obsidian markdown into pandoc markdown:
frontmatter and %% comments dropped, callouts unwrapped and shown open (folded ones too), wikilinks as plain text.
Then pandoc makes standalone HTML and headless Chromium (or Brave) prints it in a throwaway profile, so a running
browser is never touched. Needs pandoc and chromium. Never writes into the vault; pick OUT outside it.
"""
import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vault_edits import get  # noqa: E402

CALLOUT = re.compile(r"^>\s?\[!([\w-]+)\]([+-]?)\s*(.*)$")

CSS = """
@page { size: %(paper)s; margin: 0.55in 0.6in; }
html, body { background: white; }
body { font-family: "Noto Sans", "Liberation Sans", "DejaVu Sans", Arial, sans-serif; font-size: 10.5pt;
       line-height: 1.38; color: #111; max-width: none; margin: 0; padding: 0; hyphens: manual; }
h1 { font-size: 17pt; margin: 0 0 8pt; line-height: 1.2; }
h2 { font-size: 13pt; margin: 16pt 0 6pt; padding-bottom: 2pt; border-bottom: 1px solid #ccc;
     break-after: avoid; page-break-after: avoid; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; break-after: avoid; }
p { margin: 4pt 0; }
ul, ol { padding-left: 18pt; margin: 4pt 0; }
li { margin: 2pt 0; }
table { border-collapse: collapse; width: 100%%; margin: 6pt 0 10pt; font-size: 9.5pt;
        break-inside: avoid; page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #f1f1f1; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; border-left: 3px solid #999; background: #fafafa; color: #111; }
.callout { margin: 8pt 0; padding: 6pt 10pt; border-left: 4px solid #4a7ebb; background: #f3f7fc; }
.callout > p:first-child { margin-top: 0; }
.c-warning, .c-caution, .c-attention { border-color: #d48a00; background: #fff8ec; }
.c-success, .c-check, .c-done { border-color: #2e8b57; background: #f1faf4; }
.c-quote, .c-cite { border-color: #888; background: #f6f6f6; }
.c-danger, .c-error, .c-bug, .c-failure { border-color: #c0392b; background: #fdf1f0; }
a { color: #1a55a8; text-decoration: none; }
code { font-size: 9.5pt; }
mark { background: #fff3a3; }
"""


def obsidian_to_pandoc(text):
    """Obsidian markdown -> pandoc markdown: drop frontmatter and %% comments, unwrap callouts into fenced divs."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5:]
    text = re.sub(r"%%.*?%%", "", text, flags=re.S)
    text = re.sub(r"!\[\[([^\]]+)\]\]", r"[\1]", text)
    text = re.sub(r"\[\[([^\]|#]+)(?:#[^\]|]*)?\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]|#]+)(?:#([^\]|]*))?\]\]",
                  lambda m: m.group(1) + (f" › {m.group(2)}" if m.group(2) else ""), text)
    text = re.sub(r"==([^=\n]+)==", r"<mark>\1</mark>", text)
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        m = CALLOUT.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        kind, _fold, title = m.groups()
        body = []
        i += 1
        while i < len(lines) and lines[i].startswith(">"):
            line = lines[i]
            body.append(line[2:] if line.startswith("> ") else line[1:])
            i += 1
        out += ["", "::: {.callout .c-%s}" % kind.lower(), f"**{title.strip() or kind.capitalize()}**", ""]
        out += body + ["", ":::", ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Make a print-ready PDF of an Obsidian note without LaTeX.")
    ap.add_argument("note", help="vault-relative path, e.g. 'Folder/Note.md'")
    ap.add_argument("out", help="PDF to write (outside the vault)")
    ap.add_argument("--paper", default="Letter", choices=["Letter", "A4"])
    a = ap.parse_args()

    browser = shutil.which("chromium") or shutil.which("brave") or shutil.which("google-chrome-stable")
    if not shutil.which("pandoc") or not browser:
        sys.exit("needs pandoc and chromium (or brave) on PATH")
    text, _ = get(a.note)
    title = pathlib.PurePosixPath(a.note).stem
    work = tempfile.mkdtemp(prefix="hermes-note-pdf-", dir=os.environ.get("TMPDIR"))
    try:
        md, css, html = (os.path.join(work, n) for n in ("note.md", "style.css", "note.html"))
        pathlib.Path(md).write_text(obsidian_to_pandoc(text), encoding="utf-8")
        pathlib.Path(css).write_text(CSS % {"paper": a.paper}, encoding="utf-8")
        subprocess.run(["pandoc", md, "-f",
                        "markdown+hard_line_breaks+autolink_bare_uris-tex_math_dollars-raw_tex-yaml_metadata_block",
                        "-t", "html5", "-s", "--embed-resources", "-c", css, "--metadata", f"pagetitle={title}",
                        "-o", html], check=True, timeout=120)
        out = os.path.abspath(a.out)
        r = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                            f"--user-data-dir={os.path.join(work, 'profile')}", "--no-pdf-header-footer",
                            f"--print-to-pdf={out}", pathlib.Path(html).as_uri()],
                           capture_output=True, text=True, timeout=180)
        if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
            sys.exit(f"browser print failed (exit {r.returncode}): {r.stderr[-600:]}")
        print("wrote", out, os.path.getsize(out), "bytes")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()

# Verifying delegated artifacts before commit

## When to Use

A subagent or a kanban worker produced files you will commit or cite:
generated images, renders, data files, reports with a generator script. Its
summary, its README's list of checks and its hash table are self-reports.
Re-run the checks yourself, in this order.

## Steps

1. **Wait for done.** A worker writes outputs before its README and its
   final fixes, so files on disk mid-run are not the deliverable. Confirm
   the delegation result or the card's status (`kanban_show`: `done`, run
   summary, metadata). Until then keep the files untracked and out of every
   commit.
2. **Inventory against the report.** `git status --short
   --untracked-files=all` shows exactly which files arrived. Compare sizes,
   image dimensions and SHA-256 prefixes with the worker's table:

   ```python
   from PIL import Image; import hashlib, glob, os
   for p in sorted(glob.glob('<dir>/*.png')):
       im = Image.open(p)
       print(os.path.basename(p), im.size, im.mode, os.path.getsize(p),
             hashlib.sha256(open(p, 'rb').read()).hexdigest()[:16])
   ```
3. **Determinism.** Copy the generator into a fresh scratch dir, run it
   there, record exit code and seconds, and compare every output's
   `sha256sum` with the repo copy. Byte-identical output proves the files
   you commit come from the script you commit. Pass any output-path option
   explicitly if the script has one; most write next to `__file__`.
4. **Content scans on the source.** Rendered text comes from the script, so
   grep the script (case-insensitive) for the project's banned words, and
   count disallowed scripts with a regex, for example kana, CJK, hangul and
   full-width forms: `[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]`.
   Text a grep cannot see (glyphs drawn from data) gets the visual check.
5. **Provenance.** For every third-party asset it renders or bundles (fonts,
   sounds, data): the package's licence field (`pacman -Qi <pkg>`), the
   licence file under `/usr/share/licenses/<pkg>/` (licence title, any
   Reserved Font Name), and the asset's hash against the README.
6. **Comparative claims.** When the README says one option beats another
   (font A covers glyphs font B lacks), run the worker's own checker on each
   option rather than rewriting it: load the script with
   `importlib.util.spec_from_file_location` and call the function. Only when
   its top level is guarded by `if __name__ == "__main__"`: importing runs
   any unguarded render.
7. **Visual check.** View the overview image whole, then full-resolution
   `region` crops (top and bottom halves) of at least the recommended
   variant. Look for missing-glyph boxes, clipping and unintended overlap,
   and tell deliberate glitches from defects.
8. **Record and commit.** Append a dated verification section to the
   artifact's README: what you ran, the results, and the operator's ruling
   on any conflict the worker flagged. Commit the artifact folder alone, by
   pathspec, then fold its findings into the design or docs in a separate
   commit. Delete the scratch copy.

## Pitfalls

- A conflict the worker flags between its brief and the project's design is
  not the worker's to settle, and not yours if it changes what gets built:
  apply the operator's ruling (or ask), and write it where the next session
  looks (`DECISIONS.md`, the README).
- A README that names the deliverable's checks ("re-renders byte-identical",
  "no banned words") is still a self-report: quote your own run of each
  check in the commit and the reply, not the worker's.

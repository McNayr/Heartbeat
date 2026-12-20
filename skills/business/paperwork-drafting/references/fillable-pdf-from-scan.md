# Fillable PDF From A Scanned Form

Use when an agency form exists only as a scan (no text layer, no fields) and the operator asks Hermes to "do the paperwork". Hermes adds typing fields on the form's own blanks. The operator types the personal details, ticks the sworn answers, prints and signs. The details never pass through Hermes, a chat or a synced vault.

Built and verified 2026-11-07 on the Municipio de Cove residency form (2 pages, 614x1000 pt scan, 21 fields).

## Tools

- Poppler `pdftoppm` / `pdfinfo`, tesseract with the form's language (`spa`), `qpdf --check`.
- PyMuPDF (`import pymupdf`). When the system Python has no PDF library, install it into a scratch venv (`python3 -m venv $TMPDIR/pdfenv && $TMPDIR/pdfenv/bin/pip install pymupdf`), never system-wide.

## Method

1. Render at a known resolution: `pdftoppm -r 200 -png form.pdf page`. Then PDF points = pixels x 72/200 = x 0.36. PyMuPDF rects use a top-left origin, like the image.
2. Get the label positions: `tesseract page-1.png page-1 -l spa --psm 4 tsv`. Group level-5 words by (block, paragraph, line) and print each line's box and text. Printing the text of a blank form is fine.
3. Find the blanks:
   - Anchor each text field to its label: x from the label's right edge + 10-15 px to the right margin; y from the label top - 6 to the label bottom + 6.
   - Faint or skewed underscore lines often don't show up in pixel scans (threshold 120 found none on page 1; page 2 was skewed by about 1 deg), so don't depend on them.
   - Answer options the OCR misses ("Si ___ No ___") and tick blanks to the left of list items: crop the region and read the positions with vision, then convert crop coordinates to page coordinates.
4. Build the widgets:
   - Text fields: `Helv`, 10 pt, dark-blue ink `(0, 0.1, 0.55)`. Use `text_fontsize = 0` (auto-fit) for fields where long names must fit a short blank.
   - Make them transparent (`fill_color=None`, `border_color=None`), so the printout looks like the original form with ink on it.
   - Give each field an English tooltip (`field_label`) that names the Spanish label and what to write.
   - Checkboxes for list items and sworn yes/no answers. In the blank fillable copy, pre-tick only facts the operator already stated (documents they will bring) and leave sworn answers unticked. In a filled copy, a sworn answer may be pre-ticked from a fact the operator stated; list it in the review checklist.
   - Never add a field on a signature line: signatures are by pen.
5. Check before delivering:
   - Build a second copy filled with dummy values (`PRUEBA <FIELD>`, a fake phone, a date in words) and render it with `pdftoppm -r 100`.
   - Look at crops: each value on its blank, no overlap with printed words, the right boxes ticked.
   - Fix and rebuild; one pass usually means nudging a field away from its label and shrinking a field that runs into the next printed word.
   - Run `qpdf --check`, list the widgets, and confirm the delivered copy has no typed values.
   - To check a real filled copy without seeing the values: build a second copy with every value masked (letters to x, digits to 9) into `drafts/` as `(test)`, render it, look at it, then delete both the copy and the renders. It shows exactly what is filled where.
   - The operator will read every empty line as a mistake. The review checklist must say what is blank on purpose: the office-use box, sections for other kinds of applicants, conditional tables (such as minors), and the signature and date lines.
6. Deliver into the project's git-ignored drafts folder (`documents/<category>/drafts/<form> (fillable).pdf`; check with `git check-ignore`), never into a synced vault. The operator guide in the vault links it with an encoded `file:///` URL (`%20` for spaces, `%28`/`%29` for parentheses), labelled "on the laptop". Tell the operator to save the filled copy outside the vault.

## Keep It In The Project

The scratch folder is pruned after 24 h idle, so a working field map must not live there. Move it into the project as a form spec: in cove, `scripts/fill_form.py` (`FormSpec` = source PDF, `Field`s with 200-dpi boxes, a fill function from profile keys, English review lines), with stdlib tests in `tests/test_fill_form.py` and PyMuPDF in the git-ignored `.venv-forms`. Add the next form by adding a `FormSpec`, not a new script.

The tool already handles:
- output only to `documents/<category>/drafts/`
- field names printed, never values
- `--filled` refused without a name in the profile
- values wider than their blank auto-shrunk (`pymupdf.get_text_length` against the rect width minus 4 pt)
- ISO or English-month dates rewritten as `5 marzo 1990`; ambiguous `03/05/1990` left as typed for the review to catch

Helv renders Spanish accents and ñ correctly.

## Print File

When the operator has to print somewhere else (a print shop, a library, a friend's printer, or a phone), give them one flattened file (`fill_form.py <form> --print`).

- `doc.bake()` turns the fields into page content, so the file prints the same in any app. Check it numerically, not by eye: the baked form pages should differ by 0 pixels from the on-screen filled copy, and by a few thousand from the blank scan (that difference is the typed ink).
- Add the copies the office keeps as `Attachment` specs (glob patterns under `documents/`, one match each). Don't put home sector or street names in tracked code; glob around them.
- Put ID cards front and back on one page at ID-1 size (3.375 x 2.125 in = 243 x 153 pt) with `show_pdf_page`. Phone scans are often page-sized and would otherwise print as a giant card. Verify the layout by measuring the dark-pixel bands of a low-res render, never by viewing the ID.
- Match the form's page size (Lakeside forms are often legal, 8.5 x 14 in). Tell the operator to choose *Fit to page* on letter paper, and to move the file by USB or email to themselves, never through a synced vault. Mode 600.

## Pitfalls

- Fields with no Print flag show on screen but come out blank on paper, and a render check can't catch it. PyMuPDF 2.1 sets `/F 4`; set it explicitly anyway (`doc.xref_set_key(annot.xref, "F", "4")` on the annot returned by `add_widget`). Check it with `doc.xref_get_key(w.xref, "F")` for each `page.widgets()` entry. `page.annots(types=[PDF_ANNOT_WIDGET])` lists no widgets, so a flag check written with it silently counts zero.
- Filled copies hold personal details: make them mode 600, like the profile.

- A single-line text field clips overflow silently: auto-fit the long ones or widen them.
- Same-named fields don't reliably share a value across viewers (Evince/poppler versus pdf.js). Use separate fields and say "your name again" in the tooltip.
- A light fill colour makes fields easy to find on screen, but it prints too. Leave fields transparent and point the operator to the labels instead. Chromium and Brave highlight fields on screen.
- Check the default PDF app (`xdg-mime query default application/pdf`; Evince here fills and saves forms) and printers (`lpstat -p`; none configured here). Tell the operator how they will actually print.

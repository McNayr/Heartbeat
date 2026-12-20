---
name: svg-engineering-drawings
description: Use when generating SVG drawings in Python. Test labels.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [svg, drawings, diagrams, rsvg-convert, testing]
    related_skills: [test-driven-development, procedural-wallpaper-pillow]
---

# SVG Engineering Drawings From Python

## When to Use

Use for package drawings, livery sheets, layouts and diagrams written as
hand-built SVG with the standard library and rendered to PNG. Labels that
overlap lines or other labels were the main defect in two separate tools in
one project, so the label check below is not optional.

## Rules

1. Draw in absolute pixel coordinates with no `transform`, one scale per
   view, and print the scale in the title block (`1 px = N mm`). Tests can
   then read positions back from the SVG.
2. Keep text out of dense geometry: a color-coded legend instead of item
   labels, dimension labels outside the part outlines, summary lines below
   the drawing.
3. Write each attribute once per element; a duplicated attribute makes the
   SVG invalid XML. Escape text with `xml.sax.saxutils.escape`.
4. Put a layout checker in the code and run it in the unit tests over every
   view: estimate each text box (width about 0.55-0.6 x font size x
   characters, height about the font size) and flag text overlapping text,
   text crossing lines or circles, and text leaving the canvas.
5. In the tests, parse every written SVG with `xml.etree.ElementTree`.
6. Mutation-test the checks: plant a mutant that disables the checker (or a
   geometry rule) and confirm a test fails.
7. Render with `rsvg-convert --format png -w 1400 -o out.png in.svg` (about
   1000 for sheets of thumbnails) and look at each PNG with vision_analyze;
   use its `region` crop to zoom into dense areas. For isometric or side
   views of 3D members, draw members sorted by view depth so near tubes
   overdraw far ones.
8. Label placeholder geometry inside the drawing (for example "stand-in
   outline, not the body design"), so a placeholder is never read as a
   design.
9. Keep every number in an inputs file with a `basis` string per value, so
   the drawings can be re-rendered when research replaces an estimate.
10. Size each view's drawing area to every state it draws, not just the
    static one: a wheel drawn at full droop hangs below the static ground
    line and ran into the legend.
11. Draw highlight boxes that cover large areas as dashed outlines, not
    fills, so the geometry under them stays readable. Give envelopes (rim
    barrels, caliper envelopes) their own colours and legend entries as
    dashed boxes.
12. List every member group drawn in the legend, including groups a
    generator adds later (towers, braces), so none fall back to an unlisted
    grey.

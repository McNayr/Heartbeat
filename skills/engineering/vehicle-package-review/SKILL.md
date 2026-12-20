---
name: vehicle-package-review
description: Use when reviewing a vehicle package. Check what boxes hide.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [vehicle, chassis, package, review, motorsport, mass-model]
    related_skills: [svg-engineering-drawings, grounded-citations, dispatching-parallel-agents]
---

# Vehicle package review

## When to Use

Before a vehicle concept, package drawing or mass model goes to an engineer or
builder, and whenever a box-at-mass-centre model reports "no clashes". Such
models carry H-points and helmets but no legs, tube paths, routes or swept
volumes, so they pass layouts a fabricator rejects at a glance.

## Checklist (rule, then why)

1. Seat people with legs. Lay out heel point and ball of foot (Drillis and
   Contini: thigh 0.245 H, shank 0.246 H, foot 0.152 H; knee 120-140 degrees),
   the pedal box and its master cylinders, and the firewall, then check them
   against the engine's rear face and width. A front-mid engine usually puts
   the footwells beside it, which sets seat spacing, not the gearbox width.
2. Place the main hoop by the rule (PPIHC 105.1: at least 2 in above and no
   more than 10 in behind the driver's helmet top), then see what sits in the
   hoop plane. A fuel cell can pass under the hoop's diagonals between its
   legs; a flat bulkhead at the hoop cannot.
3. Size fuel cells by usable volume: take off walls, about 3% foam, the
   collector and any propshaft tunnel. A 520 x 700 x 300 mm box held about
   70 L, not 80.
4. Read the gearbox maker's output-angle range and ask where 0 degrees is,
   then route the propshaft against the lower-arm pickups and the front
   accessory drive.
5. Outer drive-joint angle = acos(cos lock x cos shaft angle). Set the lock
   stop at full droop with a margin.
6. Air jacks: each jack lifts its share of an axle, never the whole car.
7. Cage tubes: check every named size against the rule table, using the
   table's own imperial column. FIA and Motorsport UK list 38 x 2.5 mm as
   1.5 x 0.095 in and 45 x 2.5 mm as 1.75 x 0.095 in, so a strict metric
   reading wrongly fails those sizes.
8. Give rule-required parts their own mass lines: floor and roof panels,
   firewalls (PPIHC: 20-gauge metal), cell box and guard, seat attenuators,
   heat shields, remote-radiator lines and coolant, propshaft tunnel and
   loops. A percentage allowance for brackets and fluids does not cover them.
   Cross-check part masses against rulebook weight allowances: FIA Article
   285 sets T1+ minimums 25 kg lower with seat attenuators (2,010 against
   2,035 kg, petrol), which matched Prodrive's "around 26kg" system where a
   model had carried 10 kg.
9. Mount loads include the motion ratio: damper and bump-stop mounts carry
   wheel load x ratio. A solid bump stop with a lever ratio above 1 carries
   more than the wheel load (about 120 kN for a 111 kN landing), so its
   frame node needs a tube along the stop's axis and triangulation to the
   floor and the hoop. In a frame FEA, compare axial-only utilisation with
   the combined figure: high bending with low axial means a triangulation
   fault, not a tube-size fault, and thicker walls only add mass.
10. Check swept envelopes: tyres at full lock with full bump and droop, wheel
    inner barrels at each offset, half-shafts, propshafts and dampers.
11. Check down-vision over the bonnet from the eye point.
12. Handbrake with a centre differential: a rear disconnect alone leaves the
    front almost no drive; lock the centre on the lever or use a centre that
    opens against braked rear wheels.
13. Discs run about 0.79 of the rim diameter on published rally cars.
14. Check "lightest material" picks against each venue's rules, part by part:
    Motorsport UK speed events (Goodwood) require steel wheel nuts and ban
    composite or extended studs; the PPIHC bans carbon wheels, wants a steel
    or aluminium fuel-cell bulkhead and a 0.125 in aluminium or 1/16 in steel
    floor unless its Director approves, and allows no co-driver; FIA Rally1
    and T1 ban titanium and magnesium alloys unless a rule allows them.
15. Name the design case behind every strength check: abuse (ultimate: no
    fracture or buckling, factor 1.0 on yield), routine big hit (limit: no
    yield, 1.25 at about two-thirds of the abuse load) and fatigue at welded
    nodes (welded-joint fatigue does not rise with tensile strength; FAT
    45-71 joints allow only about 19-32 MPa of range at 10 million cycles).
    Before calling a rule's loads limit or ultimate, read its pass
    criterion: the FIA cage tests allow plastic distortion within 50 or
    100 mm but no breakage, which makes them ultimate-type. Scale published
    load figures to the current mass with crew.
16. Before freezing hardpoints, check every frame-side pickup for room to
    triangulate: at least three non-coplanar tubes from it must clear the
    engine, prop shaft, half-shaft and swept arms. A boxed-in pivot (the
    front lower-arm rear pivot beside the sump) forces its short tubes to
    work as beams, and no tube size fixes that.
17. Check what each percentage allowance is charged on. A general
    brackets-and-fluids percentage applied to a frame line that carries
    its own allowance, to complete wheels and tyres, or to a body line that
    counts its own hardware double counts (48.8 of 133 kg in one model).
    Re-base it, then replace it with a bottom-up count.
18. Quote a weight gap only against the ceiling's own definition
    (protection kit, spares, fuel level), and compare the mass with crew
    against the mass the landing loads were scaled to. In a grip-limited
    AWD launch, mass barely moves 0-60 (about 0.02 s per 100 kg on tarmac,
    nothing on gravel), so acceleration cannot justify a weight ceiling.
19. Keep a model's moving status numbers (frame mass, worst case) in one
    marked block of the concept that other sections refer to, so a later
    round patches one place. Check each 'why' against the source's own
    wording: paraphrases drift.
20. Before recommending a lighter part, check the venue rule for that part.
    The FIA rally safety article wants a laminated windscreen, so a
    polycarbonate screen saves weight only where the venue allows it.

## Making the model see it

Add mass-0 envelope items for feet and pedals, suspension pickups and routes,
so the model's clash check reports them; keep their masses in other lines.
Keep frozen earlier inputs as a test fixture for hand-checked numbers, and put
new test classes after the tests they would otherwise swallow.

## Reviewer subagent brief

- Read-only: scratch dir only; run tests with PYTHONDONTWRITEBYTECODE=1 and
  TMPDIR pointed at scratch so nothing lands in the repo.
- Label each finding error, packaging conflict or judgement call; recompute
  every challenged number in Python.
- Parent: before accepting a rule-based finding, re-read the rule text it rests
  on. A reviewer misread a tube table's imperial equivalents once; record
  findings not taken, with the reason.

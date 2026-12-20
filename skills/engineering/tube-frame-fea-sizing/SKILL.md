---
name: tube-frame-fea-sizing
description: Use when sizing a tube frame by FE. Topology before wall.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [engineering, frame, fea, chassis, fatigue]
    related_skills: [vehicle-package-review, suspension-geometry-design, svg-engineering-drawings]
---

# Tube-frame FE sizing

## When to Use

Use when building or running a beam-element model of a welded tube frame
(race-car chassis, roll cage, off-road frame) to size tubes against
landing, cage and fatigue cases, or when verifying a helper's frame run.

## Rules

1. Fix topology before sizing. When the heaviest catalogue tube still
   fails in bending, more wall will not fix it: give the load an axial
   path (a node with three or more non-coplanar members), or a plate
   detail. Automatic triangulation around boxed-in pickups leaves short
   tubes in bending, and the frame gains mass every round.
2. Put every suspension pickup at a truss node. Never put one mid-span.
   Design each corner as a module: damper and stop tops are apexes of
   braced pyramids based on rail or hoop nodes. Give the corner its own
   main-structure rails first (upper rails over the arches, a bulkhead
   ring); a module grown only from far base nodes can be a near-mechanism,
   so check displacements under a unit load at each pickup after the first
   solve. Land rails at braced cage nodes, never mid-height on a pillar:
   a front rail landing mid-pillar bends the A-pillar in a one-wheel
   landing.
3. Merge coincident nodes (two damper tops 1 mm apart) instead of tying
   them with a short rigid link, which ill-conditions the skyline solve.
4. Compare total tube length with a hand estimate. A generated frame with
   twice the estimate's length is carrying tubes that do little: prune
   members below a stated force threshold over all cases.
3. Key stored optimiser outputs (brace sets) to a hash of the pickup
   geometry. On a mismatch, re-search or fail loudly, and time-limit the
   search. A brace list searched on old hardpoints fails on new ones.
4. Keep occupants' space out of any brace search. A stiffness optimiser
   will happily run a roof-to-tunnel diagonal across the windscreen view.
5. Solve suspension linkages by stepping out from static in small
   wheel-centre increments, taking the root nearest the previous pose. A
   cold Newton start from a reference angle jumps to the other branch.
6. Rank brace candidates by EA/L x (relative end displacement along the
   bar)^2 and re-solve only a shortlist.
7. Name each load case's basis: abuse (ultimate, 1.0 on yield, buckling
   1.25), routine (two-thirds load, 1.25), and FIA cage loads (the FIA
   allows plastic distortion but no breakage). Apply landings at the
   full-bump pose: force at the stop = wheel load x stop ratio there.
   Bound any damper-path load by what a real damper can produce (spring at
   full bump plus damping at the landing shaft speed, capped by bore
   pressure x area).
8. Check fatigue by joint detail, not tube size. IIW welded-joint curves
   do not rise with steel strength. Plain tube-to-tube saddles rate about
   FAT 45, which allows about 20 MPa at the knee with gamma_M 1.3. Choose
   details instead: through-plates, sleeves, gusset pairs or through-chords.
   State the spectrum's period (per season or per life) every time you
   quote a Miner sum.
9. Record an unmet design requirement as @unittest.expectedFailure with
   its reason, rather than loosening the test, and keep a separate test
   for the parts that pass.
10. To verify a helper's run, re-run it into a fresh directory and compare
    results.json without the timestamp keys. Re-sum the member masses by
    region from nodes, members and sizes. Then run the frame on the
    current hardpoints: helpers usually design on a frozen older set.
11. When a round regresses, diff the member lists and the brace sets
    against the last good round before blaming loads: here the rear
    failed because a stopping rule cut the braces from 7 to 3, not because
    the module changed. After a few rounds of rule changes, switch to an
    explicit topology (every member named, with a purpose) and a ratchet:
    keep a change only if no case gets worse than the best earlier result.
12. Check every generated or designed tube against every tyre's swept
    volume, rear as well as front, with the steered tyres at the real
    contact-free lock, not the rack's travel. Checking only the steered
    front hid four rear legs inside the rear tyre for three rounds.
13. Results files over 1 MiB trip the terminal's script scan: read them
    from execute_code, never name them inside a terminal heredoc.
14. Never pass --write-braces (or any flag that writes the inputs file) in
    a verification run; verification runs must be read-only.
15. A ratchet on utilisation ratios blocks every lighter size list, because
    a fully stressed design wants ratios near 1.0. Apply the ratchet to
    topology edits at a fixed size list, and gate sizing on pass or fail.
16. Judge idle members from each member's highest ratio over all cases,
    never from one case's drawing. One landing sheet looked mostly green,
    yet 188 of 279 frame members reached 0.5-1.0 in some case.
17. Before adding members around an over-1.0 member in bending, check
    whether the design case allows a nonlinear tier. A linear first-yield
    screen ignores the plastic reserve of compact tubes (Z/S about
    1.3-1.4). Use that tier only where the rule allows permanent set (not
    the cage), and keep buckling linear with its factor.
18. A lateral pickup load at a height above the only possible tie line
    cannot be carried axially. Flag it as a pickup-geometry problem before
    adding drop pairs.
19. Run topology experiments with a fast in-memory evaluate, and log every
    try (change, mass, worst ratio, kept or rejected) in the inputs' design
    log, so the report shows the path.
20. Plastic or tiered relief inside a fully stressed loop moves moment into
    short, stiff bending links: as the tubes around them lighten, those
    links can fail even on the plastic check. Watch them and give them a
    stiffness floor, a fabricated bracket section, or a geometry fix.
21. Pick cut lists greedily from a per-member pass table built from the
    stored forces, which takes seconds, then gate each candidate list with
    a full re-size.
22. When a nonlinear tier exists, colour utilisation drawings by the active
    check's governing ratio, and draw tier-2-only members in their own
    colour. A tier-1 colour scale paints passing members as failures.
23. Mirror every one-wheel case on the other axle. A one-wheel front case
    alone left the rear cross tubes unchecked for a one-wheel rear
    landing.
24. Never call a frame 'passing' until the case set is complete: every
    landing on each axle and each wheel, both load paths, routine and
    FIA. A pass on a partial set is provisional. Say which cases are
    missing, or the first new case withdraws the claim (it did, at 1.43).
25. A short link between two pickups that is loaded by the corner
    twisting gets no help from a bigger section, which only draws more
    moment, and none from the plastic tier, since torsion has little
    reserve. Fix it with a load path, a merged pickup plate, or a moved
    pickup.
26. When each round adds mass to fix new failures (here three in a row),
    stop iterating and run an architecture review: measure length and
    mass by function against an independent estimate, and mass against
    the governing load. Then choose between incremental and lean
    redesign.
27. Before designing a corner, test straight rails through the pickups
    against the half-shaft sweep and the package boxes. If they clash,
    move the pickups (a suspension round), not add web members. Sliding a
    pivot along its own axis leaves the arm's kinematics unchanged, so
    use that first to put pickups on ring nodes.
28. Find each member's governing case as the case that fails at the next
    lighter allowed size, per mirror pair. Report stiffness floors,
    minimum walls and up-only locks apart. Governing mass is not removable
    mass, so measure savings with re-sized load-sensitivity runs: here the
    one-wheel cases governed 96.8 kg, but removing them saved 22-23 kg.
29. Under a tiered (plastic) abuse check, the linear routine case governs
    bending members, so budget for it.
30. Put a toe-link inner point at a ring corner, or at a dedicated node
    with its own lateral member, never mid-way on a post that also carries
    an arm pivot.

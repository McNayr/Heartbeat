---
name: suspension-geometry-design
description: Use when setting wishbone hardpoints. Check all travel.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [vehicle, suspension, kinematics, steering, hardpoints, motorsport]
    related_skills: [vehicle-package-review, svg-engineering-drawings, test-driven-development]
---

# Suspension geometry design

## When to Use

When choosing or checking double-wishbone hardpoints, steering geometry and
damper mounts for a car designed in-house, especially one set of pickups that
serves several ride heights (rally, tarmac, speed trims).

## Rules (rule, then why)

1. Evaluate each trim at its own static position and travel. A lowered trim
   on the same pickups sits deep into the rally trim's bump range, so one set
   of pickups trades rally bump camber against tarmac roll-centre height.
   Show that trade to the owner; a second pickup hole is the usual way out.
2. Check steering lock at every suspension position, on both wheels. The
   rack stop is set by the worst case (usually the outer drive joint at full
   droop: lock = acos(cos(joint limit - margin) / cos(shaft angle))), and a
   steering ratio that changes through travel loses more lock at full bump.
   One v0 held 44.4 deg at ride height but 38.5 deg through travel.
3. Check the Ackermann sign and size. A tie-rod inner end ahead of its outer
   end cancels an outward steering arm. Positive Ackermann lets the inside
   wheel reach the joint limit first, so the outside wheel gets less lock
   (+20% gave 44.4 inside and 40.5 outside); near-parallel at full lock lets
   both reach the limit together.
4. Choose damper units by eye-to-eye length at full bump and full droop, not
   stroke alone, and keep motion ratios near 2 or less for long travel.
5. Model the steered tyre's swept envelope (full lock with full bump and
   droop) and check it against arms, dampers and bump stops, plus ball
   joints and steering-arm joints against the rim barrel (rim radius less
   about 15 mm) for every wheel size.
6. Check every member and pickup against the package boxes in every trim:
   guards, prop boxes and rack housings drawn too wide or too long show up
   only here.
7. For lock with driven wheels, keep the outer drive joint's centre on the
   steering axis and set the inner joint height so the shaft angles at full
   bump and full droop are equal. Then check scrub radius and caster: a
   near-vertical kingpin by the joint gave 123 mm of scrub and 2.4 deg of
   caster, too much kickback and too little trail for a fast car. KPI of
   about 10-13 deg with the axis still through the joint centre cuts scrub
   without costing lock.
8. With the lower arm and tie rod fixed and bump steer held near zero, the
   instant centre is nearly fixed, so a second upper-arm hole barely moves
   the roll centre (it moved -23 to -5 mm and cost 1.9 deg of lock). Plan
   lower-arm holes or a per-trim ride height instead.
9. Place each damper and bump-stop top along the chord of its bottom point's
   path: the motion ratio stays flat and the axis stays on the load path.
   Then fit catalogue units by eye-to-eye length with end margin.
10. Quote lock only after a contact sweep: every rack position both ways,
    every travel step, every trim, with the tyre against every member,
    damper and stop, and member against member. A joint-limited lock means
    nothing if parts touch, even with the wheels straight.
11. Direct-acting dampers on the lower arm sit inside the steered tyre's
    sweep at large lock. Long travel plus about 45 deg of lock needs the
    dampers behind the half-shaft or inboard on rockers, or less lock.
    Check the inside and outside wheel at full droop and full bump.
12. Keep old design limits in the file and report the miss rather than
    relaxing a limit to make a test pass.

## Verify a geometry tool

- Re-run it from the repo and compare its results file with the child's.
- Re-derive one number independently: intersect each pivot axis with the
  wheel-centre plane, project to the front view, find the instant centre and
  the roll centre (contact patch to IC at y = 0). It matched to the mm.
- Hand cases for its tests: equal parallel arms give zero camber change and
  a roll centre on the ground; a known IC; the joint-angle formula; a damper
  at mid-arm has a motion ratio of 2; left-right mirror symmetry.

## Speed

For bump-steer and tie-rod searches, solve the arms once per travel step and
turn only the upright about the kingpin axis for each candidate; it is about
100 times faster than re-solving the whole corner. For whole-corner point
searches, a random local search on a penalty function, kept in the
persistent kernel, runs about 10 evaluations a second; 2-3 minute searches
find workable corners.

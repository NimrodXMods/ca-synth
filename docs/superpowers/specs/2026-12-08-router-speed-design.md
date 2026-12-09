# Router speed: design

Date: 2026-12-08. Status: draft for the user's approval.

## Intent

Builds are slow: `npu1` (62 cells, 71 nets) takes about 200 s, almost all of it in routing. The user's priorities
before most of v3 are build speed and layout quality (the user, 2026-12-08). This project covers speed only, in the
router. Layout quality is a separate project brainstormed afterwards, and a fast router makes its multi-seed
comparisons affordable. The CA wire-delay limit (`TOOSLOW`) is deferred until a design actually runs into it (the user,
2026-12-08).

## Measurements (npu1, seed default, unprofiled, 2026-12-08)

- **Attempt 1:** 60 PathFinder rounds in 161 s, ending in `RoutingFailed`.
  - Overuse falls from about 1000 nodes to 7 by round 18 (about 105 s).
  - From round 30 on it stays at 2–6 nodes and never clears (about 50 s).
- **Attempt 2,** after one widening and a refine anneal: converges in 10 rounds, 38 s.
- **Search time:**
  - First A* pass (`_StepSearch.forward` with dominance): 135 s.
  - `remaining_cost` (backward Dijkstra setting up the fallback): 63 s.
  - Fallback B&B `forward`: 0.2 s.
  - The first pass refused a step in 2019 of 2089 Steiner steps, so the fallback ran in 2019 of them. It changed the
    path in 30 and never hit its push cap.
- **No skip gate:** skipping the fallback when every refused step's g was at least the found cost saved only 14 of
  2019 runs, so a skip gate is not part of this design.

Profile driver and logs: scratchpad only (not committed); the builder re-measures for the baseline.

## Goals

1. **Fail fast:** a PathFinder attempt that has stopped improving ends early with `RoutingFailed`, so the
   widen/refine loop in `__main__.build` starts sooner.
2. **Faster inner loop:** make the search code (`astar.py`, the cost closure in `pathfinder.py`, `Lattice.edge_ok`)
   faster without changing any result.
3. **Target:** `npu1` builds in 60 s or less on the user's machine.

## Non-goals and anti-goals

- **Non-goals:**
  - No placement or annealer changes.
  - No new routing algorithm.
  - No C or compiled code, and no new dependency (standard library only).
  - No timing/wire-delay work.
- **Anti-goal:** any change to a routed layout from the inner-loop work. Goal 2 must be behaviour-identical: same
  inputs and seed, same PNG, bit for bit. That is what lets us skip re-judging the levels in the game.
- **Anti-goal:** fail-fast giving up on a design that today converges in its first attempt.

## Approaches considered

1. **Router speed only:** fail fast plus a result-preserving inner-loop rewrite. *Chosen (the user, 2026-12-08).*
2. **Congestion-aware placement** so the first attempt usually succeeds. It helps speed and quality but changes
   layouts. Deferred to the layout-quality project.
3. **Router core in C.** Fastest, but it adds a build step and goes against the standard-library-only policy. Ruled
   out unless approach 1 falls short.

## Design

### Fail fast (goal 1)

- **Parameter:** add `RouteParams.patience: int`. `_Negotiation.run` tracks the best score so far (overused
  resources + unrouted nets) and raises `RoutingFailed` when `patience` rounds pass without a new best.
  `max_iters` (60) stays as the hard cap.
- **What it reports:** the overused nodes of the last round, as today.
- **npu1 example:** the best is 7 at round 18 and nothing beats it until round 29, so patience 10 stops after round
  28 instead of 59. Patience 15 reaches the new best of 3 at round 29 and stops after round 44. (An earlier draft said
  39 for patience 10; corrected 2026-12-08.)
- **Choosing the default (builder):** for every level that converges, log the longest run of rounds without a new
  best that came before convergence. Set the default above the largest of these with a margin, so every level that
  converges today still converges in the same round with the same layout.
- **Applies to every attempt,** the refine attempts included.
- **Optional, builder's call if it is cheap:** a `--route-patience` CLI flag.
- **Effect on layouts:** a design that fails attempt 1 today now fails it earlier, with less negotiation history. The
  widen step sees a different overused set, so its later layout may differ. Today only designs that need widening
  can be affected. Any level whose PNG changes because of this must pass `ca_cli` again (the user runs it, or a
  desktop session with `CASYNTH_CA_CLI`).

### Faster inner loop (goal 2)

- **Same results, faster code:** the same algorithms, the same visiting order and the same floating-point
  arithmetic, so ties resolve as they do now.
- **Candidate techniques; the builder picks by measurement:**
  - Index nodes as `i * nj + j` integers.
  - Precompute per-node flags (blocked, tile, reserved net, band) into flat lists or `bytearray`s once per lattice.
  - Keep `occ`/`hist` per resource in flat lists, updated incrementally in `_reroute`.
  - Inline the cost and the `edge_ok` checks into the search loops; hoist attributes into locals.
  - Replace `_on_chain`'s linear parent walk with a cheaper membership test that refuses exactly the same steps.
  - Speed up `remaining_cost` the same way; it stays the same Dijkstra.
- **Float operations:** keep their order (for example, `hist * (1 + pres_fac * occ)` per resource multiplied in the
  same order, then `+ cross_cost`, then `* band`), since a reordering can change ties.
- **Public signatures:** `route_net`, `route_all`, `RoutingFailed` and `Lattice`'s public methods keep their
  signatures, or every caller and test is updated in the same change. `__main__` is the only multi-component importer.

### Verification

- **Baseline, before any change:**
  - Build every example in `examples/` with its level and `tests/fixtures/netlists/` netlist at the default seed.
  - Record a hash of each PNG plus the wall times for routing and for the whole build.
  - Commit the script as a dev tool; the script's location is the builder's call.
- **After goal 2:** every hash is identical, and the unit tests pass.
- **After goal 1:** every level that converged in attempt 1 still has an identical hash. Others are listed, and their
  changed PNGs go to the game.
- **Record:** the new timings in `AGENTS.md`, replacing the "about 220 s" note, and the `TODO.md` "Build time" item.

## Left to the builder

- The order of the two goals (goal 2 first keeps the hash check clean).
- Which inner-loop techniques pay off.
- The patience default, from data.
- Where the baseline script lives.
- Whether `--route-patience` is exposed.

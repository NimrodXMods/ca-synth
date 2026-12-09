# Router Speed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut `npu1`'s build from about 200 s to 60 s or less by making the router's inner loop faster without changing any
result, and by ending a stuck PathFinder attempt early.

**Architecture:**
- **Bench tool:** records PNG hashes and timings for all 19 levels. It gates every step.
- **Reference oracle:** the current `astar.py` and `pathfinder.py` are frozen under `tests/reference/` as an oracle for
  equivalence tests.
- **Inner loop:** the search moves to integer node indices with flag arrays precomputed per lattice.
- **Fail fast:** a `patience` rule in `_Negotiation.run`.

**Tech Stack:** Python 3.10+, standard library only (plus the existing Pillow); `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-08-router-speed-design.md`

## Global Constraints

- **Dependencies:** standard library only, no new dependency, no compiled code.
- **Goal 2 is behaviour-identical:** same inputs and seed, same PNG, bit for bit, for all 19 levels.
- **Fail fast must not change a level that converges in its first attempt today:** same round, same PNG.
- **`max_iters` stays 60** as the hard cap.
- **Target:** `npu1` builds in 60 s or less (wall time, default seed, on the user's machine).
- **Placement:** no changes to placement or the annealer.
- **Public API:** `route_all(lat, params)`, `RoutingFailed`, `RouteParams` and `resources_used` keep working for
  `__main__` and the existing tests.
- **Components:** a component imports only itself and `common/` (`tests/` and `tools/` may import anything).
- **Commits:** every commit message ends with a line `(Commit Message by Claude)`.
- **Branch:** work on branch `router-speed` from `main`, never force-push, and merge only when the user says so.

## Review Focus

1. **Index wraparound:** with `k = i * nj + j`, a step west from `j = 0` or east from `j = nj-1` must not land on the
   neighbouring row. Expected: such steps are refused exactly as `in_bounds` refuses them today. Test in Task 2:
   `test_border_steps_do_not_wrap`.
2. **Tile and pin rules in the flag arrays:** the precomputed arrays must refuse exactly the steps `edge_ok` refuses.
   Those are tile-to-tile steps, leaving a tile except from the net's own pin node, and entering a node reserved for
   another net. Test in Task 2: `test_edge_flags_match_edge_ok` over every edge of the `npu1` fixture lattice for
   several nets.
3. **Ties under equal costs:** integer-valued costs create many equal-f paths, and the new search must break them as
   the old one does. Test in Task 2: `test_matches_reference_on_random_lattices`, with costs drawn from {1, 2, 3, inf}.
4. **Patience with unrouted nets:** the score counts unrouted nets too, so an attempt with 0 overuse but 1 unrouted
   net is not "converged". Test in Task 4: `test_patience_counts_unrouted_nets`.
5. **Lattice rebuilt per attempt:** each widening builds a new `Lattice`, so cached flag arrays must belong to the
   lattice instance and never be shared between instances. Test in Task 2: `test_flags_cached_per_instance`.

---

### Task 1: Bench tool and reference oracle

**Files:**
- Create: `tools/bench_routes.py`
- Create: `tests/reference/__init__.py`, `tests/reference/astar_ref.py`, `tests/reference/pathfinder_ref.py`
- Test: `tests/test_route_reference.py`

**Interfaces:**
- Produces: `python tools/bench_routes.py run --label L [--levels a,b] [--jobs N]`
  - Builds each level and writes `out/bench/L.json`: `{level: {"sha256": str, "exit": int, "wall_s": float,
    "route_lines": [str]}}`.
  - The levels are the 19 names in `tests/test_ca_e2e.py` (`LEVELS + V2_LEVELS`).
  - Each build is `python -m casynth build examples/<n>.v --netlist tests/fixtures/netlists/<n>.json --level <KERNELS>/<n>.lua -o out/bench/L/<n>.png -v`,
    with `CASYNTH_CA_CLI` removed from the child's environment. Exit 0 or 3 is success; anything else is recorded and
    reported.
  - `KERNELS` resolves like `tests/test_e2e.py` (`CASYNTH_CA_REPO`, default `../circuit-artist`).
- Produces: `python tools/bench_routes.py compare A B`
  - Prints one line per level: `same` or `DIFF`, plus both wall times.
  - Prints a total line.
  - Exits 1 if any hash differs.
- Produces: `tests.reference.pathfinder_ref.route_all(lat, params)` and `tests.reference.astar_ref.route_net(...)`
  - Verbatim copies of today's `casynth/route/pathfinder.py` and `astar.py`, with only the imports changed: the
    reference pathfinder imports the reference astar. `Lattice`, `RouteParams` and `RoutedNet` still come from
    `casynth`.
  - A header comment says: frozen oracle, never edit.

- [ ] **Step 1: Copy the two modules into `tests/reference/` and fix their imports**

- [ ] **Step 2: Write the oracle self-test**

  In `tests/test_route_reference.py`, `test_reference_matches_current_router`:
  - For the `halfadder`, `fulladder` and `adder4bit` fixtures, build the lattice the way `__main__.build` does at
    seed 1 (`initial_placement` → `anneal` → `to_placement` → `build_lattice`).
  - Assert that `route_all(lat, RouteParams())` and `pathfinder_ref.route_all(lat, RouteParams())` give equal
    `{net: edges}`.
  - Put the lattice-building helper in the test module as `fixture_lattice(name) -> Lattice`. Task 2 reuses it.

- [ ] **Step 3: Run it**

  Run: `python -m unittest tests.test_route_reference -v`

  Expected: PASS. It passes trivially now; it guards later tasks.

- [ ] **Step 4: Write `tools/bench_routes.py`**

  - Insert the repo root on `sys.path` so it runs as `python tools/bench_routes.py`.
  - Use `subprocess`, `hashlib` and `concurrent.futures` for `--jobs`.
  - Default `--jobs 1`, so timings aren't skewed.

- [ ] **Step 5: Record the baseline**

  Run: `python tools/bench_routes.py run --label base --jobs 4` (used only for hashes), then
  `python tools/bench_routes.py run --label base-t --levels npu1,registerfile,adder4bit` (timing).

  Expected:
  - All 19 levels exit 0 or 3.
  - `out/bench/base.json` exists.
  - `npu1`'s wall time is about 200 s.
  - Note the timings in the task report.

- [ ] **Step 6: Commit**

  ```bash
  git add tools/bench_routes.py tests/reference tests/test_route_reference.py
  git commit -m "Bench tool for route hashes/timings; frozen reference router for equivalence tests"
  ```

  End the commit message with `(Commit Message by Claude)`.

### Task 2: Integer-indexed search with precomputed lattice flags (result-identical)

**Files:**
- Modify: `casynth/route/lattice.py` (add flag arrays)
- Modify: `casynth/route/astar.py` (search over integer indices)
- Modify: `casynth/route/pathfinder.py` (only where needed to call the new search)
- Test: `tests/test_lattice.py`, `tests/test_astar.py`, `tests/test_route_reference.py`

**Interfaces:**
- Consumes: `fixture_lattice(name)` and the reference modules (Task 1).
- Produces: `Lattice.flags() -> LatticeFlags`
  - Computed on first call from `_blocked`, `_tile_nodes`, `_reserved`, `_north_below` and `_south_above`, and cached
    on the instance.
  - `LatticeFlags` is a small class in `lattice.py` with:
    - `ni`, `nj`
    - `blocked: bytearray`
    - `tile: bytearray`
    - `reserved: list[int]` (`-1` = none)
    - `band: bytearray` (0 none, 1 north, 2 south)
  - All arrays are indexed by `k = i * nj + j`.
  - Document that the lattice must not be mutated after its first `flags()` call. `build_lattice` and the test
    `GridLattice` both finish setting it up before routing.
- Produces: `route_net(lat, net, cost, bbox, bend_cost)`
  - Unchanged signature and semantics: `cost(node: Node, resource: str) -> float`, edges returned as tuples of node
    tuples.
  - Internally the search uses integer indices and the flag arrays. It converts to tuples only when calling `cost` and
    when building the returned edges.
  - Keep the cost callable interface in this task.

- [ ] **Step 1: Write the failing tests**

  In `tests/test_lattice.py`:
  - **`test_edge_flags_match_edge_ok`**
    - Covers every ordered neighbour pair (u, v) of `fixture_lattice("npu1")`, built by importing the helper from
      `tests.test_route_reference`, for 5 nets including an IO net.
    - Assert that `astar._step_allowed(flags, ku, kv, net) == lat.edge_ok(u, v, net)`.
    - `_step_allowed(flags, ku, kv, net) -> bool` is the module-level helper the search inlines.
  - **`test_border_steps_do_not_wrap`**
    - Use a 3×4 `GridLattice`.
    - Steps from `(i, 0)` west and from `(i, 3)` east are refused, and so are steps north from i=0 and south from
      i=ni-1.
    - Use the search's neighbour-generation helper `astar._neighbours(flags, k)`, which yields `(d_index, k2)` only for
      in-bounds neighbours.
  - **`test_flags_cached_per_instance`**
    - `lat.flags() is lat.flags()`.
    - Two lattices with different blocked sets give different `blocked` arrays.

  In `tests/test_route_reference.py`:
  - **`test_matches_reference_on_random_lattices`**
    - Use 200 seeded random `GridLattice`s, 4–12 × 4–12, with random blocked nodes and 2–4 terminals.
    - Costs come from a seeded table over {1, 2, 3, `math.inf`} per (node, resource).
    - Use random bboxes, including ones touching the border.
    - Assert that `route_net` equals `astar_ref.route_net` (equal edge sets, or both None).
  - **`test_route_all_matches_reference_on_fixtures`**
    - For `halfadder`, `decoder_2bit`, `adder4bit` and `register4`, assert equal `{net: edges}`, or that both raise
      `RoutingFailed` with equal `overused`.

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_lattice tests.test_route_reference -v`

  Expected: the new lattice tests fail (`flags`/`_step_allowed`/`_neighbours` not defined); the reference tests pass.

- [ ] **Step 3: Implement `Lattice.flags()` and `LatticeFlags`; in `astar.py` add `_neighbours` and `_step_allowed`, then convert the search**

  Convert `_StepSearch.forward`, `remaining_cost` and `_search`'s heuristic to integer indices.
  - **Same order:**
    - Keep DIRECTIONS in the same order.
    - Keep identical heap tuples `(f, h, seq, g, rec)`, with the same values and the same `seq` order.
    - Keep identical float expressions.
    - Sources stay sorted in the same tuple order: sort by `(i, j)`, not by `k`. The two orders agree only because
      `k = i * nj + j` is monotone in `(i, j)`; assert that in a comment.
  - **`_on_chain` replacement:**
    - Keep `reached` semantics.
    - The fallback B&B (`dominance=False`) may use a per-record frozen ancestor set or depth-bounded walk, but it must
      refuse exactly the steps the old code refuses.
  - **Manhattan to the nearest goal:** precompute goal coordinates as two lists; the expression and min order must
    match.

- [ ] **Step 4: Run all tests**

  Run: `python -m unittest discover -s tests -t . -v`

  Expected: all pass, including the existing `test_astar` and `test_pathfinder` suites, unchanged.

- [ ] **Step 5: Check the hashes and timing**

  Run: `python tools/bench_routes.py run --label t2 --jobs 4 && python tools/bench_routes.py compare base t2`

  Expected: 19 × `same`, exit 0. Then time `npu1` alone (`--levels npu1 --label t2-t`) and note it in the report.

- [ ] **Step 6: Commit**

  ```bash
  git add casynth/route tests/test_lattice.py tests/test_route_reference.py
  git commit -m "route: integer-indexed search over precomputed lattice flags (identical results)"
  ```

  End the commit message with `(Commit Message by Claude)`.

### Task 3: Memoised cost per `route_net` call (result-identical)

Ruling (controller, 2026-12-08, after Task 2 measured npu1 at 112.6 s): Task 3 is needed. The first approach is a
per-call cost memo, not inline `CostArrays`.
- The cost of a (node, resource) pair is constant for the whole of one `route_net` call: `_reroute` updates `occ`
  only after `route_net` returns. A memo therefore returns the same floats by construction.
- It keeps the callable API and one search path, and shares lookups across the first pass, `remaining_cost`, the
  fallback and every Steiner step of the net.
- Escalate to inline arrays (the former `CostArrays` design) only if npu1 stays above about 82 s with the memo.
  Report the number first.

**Files:**
- Modify: `casynth/route/astar.py` (and `casynth/route/pathfinder.py` only if needed)
- Test: `tests/test_route_reference.py`, `tests/test_astar.py`

**Interfaces:**
- Consumes: `Lattice.flags()`, `LatticeFlags`, the integer-indexed search from Task 2.
- Produces: `route_net(lat, net, cost, bbox, bend_cost)` keeps its signature and semantics.
  - Internally, every `cost(node, resource)` lookup goes through a lazy memo indexed by (k, resource code), for
    example three flat lists filled with a sentinel. The memo is created per `route_net` call and discarded after it.
  - The docstring states that `cost` must be pure (same value for the same arguments) for the duration of one call.
    Check that no callable in `tests/test_astar.py` or `tests/test_pathfinder.py` violates this.

- [ ] **Step 1: Write the failing tests**
  - **`test_cost_asked_at_most_once_per_call`:** a counting cost callable over `fixture_lattice("adder4bit")`, for
    several nets. Each (node, resource) pair is asked at most once per `route_net` call.
  - **`test_matches_reference_on_many_routed_cases`:** random `GridLattice` cases until at least 1000 are routed by
    `astar_ref.route_net`.
    - Sparser inputs: costs from {0.25, 1, 2, 3}, so some cases are not admissible; at most 10% of nodes blocked.
    - Full, past-the-border and clipped bboxes.
    - Assert that edge sets are equal, or that both are None.
    - This also addresses the Task 2 review's Minor 1: the old random test returned None in 119 of 200 cases.

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_route_reference -v`

  Expected: the at-most-once test FAILS, because today's search asks for the same pair repeatedly; the
  many-cases test passes.

- [ ] **Step 3: Implement the memo in `astar.py`.**

- [ ] **Step 4: Run everything, compare hashes, time npu1**

  Run: `python -m unittest discover -s tests -t . -v`, then
  `python tools/bench_routes.py run --label t3 --jobs 4 && python tools/bench_routes.py compare base t3`, then
  `python tools/bench_routes.py run --label t3-t --levels npu1`

  Expected: all tests pass, 19 × `same`; report npu1's wall time.

- [ ] **Step 5: Commit**

  Message: "route: memoise cost per route_net call (identical results)". End it with `(Commit Message by Claude)`.

### Task 4: Fail fast (patience)

**Files:**
- Modify: `casynth/route/pathfinder.py`, `tools/bench_routes.py`, optionally `casynth/__main__.py`
- Test: `tests/test_pathfinder.py`

**Interfaces:**
- Produces: `RouteParams.patience: int | None`
  - It ends an attempt once `patience` rounds pass without a new best.
  - `None` disables it, giving today's behaviour.
  - The default is set in Step 5 from data.
- Produces: `route_all(lat, params, on_round=None)`
  - `on_round: Callable[[int, int], None] | None` is called after every round with `(round_index, score)`.
  - score = number of overused (node, resource) keys + number of unrouted nets.
- **Rule:**
  - After round r, if `score < best` then `best, best_round = score, r`.
  - Else if `params.patience is not None and r - best_round >= params.patience`, raise `RoutingFailed` with the same
    payload as the max_iters exit.
  - npu1 check (base `instr.log`): attempt 1 scores 7 at round 18, and rounds 19-28 never go below 7, so patience
    10 stops after round 28 and patience 8 after round 26. Patience 15 reaches the new best of 3 at round 29 and
    stops after round 44.

- [ ] **Step 1: Write the failing tests** in `tests/test_pathfinder.py`

  - **`test_patience_stops_a_stuck_attempt`**
    - Use the `test_impossible_demand_raises` lattice with `RouteParams(patience=3, max_iters=60)`.
    - Record rounds via `on_round`.
    - It raises `RoutingFailed` and the last round index is < 59, and `= best_round + 3`.
  - **`test_patience_none_runs_all_rounds`**
    - Same lattice, `patience=None`, `max_iters=12`.
    - 12 rounds recorded, then `RoutingFailed`.
  - **`test_patience_counts_unrouted_nets`**
    - Use the `test_unroutable_net_raises` lattice.
    - Scores passed to `on_round` are ≥ 1 in every round even when no node is overused, and it still raises.
  - **`test_patience_does_not_change_a_converging_route`**
    - Run `corridor_lattice()` with `patience=1` and `patience=None`.
    - The routes are equal.

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_pathfinder -v`

  Expected: the new tests FAIL on the unknown `patience` and `on_round`.

- [ ] **Step 3: Implement** the rule in `_Negotiation.run`, with `patience` defaulting to `None` for now.

- [ ] **Step 4: Measure the stalls**

  Add `--stalls` to `tools/bench_routes.py run`. It runs each level in-process through the same build path with an
  `on_round` hook and records, per routing attempt, whether it converged, its round count and its longest stall.
  - A stall is the number of rounds since the last new best.
  - The longest stall before convergence is the patience the attempt needed.

  Run: `python tools/bench_routes.py run --label stalls --stalls --jobs 4`

  Expected: a table of `level, attempt, converged, rounds, max_stall`.

  Also make `run` keep the build's `canvas:` and `nets:` lines in the JSON (field `layout_lines`). Task 4's report
  then gives npu1's canvas size, crossing count and number of widenings against the base: 152x336 px, 228
  crossings, 1 widening. With an earlier stop, widening sees more overused nodes and may grow the canvas more. That
  is a trade-off for the user, so report it; don't tune it away.

- [ ] **Step 5: Set the default**

  `RouteParams.patience = max(max_stall over converging attempts in all 19 levels) + 5`, but at least 8.
  - Write the measured max and the formula in a comment next to the default.
  - If the result is 30 or more, it saves nothing on npu1. Stop and report to the user with the stall table instead
    of committing a default.

- [ ] **Step 6: Run everything, compare hashes, time npu1**

  Run: `python -m unittest discover -s tests -t . -v`, then
  `python tools/bench_routes.py run --label t4 --jobs 4 && python tools/bench_routes.py compare base t4`, then
  `python tools/bench_routes.py run --label t4-t --levels npu1`

  Expected:
  - Tests pass.
  - Every level whose first attempt converged at base is `same`. A level that needed widening at base may `DIFF`;
    list those in the report.
  - npu1's wall time is 60 s or less. If not, report the number and what remains; don't tune further without the user.

- [ ] **Step 7: Optional `--route-patience N` flag on `build`.** Add it only if it is a few lines. Help text:
  "stop a routing attempt after N rounds without improvement (default: RouteParams.patience)".

- [ ] **Step 8: Commit**

  Message: "route: stop a stuck PathFinder attempt after `patience` rounds without a new best". End it with
  `(Commit Message by Claude)`.

### Task 5: Notes, game check handoff, plan archive

**Files:**
- Modify: `AGENTS.md`, `TODO.md`
- Move: `docs/superpowers/plans/2026-12-08-router-speed.md` → `docs/plans/2026-12-router-speed.md`

- [ ] **Step 1: Update `AGENTS.md`**
  - In the row-placement paragraph, replace "`npu1` ... builds in about 220 s ..." with the measured new times: total,
    plus the attempt-1 fail time.
  - Add one line on `tools/bench_routes.py` (run/compare, and that identical hashes are the check for
    result-preserving router changes) to Commands.

- [ ] **Step 2: Update `TODO.md`**
  - Tick the "Build time" item with the result.
  - If Task 4 listed DIFF levels, add an open item: "re-judge in the game: <levels> (layouts changed by router
    patience)". Use `python -m unittest tests.test_ca_e2e -v` with `CASYNTH_CA_CLI` set in a desktop session.

- [ ] **Step 3: Archive the plan** (copy, then remove the original) and commit everything with a message ending in
  `(Commit Message by Claude)`. Push the branch with `git push -u origin router-speed`; don't merge.

# Routing Robustness and Tighter Tiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** add pin copies (access points drawn only when used), a transactional PathFinder clean-up pass, and tighter
combinational tiles, then compare against `checkpoint-1` and judge all 19 levels in the game.

**Architecture:**
- **Tile model:** tiles gain `copies`, each a copy pixel plus its stub, drawn only when the routing touches the copy.
- **Lattice:** keeps one primary node per terminal and adds a copy map. `route_net` treats a terminal and its copies
  as one group, and the renderer draws the stubs of used copies.
- **Clean-up:** runs inside `_Negotiation.run` on a stall and before failing. It commits only a fully legal result
  and otherwise restores a snapshot.
- **Order:** Tasks 1–3 leave every non-stalling level's PNG identical (checked by hash). Task 4 changes the tiles,
  after the user approves the drawings.

**Tech Stack:** Python 3.10+, standard library + Pillow; `unittest`; `tools/bench_routes.py`; `ca_cli` for the game.

**Spec:** `docs/superpowers/specs/2026-12-08-routing-robustness-design.md`

## Global Constraints

- **Dependencies:** standard library only (plus the existing Pillow). No feedthroughs, no pin-strip room, no
  analytic/overlap placer.
- **Sequential tiles:** do not change `cells/CA_DFF.tile`, `CA_DLATCH.tile` or `CA_RSLATCH.tile`.
- **Tile rules:**
  - Size odd in both dimensions.
  - Primary pins and copies at even coordinates on the tile edge.
  - Other edge wire allowed only for stub pixels at odd coordinates.
- **Clean-up defaults:** `cleanup_after=8`, `cleanup_orders=4`, `cleanup_neighbours=4`, `cleanup_budget=200`
  (`route_net` calls per clean-up). `cleanup_after=None` must reproduce `checkpoint-1` routing bit for bit.
- **Clean-up behaviour:** it never changes `pres_fac` or history, and is deterministic (no randomness; orderings
  derived from sorted net ids).
- **Placer cost estimates** use each pin's primary location.
- **Tile tests:** every subset of copies up to 2^10 subsets per tile. Above that: all-used, none-used, each single
  copy, plus a fixed-seed sample of 256 subsets.
- **Acceptance proposal (reported, not blocking):** total canvas area and total crossings no worse than
  checkpoint-1, and no level's build time more than 20% worse. A mixed result does not stop the work; the user
  decides at merge.
- **Game run:** needs a desktop session. Ask the user before running `ca_cli` (Task 6).
- **Process:**
  - Commit messages end with the line `(Commit Message by Claude)`.
  - Work on branch `routing-robustness` from `main` (`66f2b9d` or later).
  - Never force-push, and do not merge.

## Review Focus

1. **A copy outside the net's search box:** a copy may sit up to a tile's width from its primary, so it can fall
   outside the terminals' bounding box plus margin. The router should still be able to use it. The box covers every
   group node. Test in Task 2: `test_bbox_covers_copies`.
2. **Two copies of one pin used by the same net:** the result must extract as one net with no short to another pin.
   Test in Task 2: `test_feedthrough_extracts_as_one_net`, which renders, extracts and compares nets with the checker.
3. **Stubs under rotation:** stubs must be drawn at the oriented positions in all 8 orientations. Test in Task 2:
   `test_render_copies_all_orientations`.
4. **Clean-up with an unrouted net:** a net with no route is part of the clean-up set, like a net on an overused
   resource. Test in Task 3: `test_cleanup_includes_unrouted_nets`.
5. **A failed clean-up must leave no trace:** `occ`, `hist`, `used`, `edges` and `pres_fac` are exactly as before.
   Test in Task 3: `test_failed_cleanup_restores_state`.

---

### Task 1: Tile model and loader for pin copies

**Files:**
- Modify: `casynth/common/tile.py`, `casynth/cells/library.py`
- Create: `tests/fixtures/tiles/CA_INV.tile` (the spec's worked 7×5 inverter, copied verbatim from the spec,
  including its two `# cell:`/`# pins:` lines)
- Test: `tests/test_tiles.py`

**Interfaces:**
- Produces: `TileCopy(pin: str, x: int, y: int, stub: frozenset[tuple[int, int]])`, a frozen dataclass in
  `tile.py`. `stub` includes the copy pixel itself.
- Produces: `Tile.copies: tuple[TileCopy, ...]`
  - Default `()`, so existing constructions keep working.
  - `Tile.wire` stays the always-drawn pixels.
  - `Tile.oriented(o)` transforms the copies and their stubs too.
- Produces: `Tile.drawn(used: Iterable[TileCopy]) -> frozenset[tuple[int, int]]`. It returns `wire` plus the stubs of
  `used`. Pass copies taken from the same (oriented) tile.
- Produces: `load_tile` parses the notation:
  - Uppercase = primary, lowercase at an even edge coordinate = copy, other lowercase = stub pixel.
  - Each copy's stub is the smallest set of that letter's lowercase pixels that 4-connects the copy to the pin's
    always-drawn wire (BFS).
  - A copy with no such set, or with two different smallest sets, is a `ValueError`.
  - Lines starting with `# ` are headers or comments: keep `# cell:` and `# pins:`, ignore the rest.
- Produces: `Tile.validate()` additionally checks that copies sit at even edge coordinates, and allows edge pixels
  that belong to a stub at an odd coordinate.
- Produces: `tests/test_tiles.py` helper `copy_subsets(tile) -> Iterator[tuple[TileCopy, ...]]`, following the
  Global Constraints rule (sample with `random.Random(0)`). `eval_tile` and `_wired` take an optional
  `used=()` argument.

- [ ] **Step 1: Write the failing tests** in `tests/test_tiles.py`

  - `test_loads_copies`: the fixture inverter has 4 copies at (0,0), (0,4) for A and (6,0), (6,4) for Y.
    - The stub of the (0,0) copy is `{(0,0), (0,1)}`.
    - `tile.wire` is exactly `{(0,2),(1,1),(1,2),(1,3),(3,1),(4,2),(3,3),(6,2)}`.
  - `test_copies_every_subset_every_orientation`: for every subset of copies and every orientation:
    - one NAND;
    - all drawn A access pixels on one net, all drawn Y access pixels on one net, the two nets different;
    - the truth table matches.
  - `test_ambiguous_stub_rejected`: a tile where a copy has two different smallest stub sets raises `ValueError`.
  - `test_unconnected_copy_rejected`: a lowercase copy with no lowercase path to the pin's wire raises `ValueError`.
  - `test_copy_at_odd_coordinate_rejected`: raises `ValueError`.
  - `test_all_tiles_validate` and `test_tile_function_all_orientations` keep passing for `cells/*.tile` (no copies
    there yet).

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_tiles -v`

  Expected: the new tests FAIL (lowercase letters rejected, no `copies`).

- [ ] **Step 3: Implement it** in `tile.py` and `library.py`.

- [ ] **Step 4: Run all tests**

  Run: `python -m unittest discover -s tests -t . -v`

  Expected: all pass.

- [ ] **Step 5: Commit.** End the message with `(Commit Message by Claude)`.

### Task 2: Pin copies in the lattice, router and renderer

**Files:**
- Modify: `casynth/route/lattice.py`, `casynth/route/astar.py`, `casynth/route/pathfinder.py`,
  `casynth/render/render.py`
- Test: `tests/test_route_copies.py` (new), plus the existing route tests

**Interfaces:**
- Consumes: `Tile.copies`, `TileCopy`, `Tile.drawn` (Task 1).
- Produces: `Lattice.copies: dict[Node, tuple[Node, ...]]`
  - Maps a primary pin node to its copy nodes, in sorted order.
  - `build_lattice` fills it, reserves copy nodes for the pin's net and unblocks them, as it does for primaries.
  - `lat.terminals` is unchanged: primaries and level pins only.
- Produces: `route_net(lat, net, cost, bbox, bend_cost)`, same signature.
  - Terminal groups are `(t,) + lat.copies.get(t, ())` for each terminal.
  - The first group's nodes all start as tree nodes.
  - Reaching any node of a group satisfies that group, and all of the group's nodes join the tree as sources.
  - The degree rule is unchanged. `LatticeFlags` includes copy nodes like pins.
- Produces: the per-net search box in `_Negotiation._bbox` spans every node of the net's groups.
- Produces: `render` draws, for each cell, `tile.oriented(o).drawn(used)`. A copy is used if its node is an endpoint
  of an edge of the pin's net.
- Invariant: with no tile copies, routing and rendering are bit-identical to the current code.

- [ ] **Step 1: Write the failing tests** in `tests/test_route_copies.py`

  Use `load_tile("tests/fixtures/tiles/CA_INV.tile")` in a hand-built placement with a level whose ports make the
  intended terminals obvious.
  - `test_route_uses_nearer_copy`: an input net arriving from the north connects to the inverter's north copy of A,
    and the primary A is not on the routed path.
  - `test_feedthrough_extracts_as_one_net`:
    - Setup: two inverters whose A inputs are on one net, placed so the cheapest tree enters one inverter's A copy
      and leaves from another of its A copies.
    - Assert: `checker.check` on the rendered PNG passes, with the netlist matching.
  - `test_bbox_covers_copies`: `_Negotiation(lat, RouteParams())._bbox(net)` contains every copy node of the net.
  - `test_unused_copies_not_drawn`: the rendered bitmap has no wire at an unused copy's stub pixels.
  - `test_render_copies_all_orientations`: for o in 0..7, a single-inverter design renders and passes `checker.check`.
  - `test_no_copies_is_bit_identical`: `route_all` equals `pathfinder_ref.route_all` on `fixture_lattice("adder4bit")`.
    This already exists as `test_route_all_matches_reference_on_fixtures`; keep it passing.

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_route_copies -v`

  Expected: FAIL (no `Lattice.copies`).

- [ ] **Step 3: Implement it** in lattice, astar, pathfinder and render.

- [ ] **Step 4: Run all tests and check the hashes**

  Run: `python -m unittest discover -s tests -t . -v`, then
  `python tools/bench_routes.py run --label rr-t2 --jobs 4 && python tools/bench_routes.py compare base rr-t2`

  `base` is the checkpoint-1 baseline in `out/bench/base.json`. If it is missing in this checkout, record it first at
  the branch's base commit.

  Expected: tests pass; 19 × `same`.

- [ ] **Step 5: Commit.** End the message with `(Commit Message by Claude)`.

### Task 3: Clean-up pass

**Files:**
- Modify: `casynth/route/pathfinder.py`, `casynth/__main__.py` (the `-v` line)
- Test: `tests/test_cleanup.py` (new), `tests/test_route_reference.py`

**Interfaces:**
- Consumes: `route_net` (Task 2).
- Produces: `RouteParams.cleanup_after: int | None = 8`, `cleanup_orders: int = 4`, `cleanup_neighbours: int = 4`,
  `cleanup_budget: int = 200`.
- Produces: `route_all(lat, params, on_round=None, on_cleanup=None)`
  - `on_cleanup: Callable[[int, bool, int, float], None]` is called after each clean-up attempt with
    `(round, succeeded, reroutes, seconds)`.
  - `__main__.build` with `-v` prints `route: clean-up at round R fixed it in N reroute(s), S s` for a successful
    attempt.
- **When it runs:** when the stall count first reaches `cleanup_after`, at each further multiple, and once after the
  last round before `RoutingFailed`. The stall count is rounds since the last new best score, the same as
  `patience`.
- **Algorithm:** spec section 1, Steps A–C.
  - **Hard cost:** `math.inf` for a (node, resource) another net holds. The straight pass over the other resource
    keeps `cross_cost`.
  - **Blockers of a failed net:** nets holding a resource on that net's route under the normal negotiated cost.
  - **Neighbourhood:** the `cleanup_neighbours` nets with the most routed nodes inside the bounding box of the
    overused nodes, grown by `bbox_margin`; ties broken by net id.
- `cleanup_after=None` gives today's behaviour. The reference-equivalence tests pass it explicitly.

- [ ] **Step 1: Write the failing tests** in `tests/test_cleanup.py`

  - `test_cleanup_resolves_stuck_state`: on a hand-built lattice where negotiation oscillates, run
    `route_all(lat, RouteParams(max_iters=20, cleanup_after=3))` with a recording `on_cleanup`. The result is legal
    (no shared resource) and `on_cleanup` saw a success.
  - `test_failed_cleanup_restores_state`: on an impossible-demand lattice (the existing `_impossible_lattice` in
    `tests/test_pathfinder.py`), snapshot `occ`, `hist`, `used`, `edges` and `pres_fac` just before a clean-up. They
    are equal right after a failed one. Call the clean-up method directly; name it `_Negotiation._cleanup() -> bool`.
  - `test_cleanup_includes_unrouted_nets`: on the `test_unroutable_net_raises` lattice, the clean-up set contains
    the unrouted net (assert through a small seam: `_Negotiation._cleanup_set() -> list[int]`).
  - `test_cleanup_none_matches_reference`: with `cleanup_after=None`, `route_all` equals the reference on the
    fixture lattices (adapt `test_route_all_matches_reference_on_fixtures` to pass it).
  - `test_cleanup_deterministic`: two runs with the same input give equal routes.

- [ ] **Step 2: Run them**

  Run: `python -m unittest tests.test_cleanup -v`

  Expected: FAIL (unknown `cleanup_after`).

- [ ] **Step 3: Implement it** in `pathfinder.py`, and the `-v` line in `__main__.py`.

- [ ] **Step 4: Run all tests, compare hashes and time the stalling levels**

  Run: `python -m unittest discover -s tests -t . -v`, then
  `python tools/bench_routes.py run --label rr-t3 --jobs 4 && python tools/bench_routes.py compare base rr-t3`

  Expected: tests pass. Every level is `same` except levels whose routing stalls for 8 or more rounds; at base that
  is npu1 and adder4bit.
  - List the DIFF levels.
  - Report npu1's and adder4bit's wall time and route lines (expected: npu1 needs no widening).

- [ ] **Step 5: Commit.** End the message with `(Commit Message by Claude)`.

### Task 4: Redraw the combinational tiles (planned stop for the user's review)

**Files:**
- Modify: `cells/CA_INV.tile`, `CA_NAND2.tile`, `CA_AND2.tile`, `CA_BUF.tile`, `CA_OR2.tile`, `CA_NOR2.tile`,
  `CA_XOR2.tile`, `CA_XNOR2.tile`, `CA_MUX2.tile`, `CA_TIE0.tile`, `CA_TIE1.tile`
- Create: `cells/variants/` with a tight version of any tile whose copies needed a larger size (same file names)
- Create: `docs/tiles-review.md`: each tile old vs new as text grids, with size and copy positions
- Test: `tests/test_tiles.py`

**Interfaces:**
- Consumes: the tile notation (Task 1).
- Produces: `cells/*.tile` with the redrawn tiles. INV is exactly the spec's worked example.
- Produces: `python -m casynth build ... --cells DIR`, which loads tiles from DIR (default `cells/`) through
  `load_library(dir)`. Task 5 uses it to compare variants.

- [ ] **Step 1: Draw each tile**
  - As small as the rules allow, with copies wherever they fit without growing the tile: inputs on the west side and
    the north/south corners or edges, outputs on the east side and corners.
  - NAND2's inputs need a jog to even coordinates.
  - The function and NAND count per cell are unchanged (`CELL_TYPES`).

- [ ] **Step 2: Run the tile tests**

  Run: `python -m unittest tests.test_tiles -v`

  Expected: all pass, every subset and every orientation; sampled tiles are named in the report.

- [ ] **Step 3: Add `--cells`** to `build` (and `check` if it loads tiles), with a test in `tests/test_e2e.py` that
  builds halfadder with `--cells` pointing at `cells/`.

- [ ] **Step 4: Write `docs/tiles-review.md`** and commit, ending the message with `(Commit Message by Claude)`.

- [ ] **Step 5: STOP.** Report to the controller, who presents `docs/tiles-review.md` to the user. Continue with Task
  5 only after the user approves the drawings; apply any changes they ask for first.

### Task 5: Bench comparison against checkpoint-1

**Files:**
- Modify: `tools/bench_routes.py`
- Create: `docs/reports/2026-12-routing-robustness.md` (the comparison)

**Interfaces:**
- Produces: `bench_routes.py run`
  - `--seeds 1,2,3`: one build per level and seed; JSON keys `"<level>@<seed>"`.
  - `--repo PATH`: build with `cwd=PATH`, to run checkpoint-1 from a temporary `git worktree add <tmp> checkpoint-1`.
  - `--cells DIR`: passed through to `build`.
  - Records per build: `canvas_px` (w*h from the `canvas:` line), `crossings` (from the `nets:` line), `wire_px`
    (non-black pixels of the output PNG), widenings (`after N widening(s)`), `wall_s`.
- Produces: `bench_routes.py report A B`, which writes a markdown table per level and seed, plus totals and a verdict
  line against the acceptance proposal.

- [ ] **Step 1: Write a failing test** in `tests/test_bench.py` (new):
  - `test_parse_build_output` on a captured `-v` output string, giving canvas, crossings and widenings.
  - `test_report_totals` on two small hand-made JSON dicts.

- [ ] **Step 2: Run it**

  Run: `python -m unittest tests.test_bench -v`

  Expected: FAIL.

- [ ] **Step 3: Implement it.**

- [ ] **Step 4: Run the comparison**
  - checkpoint-1 from a temporary worktree: `--repo <tmp> --seeds 1,2,3 --label cp1`.
  - The branch: `--seeds 1,2,3 --label rr`.
  - One more run per variant directory, if `cells/variants/` exists.
  - `report cp1 rr > docs/reports/2026-12-routing-robustness.md`.
  - Remove the temporary worktree afterwards.

  Expected: a report with totals and the verdict; regressions listed per level.

- [ ] **Step 5: Choose the variants**
  - For each tile with a variant, keep the version with the better totals. Ties go to the with-copies version.
  - Record the choice in the report and move the losing file to `cells/variants/` if it is not already there.

- [ ] **Step 6: Commit** the tool, the test and the report, ending the message with `(Commit Message by Claude)`.

### Task 6: Game run, notes, archive

**Files:**
- Modify: `AGENTS.md`, `TODO.md`
- Move: this plan → `docs/plans/2026-12-routing-robustness.md`

- [ ] **Step 1: Ask the user before running the game.** With approval, run, with `CASYNTH_CA_CLI` set to the
  `ca_cli` path in `AGENTS.md`:
  `python -m unittest tests.test_ca_e2e tests.test_ca_cells_e2e -v`

  Expected: every level PASS. On a FAIL, apply the rebuild cap in `AGENTS.md` and report.

- [ ] **Step 2: Update the notes**
  - **`AGENTS.md`:**
    - The tile notation (pin copies, stubs, the edge rule for stubs).
    - The clean-up pass and its defaults.
    - The `--cells` flag and the new bench options.
    - npu1 timing.
  - **`TODO.md`:**
    - Tick the items for the clean-up pass and the tiles.
    - Keep feedthroughs and pin-strip room as deferred.
    - Add any regression the report lists.

- [ ] **Step 3: Archive the plan** (copy, then remove the original). Commit, ending the message with
  `(Commit Message by Claude)`, and push with `git push -u origin routing-robustness`; do not merge.

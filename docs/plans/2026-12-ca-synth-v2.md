# ca-synth v2 (row placement, sequential cells) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace v1's square site grid with per-cell rectangles in rows, add flip-flop/latch cells, and build the
game's 9 memory-chapter levels from Verilog (ending with `npu1`), each judged PASS by the real game via `ca_cli`.

**Architecture:** Placement becomes a `RowPlan` (ordered cells per row, packed to pixel positions) with its own
initial placement, annealer and widening, behind the unchanged `Placement`/`PlacedCell` interface to routing and
rendering. Sequential behaviour lives only inside three new tiles; yosys maps flip-flops/latches onto them, a Python
pass recognises RS latches, and every CA cell is instantiable by name. Designs with state skip ca-synth's functional
check and are judged by `ca_cli` at the end of `build`.

**Tech Stack:** Python 3.10+ (stdlib + Pillow), yosys/ABC (OSS CAD Suite), `ca_cli` from the user's CA fork.

**Spec:** `docs/superpowers/specs/2026-12-08-ca-synth-v2-design.md` (read it first; §3 has the facts with sources).

## Global Constraints

- Repo `R:\gitrepos\ca-synth`. Work on branch `v2` (from `main`); commit after each task, messages ending with the
  line `(Commit Message by Claude)`; the controller pushes `v2` to origin after each reviewed task. Never touch
  `R:\gitrepos\circuit-artist` (read-only rules reference) or the fork worktree `R:\gitrepos\circuit-artist-cli`.
- Python stdlib + Pillow only; a component imports only itself and `casynth/common/`; `casynth/__main__.py` is the only
  module importing several components. Printed text ASCII only (cp1252 console).
- PNGs: RGBA, alpha 255. Level pins on the left edge (x=0); inputs fan in from the north, outputs leave to the south.
- Real game: `CASYNTH_CA_CLI=R:/gitrepos/circuit-artist-cli/build/ca_cli.exe` (desktop session available). Contract:
  exit code 0 PASS · 1 FAIL · 2 CIRCUIT_ERROR · 3 LUA_ERROR · 4 TIMEOUT · 5 ABORTED · 64 usage, plus the matching last
  stdout line `RESULT: ...`; use `casynth.cagame.run_ca_cli` (it infers `--root` under `default_mod`).
- yosys: `CASYNTH_YOSYS=R:/oss-cad-suite/bin/yosys.exe` (synth.run adds bin/lib to PATH). Tests needing yosys or the
  game skip cleanly when unavailable; the full suite stays green without them:
  `python -m unittest discover -s tests -t . -v`.
- `build` exit codes (spec §5.4): 0 PASS (game PASS for designs with state; Python check for combinational) · 1 bad
  input / DRC or check failure / game FAIL, CIRCUIT_ERROR or LUA_ERROR · 2 routing failed · **3 unverified** (design
  with state, PNG written, `CASYNTH_CA_CLI` not set).
- Logic depth runs left to right, as in v1 (spec §5.3 as corrected 2026-12-08).
- Stop and report to the controller (who brings it to the user) for: a timing race that would need delay hacks,
  `CIRCUIT_ERROR TOOSLOW`, a reference tile whose latch core misbehaves, or a v1 level that cannot be made to pass
  again. A plain functional FAIL of an example design is ordinary work: fix the Verilog and re-run.
- No space optimisation beyond per-cell rectangles (no area term other than the row-balance term; no multi-layer).

## Review Focus

1. One cell far wider than the rest (a flip-flop among small gates) → rows stay balanced and the canvas is not one
   long row (Task 3 test `test_wide_cell_rows_balanced`).
2. Netlists with no cells or one cell (shift levels have bare nets; cell-level tests have one cell) → placement,
   packing and widening work (Task 2 tests `test_empty_netlist`, `test_single_cell`).
3. A latch whose enable/data cone has three or more leaf signals, or whose cone cells also feed other logic → the
   RS matcher leaves it alone (Task 5 tests `test_rs_no_match_three_signals`, `test_rs_keeps_shared_logic`).
4. `build` of a design with state given only `--ports` (no level script) → clear error up front, exit 1, no synthesis
   (Task 6 test `test_sequential_needs_level`).
5. Don't-care per bit (`1022` on a 4-bit port) and a `2` in an input column → per-bit masking works; an input `2` is a
   clear parse error (Task 1 tests).

---

### Task 1: Parser don't-care, width-0 ports, iterative depth DFS

**Files:**
- Modify: `casynth/portspec/parse.py`, `casynth/common/ports.py` (PortSpec), `casynth/checker/evaluate.py` and/or
  `casynth/checker/check.py` (masked compare), `casynth/place/initial.py` (`_depths`)
- Test: `tests/test_portspec.py`, `tests/test_check.py`, `tests/test_place.py` (existing files; add cases)

**Interfaces:**
- Produces: `PortSpec.masks: list[dict[str, int]]` — parallel to `cases`, port -> don't-care bit mask (bit set =
  don't care); empty dicts when none. `cases` hold the value with don't-care bits as 0.
- `_depths(nl) -> dict[str, int]` iterative (no recursion), same results as v1 on all fixtures.

- [ ] **Step 1: Write failing tests:**
  - `test_dont_care_output`: `test 1 0 1 2` on ports CLK,D,E (in) Q (out) → case Q=0, mask Q=1.
  - `test_dont_care_per_bit`: a 4-bit output token `1022` → value `0b1000`, mask `0b0011`; `2222` → mask `0b1111`.
  - `test_dont_care_input_rejected`: a `2` in an input column → `PortSpecError` naming the port.
  - `test_width_zero_rejected`: `conn out 0 A` → `PortSpecError`.
  - `test_v2_levels_parse`: `load_level` succeeds on all 9 memory-chapter levels (under `CASYNTH_CA_REPO`, default
    `../circuit-artist`; skip if absent), with the port lists of spec §3 for `npu1` and `registerfile`.
  - `test_check_ignores_dont_care`: a circuit whose output differs from the case only in masked bits passes.
  - `test_depths_iterative_deep_chain`: a 3000-inverter chain netlist gets depths 0..2999 without RecursionError.
- [ ] **Step 2:** `python -m unittest tests.test_portspec tests.test_check tests.test_place -v` → new tests FAIL.
- [ ] **Step 3: Implement** the parser change (token chars `0`/`1`/`2`, MSB first as today), the masked comparison in the
  checker, and the iterative DFS.
- [ ] **Step 4:** Full suite → OK.
- [ ] **Step 5:** Commit (`v2: parser don't-care and width checks; iterative depth DFS`).

### Task 2: Row model, initial row placement, packing to pixels

**Files:**
- Create: `casynth/place/rows.py`
- Modify: `casynth/place/initial.py`, `casynth/place/__init__.py`
- Test: `tests/test_rows.py`

**Interfaces:**
- Produces (in `casynth/place/rows.py`, exported from `casynth.place`):
  ```python
  @dataclass
  class RowPlan:
      rows: list[list[tuple[str, int]]]   # per row, left to right: (cell name, orientation 0..7)
      row_gap: list[int]                  # px below each row, even, >= gutter_px (widen grows these)
      cell_gap: dict[str, int]            # extra px after a cell in its row, even, default 0 (widen grows these)
  ```
  `cell_sizes(nl, tiles) -> dict[str, tuple[int, int]]` (tile w, h in orientation 0) and
  `pack(plan, nl, tiles, params) -> tuple[dict[str, tuple[int, int, int]], int, int]` returning cell -> (x, y, o)
  top-left pixels (even) plus content right edge and bottom edge. Row r's y = `margin_top_px` + sum over rows above
  of (row height + row_gap); a row's height = tallest oriented tile in it (0 for an empty row); x starts at
  `PIN_STRIP + gutter_px` and advances by (oriented width + gutter_px + cell_gap[cell]). Odd tile sizes are rounded
  up to even pitch.
- `initial_placement(nl, tiles, spec, params) -> RowPlan` (replaces the grid version): v1's depth columns and
  within-depth order decide (row, x-order): cell at v1 (column c, row r) goes to row r, rows ordered by c; then rows
  longer than the target width are split/rebalanced so no row exceeds `target_width(nl, tiles, params)` by more than
  one cell; orientation 0.
- `target_width(nl, tiles, params) -> int`: sqrt-of-total-area heuristic so the canvas is roughly square (builder's
  formula; document it in the docstring).
- `to_placement(nl, tiles, spec, plan, params) -> Placement` (new signature; same output rules as v1: width = max
  content right, pins/`x0`) + `gutter_px`; height = bottom + `margin_bottom_px`, at least covering every level pin).
- `SiteGrid`, `Assignment` and `place/grid.py` are removed in Task 3 (annealer/widen still use them until then);
  keep both models side by side only within this task's branch state.

- [ ] **Step 1: Write failing tests** (`tests/test_rows.py`, tiles from `load_library()`, fixture netlists):
  - `test_pack_positions`: rows `[[("a",0),("b",0)],[("c",0)]]` with known tile sizes → exact (x, y) per cell,
    gutter 8, cell_gap and row_gap honoured, all coordinates even.
  - `test_pack_orientation_swaps_size`: an orientation that rotates 90° uses (h, w).
  - `test_initial_covers_all_cells_once` on every fixture netlist; `test_initial_depth_left_to_right`: within a
    row, depth is non-decreasing left to right.
  - `test_empty_netlist` and `test_single_cell`: plans and placements valid; canvas covers every level pin.
  - `test_to_placement_no_overlap`: no two oriented tile rectangles (plus gutter) overlap, for every fixture.
- [ ] **Step 2:** Run `python -m unittest tests.test_rows -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run → PASS; full suite still OK (build still uses the grid path).
- [ ] **Step 5:** Commit (`v2: row placement model, initial rows and packing`).

### Task 3: Row annealer and widening; switch `build`; v1 regression in the game

**Files:**
- Modify: `casynth/place/anneal.py`, `casynth/place/widen.py`, `casynth/place/__init__.py`, `casynth/__main__.py`
- Delete: `casynth/place/grid.py` (and `SiteGrid`/`Assignment` uses)
- Test: `tests/test_place.py` (adapt the existing grid/widen tests to rows), `tests/test_e2e.py`

**Interfaces:**
- Consumes: Task 2's `RowPlan`, `pack`, `initial_placement`, `target_width`, `to_placement`.
- Produces: `anneal(nl, tiles, spec, plan, params, t_start=None) -> RowPlan`;
  `placement_cost(nl, tiles, spec, plan, params) -> float`;
  `widen(plan: RowPlan, pl: Placement, overused: list[Node], nl, tiles, params) -> RowPlan` (adds 4 px to `cell_gap`
  of the cell left of each overused node in its row and/or to `row_gap` of the row above it — targeting is the
  builder's call; every overused node must gain space near it);
  `PlaceParams.w_balance: float` (row-balance weight).
- Cost = v1 terms (HPWL + RUDY congestion + crossing proxy) on packed positions + `w_balance` × max(0, longest row
  − target width). Moves: swap two cells (same or different rows), move one cell to another row/position, change
  orientation (8). Incremental evaluation may recompute every net touching a changed row.
- `build` in `__main__.py` uses `initial_placement → anneal → (to_placement → route → widen → anneal refine)*`
  exactly as today, with the RowPlan; verbose line `place: N row(s), widths ...`.

- [ ] **Step 1: Write failing tests:**
  - `test_anneal_reduces_cost` on adder4bit (strict decrease from the initial plan; TODO item).
  - `test_anneal_deterministic`: same seed → identical plan.
  - `test_moves_undo_restore`: random move + undo returns the exact plan and cost.
  - `test_wide_cell_rows_balanced`: a netlist with one tile 4× wider than the others → longest row ≤ target width +
    widest tile.
  - `test_widen_adds_space_near_overused`: after widen, every overused node is within one tile of a grown gap.
  - `test_build_all_v1_fixtures`: e2e build of all 10 v1 fixture netlists → exit 0, Python check PASS (existing e2e
    tests adapted).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement**; remove the grid code.
- [ ] **Step 4:** Full suite → OK. Then the game check: `CASYNTH_CA_CLI=... python -m unittest tests.test_ca_e2e -v`
  → all 11 PASS. Record a table of canvas sizes v1 (old grid: from `git stash`/main build) vs rows for the 10 levels +
  gates_extra in the report. A level that can't route or pass → see Global Constraints (stop).
- [ ] **Step 5:** Commit (`v2: row annealer and widening; build uses row placement`).

### Task 4: Sequential cell types and tiles, tested in the game

**Files:**
- Create: `cells/CA_DFF.tile`, `cells/CA_DLATCH.tile`, `cells/CA_RSLATCH.tile`
- Create: `tests/ca_levels/cell_dff.lua`, `tests/ca_levels/cell_dlatch.lua`, `tests/ca_levels/cell_rslatch.lua`
- Modify: `casynth/common/celltypes.py`, `casynth/common/netlist.py` (evaluate refuses sequential cells)
- Test: `tests/test_tiles.py` (tile validity), `tests/test_ca_cells_e2e.py` (game, gated on `CASYNTH_CA_CLI`)

**Interfaces:**
- Produces: `CellType.sequential: bool = False` (new field, default keeps v1 entries unchanged); new entries
  `CA_DFF` inputs `("D", "C")` outputs `("Q",)`, `CA_DLATCH` inputs `("D", "E")` outputs `("Q",)`, `CA_RSLATCH`
  inputs `("S", "R")` outputs `("Q",)`, all `sequential=True`, `nands` = NAND count of the tile, `func` raising
  `ValueError("sequential cell")`. `common.netlist.evaluate` raises the same for netlists with sequential cells.
- Tiles: copied from `docs/research/seq-cells-ref.png`, first row of designs (single-layer; the second row uses layer 2: RS latch, D latch with
  CLK as enable, D flip-flop), pins brought to the border in v1 style (inputs west, output east; pin letters as above),
  cropped to bbox + 1 px margin like `cells/CA_MUX2.tile`. Keep the drawn NAND core exactly; only the pin wiring to
  the border may be added.

- [ ] **Step 1: Write failing tests:**
  - `tests/test_tiles.py::test_seq_tiles_valid`: the three tiles load, validate in all 8 orientations, pins match
    `CELL_TYPES`, NAND count from pixel extraction equals `nands`.
  - `tests/test_ca_cells_e2e.py::test_cell_in_game` (skip without `CASYNTH_CA_CLI`): for each sequential cell and each
    orientation 0..7, build a one-cell design (Placement with that orientation, routed with `build_lattice` +
    `route_all`, rendered, saved RGBA) against its `tests/ca_levels/cell_*.lua` (comb_level format: ports in the
    cell's pin order; tests: DFF captures D on CLK 0→1 only and holds otherwise; D latch transparent while E=1, holds
    while E=0; RS latch set/reset/hold, never S=R=1; first row's output `2`) → `run_ca_cli(...).verdict == "PASS"`
    (24 runs). Pass `root=<CA clone>/assets/default_mod` for these scripts.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement** cell types and tiles.
- [ ] **Step 4:** Run unit + game tests → PASS. A tile whose core fails in the game → stop (Global Constraints).
- [ ] **Step 5:** Commit (`v2: D flip-flop, D latch and RS latch tiles, verified in the game in all orientations`).

### Task 5: Synthesis — sequential mapping, technology primitives, RS-latch recognition

**Files:**
- Create: `casynth/synth/ca_seq_map.v` (techmap: `$_DFF_P_` → `CA_DFF`, `$_DLATCH_P_` → `CA_DLATCH`),
  `casynth/synth/ca_cells_lib.v` (blackbox modules for every CA cell, pin names as in `CELL_TYPES`),
  `casynth/synth/rsmatch.py`
- Modify: `casynth/synth/synth.ys.tmpl`, `casynth/synth/run.py`, `casynth/synth/read_json.py`
- Test: `tests/test_synth.py` (yosys-gated), `tests/test_rsmatch.py` (pure, netlist fixtures built in the test)

**Interfaces:**
- Consumes: Task 4's `CELL_TYPES` entries.
- Produces: `synthesize(verilog, out_json, top="top", nand_only=False)` unchanged signature; script becomes
  `read_verilog -lib <ca_cells_lib.v>; read_verilog <design>; hierarchy -check -top; synth -flatten -top;
  dfflegalize -cell $_DFF_P_ x -cell $_DLATCH_P_ x; techmap -map <ca_seq_map.v>; abc -genlib <genlib>; opt_clean;
  write_json` (builder adjusts flags so instantiated CA cells and mapped sequential cells pass `abc` untouched).
  Unsupported sequential cells (anything `dfflegalize` can't reach: async set/reset, ...) → `SynthError` naming the
  cell type. `read_yosys_json` accepts every `CELL_TYPES` key as a cell type (instantiated or mapped).
- `recognize_rs_latches(nl: Netlist, max_cone: int = 8) -> Netlist` in `casynth/synth/rsmatch.py`: for each
  `CA_DLATCH`, collect the combinational cones of its `E` and `D` nets (stop at circuit inputs, sequential outputs,
  or `max_cone` cells); if together they depend on exactly two nets a, b and, as truth tables over (a, b): E = a|b
  (rows ab=10, 01 enabled, 00 disabled; 11 ignored) and D=1 when only a, D=0 when only b → replace with
  `CA_RSLATCH(S=a, R=b, Q=latch Q)` and delete cone cells whose outputs have no other readers. Also try (a, b)
  swapped. Called by `__main__` after reading the netlist (synthesised or `--netlist`).

- [ ] **Step 1: Write failing tests:**
  - `test_rs_match_basic`: DLATCH with E=OR(s,r), D=s → one `CA_RSLATCH(S=s,R=r)`, cone removed.
  - `test_rs_match_nor_inverted_form`: E via NOR + INV, D = AND(s, INV r) → matched.
  - `test_rs_no_match_three_signals` and `test_rs_keeps_shared_logic` (Review Focus 3).
  - `test_rs_no_match_dlatch`: a true D latch (E, D independent inputs) untouched.
  - yosys-gated: `test_synth_dff` (`always @(posedge clk) if (rst) q<=0; else if (e) q<=d;` → one `CA_DFF`, logic in
    front), `test_synth_dlatch`, `test_synth_rs_inferred` (`always @* if (S) Q=1; else if (R) Q=0;` → after
    `recognize_rs_latches`, exactly one `CA_RSLATCH` and no other cells), `test_synth_primitive_instance`
    (`CA_RSLATCH u(.S(s),.R(r),.Q(q));` → passes through), `test_synth_async_reset_rejected` → `SynthError`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run (with `CASYNTH_YOSYS` set) → PASS; full suite OK; v1 fixtures re-synthesise unchanged
  (existing synth tests).
- [ ] **Step 5:** Commit (`v2: sequential mapping, CA primitives, RS-latch recognition`).

### Task 6: Checker skip for state; `build` judged by the game

**Files:**
- Modify: `casynth/checker/check.py`, `casynth/__main__.py`
- Test: `tests/test_check.py`, `tests/test_e2e.py`, `tests/test_cagame.py`

**Interfaces:**
- Consumes: `CellType.sequential` (Task 4), `run_ca_cli`/`find_ca_cli` (existing), `recognize_rs_latches` (Task 5).
- Produces: `check(bmp, spec, netlist=None, ..., functional: bool = True) -> Report`; with `functional=False`
  extraction + DRC run, vector evaluation is skipped and the report line reads
  `functional: not checked (sequential design; judged by the game)`. `__main__` passes `functional=False` when the
  netlist has a sequential cell; `check --ca` without `--netlist` passes `functional=False` when extraction finds a
  loop.
- `build` for a design with a sequential cell: requires `--level` (else `error: a design with state needs --level
  (the game judges it)`, exit 1, before synthesis when `--netlist` is given, right after synthesis otherwise); after
  the Python check passes, runs `run_ca_cli(png, level)` and prints `CA: <result line>` (and the `CA| ` detail lines on
  failure, as `check --ca` does); exit per Global Constraints, 3 when `CASYNTH_CA_CLI` is unset
  (`UNVERIFIED: set CASYNTH_CA_CLI to judge this design in the game`). New flag `build --ca` runs the game check for
  combinational designs too.

- [ ] **Step 1: Write failing tests** (fake CLI via `[sys.executable, fake.py]` as in `tests/test_cagame.py`, a
  one-DFF fixture netlist `tests/fixtures/netlists/cell_dff.json`):
  - `test_sequential_skips_functional`; `test_sequential_needs_level` (Review Focus 4);
  - `test_build_sequential_unverified_exit3` (env unset); `test_build_sequential_game_pass_exit0`;
    `test_build_sequential_game_fail_exit1` (fake CLI prints `RESULT: FAIL ticks=5`, exit 1);
  - `test_build_ca_flag_combinational`: `--ca` on halfadder runs the (fake) game.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Full suite OK; with the real `CASYNTH_CA_CLI`, build
  `cell_dff.json` against `tests/ca_levels/cell_dff.lua` → exit 0.
- [ ] **Step 5:** Commit (`v2: designs with state are judged by the game`).

### Task 7: v2 levels, part 1 — `latch_door`, `dlatch`, `dflipflop_with_enable`, `dff_w_r`, `register4`

**Files:**
- Create: `examples/<level>.v` (module `top`, ports in the level's declaration order, names as in the level),
  `tests/fixtures/netlists/<level>.json` (raw yosys JSON as in v1; `recognize_rs_latches` runs at build time)
- Modify: `tests/test_ca_e2e.py` (add these 5), `tests/test_synth.py` (fixture regeneration check, yosys-gated)

**Interfaces:**
- Consumes: everything above. Level scripts: `<CA clone>/assets/default_mod/levels/kernels/<level>.lua`.
- `latch_door` in plain Verilog (inferred RS latch); `dlatch` with `always @*` latch; the three clocked levels with
  `always @(posedge CLK)`; `dff_w_r` reset is synchronous with priority over enable (spec §3).

- [ ] **Step 1:** Write the 5 designs and fixtures; extend `test_ca_e2e.py` with them (`PASS` expected).
- [ ] **Step 2:** Run the game e2e → FAIL until built correctly (new tests).
- [ ] **Step 3:** Iterate on the Verilog until all 5 PASS in the game (stop conditions per Global Constraints).
- [ ] **Step 4:** Full suite OK (game tests skip without the env var); record canvas size, cells and crossings of
  each PNG in the report.
- [ ] **Step 5:** Commit (`v2: latch and flip-flop levels`).

### Task 8: v2 levels, part 2 — `registerfile`, `combo_detector`, `photo`, `npu1`; docs

**Files:**
- Create: `examples/<level>.v`, `tests/fixtures/netlists/<level>.json` for the 4 levels
- Modify: `tests/test_ca_e2e.py` (all 19 levels), `AGENTS.md`, `README.md`, `TODO.md`

**Interfaces:**
- Consumes: as Task 7. `npu1` behaviour from `npu1.lua` (`runInstruction`: NOP; LOAD reg1 ← data; MOV reg1 ← reg2;
  NAND R0 ← ~(R0 & R1); `y` = R3 per the user's solution notes; rst/clk handling as the level's generated rows show)
  and the user's solution description (spec §1). `registerfile`, `combo_detector`, `photo`: read their level scripts.

- [ ] **Step 1:** Write the 4 designs (smallest first, `npu1` last) and fixtures; add to `test_ca_e2e.py`.
- [ ] **Step 2–3:** Iterate until all PASS in the game (stop conditions per Global Constraints — `TOOSLOW` on `npu1`
  is an explicit stop).
- [ ] **Step 4:** Full suite OK; game e2e: all 19 levels PASS. Write `out/<level>.png` for the 9 v2 levels for the
  user's manual acceptance.
- [ ] **Step 5:** Docs: `AGENTS.md` (row placement, sequential cells and primitives, RS recognition, build exit 3,
  `build --ca`), `README.md` (v2 levels, Verilog notes: inferred flip-flops/latches, primitives by name),
  `TODO.md` (v2 acceptance list for the 9 levels, pending the user's in-game check; remove done items). Commit
  (`v2: register file, combo detector, photo and NPU-P0 levels; docs`).

### After the last task

Final whole-branch review; then, with the user's OK, merge `v2` into `main` (and `v1-flow`), push, and archive this
plan to `docs/plans/2026-12-ca-synth-v2.md`.

# ca-synth v2 — row placement and sequential cells — design

**Status:** approved by the user (2026-12-08); builder check done.
**Builds on:** v1 (`docs/superpowers/specs/2026-12-07-ca-synth-v1-design.md`, all 10 kernel levels pass in CA) and the
`ca_cli` real-game runner (`docs/superpowers/specs/2026-12-07-ca-cli-design.md`; `casynth/cagame`,
`check --ca`, env `CASYNTH_CA_CLI`).

## 1. Why

v1 synthesises combinational circuits only, and places every cell in a square site as large as the largest cell, so
flat cells (XOR 17x9, AND 13x7) waste space. v2 is the first step toward stateful designs: latches and flip-flops,
the game's memory-chapter levels, and finally the user's own target design, the NPU-P0 (`npu1` level; the user's
Workshop solution https://steamcommunity.com/sharedfiles/filedetails/?id=3735346124 — a 1-bit CPU: 4 resettable
D flip-flops with enable as a register file, an op decoder, read/write register muxes, a NAND unit).

Success: `python -m casynth build` produces, from Verilog, a single-layer PNG for each of the 9 memory-chapter levels
(below), ending with `npu1`, and each one passes in the real game (`ca_cli`); the 10 v1 levels still pass.

## 2. Goals, non-goals, anti-goals

Goals
- G1. Row placement: each cell occupies its own minimal rectangle (its tile size plus the routing gutter); cells sit
  in horizontal rows, each row as tall as its tallest cell. (the user, 2026-12-08)
- G2. Sequential cells as fixed tiles: a D flip-flop, a D latch and an RS latch, drawn from the user's reference
  image (§3).
- G3. Synthesis maps Verilog flip-flops/latches onto those cells; enables and synchronous resets become ordinary
  logic in front of a plain flip-flop.
  A set/reset latch written in plain Verilog is recognised and mapped to the RS-latch cell; any cell can also be
  instantiated by name (technology primitives). (the user, 2026-12-08)
- G4. The real game is the judge for designs with state (the user, 2026-12-08: option A): `build` runs `ca_cli` as
  its final check for such designs.
- G5. The 9 memory-chapter levels as the v2 level set, each with an example Verilog design that passes in the game:
  `latch_door`, `dlatch`, `dflipflop_with_enable`, `dff_w_r`, `register4`, `registerfile`, `combo_detector`, `photo`,
  `npu1`.
- G6. The level parser accepts `2` (don't-care) values in test rows.

Non-goals
- Any other space optimisation beyond per-cell rectangles (the user, 2026-12-08): no area term chasing a smaller
  canvas, no cell compaction, no multi-layer output.
- A Python simulator for state (option B was rejected): ca-synth's checker does not verify sequential behaviour.
- Clock generation (levels drive `clk` as an ordinary input, one value per test row).
- Asynchronous set/reset cells (no v2 level needs them; `dff_w_r`'s reset is synchronous, see §3).
- A wire-delay (`TOOSLOW`) estimate in ca-synth (still a TODO item; the game reports it).

Anti-goals (a failure even if it "works")
- A v1 level that passed in the game failing after v2.
- Reporting a sequential design as passing when the game was not run.
- Feedback loops outside tiles: all state lives inside the latch/flip-flop tiles, so the placer, router and checker
  never see a combinational loop in a correct design.

## 3. Constraints and facts (2026-12-08)

- **Sequential reference image** (the user's, linked in `TODO.md`):
  https://images.steamusercontent.com/ugc/11002962073593500034/3992045FEC1BD1B8F23558F4F93BB9B64C802E86/
  (144x128 RGBA). Its first row of designs holds three **single-layer** cells (correction 2026-12-08: the PNG is a 2-layer CA image; the second row closes its loops on layer 2, stored in the bottom half), left to right: an
  RS latch (inputs R, S; output Q), a gated D latch (inputs D, CLK = enable; output Q) and an edge-triggered D
  flip-flop (inputs DATA, CLK; output Q). The first row and the bottom half are a 2-layer variant (layer 1 / layer 2)
  and are not used in v2. There are no enable or reset variants.
- **How the game tests memory levels:** the levels drive `clk` (and everything else) as plain inputs, one test row
  at a time; each row is applied, the sim runs until idle (or for the level's update interval), then outputs are
  checked. Rows are written so data settles before the clock edge (e.g. `dff_w_r`: D changes while CLK=0, the next
  row raises CLK).
- **`dff_w_r` reset is synchronous** with priority over enable: `test 0 1 0 1 1` (CLK=0, RST=1) keeps Q=1; the next
  row `test 1 1 0 1 0` (rising edge) resets Q. So `Q <= RST ? 0 : (E ? D : Q)` on the rising edge.
- **Port parsing:** `casynth.portspec.load_level` already reads all 9 levels' ports (`conn` lines, and the Lua
  `ports = {...}` table form used by `npu1`, `registerfile`, `combo_detector`); it fails only on `2` test values
  (`photo`, `latch_door`, `dflipflop_with_enable`, `dff_w_r`, `register4`). `npu1`, `registerfile` and
  `combo_detector` generate their test rows in Lua, so ca-synth has no cases for them (fine: the game judges).
- **Port layouts:** `npu1`: in `rst`, `clk`, `op[2]`, `data`, `reg1[2]`, `reg2[2]`; out `y`. `registerfile`: in
  `rst`, `clk`, `data`, `waddr[2]`, `write_enable`; out `y0..y3`. Others: see the level scripts.
- **Current placement** (`casynth/place/`): `SiteGrid` with one square `site` size (max tile dimension), per-column
  and per-row gaps, `x0 = PIN_STRIP(8) + gutter(8)`; `Assignment = cell -> (column, row, orientation)`;
  logic-depth initial placement (`initial.py`, recursive DFS); simulated annealing (`anneal.py`: HPWL + RUDY
  congestion + bbox-overlap crossing proxy, VPR-adaptive temperature); `widen.py` adds 4 px gaps near overused
  routing nodes on failure. Routing (`casynth/route`) works on the whole canvas lattice and does not depend on the
  site grid; rendering takes pixel placements (`PlacedCell(name, x, y, o)`).
- **Synthesis today:** `read_verilog; hierarchy; synth -flatten; abc -genlib <genlib>; opt_clean; write_json`.
  ABC maps combinational logic only; yosys sequential cells (`$_DFF_P_`, `$_DLATCH_P_`, ...) pass through it.
- **Checker today:** extracts NANDs from pixels, DRC, then zero-delay vector evaluation; a loop raises `CombLoop`.
  Sequential tiles contain NAND feedback loops, so evaluation must be skipped for designs with state.
- `ca_cli` (fork `feat/ca-cli`): exit 0 PASS, 1 FAIL, 2 CIRCUIT_ERROR, 3 LUA_ERROR, 4 TIMEOUT, 5 ABORTED, 64 usage;
  last stdout line `RESULT: ...`; needs a desktop session. ca-synth's `casynth/cagame.run_ca_cli` infers `--root`
  for level scripts under a `default_mod` directory.

## 4. Approaches considered

Placement slots
- **Rows (chosen by the user, 2026-12-08: "might be a little more difficult but worth it").** Standard-cell style:
  each cell takes its own width + gutter in its row; row height = tallest cell in the row + gap. Moves: swap two
  cells, move a cell to another row/position, change orientation; rows are re-packed after a move.
- Variable grid: per-column width and per-row height. Smallest change to the v1 grid, but one large cell (a
  flip-flop) widens its whole column; wastes space with mixed sizes.

Who judges designs with state
- **A. The real game via `ca_cli` (chosen by the user, 2026-12-08).**
- B. A Python sequential simulator in the checker. Rejected: a second simulator that can disagree with the game on
  timing.

## 5. Design

### 5.1 Cells (`cells/`)
New tiles, same `.tile` text format as v1 (pins on the tile border, `# pins:` header):
- `CA_DFF`: pins `D=in C=in Q=out` — rising-edge D flip-flop.
- `CA_DLATCH`: pins `D=in E=in Q=out` — transparent while E=1.
- `CA_RSLATCH`: pins `S=in R=in Q=out` — set/reset latch (behaviour for S=R=1 is whatever the drawn latch does; no
  v2 design relies on it).
The reference image is committed as `docs/research/seq-cells-ref.png` (provenance; the user's own image). Each tile is
copied from its single-layer row, with its pins brought to the tile border in the v1
style (inputs on the west edge, output on the east edge) and the tile cropped to its bounding box plus the 1 px
margin v1 tiles use. Each tile gets a cell-level test in the real game (a tiny generated level or the matching game
level via `ca_cli`) before anything is built on it, in **all 8 orientations** the v1 placer allows (8 small PNGs per
cell; cheap with `ca_cli`) — so sequential cells use the same move set as other cells (Claude's call).
If a tile fails: fix the pin wiring brought out to the border; if the latch core itself misbehaves, stop and ask the
user (the cells are the user's designs; no substitute NAND design without them) (Claude's call).

### 5.2 Synthesis (`casynth/synth`)
After `synth -flatten`: `dfflegalize` to plain rising-edge flip-flops and positive-enable latches (enables and
synchronous resets become logic in front of the D input), `techmap` those to `CA_DFF` / `CA_DLATCH` (a small map
file next to the genlibs); then `abc -genlib` as today.

**Technology primitives (the user, 2026-12-08):** every CA cell (`CA_NAND2` … `CA_DFF`, `CA_DLATCH`, `CA_RSLATCH`) is
also instantiable by name in Verilog, like an FPGA vendor's primitive library: a Verilog blackbox/library file for the
cells is read with the design (`read_verilog -lib`), instances pass through synthesis untouched (`keep`/`blackbox`),
and `read_yosys_json` takes them as cells of that type. This is how a design forces a mapping.

**RS-latch recognition (the user, 2026-12-08):** yosys has no native RS-latch inference — checked with the local
yosys: `always @* if (S) Q = 1; else if (R) Q = 0;` becomes `$_DLATCH_N_` with enable `NOR(S, R)` (plus logic for D),
and `opt_dff` does not recover a set/reset form. So ca-synth adds a matcher that replaces a D latch whose enable and
data, as functions of exactly two signals a and b, equal the set/reset pattern (latch enabled iff a or b; D = a when
only a is high, D = 0 when only b is high) with `CA_RSLATCH(S=a, R=b)`, removing the now-unused enable/data logic.
It matches by function (a truth table over the two signals of the small cone), not by structure, so it doesn't depend
on how yosys happened to build the logic. Caveat: the case S=R=1 is treated as don't-care (Verilog gives one of them
priority; the drawn latch may do something else); none of the v2 levels drives S and R together (`latch_door` checked).
Where it lives (a yosys `extract` pattern, a pass on the JSON netlist in `casynth/synth`, …) is the builder's call; a
design that needs exact S=R=1 behaviour can instantiate cells explicitly instead. `--nand-only` keeps the sequential tiles (they are NAND-built). `read_yosys_json` accepts the new cell
types. Unsupported sequential cells (async reset, negative-edge, ...) fail synthesis with a clear message.

### 5.3 Row placement (`casynth/place`)
- Model: `R` rows; each row an ordered list of `(cell, orientation)`. A cell's x = row start + sum of (width +
  gutter) of the cells before it; row y = top margin + sum of (height + gap) of the rows above; width/height are the
  tile's in that orientation. Canvas width = longest row. The pin strip, `x0`, margins and the inputs-north /
  outputs-south routing bias stay as in v1.
- Initial placement: as v1, logic depth runs left to right (v1 put depth d in column d) and v1's within-depth order
  picks the row; each row then holds its cells ordered by depth (correction 2026-12-08: an earlier draft said "depth
  0 near the top"); rows balanced to a target width (total cell width / R, R chosen so the canvas is roughly square — builder's
  call). For depth, sequential cells' outputs count as depth-0 sources (the DFS cuts at sequential cells), and the DFS
  becomes iterative (TODO item).
- Annealing: same cost terms as v1 (HPWL + congestion + crossing proxy) on the re-packed pixel positions, plus a
  row-balance term that penalises the longest row exceeding the target width (needed now that row lengths vary — not
  an area optimisation beyond that). Moves: swap two cells (any rows), move one cell to another row/position, flip
  orientation.
- Widen on routing failure: add gap after the cell(s) nearest an overused node within its row, and/or between the
  rows around it (same 4 px steps, same retry loop and `--max-retries`).
- The output `Placement(cells, width, height)` / `PlacedCell` interface to routing and rendering is unchanged.

### 5.4 Checks and the build verdict
- `casynth/checker`: extraction and DRC unchanged. If the netlist contains a sequential cell, functional vector
  evaluation is skipped and the check reports `functional: not checked (sequential design; judged by the game)`.
  Combinational designs are checked as in v1, with `2` (don't-care) outputs ignored.
- `build` for a design with sequential cells: after the Python DRC passes, run `ca_cli` on the PNG with the level
  script (`--level` is then required; `--ports` alone can't be judged) and use its verdict. Exit codes: 0 game PASS;
  1 bad input / DRC failure / game FAIL, CIRCUIT_ERROR or LUA_ERROR; 2 routing failed; **3 unverified** — PNG written
  but `CASYNTH_CA_CLI` is not set (message says so). Combinational designs keep v1 behaviour; `build --ca` opts them
  into the game check too.
- `check --ca` (exists) works unchanged for sequential PNGs.

`check` follows the same rule (added 2026-12-08 after the final review): when the design has state (from the netlist, or, without `--netlist`, a NAND loop in the PNG) and `--ca` is not given, it prints `UNVERIFIED` and exits 3; with `--ca` the game decides. From the PNG alone a combinational loop looks the same, so it is also reported as unverified rather than failed.

### 5.5 Parser
`casynth/portspec`: accept `2` in test rows as don't-care for outputs (and inputs? — no level uses it on inputs;
reject there with a clear error). Width-0 ports rejected (TODO item).

### 5.6 Examples and tests
Who runs the game: the builder does. `ca_cli` is built at `R:/gitrepos/circuit-artist-cli/build/ca_cli.exe` on the
user's Windows desktop; set `CASYNTH_CA_CLI` to it. Every step that changes placement or cells is verified in the game
before the next step.

Iterating on designs (Claude's call): a functional FAIL of an example design (wrong output) is ordinary design work —
fix the Verilog and re-run. Stop and bring it to the user only for: timing races that need delay hacks, `TOOSLOW`, a
reference tile that misbehaves, or a v1 level that cannot be made to pass again.

- `examples/<level>.v` for the 9 memory-chapter levels (module `top`, ports in the level's order).
- `tests/fixtures/netlists/<level>.json` pre-synthesised, as in v1, so tests run without yosys.
- Unit tests: row model (packing, x/y, canvas size), moves + undo, widen, iterative DFS with sequential cuts,
  parser `2`, synth mapping (with yosys; skip without), checker skip for sequential designs.
- e2e: the existing `tests/test_ca_e2e.py` (skips without `CASYNTH_CA_CLI`) extended to all 19 levels (10 v1 + 9
  v2) built from fixtures and judged by the game.
- Manual acceptance: the user loads the 9 v2 PNGs in the game (as for v1), especially `npu1`.

## 6. Order of work (for the plan)

1. Parser `2` + width-0; iterative DFS. 2. Row placement replacing the square grid, v1 levels re-verified in the
game (all 10 still PASS; record canvas sizes before/after). Bar (Claude's call): every v1 level must still route and
PASS in the game with default settings (a different seed or more widen retries as the default is fine if needed);
larger canvases are acceptable but are recorded and reported; a level that cannot route at all is a blocker. 3. Sequential tiles + cell-level game tests. 4. Synthesis
mapping. 5. Checker skip + build verdict via `ca_cli`. 6. The 9 v2 levels, smallest first, `npu1` last.

## 7. Risks

- **Timing in the game:** logic in front of a flip-flop's D (enable mux, reset gating) adds delay; levels change D a
  row before the clock edge, so it should settle, but `ca_cli` is the judge. If a level fails on timing, record it
  and stop for the user rather than hacking delays.
- **`TOOSLOW` on `npu1`:** long nets may exceed the game's wire-delay limit; the game reports it (CIRCUIT_ERROR
  TOOSLOW). If it happens, stop and bring it to the user (options: the deferred delay estimate, buffering).
- **Power-on state:** NAND latches start in an arbitrary state; the levels begin with reset rows / `2` outputs, so
  this should not matter.
- **Reference tiles:** they must be correct as single tiles at every orientation the placer may use; the cell-level
  game test (§5.1) covers the orientations used.

## 8. Left to the builder

Tile pixel details (where pins land on the border), number of rows, cost weights and move mix, the yosys map file
form, message wording, the cell-level test levels' form, and how row-gap/cell-gap widening is targeted.

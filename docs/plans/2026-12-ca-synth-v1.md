# ca-synth v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a combinational Verilog module plus a Circuit Artist (CA) level file into a single-layer PNG that passes
that level, using simulated-annealing placement and PathFinder routing on a 2-pixel lattice.

**Architecture:** A `casynth` Python package of independent components (`portspec`, `synth`, `cells`, `place`,
`route`, `render`, `checker`) that talk only through data types in `casynth/common/`. The checker — a re-implementation
of CA's pixel rules plus a functional evaluator — is built first and is the test oracle for everything after it.

**Tech Stack:** Python 3.10+ standard library, Pillow (PNG I/O only), Yosys/ABC from OSS CAD Suite, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-07-ca-synth-v1-design.md` (read it first; it cites
`docs/research/ca-rules.md`, `cell-library.md`, `pnr-algorithms.md`).

## Global Constraints

- Dependencies: Python standard library + Pillow only. Tests use `unittest` (no pytest).
- A component package imports only itself and `casynth.common`. Only `casynth/__main__.py` imports several
  components. Tests may import anything.
- Wire test: a pixel is wire iff `int(0.299*R + 0.587*G + 0.114*B) >= 1`; alpha ignored. Never emit near-black wire.
- Connectivity: 4-neighbour only; diagonals never connect. A non-NAND-core wire pixel with wire on all 4 sides is a
  crossing (horizontal and vertical pass through without connecting).
- NAND patterns, socket offsets and box sizes exactly as `pd_list` in CA `src/nand_detection.c:27-100`
  (copied in `ca-rules.md` §3).
- Level pins: x = 0; first port's bit 0 at y = 4; bit i at y + 2i (LSB on top); next port's bit 0 at previous port's
  last pin y + 8; inputs and outputs share one sequence in declaration order. `conn out` / `input=false` /
  `AddPortOut` = **circuit input**; `conn in` / `input=true` / `AddPortIn` = **circuit output**.
- Driverless wires read as 0 in CA. Single wire layer only.
- Canvas width and height padded to multiples of 8.
- v1 finish line: `halfadder`, `fulladder`, `adder4bit`, `decoder1`, `decoder2`, `decoder_2bit`, `sevenseg`,
  `shift1`, `shift2`, `barrel1`.
- Text files are read/written with `encoding="utf-8"`; CLI output is ASCII only (Windows console is cp1252).
- External paths come from environment variables, never hard-coded: `CASYNTH_CA_REPO` (CA clone; default
  `<repo>/../circuit-artist`), `CASYNTH_YOSYS` (yosys executable; default `shutil.which("yosys")`). Tests needing
  either use `unittest.skipUnless`.
- Run Python and the tests from a plain shell (Python 3.13 with Pillow on this machine), **not** after
  `R:\oss-cad-suite\environment.bat`, which puts its own Python 3.11 (no Pillow) first on PATH. Point
  `CASYNTH_YOSYS` at `R:\oss-cad-suite\bin\yosys.exe`; Task 7 confirms yosys runs that way and records the result
  in `AGENTS.md`.
- Work on branch `v1-flow` (create from `main` before Task 1). Commit messages end with the line
  `(Commit Message by Claude)`.
- Test command: `python -m unittest discover -s tests -t . -v`. Single test:
  `python -m unittest tests.test_extract.ExtractTests.test_crossing -v`.

## Review Focus

1. **Verilog ports that don't match the level** (wrong name, width or direction) must stop the build with a message
   naming the port — never produce a PNG wired to the wrong pins. Test: Task 13 `test_port_mismatch_is_error`.
2. **Output bits wired straight to input bits with no cell** (`shift1`, `shift2`, `barrel1`) and several output bits
   on one net must route as one multi-terminal net. Tests: Task 10 `test_io_only_net`, Task 14 e2e `shift1`.
3. **Constant outputs** (`shift1` has a constant-0 bit; yosys emits `"0"`/`"1"`/`"x"` bits in JSON) must become TIE
   cells, not dangling or crashing. Test: Task 7 `test_constant_bits_become_tie_cells`.
4. **Same-net 4-way junctions** (CA splits the net) must be impossible in router output and caught by the checker if
   they occur. Tests: Task 3 `test_same_net_four_way_splits`, Task 9 `test_tree_never_has_degree_four`.
5. **Unroutable designs** must end after a bounded number of widen-and-retry rounds with a congestion report and a
   non-zero exit code, never loop forever. Test: Task 13 `test_routing_failure_is_bounded`.

---

### Task 1: Package scaffold, geometry and bitmap

**Files:**
- Create: `casynth/__init__.py`, `casynth/common/__init__.py`, `casynth/common/geometry.py`,
  `casynth/common/bitmap.py`, `tests/__init__.py`, `tests/test_geometry.py`, `tests/test_bitmap.py`,
  `requirements.txt` (one line: `Pillow`)

**Interfaces:**
- Produces:
  - `geometry.transform(x: int, y: int, w: int, h: int, o: int) -> tuple[int, int]` — orientation `o` in 0..7:
    if `o & 4`, mirror horizontally first (`x -> w-1-x`); then rotate clockwise `o & 3` times, each rotation mapping
    `(x, y)` in a `w`×`h` box to `(h-1-y, x)` in an `h`×`w` box.
  - `geometry.transformed_size(w: int, h: int, o: int) -> tuple[int, int]`
  - `bitmap.Bitmap(w: int, h: int)` with `.w`, `.h`, `.data: bytearray` (0 = black, 1..255 = wire colour class),
    `.get(x, y) -> int` (0 outside the image), `.set(x, y, v: int = 1)`, `Bitmap.from_rows(rows: list[str])`
    (`.` and space are black, any other char is wire class 1), `Bitmap.from_png(path)`,
    `.save_png(path)` (palette below), `.padded(mult: int = 8) -> Bitmap` (grow right/bottom with black).
  - `bitmap.PALETTE = {1: (200, 200, 200), 2: (255, 170, 40), 3: (40, 140, 255), 4: (120, 220, 120)}`
    (generic, cell wire, routed wire, level pin).

- [ ] **Step 1: Write failing tests**
  - `test_transform_identity`: `transform(1, 2, 5, 7, 0) == (1, 2)`.
  - `test_rotate_once`: `transform(0, 2, 9, 7, 1) == (4, 0)`; `transformed_size(9, 7, 1) == (7, 9)`.
  - `test_eight_orientations_distinct`: for a 3×5 box, the 8 images of point `(0, 1)` are pairwise distinct.
  - `test_odd_box_keeps_even_parity`: for `w, h = 9, 7`, every even-coordinate point maps to an even-coordinate
    point under all 8 orientations.
  - `test_from_png_gray_threshold`: an RGBA PNG with pixels `(0,0,0,255)`, `(0,0,1,255)`, `(0,0,3,255)`,
    `(0,0,9,255)`, `(255,0,0,0)` loads as black, black, black, wire, wire (`int(0.114*9) = 1`; alpha ignored).
  - `test_padded`: a 10×3 bitmap pads to 16×8 and keeps its pixels.
- [ ] **Step 2: Run** `python -m unittest tests.test_geometry tests.test_bitmap -v` — expect import errors.
- [ ] **Step 3: Implement** `geometry.py` and `bitmap.py` as specified (Pillow `Image.open(...).convert("RGB")` for
  reading; `"RGB"` mode for writing).
- [ ] **Step 4: Run** the same command — expect all PASS.
- [ ] **Step 5: Commit** `feat: casynth package scaffold, geometry and bitmap`.

### Task 2: Port spec (`common.ports` + `portspec`)

**Files:**
- Create: `casynth/common/ports.py`, `casynth/portspec/__init__.py`, `casynth/portspec/parse.py`,
  `tests/test_portspec.py`

**Interfaces:**
- Produces:
  - `ports.Port(name: str, width: int, is_input: bool)` (frozen dataclass; `is_input` = circuit input).
  - `ports.PortSpec(ports: list[Port], cases: list[dict[str, int]])` — `cases` maps port name → integer value
    (LSB = bit 0); empty list when the level has no literal vectors.
  - `ports.pin_positions(spec: PortSpec) -> dict[tuple[str, int], tuple[int, int]]` — `(name, bit) -> (x, y)`.
  - `portspec.parse_level(text: str) -> PortSpec`, `portspec.load_level(path) -> PortSpec`,
    `portspec.parse_ports_arg(s: str) -> PortSpec` (`"a:in:4,sum:out:4"`; here `in`/`out` are from the
    **circuit's** view, unlike Lua), `portspec.PortSpecError(Exception)`.

Supported level forms (regex over the text, no Lua interpreter):
1. `comb_level[[ ... ]]` or `comb_level([[ ... ]], extra)`: lines `conn out|in <width> <name>`; lines
   `test <v1> ... <vN> <case name...>` where `vK` is an MSB-first binary string for the K-th `conn` in order.
2. `easyAddTest({ ports = { {name="a", width=4, input=false}, ... }, cases = { {a=bits("0000"), ...}, ... } })`.
   Cases built by Lua code (e.g. `makeCases()`) are not extracted → `cases = []`.
3. `AddPortOut(<w>, '<name>'[, LEFT|RIGHT])` / `AddPortIn(...)` calls; `RIGHT` → `PortSpecError` (right side is
   treated as not working).

- [ ] **Step 1: Write failing tests** (level files read from `$CASYNTH_CA_REPO/assets/default_mod/levels/kernels/`,
  skipped if absent; plus inline strings):
  - `test_halfadder`: ports `a(in,1) b(in,1) sum_a_b(out,1) carry(out,1)`; 4 cases; case 4 =
    `{a:1, b:1, sum_a_b:0, carry:1}`.
  - `test_shift1_multibit`: `a(in,4)`, `shifted_a(out,4)`; case `n=13` = `{a:0b1101, shifted_a:0b0110}`.
  - `test_sevenseg_paren_form`: 8 ports, first `n(in,4)`, 10 cases.
  - `test_adder4bit_easyaddtest`: ports `a(in,4) b(in,4) sum_a_b(out,4)`; case `"1+7"` = `{a:1, b:7, sum_a_b:8}`.
  - `test_addport_calls`: `"function _Setup()\n PORT_A = AddPortOut(7, 'a', LEFT)\n PORT_B = AddPortIn(7, 'b')\nend"`
    → `a(in,7)`, `b(out,7)`, `cases == []`.
  - `test_right_side_rejected`: `AddPortIn(1, 'q', RIGHT)` raises `PortSpecError`.
  - `test_pin_positions`: for `a(in,7)`, `b(out,7)`: `a[0]=(0,4)`, `a[6]=(0,16)`, `b[0]=(0,24)`, `b[6]=(0,36)`.
  - `test_ports_arg`: `parse_ports_arg("a:in:4,s:out:1")` → two ports, `is_input` True/False.
- [ ] **Step 2: Run** `python -m unittest tests.test_portspec -v` — expect FAIL.
- [ ] **Step 3: Implement** `ports.py` and `portspec/parse.py`.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: level port spec parsing and pin positions`.

### Task 3: Checker — extraction (pixels → NANDs and nets)

**Files:**
- Create: `casynth/checker/__init__.py`, `casynth/checker/extract.py`, `tests/test_extract.py`

**Interfaces:**
- Consumes: `Bitmap` (Task 1).
- Produces:
  - `extract.Nand(x: int, y: int, orient: str, a: int, b: int, out: int)` — `(x, y)` = box top-left; `orient` in
    `{"right","left","up","down"}`; `a`, `b`, `out` = net ids, `-1` if the socket pixel is not wire.
  - `extract.Circuit(nnets: int, nands: list[Nand], h_net: list[int], v_net: list[int], w: int, h: int)` —
    per-pixel net id for the horizontal and vertical half (equal except at crossings; `-1` for black/core).
  - `extract.Circuit.net_at(x, y) -> int` (horizontal-half net; for pins and sockets).
  - `extract.extract(bmp: Bitmap) -> Circuit`.

Algorithm (from CA source; confirm each rule against `pixel_graph.c` and `nand_detection.c` while implementing):
1. NAND detection exactly as `find_nands`: candidates are wire pixels whose 4 neighbours are black (outside the image
   counts as black); for each of the 4 `pd_list` patterns, place the candidate at `(ox, oy)` inside the box and test
   every cell (`0` black, `1` wire, `-1` don't care); sockets must lie inside the image. Erase the 3 core pixels.
2. Union-find over remaining wire pixels: a crossing pixel (wire on all 4 sides) joins left↔right through its
   horizontal half and up↔down through its vertical half; every other wire pixel is one node joined to its 4-neighbour
   wire pixels (using the neighbour's matching half if the neighbour is a crossing).

- [ ] **Step 1: Write failing tests** (use `Bitmap.from_rows`):
  - `test_each_orientation_detected`: the four `ca-rules.md` §3 grids (with sockets drawn as wire) each give exactly
    one `Nand` with the right `orient` and distinct `a`, `b`, `out` nets.
  - `test_core_is_not_wire`: after extraction the three core pixels have net `-1`.
  - `test_crossing`: rows `".#.", "###", ".#."` → `h_net` of the centre ≠ `v_net` of the centre; 2 nets total.
  - `test_diagonal_does_not_connect`: `"#.", ".#"` → 2 nets.
  - `test_t_junction_connects`: `"###", ".#."` → 1 net.
  - `test_same_net_four_way_splits`: a plus shape `"..#..", "..#..", "#####", "..#..", "..#.."` (no ring) gives
    net(left end) == net(right end), net(top end) == net(bottom end), and net(left end) != net(top end).
  - `test_socket_missing`: a RIGHT NAND with the A socket pixel black → `nand.a == -1`.
- [ ] **Step 2: Run** `python -m unittest tests.test_extract -v` — expect FAIL.
- [ ] **Step 3: Implement** `extract.py`.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: checker pixel extraction (NANDs, nets, crossings)`.

### Task 4: Checker — DRC, evaluation, `check()`, and CA reference solutions

**Files:**
- Create: `casynth/common/celltypes.py`, `casynth/common/netlist.py`, `casynth/checker/drc.py`,
  `casynth/checker/evaluate.py`, `casynth/checker/check.py`, `tests/test_check.py`, `tests/test_solutions.py`

**Interfaces:**
- Consumes: `extract()` (Task 3), `PortSpec`, `pin_positions` (Task 2).
- Produces:
  - `celltypes.CellType(name, inputs: tuple[str, ...], outputs: tuple[str, ...], nands: int, func)` where
    `func(dict[str, int]) -> dict[str, int]`; `celltypes.CELL_TYPES: dict[str, CellType]` with:
    `CA_NAND2(A,B→Y,1)`, `CA_INV(A→Y,1)`, `CA_BUF(A→Y,2)`, `CA_AND2(A,B→Y,2)`, `CA_OR2(A,B→Y,3)`,
    `CA_NOR2(A,B→Y,4)`, `CA_XOR2(A,B→Y,4)`, `CA_XNOR2(A,B→Y,5)`, `CA_MUX2(A,B,S→Y,4; Y = B if S else A)`,
    `CA_TIE0(→Y,0)`, `CA_TIE1(→Y,1)`.
  - `netlist.Terminal(owner: str, pin: str)` (frozen) — cell pin, or `owner="$io"`, `pin=f"{port}[{bit}]"`.
  - `netlist.Cell(name: str, type: str, pins: dict[str, int])` (pin → net id).
  - `netlist.Netlist(cells: list[Cell], inputs: dict[str, list[int]], outputs: dict[str, list[int]])` — per port,
    net id per bit (LSB first).
  - `netlist.net_terminals(nl: Netlist) -> dict[int, list[Terminal]]`.
  - `netlist.evaluate(nl: Netlist, values: dict[str, int]) -> dict[str, int]` (topological order over
    `CELL_TYPES[type].func`).
  - `drc.Issue(level: str, code: str, msg: str, at: tuple[int, int] | None)`; codes:
    `SOCKET_UNCONNECTED` (error), `MULTIPLE_DRIVERS` (error; drivers = NAND outputs and circuit-input pins),
    `PIN_UNCOVERED` (warning). An output pin sharing a net with an input pin is legal (one driver: the Lua pin; CA's
    shift solutions do this).
  - `drc.drc(c: Circuit, spec: PortSpec) -> list[Issue]`.
  - `evaluate.evaluate_circuit(c: Circuit, spec: PortSpec, values: dict[str, int]) -> dict[str, int | None]` —
    0/1/X simulation (`NAND(X,0)=1`, `NAND(X,1)=X`); driverless nets are 0; a port with any X bit → `None`;
    raises `evaluate.CombLoop` on a cycle.
  - `check.Report(ok: bool, issues: list[Issue], failures: list[str])`.
  - `check.check(bmp: Bitmap, spec: PortSpec, netlist: Netlist | None = None, vectors: int = 256, seed: int = 0)
    -> Report` — vectors: `spec.cases` if non-empty; else exhaustive if total input bits ≤ 16, else `vectors` random
    ones compared with `netlist.evaluate`; neither cases nor netlist → `ValueError`. `ok` = no error issues and no
    failures. A `None` output is a failure.
  - `check.main(argv)` used later by the CLI.

- [ ] **Step 1: Write failing tests**
  - `test_check.py` (synthetic): a hand-drawn half-NAND circuit for a 1-in/1-out level spec (`a(in,1)`, `y(out,1)`)
    computing `y = NOT a` passes; the same with the NAND output socket cut fails with `SOCKET_UNCONNECTED`; two
    input pins wired together → `MULTIPLE_DRIVERS`; `test_driverless_is_zero` (output pin on a bare stub evaluates
    to 0); `test_comb_loop_raises` (two NANDs in a ring → `CombLoop`; `check` reports it as a failure, not a
    crash).
  - `test_netlist_evaluate`: a two-cell `Netlist` (XOR then INV) evaluates correctly for all 4 inputs.
  - `test_solutions.py` (skip if `CASYNTH_CA_REPO` missing): for each v1 level, load
    `campaign_solutions/<group>/<level>.png` (groups `05_aplusb` for halfadder/fulladder/adder4bit,
    `02_sevseg1` for decoder1/decoder2/decoder_2bit/sevenseg, `06_shifter` for shift1/shift2/barrel1) and the level's
    spec; assert `check(...).ok` with no `netlist` (all ten levels have literal cases).
- [ ] **Step 2: Run** `python -m unittest tests.test_check tests.test_solutions -v` — expect FAIL.
- [ ] **Step 3: Implement** the modules above. If a reference solution fails, the checker is wrong: re-read the CA
  source, fix, and record any new rule in `docs/research/ca-rules.md`.
- [ ] **Step 4: Run** — expect PASS, including all 10 reference solutions.
- [ ] **Step 5: Commit** `feat: checker DRC, evaluation and CA reference-solution regression`.

### Task 5: Tile model and base tiles (NAND2, INV, BUF, TIE0, TIE1)

**Files:**
- Create: `casynth/common/tile.py`, `casynth/cells/__init__.py`, `casynth/cells/library.py`,
  `cells/CA_NAND2.tile`, `cells/CA_INV.tile`, `cells/CA_BUF.tile`, `cells/CA_TIE0.tile`, `cells/CA_TIE1.tile`,
  `tests/test_tiles.py`

**Interfaces:**
- Consumes: `geometry.transform`, `CELL_TYPES`, checker (tests only).
- Produces:
  - `tile.TilePin(name: str, x: int, y: int, is_output: bool)`.
  - `tile.Tile(cell_type: str, w: int, h: int, wire: frozenset[tuple[int, int]], pins: dict[str, TilePin])` with
    `.oriented(o: int) -> Tile` and `.validate() -> None` (raises `ValueError`) enforcing: `w`, `h` odd; every pin on
    the boundary at even `(x, y)`; boundary pixels black except pins; pin names equal the cell type's inputs+outputs.
  - `library.load_tile(path) -> Tile`, `library.load_library(dir: Path | None = None) -> dict[str, Tile]`
    (default dir = `<repo>/cells`).

Tile file format: header lines `# cell: CA_NAND2` and `# pins: A=in B=in Y=out`, then grid rows: `.` black, `#` wire,
a pin's letter = wire pixel that is that pin.

`cells/CA_NAND2.tile` grid (9×7; RIGHT-pattern box at (2,1); sockets A(1,2), B(1,4), O(6,3)):
```
.........
.........
A#.#...#Y
....#.##.
B#.#.....
.........
.........
```
`CA_INV`: the same with `(1,3)` wired and the `B` pin removed (`(0,4)` black). `CA_BUF`: two inverters in series.
`CA_TIE0`: pin `Y` plus at least one interior wire pixel, no NAND (driverless → 0). `CA_TIE1`: an INV whose input is
an internal TIE0 stub.

- [ ] **Step 1: Write failing tests**
  - `test_nand2_tile_validates`, and `test_all_tiles_validate` over `load_library()`.
  - `test_tile_function_all_orientations`: for every tile and every `o` in 0..7, draw `tile.oriented(o)` into a
    bitmap with a 4-px black border, run `checker.extract`, look up each pin pixel's net, and evaluate the extracted
    NAND network for every input combination (inputs forced on the input-pin nets); compare with
    `CELL_TYPES[...].func`. Put this in a test helper `eval_tile(tile, inputs) -> dict[str, int]`.
  - `test_oriented_pins_stay_even`: all pins of all orientations are at even coordinates.
- [ ] **Step 2: Run** `python -m unittest tests.test_tiles -v` — expect FAIL.
- [ ] **Step 3: Implement** `tile.py`, `library.py`, draw the 5 tiles.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: tile model and base cell tiles`.

### Task 6: Macro tiles (AND2, OR2, NOR2, XOR2, XNOR2, MUX2)

**Files:**
- Create: `cells/CA_AND2.tile`, `cells/CA_OR2.tile`, `cells/CA_NOR2.tile`, `cells/CA_XOR2.tile`,
  `cells/CA_XNOR2.tile`, `cells/CA_MUX2.tile`

**Interfaces:**
- Consumes/Produces: as Task 5. NAND counts must match `CELL_TYPES` (add `test_nand_count_matches` asserting the
  extracted NAND count of each tile equals `CellType.nands`).
- Drawing rules: inputs on the west edge, outputs on the east edge; internal nets keep ≥ 1 black pixel apart; no
  internal crossing or same-net 4-way pixel; keep tiles small (target ≤ 15×15).

- [ ] **Step 1: Add** `test_nand_count_matches` to `tests/test_tiles.py`; run — expect FAIL (tiles missing).
- [ ] **Step 2: Draw** the six tiles.
- [ ] **Step 3: Run** `python -m unittest tests.test_tiles -v` — expect PASS for all 11 tiles × 8 orientations.
- [ ] **Step 4: Commit** `feat: macro cell tiles`.

### Task 7: Synthesis (yosys → `Netlist`) and example designs

**Files:**
- Create: `casynth/synth/__init__.py`, `casynth/synth/run.py`, `casynth/synth/read_json.py`,
  `casynth/synth/ca_cells.genlib`, `casynth/synth/ca_nand.genlib`, `casynth/synth/synth.ys.tmpl`,
  `examples/<level>.v` for the 10 v1 levels, `tests/fixtures/netlists/<level>.json` (generated, committed),
  `tests/test_synth.py`

**Interfaces:**
- Consumes: `Netlist`, `Cell`, `CELL_TYPES`.
- Produces:
  - `run.find_yosys() -> str | None`; `run.synthesize(verilog: Path, out_json: Path, top: str = "top",
    nand_only: bool = False) -> None` (raises `run.SynthError` with yosys's log tail).
  - `read_json.read_yosys_json(path: Path, top: str = "top") -> Netlist` — net ids are yosys bit numbers; every
    constant bit `"0"`, `"1"` or `"x"` in a cell connection or output port gets its own new `CA_TIE0`/`CA_TIE1`
    cell (`"x"` → `CA_TIE0`); unknown cell types → `ValueError`.

`synth.ys.tmpl` (placeholders `{verilog}`, `{top}`, `{genlib}`, `{json}`):
`read_verilog {verilog}; hierarchy -check -top {top}; synth -flatten -top {top}; abc -genlib {genlib};
opt_clean; write_json {json}`. `ca_cells.genlib`: one `GATE` per non-TIE cell type, area = `nands`, formulas
`Y=!(A*B)`, `Y=!A`, `Y=A`, `Y=A*B`, `Y=A+B`, `Y=!(A+B)`, `Y=A*!B+!A*B`, `Y=A*B+!A*!B`, `Y=A*!S+B*S`, pins
`PIN * UNKNOWN 1 999 1 0 1 0`. `ca_nand.genlib`: only `CA_NAND2` and `CA_INV`.

Example designs use the level's exact port names, module name `top`, combinational `assign`s.

- [ ] **Step 1: Write failing tests**
  - `test_read_fixture_halfadder`: reading `tests/fixtures/netlists/halfadder.json` gives a netlist whose
    `evaluate` matches the halfadder level cases (tests use the fixture, so they run without yosys).
  - `test_all_fixtures_match_levels` (skip without `CASYNTH_CA_REPO`): every fixture's `evaluate` matches its level's
    cases.
  - `test_constant_bits_become_tie_cells`: a hand-written minimal JSON with an output bit `"0"` and a cell input
    `"1"` yields one `CA_TIE0` and one `CA_TIE1` cell.
  - `test_synthesize_roundtrip` (skip without yosys): synthesizing `examples/fulladder.v` to a temp file gives a
    netlist matching the level; with `nand_only=True`, only `CA_NAND2`/`CA_INV`/TIE types appear.
- [ ] **Step 2: Run** `python -m unittest tests.test_synth -v` — expect FAIL.
- [ ] **Step 3: Implement** the modules, write the 10 example designs, generate the fixtures
  (`python -c "from casynth.synth.run import synthesize; ..."` per level, or a small loop).
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: yosys synthesis to CA cell netlist, v1 example designs`.

### Task 8: Layout types and routing lattice

**Files:**
- Create: `casynth/common/layout.py`, `casynth/route/__init__.py`, `casynth/route/lattice.py`,
  `tests/test_lattice.py`

**Interfaces:**
- Consumes: `Tile`, `Netlist`, `net_terminals`, `PortSpec`, `pin_positions`.
- Produces:
  - `layout.PIN_STRIP = 8` (px reserved at the left edge for level-pin escapes); `layout.Node = tuple[int, int]`
    (lattice `(i, j)` ↔ pixel `(2i, 2j)`); `layout.Edge = tuple[Node, Node]` (sorted pair).
  - `layout.PlacedCell(cell: str, x: int, y: int, o: int)` (top-left pixel, both even).
  - `layout.Placement(cells: dict[str, PlacedCell], width: int, height: int)` (pixels).
  - `layout.RoutedNet(net: int, edges: set[Edge])`; `layout.Layout(placement: Placement,
    routes: dict[int, RoutedNet])`.
  - `lattice.Lattice` with `.ni`, `.nj`, `.blocked(n: Node) -> bool`, `.reserved(n: Node) -> int | None`
    (net that owns it), `.edge_ok(u: Node, v: Node, net: int) -> bool`, `.terminals: dict[int, list[Node]]`.
  - `lattice.build_lattice(pl: Placement, tiles: dict[str, Tile], nl: Netlist, spec: PortSpec) -> Lattice`.
  - `Lattice.band(n: Node) -> str | None` — `"north"` above the topmost placed tile, `"south"` below the lowest,
    else `None`. `Lattice.io_kind(net: int) -> str | None` — `"in"` if the net has a circuit-input level pin and no
    circuit-output pin, `"out"` for the reverse, else `None`.

Rules: a node whose pixel lies inside a placed tile's rectangle is blocked, except the tile's pin nodes, which are
reserved to the pin's net; an edge touching a tile rectangle is allowed only from a pin node to its outside
neighbour, for that pin's net. Level pin `(0, y)` and the strip nodes `(i, y/2)` for `2i < PIN_STRIP` are reserved to
the pin's net; all other strip nodes are blocked. Every terminal of every net appears in `terminals`.

- [ ] **Step 1: Write failing tests**: one NAND2 tile at `(10, 10)`: its interior nodes blocked, pin `A` node
  `(5, 6)` reserved to the A net, `edge_ok((4,6),(5,6), a_net)` true and false for another net, `edge_ok` into a
  non-pin tile node false; level pin `a[0]` at `(0,4)` → nodes `(0,2)..(3,2)` reserved, `(1,3)` blocked.
- [ ] **Step 2: Run** `python -m unittest tests.test_lattice -v` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: layout types and routing lattice`.

### Task 9: A* net routing (single net, Steiner growth)

**Files:**
- Create: `casynth/route/astar.py`, `tests/test_astar.py`

**Interfaces:**
- Consumes: `Lattice`.
- Produces: `astar.route_net(lat: Lattice, net: int, cost: Callable[[Node, str], float],
  bbox: tuple[int, int, int, int], bend_cost: float) -> set[Edge] | None` — `cost(node, resource)` gives the price of
  using `resource` `"h"`, `"v"` or `"hv"` at `node` for this net (PathFinder supplies it; `inf` = forbidden). Grows a tree from the net's first terminal; each
  step runs multi-source A* (sources = all tree nodes whose degree < 3) to the nearest remaining terminal; during a
  step every tree node other than the chosen source is impassable for this net (so a new branch never passes through
  or crosses its own tree). State
  `(node, incoming direction)`, Manhattan heuristic, bend penalty on direction change, search limited to `bbox`.
  Resource used at a node: straight horizontal pass → `"h"`, straight vertical → `"v"`, any turn, branch or terminal
  → `"hv"`. Returns `None` if a terminal is unreachable.

- [ ] **Step 1: Write failing tests** on small hand-built lattices (a tiny fake `Lattice` subclass is fine):
  straight 2-terminal route has no bends; 3-terminal net forms one connected tree reaching all terminals;
  `test_tree_never_has_degree_four` (4 terminals around a centre node: result has no node of degree 4);
  blocked wall forces a detour; unreachable terminal → `None`.
- [ ] **Step 2: Run** `python -m unittest tests.test_astar -v` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: A* Steiner net router on the lattice`.

### Task 10: PathFinder negotiation with crossings

**Files:**
- Create: `casynth/route/pathfinder.py`, `tests/test_pathfinder.py`

**Interfaces:**
- Consumes: `Lattice`, `route_net`, `RoutedNet`.
- Produces:
  - `pathfinder.RouteParams(max_iters: int = 60, pres_fac0: float = 0.5, pres_mult: float = 1.5,
    hist_fac: float = 1.0, bend_cost: float = 0.5, cross_cost: float = 8.0, bbox_margin: int = 4,
    band_bias: float = 0.5)`.
  - `pathfinder.route_all(lat: Lattice, params: RouteParams) -> dict[int, RoutedNet]`.
  - `pathfinder.RoutingFailed(Exception)` with `.overused: list[Node]`.

Resource model: each node has two resources, `h` and `v`, capacity 1 each; `"hv"` uses both. Two nets using `h` and
`v` of one node is a legal crossing; anything else sharing a resource is overuse. Cost of using resource set `R` at
node `n` = `(1 + bend) * Π_{r∈R} hist[n][r] * (1 + pres_fac * over(n, r))`, plus `cross_cost` when the other resource
at `n` is used by another net. **North-in / south-out bias** (user decision, spec §6.6, implemented as a cost
bias): a net with `lat.io_kind(net) == "in"` costs `× (1 - band_bias)` in the north band and `× (1 + band_bias)` in
the south band; `"out"` nets the reverse; other nets unbiased. Iteration: route all nets (sorted by net id) the first time; after that rip up and
re-route only nets touching an overused resource; `hist += hist_fac * overuse`; `pres_fac *= pres_mult`; failing
nets' bbox margin grows by 2. Stop when nothing is overused, else raise `RoutingFailed` after `max_iters`.

- [ ] **Step 1: Write failing tests**: two nets that must cross (one W–E, one N–S through a 1-node-wide gap) route
  with exactly one crossing node; three nets competing for a corridor resolve without overuse;
  `test_io_only_net` (a net whose terminals are two level-pin nodes and no cell) routes;
  `test_band_bias` (an input net with two equal-length routes, one through the north band and one through the south
  band, takes the north one); a lattice with an impossible
  demand raises `RoutingFailed` with a non-empty `overused`; results are identical across two runs (determinism).
- [ ] **Step 2: Run** `python -m unittest tests.test_pathfinder -v` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: PathFinder negotiated routing with crossings`.

### Task 11: Initial placement and site grid

**Files:**
- Create: `casynth/place/__init__.py`, `casynth/place/grid.py`, `casynth/place/initial.py`, `tests/test_place.py`

**Interfaces:**
- Consumes: `Netlist`, `Tile`, `PortSpec`, `pin_positions`, `Placement`, `PlacedCell`, `PIN_STRIP`.
- Produces:
  - `place.PlaceParams(gutter_px: int = 8, margin_top_px: int = 16, margin_bottom_px: int = 16, seed: int = 1,
    moves_per_cell: int = 200, w_congestion: float = 1.0, w_cross: float = 0.2)` (all pixel values even).
  - `grid.SiteGrid(ncols: int, nrows: int, site: int, col_gap: list[int], row_gap: list[int], x0: int, y0: int)`
    with `.origin(c: int, r: int) -> tuple[int, int]` (even pixels) — `site` = largest dimension of any tile in any
    orientation, rounded up to even; gaps are per column/row, even.
  - `place.Assignment = dict[str, tuple[int, int, int]]` (cell → column, row, orientation).
  - `initial.initial_placement(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, params: PlaceParams)
    -> tuple[SiteGrid, Assignment]` — columns by logic depth from circuit inputs; order within a column by the mean
    row of driving cells/pins; orientation 0; `x0 = PIN_STRIP + gutter_px`, `y0 = margin_top_px`. The top and
    bottom margins are the spec's north (input) and south (output) routing bands — v1 implements them as free routing
    space; the preference for inputs north / outputs south is a routing cost bias (Task 10).
  - `place.to_placement(nl, tiles, spec, grid, assign, params) -> Placement` — width/height cover all tiles plus
    `gutter_px` right and `margin_bottom_px` below, and at least the last level pin y + 2.

- [ ] **Step 1: Write failing tests**: halfadder fixture → no two cells share a site; all origins even; cells in a
  later logic level are in a later column; `test_canvas_covers_pins` (a spec with 11 one-bit ports and a 1-cell
  netlist → placement height > last pin y).
- [ ] **Step 2: Run** `python -m unittest tests.test_place -v` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: site grid and logic-depth initial placement`.

### Task 12: Render, CLI driver, first end-to-end PNG (halfadder)

**Files:**
- Create: `casynth/render/__init__.py`, `casynth/render/render.py`, `casynth/__main__.py`, `tests/test_render.py`,
  `tests/test_e2e.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `render.render(layout: Layout, tiles: dict[str, Tile], nl: Netlist, spec: PortSpec) -> Bitmap` — tile wire
    pixels (class 2) at their oriented positions; each routed edge paints both node pixels and the middle pixel
    (class 3); level pin pixels class 4; result `.padded(8)`.
  - CLI: `python -m casynth build <design.v> (--level <file.lua> | --ports <spec>) -o <out.png> [--top top]
    [--netlist <json>] [--nand-only] [--seed N] [--max-retries 6] [-v]` (`--netlist` skips yosys) and
    `python -m casynth check <png> (--level ... | --ports ...) [--netlist <json>]`. Exit 0 only if the final check
    passes. `build` runs: spec → synth/read → port match → library → initial placement → route → render → save →
    check, printing a short ASCII summary (cells, nets, crossings, canvas size, check result).
  - `ports.match_netlist(spec: PortSpec, nl: Netlist) -> list[str]` (add to `common/ports.py`): one message per
    missing, extra, wrong-width or wrong-direction port.

- [ ] **Step 1: Write failing tests**
  - `test_render.py`: render a hand-built `Layout` with one INV tile and two routed level-pin nets; `check` passes.
  - `test_e2e.py::test_halfadder` (needs `CASYNTH_CA_REPO`): run the CLI `build` with
    `--netlist tests/fixtures/netlists/halfadder.json` into a temp dir; exit code 0; the PNG passes `check` against
    the level; width and height are multiples of 8.
- [ ] **Step 2: Run** `python -m unittest tests.test_render tests.test_e2e -v` — expect FAIL.
- [ ] **Step 3: Implement** `render.py`, `match_netlist`, and `__main__.py` (no annealing yet; routing failure exits
  non-zero with the `RoutingFailed` report).
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Manual checkpoint:** user loads the halfadder PNG in CA (Steam beta v1.1, level `halfadder`) and
  confirms it passes; record the result in `TODO.md`. If CA disagrees with the checker, stop and fix the checker
  first (Task 3/4).
- [ ] **Step 6: Commit** `feat: render, CLI driver, first end-to-end PNG`.

### Task 13: Simulated annealing, gutter widening and retry loop

**Files:**
- Create: `casynth/place/anneal.py`, `casynth/place/widen.py`
- Modify: `casynth/__main__.py`, `tests/test_place.py`, `tests/test_e2e.py`

**Interfaces:**
- Consumes: `SiteGrid`, `Assignment`, `PlaceParams`, `RoutingFailed.overused`.
- Produces:
  - `anneal.anneal(nl, tiles, spec, grid: SiteGrid, assign: Assignment, params: PlaceParams,
    t_start: float | None = None) -> Assignment` — moves: displace to a site within the range limit (empty or swap),
    change orientation; cost = HPWL over net terminals (tile pins at their oriented positions, level pins fixed) +
    `w_congestion` × RUDY overflow + `w_cross` × crossing proxy (number of net pairs whose terminal bounding boxes
    overlap). VPR adaptive schedule (`nextpnr` `placer1.cc` ~325-346): temperature update by acceptance rate,
    range limit shrinks with acceptance. `t_start` given → low-temperature refine. Deterministic for a seed.
  - `widen.widen(grid: SiteGrid, overused: list[Node]) -> SiteGrid` — add 4 px to every column gap and row gap
    nearest an overused node (at least one gap grows).
  - Driver loop: initial → anneal → route; on `RoutingFailed`, widen → anneal refine → route, at most `--max-retries`
    times; then exit 2 with a report of overused node count and locations.

- [ ] **Step 1: Write failing tests**
  - `test_anneal_reduces_cost`: on the adder4bit fixture, the final cost is ≤ the initial cost and no two cells share
    a site; same seed → same assignment.
  - `test_widen_grows_gap`: an overused node between columns 1 and 2 grows `col_gap[1]`.
  - `test_e2e.py::test_port_mismatch_is_error`: `build` with a level whose port `b` is renamed in a temp copy → exit
    non-zero, message names `b`, no PNG written.
  - `test_e2e.py::test_routing_failure_is_bounded`: call the driver in-process (`casynth.__main__.main(argv)`) on the
    halfadder fixture with `--max-retries 2`, with `unittest.mock.patch` making the driver's `route_all` always raise
    `RoutingFailed([(5, 5)])`; assert return code 2, `route_all` called exactly 3 times, and the overuse report
    printed.
- [ ] **Step 2: Run** `python -m unittest tests.test_place tests.test_e2e -v` — expect FAIL.
- [ ] **Step 3: Implement.** `main(argv: list[str] | None = None) -> int` must be importable and return the exit
  code (`if __name__ == "__main__": sys.exit(main())`).
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat: annealing placement and widen-and-retry loop`.

### Task 14: All v1 levels end-to-end

**Files:**
- Modify: `tests/test_e2e.py`, `TODO.md`

- [ ] **Step 1: Add** a parametrised test (loop with `subTest`) building all 10 levels from their fixtures and
  asserting exit 0 and `check(...).ok`; add `test_nand_only_halfadder` (`--nand-only` path with yosys, skipped
  without it).
- [ ] **Step 2: Run** `python -m unittest tests.test_e2e -v`. Fix failures by tuning `RouteParams` / `PlaceParams`
  defaults or fixing bugs — not by special-casing levels. Expected: all PASS.
- [ ] **Step 3: Generate** the 10 PNGs into `out/` (git-ignored) with `python -m casynth build examples/<level>.v
  --level $CASYNTH_CA_REPO/assets/default_mod/levels/kernels/<level>.lua -o out/<level>.png`.
- [ ] **Step 4: Manual acceptance (user):** load each PNG on its level in CA and record pass/fail per level in
  `TODO.md`.
- [ ] **Step 5: Commit** `test: end-to-end coverage of all v1 levels`.

### Task 15: Replace the old flow and update notes

**Files:**
- Delete: `ca_place_route.py`, `synth.ys`, `NAND2.genlib`, `inv_to_nand.v`, `not_to_nand.v`, `nand_netlist.*`,
  `tb_top.vvp`, `design.v`, `run.bat`
- Modify: `.vscode/tasks.json`, `README.md`, `AGENTS.md`, `TODO.md`, `.gitignore` (add `out/`, `__pycache__/`)

- [ ] **Step 1: Delete** the old files; update `.vscode/tasks.json` to run the unit tests and a `build` of the
  halfadder example.
- [ ] **Step 2: Rewrite** README "Status", "Quick start" and "Synthesis flows" for the new CLI; update `AGENTS.md`
  "Current pipeline" and "Commands" (env vars, test command); tick finished items in `TODO.md`.
- [ ] **Step 3: Run** the full suite `python -m unittest discover -s tests -t . -v` — expect PASS.
- [ ] **Step 4: Archive the plan** per `AGENTS.md`: `cp docs/superpowers/plans/2026-12-07-ca-synth-v1.md
  docs/plans/2026-12-ca-synth-v1.md`, then remove the original.
- [ ] **Step 5: Commit** `chore: remove old experiment, document v1 flow, archive plan` and push the branch.

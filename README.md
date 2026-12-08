# Circuit Artist Synthesis

The goal of this project is to create a tool that can synthesize digital
circuits for Circuit Artist using Verilog.

The "hardware" in CA is a PNG image which represents either "wire" or "no wire"
material for each pixel. It's not a Magic type sim of actual P and N material.
"Wire" is any non-black pixel where the specific color is not meaningful for
the simulation. "No wire" is a black pixel.

The behavior of pixels in a running simulation is determined entirely by:

- Adjacency rules for what constitutes a continuous wire.
- Adjacency rules for when wires cross without connecting.
- The specific "V" shape used for NAND gates including the non-black pixels
  and the required black pixels around them, plus the input and output
  connection pixels. This is a primitive shape and does not emerge as a result
  of other rules.

When a simulation is running, the only logic states for a wire are 0, 1, or ?.
Other states aren't simulated, aside from E (error, such as two drivers on the
same wire) which is only simulated to the extent that it prevents the simulation
from running.

## Status

v1 works end to end: Verilog in, a Circuit Artist PNG out, checked by a built-in pixel-level checker. Targets the
single-layer kernel levels (halfadder, fulladder, adder4bit, decoder1, decoder2, decoder_2bit, sevenseg, shift1,
shift2, barrel1). All 10 pass in CA (Steam beta v1.1); see `TODO.md` for level, commit and result.

v2 adds row placement (each cell in its own rectangle) and sequential cells (D flip-flop, D latch, RS latch). The 9
memory-chapter levels build from `examples/<level>.v` and pass in the real game via `ca_cli`: latch_door, dlatch,
dflipflop_with_enable, dff_w_r, register4, photo, combo_detector, registerfile and npu1 (the NPU-P0, a 1-bit CPU with
four registers). Multi-layer images are not supported yet.

## Writing Verilog for CA

- Top module `top` (or `--top`), ports named, ordered and sized as in the level script.
- Flip-flops: `always @(posedge clk)`, with enables and **synchronous** resets as usual (`if (rst) q <= 0; else if
  (e) q <= d;`); they become logic in front of a rising-edge `CA_DFF`. Not supported (synthesis stops with a
  message): `negedge` clocks, asynchronous set/reset, initial values (`reg q = 0`).
- Latches: an incomplete `always @*` (`if (e) q = d;`) becomes a `CA_DLATCH`. A set/reset latch written as
  `always @* if (S) Q = 1; else if (R) Q = 0;` becomes a `CA_RSLATCH` when S and R are inputs or register outputs.
- Primitives: any CA cell can be instantiated by name to force a mapping, e.g. `CA_RSLATCH u(.S(s), .R(r), .Q(q));`
  or `CA_NOR2 g(.A(a), .B(b), .Y(y));` (the list with pin names is `casynth/synth/ca_cells_lib.v`). Use it for an
  RS latch with computed S/R, and for a clock made by a gate: yosys turns `posedge ~(a | b)` into a negative-edge
  flip-flop, which is rejected; an instantiated `CA_NOR2` keeps the clock positive (`examples/combo_detector.v`).
- Make D settle before the clock edge: the levels change inputs while the clock is low and raise it in the next test
  row. A level without a clock input needs a clock that does not race the data (see `examples/photo.v`,
  `examples/combo_detector.v`).

## Circuit Artist code

The repo is at <https://github.com/lets-all-be-stupid-forever/circuit-artist.git>

This is the ultimate source of truth for the rules that determine the shape
of NAND gates, how wires connect or cross each other, and other critical things
for generating a design.

## Prerequisites

- Python 3.10+ and Pillow (`pip install -r requirements.txt`)
- [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite) for `yosys`
- A clone of the CA repo for level files

Environment variables:

- `CASYNTH_YOSYS` - path to the yosys executable (on this machine `R:/oss-cad-suite/bin/yosys.exe`; its DLL
  directories are added to the subprocess `PATH` automatically, so a plain shell works).
- `CASYNTH_CA_CLI` - path to the fork's `ca_cli` (the real game simulator; needs a desktop session). Designs with
  state are judged by it.
- `CASYNTH_CA_REPO` - used by the tests to locate the CA clone (default `../circuit-artist`); the CLI itself takes
  `--level` paths.

## Quick start

```bat
set CASYNTH_YOSYS=R:/oss-cad-suite/bin/yosys.exe
python -m casynth build examples/halfadder.v ^
    --level ../circuit-artist/assets/default_mod/levels/kernels/halfadder.lua -o out/halfadder.png
python -m casynth check out/halfadder.png ^
    --level ../circuit-artist/assets/default_mod/levels/kernels/halfadder.lua
```

`build <design.v> (--level <lua> | --ports <spec>) -o <png> [--netlist <json>] [--nand-only] [--seed N]
[--max-retries N] [--top NAME] [--ca] [--ca-root DIR] [-v]` synthesizes (or reads `--netlist`, a yosys JSON of CA cells), places, routes, writes the PNG
and checks it. `--ports "a:in:1,b:in:1,sum:out:1"` gives the ports in declaration order instead of a level file.
A design with state (any flip-flop or latch) is judged by the game through `ca_cli`, so it needs `--level`;
`--ca` sends a combinational design to the game as well. `--ca-root` (below) also applies when `build` judges a
design with state without `--ca`.
`check <png> (--level | --ports) [--netlist <json>] [--top NAME] [--vectors N] [--seed N] [--ca] [--ca-root DIR]`
verifies an existing PNG. A design with state (sequential cells in `--netlist`, or without `--netlist` a loop through
NAND gates in the PNG) gets extraction and DRC only; the game judges it with `--ca`.
Exit codes: 0 pass; 1 bad input, failed check, or a game verdict other than PASS (FAIL, CIRCUIT_ERROR, LUA_ERROR,
TIMEOUT, ABORTED, no `RESULT:` line); 2 routing did not converge; 3 unverified: a design with state passed extraction
and DRC but the game did not judge it (`build`: `CASYNTH_CA_CLI` is not set; `check`: no `--ca`).

`check ... --ca` additionally runs the PNG in the real Circuit Artist simulator through the fork's `ca_cli` (it opens a small window; `--hidden` just hides it) (`casynth/cagame`; set `CASYNTH_CA_CLI` to its path; needs a desktop session; `--root` is inferred when the level sits under a `default_mod` directory, otherwise give `--ca-root`). Exit 0 only if both the Python checker and the game pass.

Tests: `python -m unittest discover -s tests -t . -v` (tests needing yosys or the CA clone skip when yosys is neither at `CASYNTH_YOSYS` nor on `PATH`, or the CA clone is missing).

## Pipeline

`casynth/` packages, in flow order:

1. `portspec` - ports from a level `.lua` or a `--ports` string; computes the left-edge pin positions.
2. `synth` - yosys with a CA-cell genlib (`ca_cells.genlib`, or `ca_nand.genlib` with `--nand-only`) via ABC;
   flip-flops and latches map to the sequential tiles; set/reset latches are recognised as `CA_RSLATCH`.
3. `cells` - one hand-drawn tile per cell type in `cells/*.tile`.
4. `place` - rows of cells, each in its own rectangle: logic-depth initial rows, then simulated annealing.
5. `route` - 2-px lattice, A* plus PathFinder negotiated congestion, crossings; inputs enter from the
   north, outputs leave to the south. On failure the row and cell gaps near the congestion grow and placement
   is refined.
6. `render` - RGBA PNG (CA misreads RGB PNGs, see `BUGS.md`).
7. `checker` - extracts nets/crossings/NANDs from the PNG per CA's rules, runs DRC, and evaluates the circuit
   against the level's test cases (or the netlist) with vectors; designs with state skip the evaluation (the game
   judges them).
8. `cagame` - runs the PNG on its level in the real game via `ca_cli` (the judge for designs with state).

Research and design notes: `docs/research/`, the spec in `docs/superpowers/specs/`, the archived plan in `docs/plans/`.

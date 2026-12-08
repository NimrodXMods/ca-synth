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
Sequential logic and multi-layer images are not supported yet.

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
[--max-retries N] [--top NAME] [-v]` synthesizes (or reads `--netlist`, a yosys JSON of CA cells), places, routes, writes the PNG
and checks it. `--ports "a:in:1,b:in:1,sum:out:1"` gives the ports in declaration order instead of a level file.
`check <png> (--level | --ports) [--netlist <json>] [--top NAME] [--vectors N] [--seed N]` verifies an existing PNG. Exit codes: 0 pass, 1 bad input or
failed check, 2 routing did not converge.

`check ... --ca [--ca-root DIR]` additionally runs the PNG in the real Circuit Artist simulator through the fork's `ca_cli` (it opens a small window; `--hidden` just hides it) (`casynth/cagame`; set `CASYNTH_CA_CLI` to its path; needs a desktop session; `--root` is inferred when the level sits under a `default_mod` directory, otherwise give `--ca-root`). Exit 0 only if both the Python checker and the game pass.

Tests: `python -m unittest discover -s tests -t . -v` (tests needing yosys or the CA clone skip when yosys is neither at `CASYNTH_YOSYS` nor on `PATH`, or the CA clone is missing).

## Pipeline

`casynth/` packages, in flow order:

1. `portspec` - ports from a level `.lua` or a `--ports` string; computes the left-edge pin positions.
2. `synth` - yosys with a CA-cell genlib (`ca_cells.genlib`, or `ca_nand.genlib` with `--nand-only`) via ABC.
3. `cells` - one hand-drawn tile per cell type in `cells/*.tile`.
4. `place` - logic-depth initial placement, then simulated annealing.
5. `route` - 2-px lattice, A* plus PathFinder negotiated congestion, crossings; inputs enter from the
   north, outputs leave to the south. On failure the grid is widened and placement refined.
6. `render` - RGBA PNG (CA misreads RGB PNGs, see `BUGS.md`).
7. `checker` - extracts nets/crossings/NANDs from the PNG per CA's rules, runs DRC, and evaluates the circuit
   against the level's test cases (or the netlist) with vectors.

Research and design notes: `docs/research/`, the spec in `docs/superpowers/specs/`, the archived plan in `docs/plans/`.

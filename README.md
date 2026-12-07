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

It is currently BROKEN, NOT WORKING, and needs redesign. In particular I'm
unsure if the only "physical" cell type should be NAND, or if larger standard
cells should be used even if they don't get optimized at the NAND level.

I think it might be possible to use larger cells to make synthesis easier
and have yosys just do the gate optimization prior to generating netlists
with the larger cells.

For larger cells I'm currently assuming that XOR is probably the largest
gate that needs a standard "hardware" cell.

## Circuit Artist code

The repo is at <https://github.com/lets-all-be-stupid-forever/circuit-artist.git>

This is the ultimate source of truth for the rules that determine the shape
of NAND gates, how wires connect or cross each other, and other critical things
for generating a design.

## Prerequisites

- [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite) with `yosys` on your PATH
- On this machine, `run.bat` sources `R:\oss-cad-suite\environment.bat`

## Quick start

```bat
run.bat
```

Or manually:

```bat
call R:\oss-cad-suite\environment.bat
cd /d R:\gitrepos\nand-synth-example
yosys synth.ys
```

## Synthesis flows

Two equivalent approaches produce NAND-only netlists:

| Script               | ABC mapping                | Techmap                                           | Output           |
| -------------------- | -------------------------- | ------------------------------------------------- | ---------------- |
| `synth.ys` (primary) | `abc -genlib NAND2.genlib` | `inv_to_nand.v` folds genlib `inv` → `NAND2(a,a)` | `nand_netlist.v` |

## Source design

`design.v` implements:

- `sum  = a ^ b`
- `cout = a & b`

## Technology files

- `NAND2.genlib` — ABC technology library (NAND2 + helper `inv` for the mapper)
- `inv_to_nand.v` — techmap used by `synth.ys` to eliminate genlib inverters

## Expected output

After a successful run of `synth.ys`, `stat` should report **7 NAND2 cells** and **0 inverters**. Both netlists preserve the half-adder truth table across all four input combinations.

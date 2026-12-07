# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Verilog → Circuit Artist (CA) flow. CA "hardware" is a PNG: black `(0,0,0)` = no wire, any other color = wire. Simulation behavior comes only from pixel adjacency rules (connect vs. cross) and a fixed "V"-shaped NAND primitive with required surrounding black pixels and input/output connection pixels. Wire states are 0, 1, ?, plus E (e.g. two drivers), which only halts the sim.

**Source of truth for CA rules** (NAND shape, wire connect/cross adjacency): https://github.com/lets-all-be-stupid-forever/circuit-artist — check it rather than guessing pixel rules.

**Status: the project is broken and pending redesign.** Open question: keep NAND2 as the only physical cell, or add larger standard cells (likely up to XOR) and let yosys optimize before mapping to them.

## Pipeline

1. **Synthesis (yosys)** — `synth.ys`: reads `design.v` (top module `top`, a half adder), generic `synth`, then `abc -genlib NAND2.genlib` (NAND2 + a helper `inv` that ABC's mapper needs), then `techmap -map inv_to_nand.v` folds `inv` into `NAND2(a,a)`, flattens, and writes `nand_netlist.{v,blif,json}`. Expected `stat`: 7 NAND2, 0 inverters. `not_to_nand.v` (maps `$_NOT_` → `$_NAND_`) is an alternative techmap not used by `synth.ys`.
2. **Place & route (Python)** — `ca_place_route.py` reads the NAND-only BLIF and emits a pixel-accurate PNG. Structure, in order: `BlifParser` → `Placer` (coarse grid with routing channels, `RudyCongestion` estimate) → `RouteEngine` (`TrackAllocator`, `CorridorGraph`, `MazeRouter`, rip-up/repair via `CongestionOracle`) → `Canvas` stamping `GateStamp`s per `Orientation`; `CaPlaceRoute` orchestrates and expands placement when routing fails. Enforced invariants: distinct nets keep ≥1 black pixel apart, wires never touch NAND core pixels, canvas dimensions padded to multiples of 8.

`nand_netlist.*` and `tb_top.vvp` are generated artifacts.

## Commands

Requires OSS CAD Suite (on this machine: `R:\oss-cad-suite\environment.bat`) and Pillow for the P&R script.

```bat
call R:\oss-cad-suite\environment.bat
yosys synth.ys
python ca_place_route.py nand_netlist.blif -o circuit.png [--channel N] [-v]
```

`run.bat` does the yosys step but `cd`s to a stale path (`R:\gitrepos\nand-synth-example`) — fix or run from this directory. There are no automated tests.

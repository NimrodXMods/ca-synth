# TODO

## Next
- [ ] IO pin positions: from example level `kernel.lua` files (`AddPortIn`/`AddPortOut`) derive exact pixel
      coordinates for each port/bit, and how ports map to a design's top-level ports. Note: `ca-rules.md` reports a
      3rd `AddPortOut`/`AddPortIn` argument selecting the right edge; the user reports pin placement isn't
      selectable — reconcile against the CA source.
- [ ] Pixel-rule checker (Python, stdlib + Pillow): extract nets, crossings, NANDs from a PNG per `ca-rules.md`;
      use it as the test oracle for everything below.

## Redesign (see docs/research/)
- [ ] Cell library: `ca_cells.lib` (NAND2, INV, AND2, OR2, NOR2, XOR2, XNOR2, MUX2; DLATCH, DFF, DFFR) + per-cell
      PNG tile and pin JSON; verify each tile with the checker. Constant 0/1 (TIE cells) still undecided.
- [ ] New `synth.ys` per `cell-library.md`; P&R reads `write_json` output.
- [ ] Router: 2-px lattice A* → PathFinder negotiated congestion → crossings as costed "vias" (no same-net 4-way
      junctions) → annealing placement → whitespace inflation on failure.
- [ ] IO routing: inputs fan in along the north, outputs leave along the south (see AGENTS.md Decisions).
- [ ] Timing: check net delay vs CA's 6000-tick limit; reset for sequential tiles (sim starts at X).

## Cleanup
- [ ] `run.bat` `cd`s to stale `R:\gitrepos\nand-synth-example`.
- [ ] README claims "two equivalent approaches" but the table lists one; `not_to_nand.v` is unused.

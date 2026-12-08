# TODO

## Next
- [ ] IO pin layout input: accept a port spec (name, width, direction, declaration order) — e.g. parsed from a
      level's `_Setup()` or given on the command line — and compute pin pixels per AGENTS.md; check the
      design's top-level ports match it.
- [ ] Pixel-rule checker (Python, stdlib + Pillow): extract nets, crossings, NANDs from a PNG per `ca-rules.md`;
      use it as the test oracle for everything below.

## Redesign (see docs/research/)
- [ ] Cell library: `ca_cells.lib` (NAND2, INV, AND2, OR2, NOR2, XOR2, XNOR2, MUX2; DLATCH, DFF, DFFR) + per-cell
      PNG tile and pin JSON; verify each tile with the checker. Constant 0/1 (TIE cells) still undecided.
- [ ] New `synth.ys` per `cell-library.md`; P&R reads `write_json` output.
- [ ] Router: 2-px lattice A* → PathFinder negotiated congestion → crossings as costed "vias" (no same-net 4-way
      junctions) → annealing placement → whitespace inflation on failure.
- [ ] IO routing: inputs fan in along the north, outputs leave along the south (see AGENTS.md Decisions).
- [ ] Placer sites are square, max(w,h) of the used tiles (`place/initial.py:_site_size`), so the 9-high
      XOR/XNOR/OR/NOR tiles (Task 14b) waste site area; halfadder grew 40x64 -> 48x72. Use rectangular sites
      (column width / row height) so the flat tiles pay off.
- [ ] Timing: check net delay vs CA's 6000-tick limit; reset for sequential tiles (sim starts at X).

## v1 manual acceptance (CA Steam beta v1.1)
Load each `out/<level>.png` on its level in CA and record pass/fail.
- [x] halfadder: PASS (user, 2026-12-07; loaded as noise — RGB PNG, fixed by RGBA output, see BUGS.md)
- [ ] fulladder: pending
- [ ] adder4bit: pending
- [ ] decoder1: pending
- [ ] decoder2: pending
- [ ] decoder_2bit: pending
- [ ] sevenseg: pending
- [ ] shift1: pending
- [ ] shift2: pending
- [ ] barrel1: pending

## Later (v2+)
- [ ] Sequential tiles: reference image of single-layer flip-flops and an RS latch (top half; bottom half is layer 2
      of a 2-layer design): https://images.steamusercontent.com/ugc/11002962073593500034/3992045FEC1BD1B8F23558F4F93BB9B64C802E86/
- [ ] Multi-layer output: CA supports up to 3 layers (`MAX_LAYERS`, common.h:19), stored as tiles of one PNG
      (alpha-encoded magic, img.c:1170-1174), with per-layer wire R/C (`r_per_w`/`c_per_w`). Research how layers
      interconnect before using them for routing. v1 is single-layer. (the user, 2026-12-07)

## Cleanup
- [ ] `run.bat` `cd`s to stale `R:\gitrepos\nand-synth-example`.
- [ ] README claims "two equivalent approaches" but the table lists one; `not_to_nand.v` is unused.

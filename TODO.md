# TODO

## Next
- [x] IO pin layout input: port spec from a level `.lua` or `--ports` (`casynth/portspec`); netlist ports checked.
- [x] Pixel-rule checker (`casynth/checker`): extract + DRC + vector evaluation; used as the test oracle.

## Redesign (see docs/research/)
- [x] Cell library: `ca_cells.genlib` + per-cell tiles in `cells/*.tile`, verified with the checker. TIE cells added.
      DLATCH/DFF/DFFR are still open (Later).
- [x] New yosys flow (`casynth/synth`) reading `write_json` output.
- [x] Router: 2-px lattice A* -> PathFinder -> crossings as costed vias -> annealing placement -> widen on failure.
- [x] IO routing: inputs fan in along the north, outputs leave along the south.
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
- [x] Old experiment removed (`ca_place_route.py`, `synth.ys`, `NAND2.genlib`, `run.bat`, ...).

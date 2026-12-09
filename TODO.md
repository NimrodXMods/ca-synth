# TODO

## Next
- [x] IO pin layout input: port spec from a level `.lua` or `--ports` (`casynth/portspec`); netlist ports checked.
- [x] Pixel-rule checker (`casynth/checker`): extract + DRC + vector evaluation; used as the test oracle.

- [ ] ca_cli upstream: draft PR #21 on the original repo (https://github.com/lets-all-be-stupid-forever/circuit-artist/pull/21), head `feat/ca-cli` on the fork; leave the branch there (the user, 2026-12-08). Any ca_cli change goes on `feat/ca-cli` and is pushed to the fork so it shows in the draft PR. The user is asking the CA dev whether to fold a headless/CLI mode into the main executable and how to separate the graphics calls the sim path still makes (ca_cli opens a window because of them); until that is settled, ca_cli is ca-synth's testing tool and only needs to keep working (the user, 2026-12-08). Survey of the graphics calls on the sim path: `docs/research/ca-headless-notes.md`.
- [x] Real-game check: `check --ca` / `casynth/cagame` run the PNG in CA via `ca_cli`; `tests/test_ca_e2e.py` passes all 10 v1 levels + gates_extra (2026-12-07).

## Redesign (see docs/research/)
- [x] Cell library: `ca_cells.genlib` + per-cell tiles in `cells/*.tile`, verified with the checker. TIE cells added.
      Sequential tiles (DFF, DLATCH, RSLATCH) added in v2 Task 4; no DFFR: synchronous resets are logic in front of D.
- [x] New yosys flow (`casynth/synth`) reading `write_json` output.
- [x] Router: 2-px lattice A* -> PathFinder -> crossings (costed) -> annealing placement -> widen on failure.
- [x] IO routing: inputs fan in along the north, outputs leave along the south.
- [x] Placer sites are square, max(w,h) of the used tiles, so the 9-high XOR/XNOR/OR/NOR tiles (Task 14b) waste
      site area; halfadder grew 40x64 -> 48x72. Done in v2 Task 3: row placement, each cell in its own rectangle
      (`casynth/place/rows.py`); the site grid is gone.
- [ ] Timing: check net delay vs CA's 6000-tick limit (no v2 level hit `TOOSLOW`; `npu1`, 62 cells, passes).
      Reset for sequential tiles: the memory levels start with reset rows or `2` outputs; all 9 pass in the game.
      Flip-flops and latches power up X, not 0: a row expecting 0 before any clock edge passes only because CA reads
      an X output as 0 (docs/research/ca-rules.md, IO pins). `npu1`'s first row (rst=1, clk=0, y=0) is one; the
      reset itself is first exercised by the clk=1 row after it.
- [ ] Timing margin: `combo_detector`'s shift-chain hold margin against clock skew is unmeasured. It passes in the game,
      but a different placement or routing could change the skew and break it.

## v1 manual acceptance (CA Steam beta v1.1)
Load each `out/<level>.png` on its level in CA and record level, commit and result (spec section 7).
All 10 v1 levels pass in CA on the current tiles (redrawn in a690ef9, Task 14b) -- v1 accepted (the user, 2026-12-07).
- [x] halfadder: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07).
      Past: PASS on the build from 036b420 (RGB, loaded as noise but passed; the user,
      2026-12-07); the RGBA rebuild from 3ce8ed6 loaded correctly (the user, 2026-12-07). Pre-redesign tiles.
- [x] adder4bit: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07).
      Past: PASS on the build from 3ce8ed6 (the user, 2026-12-07). Pre-redesign tiles.
- [x] fulladder: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] decoder1: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] decoder2: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] decoder_2bit: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] sevenseg: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] shift1: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] shift2: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] barrel1: PASS on the current tiles (build from a690ef9; out/*.png unchanged through 94ab110) (the user, 2026-12-07)
- [x] gates_extra (no CA level; OR2/NOR2/XNOR2/BUF/TIE1 test design, out/gates_extra.png from 94ab110): PASS,
      checked manually in CA (the user, 2026-12-07)

## v2 manual acceptance (pending the user's in-game check)
Built on branch `v2` (merged into `main`, 2026-12-08) with `python -m casynth build examples/<level>.v --level <kernels>/<level>.lua -o out/<level>.png`;
every one already passes in the game via `ca_cli` (`CA: RESULT: PASS`). Load each `out/<level>.png` on its level in
CA and record level, commit and result.
- [ ] latch_door (CA_RSLATCH from a plain set/reset `always @*`)
- [ ] dlatch
- [ ] dflipflop_with_enable
- [ ] dff_w_r (synchronous reset with priority over enable)
- [ ] register4
- [ ] photo (one flip-flop clocked by the button)
- [ ] combo_detector (RS latch for the last button, 4-bit history clocked on the release)
- [ ] registerfile
- [ ] npu1 (NPU-P0, the user's target design)

## Later (v2+)
- [x] Sequential tiles: reference image of single-layer flip-flops and an RS latch (top half; bottom half is layer 2
      of a 2-layer design): https://images.steamusercontent.com/ugc/11002962073593500034/3992045FEC1BD1B8F23558F4F93BB9B64C802E86/
      Done in v2 Task 4 from the image's first, single-layer row (the PNG is a 2-layer CA image).
- [ ] Multi-layer output: CA supports up to 3 layers (`MAX_LAYERS`, common.h:19), stored as tiles of one PNG
      (alpha-encoded magic, img.c:1170-1174), with per-layer wire R/C (`r_per_w`/`c_per_w`). Research how layers
      interconnect before using them for routing. v1 is single-layer. (the user, 2026-12-07)
- [ ] Wire-delay check: CA rejects over-long nets (`STATUS_TOOSLOW`, sim.c:570-612, SIM_MAX_WIRE_DELAY 6000);
      the checker does not model it. Add a crude Elmore estimate before designs get large (v1 nets are far below). Deferred until a design actually
      hits it (the user, 2026-12-08).
- [x] Level parser: accept `2` (don't-care) test tokens; reject width 0 (v2 Task 1).
- [ ] Level parser: ignore AddPort calls inside Lua comments.
- [x] Placement: make the logic-depth DFS iterative (recursion limit near ~1000 levels) (v2 Task 1).
- [x] Build time: `npu1` builds in about 50 s (was 205 s): integer-indexed A* over flag arrays, per-`route_net` cost
      memo; all 19 levels give bit-identical PNGs (`tools/bench_routes.py compare`), so no game re-judging was needed.
      Fail-fast `RouteParams.patience` exists but is opt-in (no value fits adder4bit and npu1; the user, 2026-12-08).
      Spec: `docs/superpowers/specs/2026-12-08-router-speed-design.md`; plan: `docs/plans/2026-12-router-speed.md`.
- [x] Routing robustness (the user, 2026-12-08): qrouter-style clean-up pass (`RouteParams.cleanup_*`) and tighter
      tiles with pin copies (drawings approved by the user, 2026-12-09); report `docs/reports/2026-12-routing-robustness.md`,
      spec `docs/superpowers/specs/2026-12-08-routing-robustness-design.md`, plan `docs/plans/2026-12-routing-robustness.md`.
      Game: all 19 levels + cells pass (2026-12-09).
- [ ] Feedthroughs (reserve routing gaps inside rows before routing, sized from a demand estimate; graywolf `feedest.c`
      idea) and pin-strip room (the north band where input nets leave the pin strip is `npu1`'s congestion). Deferred.
- [ ] Routing regressions in the report (14 builds, canvas or crossings worse than checkpoint-1): notably npu1@1
      crossings 228 -> 399; registerfile canvas up on seeds 1-2 (29760 -> 35904, 27776 -> 29952); combo_detector@3
      crossings 8 -> 16 and +46% time hidden by the 0.5 s noise floor; dff_w_r and dflipflop_with_enable recur.
- [ ] Follow-up idea: the clean-up commits the stalled negotiation's detour-heavy routes (npu1's stuck state already
      had ~410 crossings). Options: an earlier clean-up, or a post-clean-up crossing polish.
- [ ] Deferred until the v3 abutted pcell slices exist (larger cell counts, large cell size differences; the user,
      2026-12-08): analytic/quadratic placement (nextpnr `placer_heap` / SimPL) and an overlap-penalty placer
      (TimberWolf `twmc`); the router's centroid `bias_cost` can go with the layout-quality work.
- [ ] Tests: add a NAND(X,0)=1 evaluator regression test; attach outward stubs to every tile pin in all 8
      orientations. (Deferred minors from the v1 reviews, 2026-12-07; the strict anneal cost decrease on adder4bit
      and the incremental-vs-full cost check are in `tests/test_place.py` since v2 Task 3.)

## v3 direction: datapath macros (the user, 2026-12-08)
Idea: keep word-level structure instead of flattening it to gates, and build it from abutting bit-slices, the way
the user lays out CA designs by hand (copy-paste cells that line up so their wires connect at the edges).
Terms: abutment, bit-slice, parameterized cell / module generator (memory compiler is the classic case), hard macro,
datapath (structured) placement, bus routing.
- [ ] Bit-slice tiles: the user already has abuttable artwork; copy each slice into its own PNG and convert it to a
  `.tile` (needs a PNG -> tile converter and a tile notion of edge pins that must line up with the next slice).
- [ ] Keep structure in synthesis: pass yosys word-level cells (`$add`/`$alu`, n-bit `$dff` groups, `$mux` of width
  n) through as macros instead of letting `synth` flatten them (like v2's named CA primitives).
- [ ] Module generator: given n, tile a slice tile into an n-bit macro (carry/chain pins connected by abutment).
- [ ] Macro-first placement: place the few large macros first with bus pins facing each other; anneal only the glue
  logic around them.
- [ ] Bus routing: reserve bus-width corridors between macros (e.g. an 8-bit bus = 17 px with 2-px pitch) and route
  the bits as a bundle.

## v2 follow-ups (deferred review minors, 2026-12-08)
- [ ] Commit an annealer stress test (incremental vs from-scratch cost, empty rows, left/top gaps, larger move range);
  the reviewers ran one outside the repo. The annealer is the most intricate code on the branch.
- [ ] widen: assert or document the precondition "no empty rows" (IndexError otherwise; unreachable from build).
- [ ] Annealer quality: rotation is only allowed when the row height is kept (a lone/tallest non-square cell can't
  rotate); size-floor rejections count as tried moves in refine; east-band widen grows the longest row's last gap.
- [ ] Tests: v1 resynthesis compares only cell-type counts; e2e runs the game twice per level; share test constants
  via a tests helper instead of importing from test_e2e; test_place.py takes ~14 s; checker partial-mask tests thin.
- [ ] check: `format_report` says "sequential design" also when the skip came from a loop-only PNG; `check --ca` should
  use the same CASYNTH_CA_CLI existence check as build.
- [ ] Parser: easyAddTest `bits("2..")` (don't-care) is not parsed (no level uses it); unused `_bits` port param.

## Cleanup
- [x] Old experiment removed (`ca_place_route.py`, `synth.ys`, `NAND2.genlib`, `run.bat`, ...).

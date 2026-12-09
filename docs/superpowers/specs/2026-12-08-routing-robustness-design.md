# Routing robustness and tighter tiles: design

Date: 2026-12-08. Status: draft for the user's approval. Builds on `checkpoint-1` (tag, 033a0c2) and the router speed
work (`docs/superpowers/specs/2026-12-08-router-speed-design.md`).

## Intent

The user's priorities before most of v3 are build speed and layout quality (the user, 2026-12-08). Two problems
remain after the router speed work:

- **A stuck first routing attempt costs time and area.** npu1 seed 1 still fails its first attempt in about 37 s and
  then needs a widening. adder4bit takes 49 PathFinder rounds, 40 of them stuck at 2 overused resources.
- **The combinational tiles are larger than they need to be, and every pin can be reached from one side only.**
  Inputs are on the left and outputs on the right, while the preferred routing style brings inputs in from the north
  and takes outputs out to the south. Almost every net has to bend to reach a pin.

This project adds a clean-up pass to the router, tightens the combinational tiles, and lets a tile offer several
access points (pin copies) for the same pin. All three change layouts, so the levels are judged in the game once at
the end.

## Evidence (probe, 2026-12-08)

Findings are in the scratchpad (`probe/findings.md`) and summarised in `TODO.md`.

- **Stuck states move around.** The overused spots in npu1's stuck first attempt and adder4bit's plateau change from
  round to round (npu1: 138 distinct keys over 45 rounds, 18 nets). They are rarely at a pin.
- **A clean-up from the stuck state works.** It reroutes the nets holding overused resources with other nets'
  same-resource use forbidden, crossings still allowed.
  - npu1 at round 59: rerouting the two holders alone fails. Ripping up the blocker too and trying the other order
    reaches zero overuse in 4 reroutes and 0.7 s, with no widening.
  - adder4bit: 4 of 10 stuck snapshots are fixed by blockers alone, and 4 more by also ripping the 4 nets with the
    most nodes in the stuck region (0.5–1 s each).
  - One adder4bit snapshot (round 20) did not clear even with 12 nets ripped (about 2800 reroutes, 67 s), so the
    clean-up needs a budget.
  - Wire length and crossings of the cleaned-up routes are comparable to round 48's.
- **Rows have spare vertical tracks.** At most 66% of the free columns through any npu1 row are used. The
  congestion is in the north band where input nets leave the pin strip, so reserving room inside rows (feedthroughs)
  would not help today. Feedthroughs and extra pin-strip room are deferred (the user, 2026-12-08: "other stuff may
  change anyway").
- **Failing first attempts are rare.** Seeds 2–6 of npu1 and 2–4 of adder4bit and registerfile all route at the
  first attempt.

## Goals

1. **Clean-up pass (the user chose option 1A, 2026-12-08).** When PathFinder stalls, and before it gives up, try a
   transactional clean-up that can reach a legal routing without widening.
2. **Tighter combinational tiles.** Redraw INV, NAND2, AND2, BUF, OR2, NOR2, XOR2, XNOR2, MUX2, TIE0 and TIE1 as small
   as the rules allow. The user's 7×5 inverter is the reference.
3. **Pin copies (the user, 2026-12-08).** A tile may offer several access points for one pin. Each copy's connecting
   wire is drawn only when the routing uses that copy.
4. **Report and judge.** Compare canvas, crossings, wire length and build time for all 19 levels against
   `checkpoint-1`, and judge all 19 in the game.

## Non-goals and anti-goals

- **Non-goals:**
  - No feedthroughs and no extra pin-strip room (deferred).
  - No analytic or overlap-penalty placer (deferred until the v3 abutted pcell slices exist; the user, 2026-12-08).
  - No changes to the sequential tiles (DFF, DLATCH, RSLATCH). They are copies of the user's reference image and only
    the game can judge them.
  - No new dependency.
- **Anti-goals:**
  - A level that passed the game at `checkpoint-1` fails it now.
  - A clean-up that can make a legal routing worse, or that hangs a build.
  - A tile that works in one orientation or with one set of used copies but not another.

## Approaches considered

- **Clean-up pass, when it runs:**
  1. On a stall and before giving up. *Chosen (the user, 2026-12-08).* It helps npu1 and adder4bit and changes
     nothing for levels that never stall.
  2. Only at `max_iters`, just before widening. Smaller, but adder4bit keeps its 49 rounds and npu1 still spends its
     whole first attempt.
- **Extra pin-strip room:** deferred (above).
- **Pin copies:**
  1. Copies that are always drawn, i.e. dead-end stubs. Simple, but they waste space and need the edge rule relaxed
     everywhere.
  2. Copies drawn only when used (the user's notation). *Chosen.* No dead stubs, and on the inverter it costs no tile
     size.

## Design

### 1. Clean-up pass

- **Where:** in `casynth/route/pathfinder.py`, inside `_Negotiation.run`, using `route_net` with a hard cost function.
- **When it runs:**
  - The first time the stall count (rounds since the last new best score, the same score as `patience`) reaches
    `RouteParams.cleanup_after`, default 8. That is above registerfile's largest stall of 6, so levels that recover
    on their own are not touched.
  - Again each time the stall reaches a further multiple of `cleanup_after`.
  - Once more after the last round, before `RoutingFailed` is raised.
  - `cleanup_after=None` turns it off, which gives today's behaviour bit for bit. The equivalence tests against the
    frozen reference router use that.
- **Hard cost:** the normal negotiated cost, except that a (node, resource) another net holds costs `math.inf`. A
    straight pass over a node whose *other* resource is held stays legal and keeps `cross_cost`.
- **Algorithm:** transactional, within a budget.
  1. Snapshot `occ`, `hist`, `used` and `edges`.
  2. `S` = nets holding an overused resource, sorted.
  3. **Step A:** rip up all of `S`, then reroute them one at a time in sorted order with the hard cost.
  4. **Step B:** if a net fails, find its blockers: the nets holding resources on that net's path under the normal
     negotiated cost. Rip them up as well, and retry with the failed net first, then the others. Try up to
     `cleanup_orders` (default 4) orderings, rotating which failed net goes first.
  5. **Step C:** if that fails too, add the `cleanup_neighbours` (default 4) nets with the most nodes inside the
     bounding box of the overused nodes, grown by `bbox_margin`. Repeat A and B once.
  6. **Commit or restore:** stop at any point with zero overuse and every net routed, and commit; `run` then returns.
     Otherwise, or once `cleanup_budget` (default 200 `route_net` calls per clean-up) runs out, restore the snapshot
     and carry on negotiating.
  7. **No effect on negotiation:** `pres_fac` and history are not changed by a clean-up attempt.
- **Determinism:** same inputs, same result. No randomness, and every ordering is derived from sorted net ids.
- **Logging:** `on_round` stays as it is. With `-v`, the build prints one line per successful clean-up: round,
  number of reroutes and seconds.

### 2. Pin copies

**Tile notation** (extends `cells/*.tile`; the user's notation, 2026-12-08):
- `#`: wire, always drawn.
- Capital pin letter: the pin's primary access point. Always drawn, exactly one per pin, at an even coordinate on
  the tile edge.
- Lowercase pin letter at an even coordinate on the edge: a **copy** of that pin, drawn only when the routing uses
  it.
- Lowercase pin letter anywhere else: a **stub pixel**, drawn only when needed to connect a used copy.
  - A copy's stub is the smallest set of that letter's lowercase pixels that 4-connects the copy to the always-drawn
    wire of the pin's net. Touching that wire at more than one pixel is fine: on the inverter, stub (0,1) touches
    both the A bar and the primary A.
  - The loader computes the stubs. A copy with no such set, or with two different smallest sets, is an error.
- Comments: lines starting with `#` followed by a space are header or comment lines. The loader keeps `# cell:` and
  `# pins:` and ignores the rest. The user's example uses this.

**Tile rules** (`Tile.validate` plus the tile tests):
- Size is odd in both dimensions. Primary pins and copies sit at even coordinates on the edge.
- The edge rule is relaxed for stub pixels only. A stub pixel may sit on the edge at an odd coordinate. That is
  safe because routing outside a tile paints only even-row/even-column pixels plus the pixel straight out from a
  pin. Other wire on the edge must still be a pin or a copy.
- For every subset of copies (each copy used or not) and in all 8 orientations:
  - the NAND count is right;
  - all drawn access points of a pin are one net, and different pins are different nets;
  - the truth table is correct (combinational tiles).

  This is what the probe ran on the inverter: 16 subsets × 8 orientations, all passing.
- **Test cost:** enumerate every subset up to 2^10 subsets per tile. Above that, test all-used, none-used, each
  single copy, and a fixed-seed sample of 256 subsets. Record which tiles are sampled. (The designer's call.)

**Worked example: the inverter, 7×5** (the user's drawing, adapted to even coordinates). The gate's three centre
pixels are at (3,1), (4,2) and (3,3). The A bar is column 1. A copies are at (0,0) and (0,4), Y copies at (6,0) and
(6,4). Lowercase pixels are drawn only when needed:
```
# cell: CA_INV
# pins: A=in Y=out
a.....y
a#.#..y
A#..#.Y
a#.#..y
a.....y
```

**Router:**
- **Terminal groups:** each cell pin becomes a group: its primary node plus its copy nodes. All are reserved for the
  pin's net, as pin nodes are today. Level IO pins stay single nodes. Reaching any node of a group satisfies the
  group.
- **Tree start:** the tree starts from the net's first group, sorted as today. All of that group's nodes are tree
  nodes from the start, because they are connected inside the tile.
- **Joining a group:** when a branch reaches a node of a group, every node of that group joins the tree as a
  possible source for later branches. A net may therefore pass *through* a cell's pin copies: a free feedthrough on
  an input, or free fan-out on an output.
- **Degree rule:** unchanged (no node reaches degree 4).
- **Leaving a corner copy:** `Lattice.edge_ok` already lets a pin node leave its tile toward any neighbour outside
  the tile, so a corner copy can be left in either outward direction, and the router chooses. The gutter stays as it
  is. Leaving a corner paints only the pixel straight out (north or west of (0,0), say). Its diagonal neighbour
  outside the tile is never painted, because routing paints even-row/even-column pixels and the pixels between
  adjacent nodes. (Builder-check answer, the designer's call.)
- **Copy usage:** a copy is used if a routed edge touches its node. The primary is always drawn.
- **`resources_used`:** charges "hv" on the group nodes the net actually uses.
- **Crossing count:** `count_crossings` stays correct when given every terminal node.

**Renderer:** draws the always-drawn wire of each tile, plus, for each used copy, the copy pixel and its stub
(oriented like the tile).

**Placer:** the cost estimates (HPWL, RUDY, crossing proxy) use each pin's primary location. That is cheap and
deterministic. The builder may switch to the nearest copy if measurement shows a clear gain; record the choice.

**Checker:** unchanged. It extracts the finished PNG.

### 3. Tighter tiles

- **What to redraw:** the combinational tiles (INV, NAND2, AND2, BUF, OR2, NOR2, XOR2, XNOR2, MUX2, TIE0, TIE1). Each
  should be as small as the rules allow, with pin copies wherever they fit without growing the tile: inputs on the
  west side and the north and south corners or edges, outputs on the east side and corners.
- **If copies would need a larger tile,** draw both a tight version and a version with copies, and keep whichever
  gives the better overall result in the 19-level comparison.
- **NAND2:** the game puts its input sockets at odd offsets (rows 1 and 3 of the 4×5 box), so its pins need a short
  jog to reach even coordinates.
- **The user approves the drawings** before the routing work builds on them (the user, 2026-12-08: "other tiles drawn
  for your review"). This is a planned stop.
- **Tile sizes at checkpoint-1:** INV 9×7, NAND2 9×7, AND2 13×7, BUF 13×7, OR2 13×9, NOR2 17×9, XOR2 17×9,
  XNOR2 23×9, MUX2 15×13, TIE0 3×5, TIE1 9×7.

### 4. Verification

- **Tile tests:** every tile, every subset of copies, every orientation, as in the rules above.
- **Unit tests:**
  - Pin groups: a net reaches the copy nearer to its other terminals; a net passes through two copies of one input;
    unused copies are not drawn.
  - Clean-up: a constructed stuck state is resolved; a failed clean-up restores the exact prior state;
    `cleanup_after=None` matches the reference router.
- **Bench:** `tools/bench_routes.py` at seeds 1–3 for all 19 levels against `checkpoint-1`, reporting per level and in
  total: canvas size, crossings, wire length (add a `wire` count to the build's `nets:` line or to the bench record),
  widenings and wall time.
  - **Acceptance proposal:** total canvas area and total crossings no worse than checkpoint-1's, and no level's
    build time more than 20% worse.
  - Any level that gets worse on canvas or crossings is listed for the user to decide.
  - A mixed or failing result does not stop the work. The branch is finished with the comparison report, and the
    user decides at merge time whether to keep it. Tight and with-copies tile variants stay selectable until then.
    (The designer's call.)
- **Game:** all 19 levels through `ca_cli` (`python -m unittest tests.test_ca_e2e -v` with `CASYNTH_CA_CLI` set),
  plus `tests/test_ca_cells_e2e.py` for the redrawn tiles. This needs a desktop session; ask the user before running
  it. Every level must PASS.

## Left to the builder

- Data structures for terminal groups. The `Lattice` API may change as long as every caller and test is updated.
- The exact blocker definition (Step B) and the neighbourhood size, within the defaults above.
- How the bench records wire length.
- Task order. A sensible one: tile notation and loader → pin groups in the router and renderer → tile drawings
  (user review) → clean-up pass → bench comparison → game run.

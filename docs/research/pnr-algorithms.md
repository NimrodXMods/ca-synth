# Place-and-route algorithms for ca-synth

Target: Circuit Artist (CA) pixel image. One routing layer; the routing grid is the
pixel grid; distinct nets need at least 1 black pixel between them; a fixed crossing
pattern stands in for a via. Designs: tens to a few thousand NAND2 (plus maybe small
macros). Constraint: Python standard library + Pillow.

Reference clones (shallow, no submodules) live in `R:\gitrepos\pnr-refs\`:
`nextpnr`, `qrouter`, `graywolf`. VTR was not cloned (very large); its ideas are
summarised from the PathFinder/VPR literature and match nextpnr router2 closely.

> Verify the crossing pixel pattern and the NAND stamp against the CA source
> (github.com/lets-all-be-stupid-forever/circuit-artist) before coding the router's
> crossing primitive. This document treats a crossing as an opaque fixed-size tile.

---

## 1. Diagnosis of the current `ca_place_route.py`

Architecture (2400 lines): `BlifParser` -> `Placer` (layered coarse grid +
`RudyCongestion`) -> `RouteEngine` (`TrackAllocator` assigns trunk rows/cols,
`CorridorGraph` + `MazeRouter._astar` per segment, `CongestionOracle`, a bespoke
`_repair` loop with `_rip_up_batch`, `_rotate_input_trunk`, input-trunk special
cases) -> `Canvas`.

Why it likely fails:
- **Hard blocking instead of negotiation.** Foreign wire pixels are treated as
  walls (`_cell_passable`, `clearance_ok`). Early nets take the best space and later
  nets have no path; rip-up is heuristic (pick blockers, reroute in some order)
  rather than converging by cost. This is the classic sequential-router trap that
  PathFinder was invented to escape.
- **Separation checked at pixel level during search.** "Is this pixel at least one
  pixel from any other net" is a neighbourhood test that depends on direction and
  on the net's own pixels, so A* states are not independent. That is fragile.
- **No crossings used as a first-class move**, so a single layer is effectively
  planar and many netlists are simply unroutable without huge detours.
- Many special cases (input trunks, bus jogs, chain_sinks) instead of one cost model.

## 2. Survey: what fits a single-layer pixel grid with crossing "vias"

### Placement

| Algorithm | Idea | Fit for ca-synth |
|---|---|---|
| Simulated annealing (VPR, graywolf TimberWolf, nextpnr `placer1`) | Random swap/move cells, accept by Metropolis, cost = HPWL (+ congestion). Adaptive range limit and temperature. | **Best primary choice.** Simple, pure Python OK for <= a few thousand cells (incremental HPWL), handles any cost term you add (e.g. predicted crossings, RUDY). |
| Analytic / quadratic (nextpnr `placer_heap`, SimPL, RePlAce) | Solve sparse linear systems minimising squared wirelength (bound-to-bound net model), then spread and legalise; iterate with anchors. | Good quality and fast at scale, but needs a sparse solver (CG is ~60 lines in pure Python, fine). **Good optional initial placement** for SA at >1000 cells. Overkill for tens of gates. |
| Force-directed | Cells pulled by springs to connected cells, repelled by density. | Cheap seed; similar to quadratic without the solver. Acceptable as a seed, weak at the end. |
| Min-cut / recursive bisection (graywolf `mincut`, Breuer, FM/KL) | Partition the netlist recursively onto the region. | Good global structure, decent seed; pure Python FM is easy. Rarely better than SA here. |
| Levelised / topological columns (what ca-synth does now) | Columns by logic depth. | Very natural for combinational NAND logic and keeps signal flow left-to-right; **keep as SA seed**, not as final answer. |
| Detailed placement / legalisation (Tetris, Abacus, nextpnr strict legaliser in `placer_heap.cc`, `detail_place_core.cc`) | Snap to legal sites, then local swaps / window permutations. | Needed only if you use analytic placement. With SA on a site grid the placement is always legal. |

### Routing

| Algorithm | Idea | Fit |
|---|---|---|
| Lee / BFS maze | Wavefront on grid, guaranteed shortest if a path exists. | Works but slow; superseded by A*. |
| A* maze | Lee + admissible heuristic (Manhattan). | **Core search primitive.** Use with costs, not hard blocks. |
| PathFinder negotiated congestion (VPR, nextpnr `router2`) | Route all nets allowing resource sharing; node cost = (base + hist) * present_overuse_penalty; after each iteration bump history on overused nodes and grow present factor; rip up and reroute all (or only illegal) nets until no overuse. | **Best fit.** Exactly solves "who gets the scarce pixels". Requires the resource to be a discrete node with capacity 1, which is achieved with the coarse grid of §3. |
| Classic rip-up and reroute (qrouter stage 2/3, nextpnr `router1`) | Route sequentially; on failure rip up colliding nets (`find_colliding`, `ripup_colliding`) and requeue. | Works, less robust than PathFinder; the current code is in this family. Useful as a final clean-up stage. |
| Channel / track routing (left-edge, dogleg, Yoshimura-Kuh; graywolf `twsc` global + channel) | Cells in rows, wires in channels between rows, tracks assigned by interval graph. | Elegant for row-based standard cells and 2 layers (H in one layer, V in another). **On one layer every H/V intersection is a crossing**, so it degenerates into "crossing everywhere". Usable as a fallback structured style (crossing-tile at each H/V meet) but wasteful. |
| Planar / single-layer routing (river routing, planarity testing) | Route without crossings. | General netlists are not planar; only useful for bus-like segments. Not a primary method. |
| Steiner tree construction (graywolf `steiner.c`, FLUTE, RSMT) | Decompose multi-pin nets into trees. | Use the "grow from existing tree" approach (route each sink to the nearest pixel already on the net), as router2 does per arc. |

**Crossings as vias:** treat the crossing as an expensive transition, exactly as a
multi-layer maze router treats a via (qrouter `ViaCost`, nextpnr base cost of a pip).
Two good models:
A two-layer (H/V) model does not fit, because CA wires turn freely in one plane.
Use instead a
*Crossing edge*: from routing node `n` moving in direction `d`, if the node(s)
   ahead are occupied by exactly one other net running perpendicularly and the
   crossing tile is legal there, a special edge jumps over it with cost `C_cross`.
   Crossings are then a resource shared with the crossed net, so mark the crossed
   net's pixels as "crossing-locked" (it may not bend there).

## 3. Reading notes from reference code

### nextpnr (`R:\gitrepos\pnr-refs\nextpnr`)
- `common/route/router2.cc` (1925 lines) — PathFinder. Copy:
  - per-wire state `curr_cong`, `hist_cong_cost` (line ~99-117);
  - cost function `score_wire_for_arc` (line ~464-495):
    `base * hist * (1 + overuse*curr_cong_weight)`; the `bias_cost` term pulls a net
    toward its centroid;
  - per-net bounding box with margin (`setup_nets`, line ~198-204) to limit search;
  - `update_congestion` (line ~1246-1284): `hist += (curr_cong-1)*hist_weight` for
    overused wires;
  - main loop around lines ~1748-1853: route, update congestion, multiply
    `curr_cong_weight` each iteration (init 0.5..5.0, see `Router2Cfg` ~1908);
  - arcs are routed per sink, reusing the net's existing wires as sources;
  - only nets with overuse (or failed) are ripped up in later iterations.
- `common/route/router1.cc` — simpler rip-up-and-reroute A*: `route_arc(arc, ripup)`
  ~471, `ripup_net/ripup_wire/ripup_pip` ~188-289. Good model for a final
  "force legal" pass.
- `common/place/placer1.cc` — SA. Copy: adaptive range `diameter *= 1-0.44+Raccept`
  and temperature schedule by acceptance ratio (lines ~325-346, Swartz/VPR
  schedule); `try_swap_position` ~471 with incremental cost delta ~535
  (`lambda` blend of timing and wirelength — use wirelength + congestion).
- `common/place/placer_heap.cc` — analytic: header comment lines 1-40 explains the
  flow; `build_equations` ~906 (bound-to-bound net model), `solve_equations` ~1003,
  `CutSpreader` ~1504 / `cut_region` (recursive cut-based spreading), strict
  legaliser, outer loop ~255 ("stop when solved HPWL > 0.8 * legal HPWL").
- `common/place/detail_place_core.cc` — incremental bounding-box HPWL bookkeeping
  for moves, useful pattern for Python.

### qrouter (`R:\gitrepos\pnr-refs\qrouter`)
Gridded detailed maze router (Tim Edwards). Closest in spirit to a pixel grid.
- `qrouter.c`: `dofirststage` ~985 (route all nets in order, skip failures),
  `dosecondstage` ~1213 (rip up colliding nets with `ripup_colliding` ~1090,
  `route_net_ripup` ~1149, retry with effort), `dothirdstage` ~1410 (cleanup
  reroute of every net), `doroute` ~1579, `route_segs` ~2016.
- `maze.c`: `eval_pt` ~1358 is the cost function: segment cost, via cost, jog
  (direction change) cost, crossover cost, and `ConflictCost` for forcing through
  other nets (allowed but penalised — a mini-negotiation); `find_colliding` ~864,
  `ripup_net` ~1186; `set_drc_blockage` / `clear_drc_blockage` ~1137-1152 are how it
  reserves spacing around placed wires — the direct analogue of the CA 1-pixel gap.
- Cost knobs in `qrouter.h` / `qconfig.c` (`SegCost`, `ViaCost`, `JogCost`,
  `XverCost`, `BlockCost`, `ConflictCost`). Copy the idea of a jog (bend) cost: it
  produces far cleaner CA images and fewer clearance conflicts.

### graywolf / TimberWolf (`R:\gitrepos\pnr-refs\graywolf`)
- `src/twsc/` standard-cell SA placer + global router: `uloop.c` (inner annealing
  loop), `ucxx1.c`/`ucxx2.c` (single-cell move / pairwise swap), `utemp.c` and
  `newtemp.c` (temperature schedule), `findcost.c` (wirelength cost), `rowevener.c`
  (row length balancing), `feedest.c` (feedthrough estimation), `globroute.c` /
  `steiner.c` (global routing with Steiner trees).
- `src/twmc/` macro-cell placer: `overlap.c`/`penalties.c` (overlap penalty in the
  cost, an alternative to legal-only moves — useful if macros of different sizes are
  added).
- `src/mincut/` recursive min-cut partitioning seed.
- Key idea: feedthroughs (gaps reserved inside rows for vertical wires) — in CA terms,
  reserve routing columns between cell columns sized from congestion estimates.

### VTR (not cloned; read online)
`vpr/src/place/` (SA placer, `place.cpp`, move generators) and
`vpr/src/route/route_timing.cpp` / `connection_router.cpp` (PathFinder with
`pres_fac` growth ~1.3-2x per iteration, `acc_fac` history, `bb_factor`). Same
algorithms as nextpnr; nextpnr is the more readable source.

## 4. Recommendation for ca-synth

### Key modelling step: a coarse routing lattice
Route on a **lattice of pitch 2 pixels**: routing node (i, j) is pixel (2i+ox, 2j+oy);
pixels between adjacent nodes are the wire body when a net uses that edge. With
pitch 2, two different nets on two different nodes are automatically separated by
at least 1 black pixel *as long as diagonal adjacency is also checked* (CA
connectivity is 4-neighbour; verify whether diagonal touch connects. If it does not,
pitch 2 is enough; otherwise forbid two nets on diagonally adjacent nodes by making
that a soft conflict). Result: **each lattice node has capacity 1**, which is
exactly the resource model PathFinder needs. Cell pins are snapped to lattice
nodes by placing cell stamps at lattice-aligned origins, and the stamp's keep-out
(core + mandatory black border) is pre-marked as blocked nodes.

### Placement
1. Seed: current levelised (logic-depth) column placement, or for >1000 cells a
   quadratic seed (bound-to-bound + conjugate gradient, then simple cut spreading).
2. **Simulated annealing on a site grid** (sites = lattice-aligned cell slots with
   gutters). Moves: displace to random site within range limit, swap two cells,
   rotate/flip orientation (CA NAND has orientations; flipping reduces crossings).
   Cost = HPWL + w_c * RUDY congestion overflow (reuse `RudyCongestion`) +
   w_x * estimated crossings (count intersecting net bounding-box spines or
   two-pin MST segment intersections — cheap proxy). Schedule: VPR/nextpnr adaptive
   (`placer1.cc` ~325-346). Incremental cost per moved net.
3. Gutter sizing: after SA, compute per-row/column demand (RUDY) and widen
   gutters where demand > supply, then a short low-temperature SA (refine).

### Routing
1. **PathFinder over the lattice** (port of router2 core, minus timing):
   - per node: `occ`, `hist` (init 1), `base` (1; higher near cell pins to keep
     them clear);
   - cost(n) = (base + bend_cost_if_turn) * hist * (1 + pres_fac * max(0, occ+1-cap));
   - A* per sink, sources = all nodes already in the net's tree (Steiner by
     growth), sinks in order of distance; search bounded to net bbox + margin
     (grow the margin for failing nets);
   - iteration: route all nets; `hist += h_fac * overuse`; `pres_fac *= 1.5`
     (start 0.5); next iteration rip up only nets touching an overused node;
   - stop when no overuse; give up after N iterations -> grow gutters (placement
     expansion, which the current code already does) and retry.
2. **Crossings**: an extra A* edge "jump" across a node occupied by another net
   travelling perpendicularly (straight, no branch at that node). Cost `C_cross`
   (e.g. 8-20x base, tune) and require the crossing tile footprint to be free of
   third nets. Record crossings so the crossed net may not later turn or branch at
   that node (encode as hist bump or a lock flag). In PathFinder, a crossing is not
   overuse — it is legal sharing — so it does not raise `occ` of that node; but it
   should raise its cost for further crossings (capacity 1 crossing per node).
3. **Legalisation pass**: after convergence, expand lattice paths to pixels, stamp
   crossing tiles, run a pixel-level DRC (separation, crossing correctness, no
   touches to NAND cores). Any violation -> mark those nodes overused and resume
   PathFinder (qrouter stage 3 style cleanup).

### Staged implementation order
1. Data model + lattice: netlist, cell stamps aligned to lattice, pin nodes,
   blocked nodes; pixel DRC checker and a CA-simulation-free connectivity checker
   (flood fill per net) — build the checker first, it is the test oracle.
2. Simple placement: keep levelised placement, lattice-aligned, generous gutters.
3. A* on the lattice with hard blocking, no crossings; route a 7-gate half adder.
4. PathFinder negotiation (occ/hist/pres_fac); route designs of ~100 gates.
5. Crossing edges with cost; verify the crossing tile in CA itself.
6. SA placement with HPWL, then add RUDY and crossing-proxy terms, orientation moves.
7. Gutter adaptation loop (route fail -> widen congested gutters -> re-route).
8. Performance for thousands of gates: flat lists/arrays indexed by node id,
   `heapq`, incremental HPWL, bbox-limited search, rip up only illegal nets;
   optional quadratic seed.
9. Optional: macro cells (overlap-free SA with variable size sites, graywolf
   `twmc` style penalties).

All of this is standard-library Python (`heapq`, `random`, `math`, `array`) plus
Pillow for output.

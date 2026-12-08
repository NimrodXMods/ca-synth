# ca-synth v1 design: combinational Verilog → Circuit Artist PNG

Status: Approved (the user, 2026-12-07); implemented on branch v1-flow

Background research (read these; this doc does not repeat them):
- `docs/research/ca-rules.md` — CA pixel, crossing, NAND, IO-pin and sim rules with source citations.
- `docs/research/cell-library.md` — cell library recommendation.
- `docs/research/pnr-algorithms.md` — placement/routing survey and recommended algorithms.

Calls marked **(Claude's call)** were made by the assistant while writing this doc and may be overridden; everything
else was stated or agreed by the user in conversation on 2026-12-07.

## 1. Intent

Write a Verilog module for a Circuit Artist (CA) level and get a PNG that CA accepts as the solution: every level pin
connected to the right net, the circuit computing the right function. The existing `ca_place_route.py` was an
abandoned experiment and never worked; v1 is a fresh build of the flow.

The user chose to build the "real" placement and routing (simulated annealing + negotiated-congestion routing) now,
instead of a throwaway fixed-grid layout, accepting that it is more work. Starting with small combinational levels is
the point: they are small enough to debug the real algorithms on.

## 2. Roadmap (scope of this doc is v1 only)

| Version | Scope |
|---|---|
| **v1** | Combinational only: the smaller levels of the **aplusb**, **sevseg1** and **shifter** campaign groups, exactly the G2 list below. |
| v2 | The scaled-up combinational levels of those groups (e.g. `barrel32`, `amulb`, `decoder3`, `nega`, `amul2`/`amul3`, `comparator3`, `funnel_shifter`) — the user's "next version" (2026-12-07). Sequential: latch/flip-flop tiles, power-on reset; timing handled the toy way (slow clock), at most a crude worst-case delay report. |
| v3+ | Timing-aware optimisation, larger designs (performance work for thousands of cells). |

## 3. Goals, non-goals, anti-goals

**Goals (v1)**
- G1. Given a level's port declaration and a Verilog module with matching ports, produce a PNG that passes that level
  in CA.
- G2. Acceptance targets — this list is v1's finish line (user, 2026-12-07), in order: `halfadder`, `fulladder`,
  `adder4bit`; `decoder1`, `decoder2`, `decoder_2bit`, `sevenseg`; `shift1`, `shift2`, `barrel1`. Level files live in the CA clone at
  `assets/default_mod/levels/kernels/<name>.lua`.
- G3. A Python pixel-rule checker that, given a PNG and the expected port layout, extracts the circuit exactly as CA
  would and evaluates it. Every generated PNG must pass it before anyone opens CA.
- G4. Real algorithms: simulated-annealing placement and PathFinder negotiated-congestion routing with costed
  crossings on a 2-pixel lattice (per `pnr-algorithms.md`).

**Non-goals (v1)**
- Sequential logic, clocks, resets, timing analysis or optimisation.
- Performance for large designs (anything beyond a few hundred cells).
- Ports on the RIGHT edge — treated as not working (user decision, see `AGENTS.md`).
- Layout compactness beyond "routes reliably"; no area targets.
- Reusing `ca_place_route.py` code. It stays in the repo as reference until v1 replaces it, then is deleted.

**Anti-goals** (would count as failure even if output is produced)
- A PNG that only *looks* right: anything not verified by the checker against the expected function.
- Silent electrical hazards: two nets touching, a same-net 4-way junction (CA reads it as a crossing and splits the
  net), wire on a NAND core, an unconnected NAND pin, two drivers on one net.
- Hand-placed / hand-routed fixes in the output. Every pixel comes from the tool.

## 4. Constraints

- **CA version:** the user tests on the Steam "beta" branch, v1.1. The clone's `main` (commit `1c0e624`) reports
  `CA_VERSION "v1.1.0"` (`src/common.h:17`), so the checker's rules come from the same version. Re-check this if
  either side updates (the repo also has a `dev` branch).
- **CA rules are fixed** by the CA source (read-only clone at `R:\gitrepos\circuit-artist`); see `ca-rules.md`.
  Key ones for this design: 4-neighbour connectivity only (diagonals never connect); a wire pixel with wire on all 4
  sides is a crossing; NAND = 3-pixel core + required black box, 4 orientations, sockets one pixel outside the box;
  image padded to a multiple of 8.
- **Level pins** (`level_api.c:9-34`): all on the left edge, x = 0. First port starts at y = 4; bit i at y + 2i;
  next port starts at (previous port's last pin y) + 8. Inputs and outputs share one sequence, in declaration order.
  Direction is named from Lua's side: `AddPortOut` / `input=false` = **circuit input**; `AddPortIn` / `input=true` =
  **circuit output**.
- **Single wire layer** for v1 (user, 2026-12-07). CA supports up to 3 layers joined by vias (`common.h:19`,
  `pixel_graph.c:69-92`, `img.c:1165-1175`); multi-layer output is deferred to later versions, where it should make
  routing of complex designs easier. Keep the lattice/route model extensible to a layer dimension (a via = one more
  move type, like a crossing), but build nothing for layers in v1.
- **Driverless wires read as 0.** CA drives every wire with no driver to 0 at sim start (`dispatch_lone_wires`,
  `sim.c:65-77`, called at `sim.c:551`). CA's own `shift1` solution uses this for a constant-0 output.
  (`ca-rules.md` §4 previously said such wires stay X; corrected.)
- **Dependencies:** Python 3 standard library + Pillow only. Yosys (OSS CAD Suite) for synthesis. Tests use stdlib
  `unittest` (Claude's call — no pytest dependency).
- **Repo structure policy** (`AGENTS.md`): shared code in `common/`; a component imports only itself and `common/`.

## 5. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | SA placement + PathFinder routing on a 2-px lattice, crossings as costed jumps. | Compact, the code we need long-term; more work and tuning before the first PNG works. |
| B | Fixed grid: cells in logic-depth columns, one horizontal track per net, vertical taps crossing everything. | Guaranteed routable, fast to build; area grows with nets × columns, throwaway for bigger designs. |
| C | Patch `ca_place_route.py`. | Rejected: its core model (other nets are hard walls) is the reason it fails. |

The user picked A (2026-12-07): "It's more of a pain but that's part of the reason for starting relatively simple."

## 6. Design

### 6.1 Pipeline

```
level .lua ──► portspec ──────────────────────────────┐
design.v ──► yosys (synth.ys) ──► netlist.json ──► netlist ──► place ──► route ──► render ──► out.png
                                                                                         │
                                         checker ◄── out.png + portspec + netlist ◄──────┘
```

CLI (Claude's call on the name/shape): `python -m casynth build design.v --level <path/to/level.lua> -o out.png`,
plus `python -m casynth check out.png --level <...> [--netlist netlist.json]`. Alternative to `--level`:
`--ports "a:in:4,b:in:4,sum_a_b:out:4"` (order = declaration order).

### 6.2 Components (Claude's call on layout)

```
casynth/
  common/      geometry, image model (wire bitmap), port-spec and netlist data types, CA rule constants
  portspec/    parse level Lua → ordered port list → pin pixel coordinates
  synth/       run yosys, read write_json output into common netlist types
  cells/       tile library: load tile sources, generate rotations/mirrors, pin tables
  place/       initial placement + simulated annealing
  route/       lattice, A*, PathFinder, crossings
  render/      paint tiles + routed wires + level-pin stubs into a PNG
  checker/     PNG → CA-equivalent circuit → functional evaluation
  __main__.py  CLI driver (the only module allowed to import several components)
tests/         unittest suites per component + end-to-end level tests
cells/         tile source files (data, not code)
```

### 6.3 Port spec (`portspec`)

- Primary input: a CA level `.lua`. Three forms appear in the CA repo and all must be supported:
  1. Campaign combinational levels: `easyAddTest({ ports = { {name="a", width=4, input=false}, ... }, cases = {...} })`
     (`input=true` = circuit output). Registered via `AddPortIn`/`AddPortOut` in `shared/preload_chip.lua:100-112`.
  2. Direct calls in `_Setup()`: `AddPortOut(7, 'a', LEFT)`, `AddPortIn(7, 'b')`.
  3. `comb_level[[ conn out|in <width> <name> ... test <bits...> <name> ]]`
     (`assets/default_mod/shared/comb_level.lua`) — used by most v1 targets (halfadder, fulladder, sevenseg, the
     decoders, shift1, shift2). `test` values are MSB-first binary strings read with `tonumber(s, 2)`.
- Parsing is regex-level over the Lua text, not a Lua interpreter (Claude's call). Unsupported forms → clear error
  suggesting `--ports`.
- Also extract the level's test vectors where they are literal (`easyAddTest` `cases` with `bits("0101")`;
  `comb_level` `test` lines). Some levels generate cases in Lua loops (`makeCases()`, `math.random`); for those, no
  vectors are extracted and the checker compares against the yosys netlist instead.
- Output: ordered list of (name, width, direction, pin pixels).
- **Bit order:** pin i = bit i, LSB on top (`sim_port_read`, `sim.c:86-96`).
- Verilog top-level port names and widths must match the spec exactly; mismatch is an error before synthesis output is
  used.

### 6.4 Synthesis (`synth`, `synth.ys`)

- New yosys script replacing the current one: read design, `synth -top <top>`, ABC map to the v1 cell library, flatten,
  `write_json`. P&R reads JSON (keeps cell types and pin names), not BLIF.
- **v1 cell set:** NAND2, INV, AND2, OR2, NOR2, XOR2, XNOR2, MUX2, BUF (fan-out buffer). Area per cell = NAND count
  (optionally × a discount `k`, tunable). Format: genlib or Liberty — builder's choice; Liberty is the v2 direction
  because `dfflibmap` needs it.
- **Constants:** constant 0 = a driverless wire stub (CA drives it to 0). Constant 1 = INV of a constant-0 stub.
  Provide these as `TIE0` / `TIE1` tiles that the synth flow maps constant nets onto (`hilomap` or equivalent).
- A `--nand-only` path (lower every macro to NAND2) is kept for comparison/debugging (from `cell-library.md`).

### 6.5 Cell tiles (`cells/`)

- Each cell is a **prebuilt tile**: its NANDs plus internal wiring, inside a black keep-out ring, with pins as single
  pixels on the tile edge. Even a lone NAND2 is a tile, because raw NAND sockets sit on mixed pixel parities and need
  stubs out to the routing lattice.
- **Source format** (Claude's call): ASCII-art text files in `cells/` (`#` wire, `.` black, pin letters), diffable and
  reviewable, plus a small header with name, function (as a Python boolean expression or truth table) and pin
  directions. Render to bitmaps at load time.
- **Orientation:** base tile has inputs on the west, outputs on the east. All 8 rotations/mirrors are generated; the
  placer chooses. Valid because CA's wire rules are rotation-symmetric, the 4 NAND patterns are rotations of each
  other, and NAND is input-symmetric (so mirrors are fine).
- **Lattice alignment:** tile width and height are odd, pins at even offsets from the tile origin, tile origins on even
  pixel coordinates — so pins stay on lattice nodes in every orientation.
- **Verification:** every tile, in every orientation, is run through the checker and its extracted function compared
  with the declared function, as a unit test.

### 6.6 Routing lattice (shared model for place and route)

- Lattice node (i, j) = pixel (2i, 2j). A net using an edge between two adjacent nodes paints the pixel between them.
- Each node holds at most one net (capacity 1) → different nets are always ≥ 1 black pixel apart (diagonals don't
  connect in CA).
- Tile interiors and rings are blocked; pin pixels are the nodes where nets attach.
- Level pins (x = 0, y = 4 + 2i …) are lattice nodes on the left edge.
- **Level-pin routing convention (user):** circuit inputs fan in along the **north**; circuit outputs leave along the
  **south**. Concretely (Claude's proposal for implementing it): reserve a band above the cell area that input nets
  enter from the left edge and descend from, and a band below the cell area that output nets reach and run left
  along; the left-edge pin column itself is a reserved strip. Exact mechanism (hard reservation vs. cost bias) is the
  builder's.

### 6.7 Placement (`place`)

- Initial placement: logic-depth columns (inputs left, outputs right), cells in a site grid with gutters.
- Simulated annealing, adaptive schedule as in VPR / nextpnr `placer1`. Moves: displace within range limit, swap,
  change orientation. Cost = HPWL + w_c·congestion overflow (RUDY) + w_x·crossing estimate. Weights tunable.
- After SA, widen gutters where estimated routing demand exceeds supply; short low-temperature refine.
- v1 as built widens gutters only after a routing failure (widen-and-retry), not proactively after annealing (plan Task 13 / implementation choice).
- Deterministic given a seed (`--seed`, default fixed) so failures reproduce.

### 6.8 Routing (`route`)

- PathFinder (port of nextpnr router2's core idea, no timing): per-node occupancy, history cost, present-congestion
  factor growing each iteration; A* per sink growing a Steiner tree from all nodes already in the net; search bounded
  to net bounding box + margin (margin grows for failing nets); bend penalty. Iteration re-routes only nets on
  overused nodes.
- **Crossings:** an A* move that jumps over a node occupied by another net running straight through, perpendicular.
  Costs `C_cross` (tunable). Legal sharing, not overuse; at most one crossing per node; the crossed net may not turn or
  branch at that node, and the crossing's 4 arm pixels must belong to the two crossing nets only.
- **Same-net 4-way rule:** a net may never have wire on all 4 sides of one of its own pixels (CA would read it as a
  crossing and split the net). Router forbids degree-4 nodes in a net's own tree.
- No convergence after N iterations → widen gutters (back to placement) and retry; bounded number of retries, then fail
  with a congestion report.

### 6.9 Render (`render`)

- Paint tiles (chosen orientation), routed lattice paths and crossings into a bitmap; level-pin pixels at x = 0 are
  covered by their nets' wire.
- Canvas padded to a multiple of 8 in both dimensions. Colours: black (0,0,0) empty; any bright colour for wire
  (keep a few colours for readability: cell wire, routed wire, pins). Never near-black (CA treats gray < 1 as empty).
- PNG written with Pillow.

### 6.10 Checker (`checker`) — built first, the test oracle

1. **Extract** like CA does: wire bitmap (gray ≥ 1 = wire) → NAND detection (4 patterns, candidates = isolated wire
   pixel, erase cores) → 4-neighbour connectivity with crossing rule → nets.
2. **DRC:** errors for: unconnected NAND socket; two drivers on a net (NAND outputs and/or level circuit-input pins).
   Warning: level pin pixel not covered by wire (CA's soft error).
3. **Evaluate:** zero-delay functional simulation of the extracted NAND network with 0/1/X (CA's truth table:
   NAND(X,0)=1). Driverless nets are 0. Combinational loops in v1 are an error. An X on a circuit output is an error
   (CA's `ReadPort` would silently read only the value bit).
4. **Compare:** against the level's `cases` if available, otherwise against the yosys netlist exhaustively (≤ 16 input
   bits) or with N random vectors.
- Ground truth for the extractor's correctness: unit tests derived from `ca-rules.md` grids, plus CA's own passing
  reference solutions in the clone (`campaign_solutions/02_sevseg1`, `05_aplusb`, `06_shifter`, plain single-layer
  PNGs): the checker must extract them and pass them against their levels.

## 7. Testing and acceptance

- Unit tests per component (`python -m unittest`); checker tests come first.
- Tile tests: every cell × 8 orientations evaluates to its declared function.
- End-to-end tests: for each target level, Verilog in `examples/<level>.v` → PNG → checker passes against the
  level's `cases`.
- **Manual acceptance (user):** load each target PNG in CA on the corresponding level and confirm it passes. Record
  results (level, commit, pass/fail) in the plan or `TODO.md`.
- Checker regression: every reference solution in `campaign_solutions/` for the v1 level groups passes the checker.

## 8. Left to the builder

- Data-structure details, cost weights, annealing schedule constants, iteration limits.
- genlib vs. Liberty for v1.
- Exact tile drawings (subject to §6.5 rules) and tile size.
- Mechanism for the north-in / south-out bands (reservation vs. cost bias).
- How `--seed`, verbosity, and debug image dumps (e.g. congestion heat map) are exposed.
- Cleanup tasks in `TODO.md` (`run.bat`, README) when the new flow replaces the old one.

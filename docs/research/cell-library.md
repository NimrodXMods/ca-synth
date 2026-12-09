# Cell library decision: NAND2-only vs. macro standard cells

Status: recommendation (research, 2026-12). Scope: what the place-and-route (P&R)
stage places. Exact pixel rules are documented elsewhere; this doc only uses the
NAND footprint as a size unit.

## Recommendation (short)

Use a **small hybrid macro library**, but keep NAND2 as the base cell and the
unit of cost:

1. Combinational logic: ABC maps to a genlib that has `NAND2`, `INV` and a
   handful of macros (AND2, OR2, NOR2, XOR2, XNOR2, MUX2, AOI21/OAI21 only if
   they prove useful). The area of each macro is its NAND count. Logic is still
   optimized at the AIG level, so we do not lose NAND-level optimization.
2. After mapping, cells stay as macros through P&R. Each macro is a prebuilt,
   hand-verified pixel tile with fixed pins. P&R routes between tiles only.
3. Sequential logic: **always macros, never left to ABC.** Map `$_DFF_*`,
   `$_DLATCH_*` with `dfflibmap` (or `techmap`) to a hand-built D latch and a
   master/slave D flip-flop, with timing checked in CA itself.
4. Keep a flag `--nand-only` that techmaps every macro to its NAND netlist
   (`macros_to_nand.v`), so the current NAND-only flow stays available as a
   reference and for verification.

Why: the routing in CA is the hard part, not the gate count. A macro hides its
internal nets (XOR = 4 NANDs, 6 internal net segments, 1 fan-out of 3) inside a
tile that was solved once and tested once. That reduces the netlist size the
router sees by about 2x-4x on arithmetic logic, and it removes the race-prone
feedback loops from the router entirely.

## Facts that drive the decision

- **CA NAND footprint** (`circuit-artist/src/nand_detection.c`, `pd_list`): a
  4x5 (or 5x4 for Up/Down) pattern with 4 orientations. Two inputs on one side
  (1 pixel outside, rows 1 and 3), the output on the opposite side (row 2). It
  needs black pixels around it. With clearance a NAND takes about 6x7 pixels.
- **Gate delay is not fixed.** `dist_graph.c: find_gate_delay` computes
  `ceil(R_gate * (ctotal + 0.5*c_gate) + fixed_gate_delay)`, where `ctotal`
  comes from an Elmore RC tree over the driven wire (`elmore.c`). So **long
  wires and high fan-out make a gate slower.** A macro with short internal
  wires has small, predictable delays; the same gates spread out by a router
  do not. This is the main argument for macros on timing-sensitive structures
  (latches, flip-flops, XOR glitch paths).
- Wire states include `E` (two drivers), which halts the sim. Feedback loops
  that oscillate or race are visible as wrong values, not as errors.

## Yosys / ABC mapping

### genlib vs. liberty

| | `abc -genlib` | `abc -liberty` |
|---|---|---|
| File format | SIS genlib (`GATE name area O=expr; PIN ...`) | Liberty `.lib` |
| Combinational mapping | yes | yes |
| Flip-flops | no (ABC maps comb. logic only) | no for ABC; flops go through `dfflibmap -liberty` |
| Timing data | crude per-pin delays | full tables, but we have no real data |
| Effort to write | very small | larger, verbose |

ABC never maps flip-flops in either mode; yosys passes them through. In both
cases sequential cells are a separate step. Recommendation: **one Liberty file
`ca_cells.lib`** for everything (comb. + `ff`/`latch` groups), because
`dfflibmap` needs Liberty anyway and one file avoids two sources of truth for
pin names. Keep `NAND2.genlib` only as long as the migration needs it. If
writing Liberty is too heavy at first, a genlib for comb. cells plus a
`techmap` file for flops is an acceptable first step.

### Area values steer the mapping

ABC maps for delay first and then recovers area; with no `-D` target, area
recovery is what decides between cells of equal depth. Set:

    area(macro) = NAND_count(macro) * k,   k in [0.8, 1.0]

- `k = 1.0`: ABC picks a macro only when it costs no more NANDs than the loose
  gates. You get the NAND-optimal result, and macros are "free" groupings.
- `k < 1.0` (e.g. 0.85): small discount for "routing already solved". ABC then
  prefers macros even when they add a NAND or two. Tune with real P&R results.
- `INV` area: 1 (it is a NAND with tied inputs). Do not set it to 0, or ABC
  scatters inverters.
- Do not give a macro an area lower than the sum of its parts by a lot; ABC
  will then duplicate logic to use it.

Delay values in the library: set all pins to 1 unit per NAND level of the
macro (XOR = 2 levels after input inversion is shared, MUX = 2). They are only
used for ties; CA's real delay depends on wiring.

### Keeping NAND-level optimization

ABC builds an AIG from the whole cone and optimizes it (`strash; dc2; ...`)
*before* technology mapping. The library only affects the final cover. So
adding macros does not cost logic optimization; it only changes how the
optimized AIG is cut into cells. To confirm, compare `stat` NAND equivalents
from both flows (`--nand-only` vs. macro) on the test designs; the macro flow
should be within a few percent.

Do not use `-fast` in the final flow (current `synth.ys` uses it); use the
default script or a custom `-script` with `&dc2; &nf` / `amap` for area.

### Proposed `synth.ys` changes

```
read_verilog design.v
hierarchy -check -top top
synth -top top -flatten
# sequential: map generic flops/latches to CA macros
dfflegalize -cell $_DFF_P_ 01 -cell $_DLATCH_P_ 01   # only the kinds we build
dfflibmap -liberty ca_cells.lib
# combinational: NAND-optimized AIG, covered with macros
abc -liberty ca_cells.lib          # (or -genlib ca_cells.genlib)
opt_clean
# optional: lower everything to NAND2 for the reference flow
# techmap -map macros_to_nand.v ; techmap -map inv_to_nand.v
techmap -map inv_to_nand.v         # still fold INV -> NAND2(a,a) unless an INV tile exists
clean
stat -liberty ca_cells.lib
write_json  netlist.json           # P&R should read JSON (keeps pin names)
write_blif -gates -conn netlist.blif
```

Notes:
- `dfflegalize` turns flops with resets/enables into the supported kinds plus
  logic (enable becomes a MUX2 in front of D). Start with `$_DFF_P_` and
  `$_DLATCH_P_`; add `$_DFF_PN0_` (async reset) later if needed.
- P&R must read cell types and pin names, so prefer `write_json` over BLIF
  (BLIF `.gate` works too, but JSON keeps port directions).
- Fix `run.bat` stale path while touching this.

## NAND cost vs. routing

| Cell | NANDs | Internal nets | Pins (in/out) | Value as a macro |
|---|---|---|---|---|
| NAND2 | 1 | 0 | 2/1 | base cell |
| INV | 1 | 0 | 1/1 | tiny, just `NAND2(a,a)`; keep as a tile so the tie is pre-drawn |
| AND2 | 2 | 1 | 2/1 | low |
| OR2 | 3 | 2 | 2/1 | medium |
| NOR2 | 4 | 3 | 2/1 | medium |
| XOR2 | 4 | 3 (one with fan-out 3) | 2/1 | **high** |
| XNOR2 | 5 | 4 | 2/1 | high |
| MUX2 | 4 (3 + shared INV on S) | 3 | 3/1 | **high** |
| AOI21 / OAI21 | 4-5 | 3-4 | 3/1 | low, ABC rarely needs it; skip at first |
| Half adder | 5 (XOR 4 + AND reuse = 5) | 4 | 2/2 | high for arithmetic |
| Full adder | 9 | ~8 | 3/2 | **high** (ripple adders dominate many designs) |
| D latch | 4 (+1 INV for D') | loop | 2/1 (or 2/2 with Q') | **required** |
| D flip-flop (master/slave) | 8-9 | loops | 2/1 | **required** |

The worth of a macro is roughly (internal nets removed from the router) x
(how often ABC or the design uses it). Every internal net that the router does
not see is one fewer chance of a routing failure or a long, slow wire. Fewer,
bigger cells cost some wasted area (tile corners), which is cheap in CA.

Multi-output cells (HA, FA) are not chosen by ABC from a genlib/liberty.
Get them with yosys `extract_fa` (finds full/half adder structures) followed by
`techmap` to `CA_FA`/`CA_HA` before `abc`, or by `techmap` on `$add` / `$alu`
in the source. Treat this as phase 2.

## Sequential logic

CA has no flop primitive. Build them from NANDs with feedback, as fixed tiles:

- **D latch (gated, level-sensitive)**: 4 NANDs plus an INV for D. Standard
  SR-latch core with two gating NANDs. Transparent when `E=1`.
- **D flip-flop**: master/slave pair of D latches with inverted enables (about
  9 NANDs), or the classic 6-NAND edge-triggered DFF (three SR latches). The
  6-NAND version is smaller but has more timing races between its loops; the
  master/slave version is easier to reason about when delays depend on wire
  length. **Start with master/slave**; try the 6-NAND one only if area matters.

Timing and race concerns:
1. **Delays depend on wiring (Elmore).** Inside a tile the wiring is fixed, so
   the tile can be verified once in CA and reused. If a router placed these
   NANDs, every instance would have different delays and could break.
2. **Clock skew.** The clock net is long and has high fan-out, so its delay is
   large and differs per flop. With master/slave flops, hold violations happen
   when data from one flop reaches the next flop before its clock edge arrives.
   Mitigations: (a) route the clock as a balanced tree with buffer tiles
   (BUF = 2 NANDs) to limit fan-out per segment; (b) add a minimum
   data-path delay check in P&R; (c) as a simple fallback, use a two-phase
   non-overlapping clock (two latch enables) for designs that allow it.
3. **Initial state.** Latches start in `?` (unknown). Provide a flop with
   reset (`$_DFF_PN0_`) so the sim leaves `?` in a known way; otherwise
   unknown values can stay forever in feedback loops.
4. **Glitches.** XOR and MUX paths can glitch; a level-sensitive latch can
   catch a glitch while transparent. Flops (edge) are safer than raw latches;
   keep latch use for designs that ask for them explicitly.
5. **Oscillation.** Combinational loops from user code are not cells; reject
   them in synthesis (`check -assert`).

## Footprint and pin convention

> **Superseded in part (2026-12-09).** Tiles now carry pin copies and stubs on the ring (copies are extra access
> pixels of a pin, drawn only when routing uses them), and NAND2/AND2/MUX2 have inputs on the north/south edges.
> The "inputs west, outputs east" and "black 1-px ring except at pins" lines below describe the original plan; see
> the tile notation in `AGENTS.md` and the exit rule in `docs/research/ca-rules.md` (section "Tile pin copies").

- **Grid:** each macro occupies a rectangle whose width and height are
  multiples of a pitch `P` (start with P = 8 px, matching the canvas padding
  rule). Placement then works on a coarse grid of P-size slots, same as now.
- **Orientation:** signal flow left to right. Inputs on the **west** edge,
  outputs on the **east** edge. Clock / enable pins on the **south** edge
  (lets a clock tree run in horizontal channels below cell rows). This matches
  CA's "Right" NAND pattern (inputs west, output east).
- **Pin positions:** each pin is one pixel on the tile boundary, placed on
  even rows from the top, at least 2 px apart (so different nets keep at least
  one black pixel between them). Pin rows are fixed per cell and listed in the
  library metadata.
- **Keep-out:** the outer ring of the tile (1 px) is black except at pin
  pixels. Routing may not enter a tile. Tiles can abut, because each keeps its
  own black ring.
- **Rotations:** at first, none (only "Right"). Mirroring/rotation can come
  later; it complicates pin tables and the 4 NAND patterns must all be used.
- **Library format:** each cell = a small PNG (drawn and verified in CA) plus
  a JSON sidecar:

```json
{ "name": "CA_XOR2", "w": 16, "h": 16, "nands": 4,
  "pins": { "A": {"dir":"in","side":"W","y":3},
            "B": {"dir":"in","side":"W","y":11},
            "Y": {"dir":"out","side":"E","y":7} },
  "verified": "ca-sim, all 4 input combos, worst-case delay = N ticks" }
```

  The P&R script stamps the PNG instead of generating NANDs per gate. A unit
  test should load each tile, run it in CA (or in a small Python model of the
  CA rules) for all inputs, and check the truth table.

## Proposed cell list

Phase 1 (enough for any design):

| Cell | Function | Pins |
|---|---|---|
| CA_NAND2 | !(A&B) | A, B -> Y |
| CA_INV | !A | A -> Y |
| CA_BUF | A (2 NANDs; for fan-out/clock trees) | A -> Y |
| CA_AND2 | A&B | A, B -> Y |
| CA_OR2 | A\|B | A, B -> Y |
| CA_NOR2 | !(A\|B) | A, B -> Y |
| CA_XOR2 | A^B | A, B -> Y |
| CA_XNOR2 | !(A^B) | A, B -> Y |
| CA_MUX2 | S?B:A | A, B, S -> Y |
| CA_DLATCH | Q follows D while E=1 | D, E(south) -> Q |
| CA_DFF | Q <= D on rising C | D, C(south) -> Q |
| CA_DFFR | DFF with active-low async reset | D, C, RN(south) -> Q |
| CA_TIE0 / CA_TIE1 | constants | -> Y |

Phase 2: CA_HA, CA_FA (via `extract_fa`), AOI21/OAI21 only if `stat` shows ABC
would use them often, NAND3/AND3 if wide gates are common.

Constants: CA has no constant source pixel known to this doc; a TIE cell can be
`NAND2(x, NAND2(x,x))` style tricks only if some net is known. Check with the
pixel-rules doc; if CA offers input pins with fixed values, use those instead.

## Precedents

- **Minecraft redstone compilers** (e.g. MCHPRS's redpiler, ``Redstone``
  HDL projects, "MCHDL"-style yosys flows): commonly use yosys + ABC to map
  onto a small set of hand-built redstone gate "cells" (torch NOT/NOR,
  repeater, comparator-based XOR, latches from repeater locking), then place
  and route those cells on a grid. Same lesson as here: hand-built, pre-tested
  tiles for each gate type and for memory; a grid with routing channels
  between cell rows; delay depends on wire length (redstone repeaters), so
  sequential cells are always prebuilt.
- **Turing Complete**: the player builds from NAND and then unlocks
  components (NOT, AND, OR, XOR, adders, latches, registers) that become
  black-box cells. This is the same "NAND base + macro library" idea.
- **Logic World / Nandgame / Logisim**: all give latches and flip-flops as
  built-in or user-built sub-circuits rather than asking the user to wire
  feedback loops each time.
- **Real ASIC flows** (OpenROAD, Qflow with osu/sky130 libraries): small
  libraries of a few dozen cells, area numbers in Liberty steer ABC, flops via
  `dfflibmap`. Our proposal is a minimal version of this.

(These precedents are summarized from general knowledge of those projects;
links were not re-checked in this pass.)

## Risks and open points

- Wasted area: macro tiles have fixed size; small designs may be larger than
  NAND-only. Acceptable in CA.
- Tile verification needs a way to run CA on a tile (headless sim or a Python
  re-implementation of the pixel rules). Plan this before drawing many tiles.
- Area discount `k` needs tuning with real P&R runs.
- If later we want fine-grained placement (e.g. to pack logic tightly), the
  `--nand-only` path stays available.

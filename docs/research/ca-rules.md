# Circuit Artist simulation rules (from source)

Source: `R:\gitrepos\circuit-artist\src` (read-only). All citations are `file:line` in that tree
unless prefixed `ca-synth:`. Coordinates are (x, y), y grows downward.

## 1. What counts as wire

- **Import of a plain PNG** (no layer magic): `image_decode_layers` -> `image_decode_layers_const`
  -> `image_remove_blacks` (img.c:1450-1451, 1317-1334, 250-263; `image_decode_layers_log`,
  img.c:1254, is not used by the loaders). Each pixel's gray = `int(0.299R + 0.587G + 0.114B)`
  (img.c:30-37). If gray < 1 the pixel becomes BLANK (alpha 0); otherwise alpha is forced to 255
  (`to_valid_color`, img.c:27).
  - So the PNG's **alpha is ignored** on import; a transparent pixel with non-black RGB becomes wire.
  - Very dark colors become "no wire": e.g. (0,0,1)..(0,0,8) have gray 0. Use bright colors.
  - Color otherwise does not matter for logic.
- **Simulator view**: `gen_fg_code` marks a pixel as foreground iff `alpha != 0` (pixel_graph.c:335).
- Image is padded to a multiple of 8 on load with blank pixels (paint.c:584-586, img.c:1230-1247;
  also player.c:283). Max editor size 8192 (`max_img_size = 8*1024`, paint.c:556).
- **PNG must be RGBA.** The desktop load path (`paint_load_image`, paint.c:580 -> `image_decode_layers_const`,
  img.c:1317) reads `img.data` as 4-byte RGBA without converting, so a 3-channel RGB PNG loads as noise; only the web
  player converts (player.c:276). Always write RGBA with alpha 255 (see BUGS.md). CA pads a single-layer image to a
  multiple of 8 (paint.c:584) and its render texture is at least 32x32 (win_main.c:511); no minimum image size
  such as 64x64 was found in the source.
- Plain PNG = 1 layer. Multi-layer images carry magic in the alpha of pixels 0..4 of row 0:
  `255 - a` = 7, 11, 17 (img.c:14-16), version 1, layer count n (img.c:1216-1222, 1321-1340).
  The n layers have equal size and are stacked vertically (layer l = rows l*h/n .. (l+1)*h/n - 1);
  in a decoded layer any non-zero RGB is wire (img.c:1341-1371). With alpha 255 everywhere this is
  not triggered. ca-synth v1 reads and writes single-layer images only. CA's own solutions that are
  multi-layer (found 2026-12-07): 01_basics1/a_eq_b2, 02_sevseg1/{decoder_2bit, decoder3,
  match_many}, 03_routing1/{bus2, mux_4_1, mux_4_2, router}, 04_memory1/{npu1, registerfile}.
  E.g. decoder_2bit.png is 56x112 = two 56x56 layers; its `decoded` outputs run on layer 1
  (rows 70-76 = layer-1 y 14-20) and reach layer-0 logic at x=43..49, so read as one layer it fails.

## 2. Connectivity (4-neighbor, with crossings)

`sim_parse_code_and_ori` builds a 5-bit code per pixel: self, up, right, bottom, left
(pixel_graph.c:75-89). **Only the 4 orthogonal neighbours are ever looked at; diagonal pixels never
connect.** `build_graph_from_code` (pixel_graph.c:144-310) gives each pixel a horizontal-segment
node and a vertical-segment node:

- Horizontal runs are chained left to right, vertical runs top to bottom (pixel_graph.c:187-217).
- The H and V nodes of a pixel are joined only at an L (corner) or a T (pixel_graph.c:234-261).
- A pixel with **all four neighbours set** (code `bA`) creates neither an H-V link nor new nodes:
  the horizontal run and vertical run pass through **without connecting**.

### Crossing pattern (exact)

```
. # .
# # #      center pixel has wire on all 4 sides -> horizontal and vertical wires
. # .      are separate nets. Diagonals ('.') are irrelevant (may be anything).
```

Consequences:
- A crossing is any 4-way "+" pixel. There is no special crossing glyph.
- You **cannot** make a 4-way same-net junction at one pixel; it splits into two nets. Branch with
  T's / L's on different pixels.
- A 2x2 block of wire is fully connected (each pixel is an L).
- `get_crossing_pixel_direction` (pixel_graph.c:49-66) uses color only to choose render orientation,
  not connectivity.
- Terminals (NAND sockets and outputs, level pins) are resolved through the painted wire map, not
  through their graph node: `gen_wire_map` paints every component's nodes and edges into a per-pixel
  map and `wire_graph_init` reads `wire_img[idx]` for each driver and socket (wire_graph.c:96-117,
  155-227). At a crossing center the map holds the **vertical** net (it is painted after the
  horizontal one), so a terminal on a crossing attaches to the vertical run. (The FLAG_DRV node
  itself is added on the horizontal run, pixel_graph.c:263-277, but the lookup does not use it.)
  Do not put terminals on crossings. (Corrected 2026-12-07; this line previously said horizontal.)

## 3. NAND gate

Patterns: `pd_list` in nand_detection.c:27-100. Matcher: `find_nands` nand_detection.c:102-180.

How it matches:
1. Candidates = wire pixels whose 4 neighbours are all black (code == 1) (nand_detection.c:105-117).
   Out-of-image counts as black.
2. For each of 4 patterns, the candidate is placed at pattern offset (ox, oy); every pattern cell
   with value 0 must be black, 1 must be wire, -1 is don't care (nand_detection.c:126-153).
3. Input sockets (w1, w2) and output driver (w3) are pixels **outside** the pattern box, one black
   pixel away from the core; they must lie inside the image (nand_detection.c:161-172).
   They are not required to be wire by the matcher, but an unconnected NAND input or output is a
   hard error (wire_graph.c:168-180, 203-210).
4. The 3 core pixels are then erased from the wire image (`remove_nand_pixels`,
   nand_detection.c:182-217; called pixel_graph.c:494-495), so the core is not a wire.
5. NAND is symmetric, so which input is s1/s2 does not matter.

Legend: `#` wire (core), `.` must be black, `?` don't care (inside box), `A`/`B` input socket pixel,
`O` output pixel. Cells outside the box (blank here) are not checked.

RIGHT (inputs left, output right) - box 4x5 at cols 0..3:
```
 ...?
A.#..
 ..#.O
B.#..
 ...?
```
LEFT:
```
 ?...
 ..#.A
O.#..
 ..#.B
 ?...
```
UP (output on top):
```
   O
 ?...?
 ..#..
 .#.#.
 .....
  A B
```
DOWN (output at bottom):
```
  A B
 .....
 .#.#.
 ..#..
 ?...?
   O
```
(first column of spaces in RIGHT/LEFT is the column x=-1 / x=4 outside the box.)
Exact socket offsets relative to box top-left: RIGHT A(-1,1) B(-1,3) O(4,2); LEFT A(4,1) B(4,3)
O(-1,2); UP A(1,4) B(3,4) O(2,-1); DOWN A(1,-1) B(3,-1) O(2,4).

Note the terminals are not otherwise constrained: e.g. in RIGHT, the pixel (-1,2) between A and B
is unchecked, but if it is wire it merges A and B into one net by normal 4-connectivity.

## 4. Other behaviour

### Level I/O pins (kernel.lua)
- Only NAND is a built-in primitive. Everything else (inputs, outputs, clock, reset) is a level port
  declared from Lua: `AddPortIn(width, id[, pos])` = image->Lua socket (PIN_IMG2LUA);
  `AddPortOut(width, id[, pos])` = Lua->image driver (PIN_LUA2IMG) (lua_level.c:713-772, 935-938).
  Example sandbox: `AddPortOut(1,'power_on_reset')`, `AddPortOut(1,'clock')`
  (assets/custom_levels/sandbox/kernel.lua).
- Pin placement (`level_api_add_port`, level_api.c:9-34): `pos` 0/omitted = **left edge x=0**,
  `pos`=1 = **right edge x=w-1** (x=-1 wraps, pixel_graph.c:437-439). Per side, first port starts at
  y=4; bit i at y + 2i; the next port starts 8 rows below the previous port's last pin
  (last_y + 4 + 4). In/out ports on the same side share the same y sequence, in declaration order.
- A pin is a single pixel; it attaches to whatever wire covers it. Unconnected level pins are a
  soft error (flagged, not fatal) (wire_graph.c:169-180, 208-210).
  An uncovered level socket only sets `global_error_flags`, not `has_errors`, so the simulation
  still runs (wire_graph.c:203-209). Its socket value stays at the initial S_BIT_UNDEFINED (= 2,
  sim.h:25-30; sim.c:375-377), but `sim_port_read` packs only the low bit into the value
  (sim.c:94-96) and `ReadPort`/`lua_pget` returns that value (lua_level.c:394-411), so **the level
  reads an unwired output pin as 0**. The same holds for any output bit that is X internally.
  ca-synth's checker deliberately treats X on a circuit output as a failure (spec section 6.10),
  which is stricter than CA. A level input pin's wire may also be read directly by an output pin
  (one driver, legal; CA's shift solutions do this).
- Combinational levels (`shared/comb_level.lua` -> `easyAddTest`, CombinatorialTest:update) write
  the case's inputs, then on the next update compare every circuit-output port whose expected
  value is not nil; a `2...` token in a test line means "don't care" (`bits` returns nil).

### Tile pin copies (emitting pixels, 2026-12-09)
- Stub pixels may sit on a tile edge at odd coordinates. This is safe only because tiles sit at even origins: the
  outside pixel next to an odd edge stub is odd/odd, and routing (even lattice) never paints it.
- Exit rule: when the router leaves an access pixel it paints the pixel straight out of the tile. An access pixel
  with wire on its other three sides then becomes a 4-way crossing (the two runs do not connect), so a copy stub must
  not sit directly beside an output pin fed from inside the tile; join one column further in.

### Drivers, floating, loops
- Two drivers (NAND outputs and/or Lua outputs) on one wire -> STATUS_CONFLICT, hard error
  (wire_graph.c:183-191).
- Wire with no driver: gets fixed gate_delay 2 (dist_graph.c:422-427) and is **driven to 0 at sim
  start** (`dispatch_lone_wires`, sim.c:65-77, called sim.c:551) — usable as constant 0 (CA's own
  shift1 solution does). Other sockets/wires start UNDEFINED (X) (sim.c:376-391). (Corrected 2026-12-07;
  this line previously said driverless wires stay X.)
- NAND truth table with X (sim.c:269-296): NAND(X,0)=1, NAND(X,1)=X, NAND(X,X)=X. So a floating
  input acts as X; feedback loops (latches) stay X until something forces a 0 -> use reset.
- No combinational-loop detection (critical-path/SCC code is `#if 0`, sim.c:708-717). Loops just
  simulate; ring oscillators oscillate.
- Timing is event-driven: gate delay `ceil(R_gate*(C_total+0.5*C_gate) + 2)` depends on load
  capacitance (dist_graph.c:252-257, 404-408; spec sim.c:590-607), wire delay from Elmore/RC
  distance along the pixel graph. Delays are per-net so glitches are real and propagate. A net
  whose max delay exceeds `SIM_MAX_WIRE_DELAY = 6000` gets STATUS_TOOSLOW (common.h:14,
  sim.c:625-634) -> long/high-fanout nets must be split/buffered.

## 5. Comparison with ca-synth:ca_place_route.py (removed in v1)

The stamp grids (ca-synth:ca_place_route.py:117-160) were checked cell by cell against pd_list.

Correct:
- All four stamps have the right core pixels, the required black cells, and terminal positions
  (A/B/O one black pixel from the core, outside the 4x5/5x4 box). '?' corners are painted black,
  which is stricter and fine.
- Inputs at x=0, y=4, +8 per 1-bit port (ca-synth:2315-2328) matches level_api.c for 1-bit ports on
  the left, *if* the kernel declares them in that order with pos omitted.
- Padding to a multiple of 8 (ca-synth:2188) matches; CA pads anyway.
- Colors used are all bright (gray >= 1); none would be dropped as black.

Discrepancies / risks:
1. LEFT stamp is 7 wide; the last column ('-') is unused (box is x=1..4, A/B at x=5). Harmless,
   but RIGHT is 6 wide, so width differs per orientation. Labels A/B in LEFT are swapped vs. CA's
   w1/w2 (irrelevant; NAND is symmetric).
2. Pin access (ca-synth:681-697) only allows approach from in-stamp '-' cells: for RIGHT A that
   is (0,0) and (0,2); (0,2) is also adjacent to B, so a wire there merges A and B. The natural
   approach from outside (x=-1) is excluded because out-of-stamp cells are skipped. The shared
   cells between A and B (RIGHT/LEFT col, UP/DOWN row at x=2) must be reserved/forbidden unless
   both inputs are the same net.
3. Output ports are placed at the right edge **near the bottom** (y = height - margin + 4 + 8i,
   ca-synth:2330-2347). CA right-side pins start at **y=4 from the top** (level_api.c:14-26). These
   will not line up with any kernel that uses `AddPortIn(...,1)` unless the kernel is custom and
   pins are not from level_api. Also with ports on the left (pos omitted), outputs share the y
   sequence with inputs.
4. Multi-bit ports: CA uses bit i at y+2i, then +8 to the next port; ca-synth assumes each port is
   1 bit at 8-row pitch.
5. Bus gaps on corridor rows (`_paint_input_buses`, ca-synth:2300-2313) rely on a trunk crossing
   each gap: a crossing only exists if the gap pixel has wire on all four sides. A gap with no
   trunk through it breaks the bus; a trunk that ends at the bus forms a T and connects.
6. The router must never create a same-net 4-way junction on one pixel (it becomes a crossing and
   splits the net); I found no check for this.
7. No check for fanout/wire length vs SIM_MAX_WIRE_DELAY, and no reset handling for sequential
   loops that start at X.

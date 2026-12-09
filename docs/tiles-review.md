# Tile drawings for review (tighter tiles with pin copies)

Old = `cells/` at the routing-robustness checkpoint (`d6e06e0`), new = this branch. Notation: `#` wire, capital = primary pin (always drawn), lowercase on an even edge pixel = copy of that pin (drawn only when routing uses it), other lowercase = stub (drawn with its copy). Coordinates are (x, y) from the top left. The sequential tiles (DFF, DLATCH, RSLATCH) are unchanged.

**Exit rule (all tiles):** when the router leaves a pin it paints the pixel straight out of the tile. An access pixel with wire on its other three sides then becomes a 4-way crossing, whose two runs do not connect. Where that would cut copies off their net (an output fed from the west with copy stubs straight above and below it), the stubs join the net one column further in instead. Where the runs meet again inside the tile it is harmless: the inverter's A (stubs (0,1), (0,3) also touch the bar). The tile tests draw these exit pixels for every copy subset and orientation.

**Middle west copy:** where two inputs could share the west edge pixel between them (e.g. (0,4) in OR2), it is A's copy: one pixel can serve only one pin.

**Sampled tiles:** XOR2 (13 copies), XNOR2 (13) and MUX2 (12) exceed 10 copies, so the tile tests sample them (all, none, each single copy, every pair, 256 random subsets) instead of covering all subsets.

**No tight variants:** copies never forced a larger tile, so there is no `cells/variants/`.

| Tile | Old | New | Copies |
|---|---|---|---|
| INV | 9x7 | 7x5 | 4 |
| NAND2 | 9x7 | 9x5 | 5 |
| AND2 | 13x7 | 13x5 | 5 |
| BUF | 13x7 | 13x5 | 4 |
| OR2 | 13x9 | 13x9 | 7 |
| NOR2 | 17x9 | 17x9 | 7 |
| XOR2 | 17x9 | 17x9 | 13 |
| XNOR2 | 23x9 | 23x9 | 13 |
| MUX2 | 15x13 | 15x11 | 12 |
| TIE0 | 3x5 | 1x1 | 0 |
| TIE1 | 9x7 | 7x5 | 2 |

## INV: 9x7 -> 7x5

Primaries A (0,2), Y (6,2). Copies A: (0,0) (0,4); Y: (6,0) (6,4).

The spec's worked 7x5 inverter, exactly.

```
old         new
.........   a.....y
.........   a#.#..y
A#.#...#Y   A#..#.Y
.#..#.##.   a#.#..y
.#.#.....   a.....y
.........
.........
```

## NAND2: 9x7 -> 9x5

Primaries A (2,0), B (2,4), Y (8,2). Copies A: (0,0) (0,2); B: (0,4); Y: (8,0) (8,4).

Sockets sit at odd rows (1, 3), so A and B jog to the north/south edges straight above/below them (primaries (2,0), (2,4)). West primaries would need 9x7 (the old size); 7x5 cannot reach an even edge pixel without always-drawn edge wire. Y's copy stubs run down column 7, not beside Y (see the exit rule).

```
old         new
.........   aaA....yy
.........   .a#.#..y.
A#.#...#Y   aa...#.#Y
....#.##.   ..#.#..y.
B#.#.....   bbB....yy
.........
.........
```

## AND2: 13x7 -> 13x5

Primaries A (2,0), B (2,4), Y (12,2). Copies A: (0,0) (0,2); B: (0,4); Y: (12,0) (12,4).

NAND2 (as above) plus the inverter; Y is the inverter's output pixel itself.

```
old             new
.............   aaA.........y
.............   .a#.#..#.#..y
A#.#..#.#..#Y   aa...#.#..#.Y
....#.#..#.#.   ..#.#..#.#..y
B#.#..#.#....   bbB.........y
.............
.............
```

## BUF: 13x7 -> 13x5

Primaries A (0,2), Y (12,2). Copies A: (0,0) (0,4); Y: (12,0) (12,4).

Second inverter's bar moved one column right, so Y is the output pixel itself (black to its west).

```
old             new
.............   a...........y
.............   a#.#...#.#..y
A#.#..#.#..#Y   A#..#.##..#.Y
.#..#.#..#.#.   a#.#...#.#..y
.#.#..#.#....   a...........y
.............
.............
```

## OR2: 13x9 -> 13x9

Primaries A (0,2), B (0,6), Y (12,4). Copies A: (0,0) (0,4); B: (0,8); Y: (12,0) (12,2) (12,6) (12,8).

Same size: the two stacked inverters fix the height (9), the 3-gate chain the width (13). Copies only. Y's copy stubs run down column 11 (exit rule).

```
old             new
.............   a...........y
.#.#.........   a#.#........y
A#..#.#......   A#..#.#....yy
.#.#..#.#....   a#.#..#.#..y.
.........#.#Y   a........#.#Y
.#.#..#.#....   .#.#..#.#..y.
B#..#.#......   B#..#.#....yy
.#.#.........   b#.#........y
.............   b...........y
```

## NOR2: 17x9 -> 17x9

Primaries A (0,2), B (0,6), Y (16,4). Copies A: (0,0) (0,4); B: (0,8); Y: (16,0) (16,2) (16,6) (16,8).

Same size (OR2 + inverter); copies only.

```
old                 new
.................   a...............y
.#.#.............   a#.#............y
A#..#.#..........   A#..#.#.........y
.#.#..#.#..#.#...   a#.#..#.#..#.#..y
.........#.#..#.Y   a........#.#..#.Y
.#.#..#.#..#.#...   .#.#..#.#..#.#..y
B#..#.#..........   B#..#.#.........y
.#.#.............   b#.#............y
.................   b...............y
```

## XOR2: 17x9 -> 17x9

Primaries A (0,2), B (0,6), Y (16,4). Copies A: (0,0) (0,4) (2,0) (4,0) (6,0); B: (0,8) (2,8) (4,8) (6,8); Y: (16,0) (16,2) (16,6) (16,8).

Same size; copies only. A and B get copies on the north/south edge right above/below their bars.

```
old                 new
.................   a.a.a.a.........y
.######.#........   a######.#.......y
A#.......#.#.....   A#.......#.#....y
.#.#..#.#..#.#...   a#.#..#.#..#.#..y
....#.#.......#.Y   a...#.#.......#.Y
.#.#..#.#..#.#...   .#.#..#.#..#.#..y
B#.......#.#.....   B#.......#.#....y
.######.#........   b######.#.......y
.................   b.b.b.b.........y
```

## XNOR2: 23x9 -> 23x9

Primaries A (0,2), B (0,6), Y (22,4). Copies A: (0,0) (0,4) (2,0) (4,0) (6,0); B: (0,8) (2,8) (4,8) (6,8); Y: (22,0) (22,2) (22,6) (22,8).

Same size: the 5-gate chain needs 22 columns and the width must be odd. Copies only; Y's copy stubs run down column 21 (exit rule).

```
old                       new
.......................   a.a.a.a...............y
.######.#..............   a######.#.............y
A#.......#.#...........   A#.......#.#.........yy
.#.#..#.#..#.#..#.#....   a#.#..#.#..#.#..#.#..y.
....#.#.......#.#..#.#Y   a...#.#.......#.#..#.#Y
.#.#..#.#..#.#..#.#....   .#.#..#.#..#.#..#.#..y.
B#.......#.#...........   B#.......#.#.........yy
.######.#..............   b######.#.............y
.......................   b.b.b.b...............y
```

## MUX2: 15x13 -> 15x11

Primaries A (0,2), B (2,10), S (0,6), Y (14,8). Copies A: (0,0) (0,4) (2,0) (4,0) (6,0); B: (0,10); S: (0,8); Y: (14,0) (14,2) (14,4) (14,6) (14,10).

Gate NAND(S,B) moved one column right so B's socket (2,9) reaches the south edge directly: B's primary moves from (0,10) west to (2,10) south, and the blank rows go (13 -> 11 rows). Y's copy stubs run down column 13 (exit rule).

```
old               new
...............   a.a.a.a.......y
.#######.#.....   a#######.#....y
A#........#.#..   A#........#.#.y
.#.#..##.#..#..   a#.#..##.#..#.y
....#.#.....#..   a...#.#.....#.y
.#.#....#####..   .#.#....#####.y
S#......#......   S#......#....yy
.#.#....#.#....   s##.#...#.#..y.
....#.#....#.#Y   s....#.#...#.#Y
.#.#..###.#....   ..#.#..##.#..y.
B#.............   bbB..........yy
...............
...............
```

## TIE0: 3x5 -> 1x1

Primaries Y (0,0). Copies none.

Just the pin: a net with no driver reads 0. Its single pixel can be left in any direction.

```
old   new
...   Y
...
.#Y
...
...
```

## TIE1: 9x7 -> 7x5

Primaries Y (6,2). Copies Y: (6,0) (6,4).

The inverter without its A pin: the undriven bar reads 0, so the NAND outputs 1.

```
old         new
.........   ......y
.........   .#.#..y
.#.#...#Y   .#..#.Y
.#..#.##.   .#.#..y
.#.#.....   ......y
.........
.........
```

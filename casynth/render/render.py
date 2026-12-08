"""Paint tiles, routed lattice edges and level pins into a Bitmap padded for CA."""

from casynth.common.bitmap import Bitmap
from casynth.common.layout import Layout
from casynth.common.netlist import Netlist
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile

CELL_WIRE, ROUTED_WIRE, LEVEL_PIN = 2, 3, 4  # colour classes, see bitmap.PALETTE


def render(layout: Layout, tiles: dict[str, Tile], nl: Netlist, spec: PortSpec) -> Bitmap:
    """Bitmap of `layout`, padded to multiples of 8.

    Tile wire pixels sit at their oriented positions; a routed edge between nodes (i, j) and (i', j') paints both
    node pixels (2i, 2j), (2i', 2j') and the pixel between them; level pins are painted at x = 0. Raises ValueError
    for a pixel outside the placement's canvas or an edge between non-adjacent nodes.
    """
    pl = layout.placement
    bmp = Bitmap(pl.width, pl.height)

    def paint(x: int, y: int, v: int, what: str) -> None:
        if not (0 <= x < bmp.w and 0 <= y < bmp.h):
            raise ValueError(f"{what}: pixel ({x}, {y}) outside the {bmp.w}x{bmp.h} canvas")
        bmp.set(x, y, v)

    types = {c.name: c.type for c in nl.cells}
    for name, pc in pl.cells.items():
        t = tiles[types[name]].oriented(pc.o)
        for x, y in t.wire:
            paint(pc.x + x, pc.y + y, CELL_WIRE, f"cell {name}")

    for net, rn in layout.routes.items():
        for (i0, j0), (i1, j1) in rn.edges:
            if abs(i0 - i1) + abs(j0 - j1) != 1:
                raise ValueError(f"net {net}: edge {(i0, j0)}-{(i1, j1)} joins non-adjacent nodes")
            for x, y in ((2 * i0, 2 * j0), (i0 + i1, j0 + j1), (2 * i1, 2 * j1)):
                paint(x, y, ROUTED_WIRE, f"net {net}")

    for (port, bit), (x, y) in pin_positions(spec).items():
        paint(x, y, LEVEL_PIN, f"level pin {port}[{bit}]")
    return bmp.padded(8)

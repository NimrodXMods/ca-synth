"""Initial placement: columns by logic depth, rows by the mean row of the drivers."""

from collections import Counter

from casynth.common.celltypes import CELL_TYPES
from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP, PlacedCell, Placement
from casynth.common.netlist import Netlist
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile
from casynth.place.grid import SiteGrid


def _site_size(nl: Netlist, tiles: dict[str, Tile]) -> int:
    used = [tiles[c.type] for c in nl.cells] or list(tiles.values())
    side = max((max(t.w, t.h) for t in used), default=2)
    return side + (side % 2)


def _depths(nl: Netlist) -> dict[str, int]:
    driver = {}
    for cell in nl.cells:
        for pin in CELL_TYPES[cell.type].outputs:
            driver[cell.pins[pin]] = cell
    depth: dict[str, int] = {}
    state: dict[str, int] = {}  # absent = unseen, 1 = on the stack, 2 = done

    for root in nl.cells:
        if root.name in state:
            continue
        state[root.name] = 1
        stack = [(root, iter(CELL_TYPES[root.type].inputs), 0)]
        while stack:
            cell, pins, d = stack[-1]
            for pin in pins:
                src = driver.get(cell.pins[pin])
                if src is None:
                    continue
                if state.get(src.name) == 1:
                    raise ValueError("combinational loop through cell " + src.name)
                if state.get(src.name) == 2:
                    d = max(d, depth[src.name] + 1)
                    stack[-1] = (cell, pins, d)
                    continue
                stack[-1] = (cell, pins, d)
                state[src.name] = 1
                stack.append((src, iter(CELL_TYPES[src.type].inputs), 0))
                break
            else:
                stack.pop()
                depth[cell.name] = d
                state[cell.name] = 2
                if stack:
                    pcell, ppins, pd = stack[-1]
                    stack[-1] = (pcell, ppins, max(pd, d + 1))
    return depth


def _depth_order(nl, spec, depth, y0, pitch):
    """v1's depth columns and within-depth order: cell name -> (column = depth, row index in its column).

    Within a column, cells are sorted by the mean row of their drivers (or of the level input pin driving the
    net, converted to rows with y0 and pitch), so wires tend to run straight.
    """
    ncols = max(depth.values(), default=-1) + 1
    columns: list[list] = [[] for _ in range(ncols)]
    for cell in nl.cells:
        columns[depth[cell.name]].append(cell)
    input_row = {}  # net -> row-equivalent of the circuit input pin driving it
    pins = pin_positions(spec)
    for port, nets in nl.inputs.items():
        for bit, net in enumerate(nets):
            if (port, bit) in pins:
                input_row.setdefault(net, (pins[(port, bit)][1] - y0) / pitch)
    driver_net = {}
    order = {}
    for c, col in enumerate(columns):
        def key(cell):
            rows = []
            for pin in CELL_TYPES[cell.type].inputs:
                net = cell.pins[pin]
                if net in driver_net:
                    rows.append(driver_net[net])
                elif net in input_row:
                    rows.append(input_row[net])
            return (sum(rows) / len(rows) if rows else 0.0, cell.name)
        for r, cell in enumerate(sorted(col, key=key)):
            order[cell.name] = (c, r)
            for pin in CELL_TYPES[cell.type].outputs:
                driver_net[cell.pins[pin]] = r
    return order


def initial_placement(nl, tiles, spec, params):
    """Return (SiteGrid, Assignment): cell -> (column, row, orientation 0)."""

    site = _site_size(nl, tiles)
    depth = _depths(nl)
    ncols = max(depth.values(), default=-1) + 1
    nrows = max(Counter(depth.values()).values(), default=0)
    grid = SiteGrid(ncols, nrows, site, [params.gutter_px] * ncols, [params.gutter_px] * nrows,
                    PIN_STRIP + params.gutter_px, params.margin_top_px)
    order = _depth_order(nl, spec, depth, grid.y0, site + params.gutter_px)
    return grid, {name: (c, r, 0) for name, (c, r) in order.items()}


def to_placement(nl, tiles, spec, grid, assign, params):
    """Pixel Placement covering all tiles, the right gutter, the bottom margin and every level pin.

    The gap after the last column / row starts at gutter_px; whatever it holds beyond that is added to the
    canvas width / height (that is how widen gives the east and south bands more room).
    """
    cells = {}
    right = bottom = 0
    types = {c.name: c.type for c in nl.cells}
    for name, (c, r, o) in assign.items():
        x, y = grid.origin(c, r)
        cells[name] = PlacedCell(name, x, y, o)
        w, h = transformed_size(tiles[types[name]].w, tiles[types[name]].h, o)
        right = max(right, x + w)
        bottom = max(bottom, y + h)
    width = max(right, grid.x0) + params.gutter_px
    height = bottom + params.margin_bottom_px
    pins = pin_positions(spec)
    if pins:
        height = max(height, max(y for _, y in pins.values()) + 2)
    # trailing gaps grown past the gutter (by widen) extend the right gutter / bottom margin
    width += max(0, grid.col_gap[-1] - params.gutter_px) if grid.col_gap else 0
    height += max(0, grid.row_gap[-1] - params.gutter_px) if grid.row_gap else 0
    return Placement(cells, width, height)

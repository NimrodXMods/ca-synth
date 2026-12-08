"""Logic depth of each cell and v1's depth-column order (the seed of the initial row placement)."""

from casynth.common.celltypes import CELL_TYPES
from casynth.common.netlist import Netlist
from casynth.common.ports import pin_positions


def depths(nl: Netlist) -> dict[str, int]:
    """Cell name -> logic depth (0 = fed only by level inputs, constants or sequential cells); ValueError on a
    combinational loop.

    A sequential cell's output starts a new path at depth 0, like a circuit input (so a loop through a flip-flop
    or latch is no loop here); the sequential cell itself gets a depth from its inputs as usual.
    """
    driver = {}
    for cell in nl.cells:
        if CELL_TYPES[cell.type].sequential:
            continue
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


def depth_order(nl, spec, depth, y0, pitch):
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

"""Cell-level netlist: cells of CELL_TYPES joined by integer net ids."""

from collections import deque
from dataclasses import dataclass

from casynth.common.celltypes import CELL_TYPES

IO = "$io"  # Terminal owner of level port bits


@dataclass(frozen=True)
class Terminal:
    owner: str  # cell name, or IO
    pin: str  # cell pin name, or f"{port}[{bit}]"


@dataclass
class Cell:
    name: str
    type: str  # key of CELL_TYPES
    pins: dict[str, int]  # pin -> net id


@dataclass
class Netlist:
    cells: list[Cell]
    inputs: dict[str, list[int]]  # circuit input port -> net id per bit, LSB first
    outputs: dict[str, list[int]]  # circuit output port -> net id per bit, LSB first


def net_terminals(nl: Netlist) -> dict[int, list[Terminal]]:
    terms: dict[int, list[Terminal]] = {}
    for ports in (nl.inputs, nl.outputs):
        for port, nets in ports.items():
            for bit, net in enumerate(nets):
                terms.setdefault(net, []).append(Terminal(IO, f"{port}[{bit}]"))
    for cell in nl.cells:
        for pin, net in cell.pins.items():
            terms.setdefault(net, []).append(Terminal(cell.name, pin))
    return terms


def _topological(nl: Netlist) -> list[Cell]:
    driver: dict[int, int] = {}
    for i, cell in enumerate(nl.cells):
        for pin in CELL_TYPES[cell.type].outputs:
            driver[cell.pins[pin]] = i
    users: list[list[int]] = [[] for _ in nl.cells]
    indeg = [0] * len(nl.cells)
    for i, cell in enumerate(nl.cells):
        deps = {driver[cell.pins[p]] for p in CELL_TYPES[cell.type].inputs if cell.pins[p] in driver}
        indeg[i] = len(deps)
        for d in deps:
            users[d].append(i)
    ready = deque(i for i, n in enumerate(indeg) if n == 0)
    order = []
    while ready:
        i = ready.popleft()
        order.append(nl.cells[i])
        for j in users[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
    if len(order) != len(nl.cells):
        stuck = sorted(c.name for c, n in zip(nl.cells, indeg) if n)
        raise ValueError("combinational loop through cells: " + ", ".join(stuck[:8]))
    return order


def evaluate(nl: Netlist, values: dict[str, int]) -> dict[str, int]:
    """Output port values for the given input port values (LSB = bit 0).

    Raises ValueError("sequential cell") for a netlist with state: its outputs depend on history."""
    if any(CELL_TYPES[c.type].sequential for c in nl.cells):
        raise ValueError("sequential cell")
    net: dict[int, int] = {}
    for port, nets in nl.inputs.items():
        for bit, n in enumerate(nets):
            net[n] = (values[port] >> bit) & 1

    def read(n: int) -> int:
        if n not in net:
            raise ValueError("net %d has no driver" % n)
        return net[n]

    for cell in _topological(nl):
        ct = CELL_TYPES[cell.type]
        out = ct.func({p: read(cell.pins[p]) for p in ct.inputs})
        for p in ct.outputs:
            net[cell.pins[p]] = out[p]
    return {port: sum(read(n) << bit for bit, n in enumerate(nets))
            for port, nets in nl.outputs.items()}

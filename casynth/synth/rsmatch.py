"""Recognise set/reset latches: D latches whose enable and data are the set/reset pattern of two signals.

yosys has no RS-latch inference: `always @* if (S) Q = 1; else if (R) Q = 0;` becomes a D latch enabled by
S | R with D = S (in some logic form). This pass works on the casynth Netlist after reading it and replaces such
a latch with a CA_RSLATCH, matching by function (a truth table over the cone's leaves), not by structure.
"""

from itertools import product

from casynth.common.celltypes import CELL_TYPES
from casynth.common.netlist import Cell, Netlist

# Leaves a cone may have: the two signals plus slack for leaves the function ignores (such as the latch's own Q
# read back while it is closed). Bounds the truth table at 2**_MAX_LEAVES rows.
_MAX_LEAVES = 4


def recognize_rs_latches(nl: Netlist, max_cone: int = 8) -> Netlist:
    """A copy of nl where each CA_DLATCH whose E and D, as functions of exactly two signals a and b, are
    E = a | b and D = 1 when only a is high, D = 0 when only b is high, is a CA_RSLATCH(S=a, R=b) (same name and
    Q net). Only latches yosys mapped (`$`-prefixed names) are considered: a CA_DLATCH the user instantiated by
    name passes through untouched (spec section 5.2). The cones are the combinational cells behind E and D,
    stopping at circuit inputs, undriven nets and sequential outputs (the leaves); a cone with more than max_cone
    cells or more than _MAX_LEAVES leaves is left alone. "Depends on" is functional: a leaf counts if flipping it
    changes E, or D while E = 1.
    Cone cells whose outputs no longer have readers (cells or output ports) are removed; shared logic stays.

    The input a = b = 1 is a don't-care (spec section 5.2): Verilog gives one of S and R priority, while the
    CA_RSLATCH tile is set-dominant and races when S = R = 1 is released to 0, 0. A design that needs exact
    S = R = 1 behaviour instantiates cells explicitly.
    """
    driver: dict[int, Cell] = {}  # net -> combinational cell driving it
    for c in nl.cells:
        ct = CELL_TYPES[c.type]
        if not ct.sequential:
            for p in ct.outputs:
                driver[c.pins[p]] = c
    readers: dict[int, int] = {}
    for c in nl.cells:
        for p in CELL_TYPES[c.type].inputs:
            readers[c.pins[p]] = readers.get(c.pins[p], 0) + 1
    for nets in nl.outputs.values():
        for n in nets:
            readers[n] = readers.get(n, 0) + 1

    replaced: dict[str, Cell] = {}
    removed: set[str] = set()
    for latch in nl.cells:
        if latch.type != "CA_DLATCH" or not latch.name.startswith("$"):
            continue  # yosys names the latches it maps `$...`; a latch the user instantiated keeps its name
        e, d = latch.pins["E"], latch.pins["D"]
        cone = _cone(driver, (e, d), max_cone)
        if cone is None:
            continue
        cells, leaves = cone
        ab = _match(cells, leaves, e, d)
        if ab is None:
            continue
        a, b = ab
        replaced[latch.name] = Cell(latch.name, "CA_RSLATCH", {"S": a, "R": b, "Q": latch.pins["Q"]})
        for n, delta in ((e, -1), (d, -1), (a, 1), (b, 1)):
            readers[n] = readers.get(n, 0) + delta
        for c in reversed(cells):  # outputs before inputs: a dead cell can make its drivers dead
            if c.name in removed or any(readers.get(c.pins[p], 0) for p in CELL_TYPES[c.type].outputs):
                continue
            removed.add(c.name)
            for p in CELL_TYPES[c.type].inputs:
                readers[c.pins[p]] -= 1
    cells = [replaced.get(c.name, c) for c in nl.cells if c.name not in removed]
    return Netlist(cells, nl.inputs, nl.outputs)


def _cone(driver, roots, max_cone):
    """(cells in topological order, leaf nets) of the combinational logic behind roots, or None if too big."""
    order: list[Cell] = []
    leaves: list[int] = []
    seen_nets: set[int] = set()
    seen_cells: set[str] = set()
    open_nets: set[int] = set()  # nets whose driver cone is still being walked: meeting one again is a loop

    def visit(net):  # recursion depth is bounded by max_cone
        if net in open_nets:
            return False  # combinational loop: no match (depths() reports the loop)
        if net in seen_nets:
            return True
        seen_nets.add(net)
        c = driver.get(net)
        if c is None:
            leaves.append(net)
            return len(leaves) <= _MAX_LEAVES
        if c.name in seen_cells:
            return True
        seen_cells.add(c.name)
        if len(seen_cells) > max_cone:
            return False
        open_nets.add(net)
        ok = all(visit(c.pins[p]) for p in CELL_TYPES[c.type].inputs)
        open_nets.discard(net)
        if not ok:
            return False
        order.append(c)
        return True

    if not all(visit(n) for n in roots):
        return None
    return order, leaves


def _match(cells, leaves, e, d):
    """(a, b) = (S net, R net) if E and D follow the set/reset pattern of exactly two leaves, else None."""

    def evaluate(values):  # values: leaf net -> 0/1; returns (E, D or None while E = 0)
        net = dict(values)
        for c in cells:
            ct = CELL_TYPES[c.type]
            out = ct.func({p: net[c.pins[p]] for p in ct.inputs})
            for p in ct.outputs:
                net[c.pins[p]] = out[p]
        return net[e], (net[d] if net[e] else None)

    table = {bits: evaluate(dict(zip(leaves, bits))) for bits in product((0, 1), repeat=len(leaves))}
    relevant = [i for i in range(len(leaves))
                if any(table[bits] != table[bits[:i] + (1 - bits[i],) + bits[i + 1:]] for bits in table)]
    if len(relevant) != 2:
        return None
    i, j = relevant
    for s, r in ((i, j), (j, i)):
        def row(vs, vr):
            bits = [0] * len(leaves)
            bits[s], bits[r] = vs, vr
            return table[tuple(bits)]
        if row(0, 0)[0] == 0 and row(1, 0) == (1, 1) and row(0, 1) == (1, 0):
            return leaves[s], leaves[r]
    return None

"""Routing lattice: node (i, j) is pixel (2i, 2j); an edge paints both nodes and the pixel between.

Each node holds at most one net, so different nets stay at least one black pixel apart.

A cell pin is a terminal group: its primary node (in `terminals`) plus its copy nodes (`copies`), all reserved
for the pin's net and connected inside the tile. Level pins are single nodes.
"""

from casynth.common.layout import PIN_STRIP, Node, Placement
from casynth.common.netlist import IO, Netlist, net_terminals
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile


class LatticeFlags:
    """Flat per-node arrays of a lattice for the search, indexed by k = i * nj + j.

    blocked/tile: 1 or 0 (blocked() and membership of the tile nodes); reserved: the net or -1 for none
    (net ids are >= 0); band: 0 none, 1 north, 2 south. node[k] is the node tuple (i, j) itself.
    """

    def __init__(self, lat: "Lattice"):
        ni, nj = self.ni, self.nj = lat.ni, lat.nj
        size = ni * nj
        self.blocked = bytearray(size)
        self.tile = bytearray(size)
        self.reserved = [-1] * size
        self.band = bytearray(size)
        self.node = [(i, j) for i in range(ni) for j in range(nj)]
        # members outside the lattice are skipped: their k would alias another node
        for i, j in lat._blocked:
            if 0 <= i < ni and 0 <= j < nj:
                self.blocked[i * nj + j] = 1
        for i, j in lat._tile_nodes:
            if 0 <= i < ni and 0 <= j < nj:
                self.tile[i * nj + j] = 1
        for (i, j), net in lat._reserved.items():
            if 0 <= i < ni and 0 <= j < nj:
                self.reserved[i * nj + j] = net
        code = {None: 0, "north": 1, "south": 2}
        for k, n in enumerate(self.node):
            self.band[k] = code[lat.band(n)]


class Lattice:
    """The routing grid. Set it up completely before routing: flags() snapshots it on first call.

    `terminals`: net -> its primary pin nodes and level pin nodes. `copies`: primary pin node -> the nodes of
    that pin's copies, sorted (absent for a pin without copies); copy nodes are reserved like pin nodes.
    """

    def __init__(self, ni: int, nj: int):
        self.ni = ni
        self.nj = nj
        self.terminals: dict[int, list[Node]] = {}
        self.copies: dict[Node, tuple[Node, ...]] = {}
        self._blocked: set[Node] = set()
        self._reserved: dict[Node, int] = {}
        self._tile_nodes: set[Node] = set()  # nodes whose pixel lies inside a placed tile
        self._north_below = 0  # nodes with j < this are north of every tile
        self._south_above = nj  # nodes with j >= this are south of every tile
        self._io_kind: dict[int, str] = {}
        self._flags: LatticeFlags | None = None

    def flags(self) -> LatticeFlags:
        """The lattice as flat arrays, built on first call and cached: do not mutate the lattice after it."""
        if self._flags is None:
            self._flags = LatticeFlags(self)
        return self._flags

    def in_bounds(self, n: Node) -> bool:
        return 0 <= n[0] < self.ni and 0 <= n[1] < self.nj

    def blocked(self, n: Node) -> bool:
        return not self.in_bounds(n) or n in self._blocked

    def reserved(self, n: Node) -> int | None:
        return self._reserved.get(n)

    def edge_ok(self, u: Node, v: Node, net: int) -> bool:
        # The edge rule has copies in astar._step_allowed and the inline checks in _StepSearch.forward; change all three.
        if abs(u[0] - v[0]) + abs(u[1] - v[1]) != 1:
            return False
        if self.blocked(u) or self.blocked(v):
            return False
        for a, b in ((u, v), (v, u)):
            if a in self._tile_nodes and (b in self._tile_nodes or self._reserved.get(a) != net):
                return False  # leave a tile only from a pin node, outward, for its own net
        return all(self._reserved.get(n, net) == net for n in (u, v))

    def band(self, n: Node) -> str | None:
        if n[1] < self._north_below:
            return "north"
        if n[1] >= self._south_above:
            return "south"
        return None

    def io_kind(self, net: int) -> str | None:
        return self._io_kind.get(net)


def build_lattice(pl: Placement, tiles: dict[str, Tile], nl: Netlist, spec: PortSpec) -> Lattice:
    lat = Lattice((pl.width + 1) // 2, (pl.height + 1) // 2)
    cell_by_name = {c.name: c for c in nl.cells}
    top = bottom = None

    for name, pc in pl.cells.items():
        cell = cell_by_name[name]
        t = tiles[cell.type].oriented(pc.o)
        for i in range((pc.x + 1) // 2, (pc.x + t.w - 1) // 2 + 1):
            for j in range((pc.y + 1) // 2, (pc.y + t.h - 1) // 2 + 1):
                if lat.in_bounds((i, j)):
                    lat._tile_nodes.add((i, j))
                    lat._blocked.add((i, j))
        top = pc.y if top is None else min(top, pc.y)
        bottom = pc.y + t.h - 1 if bottom is None else max(bottom, pc.y + t.h - 1)
        for pin_name, p in t.pins.items():
            node = ((pc.x + p.x) // 2, (pc.y + p.y) // 2)
            if lat.in_bounds(node):
                lat._blocked.discard(node)
                lat._reserved[node] = cell.pins[pin_name]
                lat.terminals.setdefault(cell.pins[pin_name], []).append(node)
        copy_nodes: dict[str, list[Node]] = {}
        for c in t.copies:
            node = ((pc.x + c.x) // 2, (pc.y + c.y) // 2)
            if lat.in_bounds(node):
                lat._blocked.discard(node)
                lat._reserved[node] = cell.pins[c.pin]
                copy_nodes.setdefault(c.pin, []).append(node)
        for pin_name, nodes in copy_nodes.items():
            p = t.pins[pin_name]
            lat.copies[((pc.x + p.x) // 2, (pc.y + p.y) // 2)] = tuple(sorted(nodes))

    if top is not None:
        lat._north_below = (top + 1) // 2
        lat._south_above = bottom // 2 + 1

    port_nets = {(port, bit): net
                 for ports in (nl.inputs, nl.outputs)
                 for port, nets in ports.items() for bit, net in enumerate(nets)}
    strip_cols = (PIN_STRIP + 1) // 2
    pin_rows = set()
    for (port, bit), (x, y) in pin_positions(spec).items():
        net = port_nets.get((port, bit))
        j = y // 2
        if net is None or not lat.in_bounds((0, j)):
            continue
        pin_rows.add(j)
        for i in range(min(strip_cols, lat.ni)):
            lat._blocked.discard((i, j))
            lat._reserved[(i, j)] = net
        lat.terminals.setdefault(net, []).append((0, j))
    for j in range(lat.nj):
        if j not in pin_rows:
            for i in range(min(strip_cols, lat.ni)):
                lat._blocked.add((i, j))

    is_input = {p.name: p.is_input for p in spec.ports}
    kinds: dict[int, set[str]] = {}
    for net, terms in net_terminals(nl).items():
        for t in terms:
            if t.owner == IO:
                port = t.pin.rsplit("[", 1)[0]
                kinds.setdefault(net, set()).add("in" if is_input[port] else "out")
    for net, k in kinds.items():
        if len(k) == 1:
            lat._io_kind[net] = next(iter(k))
    return lat

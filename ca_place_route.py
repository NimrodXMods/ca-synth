#!/usr/bin/env python3
"""
ca_place_route.py — BLIF (NAND-only) → Circuit Artist PNG

Reads a flattened BLIF netlist whose logic cells are NAND2 gates, places gates on
a coarse grid with reserved routing channels, routes signal nets with Manhattan
paths, and emits a pixel-accurate PNG using Circuit Artist NAND gate stamps.

Circuit Artist rules enforced (see cadesign skill references):
  - NAND gates use the minimal 3-pixel core + mandatory A/B/O terminal stubs
  - Only RGB(0,0,0) is empty space
  - Wires may use corridor cells but never NAND core pixels
  - Separate nets keep at least 1 black pixel separation (router treats foreign
    wire pixels as blocked and expands placement if routing fails)
  - Canvas width and height are padded to multiples of 8

Usage:
    python ca_place_route.py nand_netlist.blif -o circuit.png
    python ca_place_route.py design.blif -o out.png --channel 10 --verbose
"""

from __future__ import annotations

import argparse
import heapq
import re
import sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Dict, Iterable, List, Optional, Set, Tuple

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "Pillow is required: pip install pillow"
    ) from exc


# ---------------------------------------------------------------------------
# Circuit Artist palette
# ---------------------------------------------------------------------------

BLACK = (0, 0, 0)
CORE_COLOR = (255, 170, 40)
TERM_COLOR = (255, 240, 80)
WIRE_COLOR = (40, 140, 255)
INPUT_COLOR = (120, 220, 120)
OUTPUT_COLOR = (220, 120, 180)

Coord = Tuple[int, int]


class CellKind(Enum):
    EMPTY = auto()
    BLOCKED = auto()  # gate cores / reserved keep-out around gates
    WIRE = auto()
    TERMINAL = auto()


# ---------------------------------------------------------------------------
# NAND gate stamps (authoritative patterns from nand-gates.md)
# ---------------------------------------------------------------------------

class Orientation(str, Enum):
    RIGHT = "right"
    LEFT = "left"
    UP = "up"
    DOWN = "down"


@dataclass(frozen=True)
class StampPixel:
    role: str  # '.', '#', 'O', 'A', 'B', '-'


@dataclass
class GateStamp:
    orientation: Orientation
    width: int
    height: int
    pixels: Dict[Coord, StampPixel]
    terminals: Dict[str, Coord]  # 'O', 'A', 'B' -> local coord

    @property
    def core_cells(self) -> Set[Coord]:
        return {p for p, sp in self.pixels.items() if sp.role == "#"}

    @property
    def forbidden_wire_cells(self) -> Set[Coord]:
        """Core plus inner '.' cells in the NAND bounding box."""
        return {p for p, sp in self.pixels.items() if sp.role in {"#", "."}}


def _parse_stamp_grid(orientation: Orientation, rows: List[str]) -> GateStamp:
    pixels: Dict[Coord, StampPixel] = {}
    terminals: Dict[str, Coord] = {}
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == " ":
                continue
            pixels[(x, y)] = StampPixel(ch)
            if ch in {"O", "A", "B"}:
                terminals[ch] = (x, y)
    if terminals.keys() != {"O", "A", "B"}:
        raise ValueError(f"{orientation} stamp missing O/A/B terminals: {terminals}")
    return GateStamp(
        orientation=orientation,
        width=max(x for x, _ in pixels) + 1,
        height=max(y for _, y in pixels) + 1,
        pixels=pixels,
        terminals=terminals,
    )


STAMPS: Dict[Orientation, GateStamp] = {
    Orientation.RIGHT: _parse_stamp_grid(
        Orientation.RIGHT,
        [
            "-....-",
            "A.#..-",
            "-..#.O",
            "B.#..-",
            "-....-",
        ],
    ),
    Orientation.LEFT: _parse_stamp_grid(
        Orientation.LEFT,
        [
            "-.....-",
            "-..#.B-",
            "O.#...-",
            "-..#.A-",
            "-.....-",
        ],
    ),
    Orientation.UP: _parse_stamp_grid(
        Orientation.UP,
        [
            "--O--",
            ".....",
            "..#..",
            ".#.#.",
            ".....",
            "-A-B-",
        ],
    ),
    Orientation.DOWN: _parse_stamp_grid(
        Orientation.DOWN,
        [
            "-B-A-",
            ".....",
            ".#.#.",
            "..#..",
            ".....",
            "--O--",
        ],
    ),
}


# ---------------------------------------------------------------------------
# BLIF parsing
# ---------------------------------------------------------------------------


@dataclass
class NandGate:
    index: int
    out: str
    a: str
    b: str


class UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def add(self, x: str) -> None:
        self.parent.setdefault(x, x)

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Prefer shorter / primary-port names as canonical root.
            if len(ra) <= len(rb):
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


@dataclass
class BlifNetlist:
    model: str
    inputs: List[str]
    outputs: List[str]
    gates: List[NandGate]
    uf: UnionFind = field(default_factory=UnionFind)

    def resolve(self, name: str) -> str:
        self.uf.add(name)
        return self.uf.find(name)

    def gate_by_output(self) -> Dict[str, NandGate]:
        return {self.resolve(g.out): g for g in self.gates}


class BlifParser:
    _GATE_RE = re.compile(
        r"^\.gate\s+(\S+)\s+(.+)$", re.IGNORECASE
    )
    _CONN_RE = re.compile(r"^\.conn\s+(\S+)\s+(\S+)$", re.IGNORECASE)

    def parse(self, path: str) -> BlifNetlist:
        model = "top"
        inputs: List[str] = []
        outputs: List[str] = []
        gates: List[NandGate] = []
        uf = UnionFind()
        gate_idx = 0

        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.split("#", 1)[0].strip()
                if not line or line.startswith("#"):
                    continue

                if line.startswith(".model"):
                    model = line.split()[1]
                elif line.startswith(".inputs"):
                    inputs.extend(line.split()[1:])
                elif line.startswith(".outputs"):
                    outputs.extend(line.split()[1:])
                elif line.startswith(".gate"):
                    m = self._GATE_RE.match(line)
                    if not m:
                        raise ValueError(f"Malformed .gate line: {line}")
                    cell_type = m.group(1)
                    if cell_type.upper() != "NAND2":
                        raise ValueError(
                            f"Unsupported cell type {cell_type!r}; only NAND2 is supported"
                        )
                    params = self._parse_params(m.group(2))
                    for key in ("O", "a", "b"):
                        if key not in params:
                            raise ValueError(f"NAND2 missing pin {key}: {line}")
                    gates.append(
                        NandGate(gate_idx, params["O"], params["a"], params["b"])
                    )
                    gate_idx += 1
                elif line.startswith(".conn"):
                    m = self._CONN_RE.match(line)
                    if not m:
                        raise ValueError(f"Malformed .conn line: {line}")
                    left, right = m.group(1), m.group(2)
                    uf.union(left, right)
                elif line == ".end":
                    break

        if not gates:
            raise ValueError("BLIF contains no NAND2 gates")

        nl = BlifNetlist(model, inputs, outputs, gates, uf)
        self._register_signals(nl)
        return nl

    @staticmethod
    def _parse_params(text: str) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for token in text.split():
            if "=" not in token:
                continue
            k, v = token.split("=", 1)
            out[k] = v
        return out

    def _register_signals(self, nl: BlifNetlist) -> None:
        for name in nl.inputs + nl.outputs:
            nl.uf.add(name)
        for g in nl.gates:
            nl.uf.add(g.out)
            nl.uf.add(g.a)
            nl.uf.add(g.b)


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------


class Canvas:
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.rgb = [BLACK] * (width * height)
        self.kind = [CellKind.EMPTY] * (width * height)
        self.net_id = [-1] * (width * height)

    def _idx(self, x: int, y: int) -> int:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError(f"Out of bounds ({x}, {y})")
        return y * self.width + x

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def get_kind(self, x: int, y: int) -> CellKind:
        return self.kind[self._idx(x, y)]

    def get_net(self, x: int, y: int) -> int:
        return self.net_id[self._idx(x, y)]

    def set_blocked(self, x: int, y: int) -> None:
        i = self._idx(x, y)
        self.rgb[i] = BLACK
        self.kind[i] = CellKind.BLOCKED
        self.net_id[i] = -1

    def paint_gate_pixel(self, x: int, y: int, role: str) -> None:
        i = self._idx(x, y)
        if role == "#":
            self.rgb[i] = CORE_COLOR
            self.kind[i] = CellKind.BLOCKED
        elif role == ".":
            self.rgb[i] = BLACK
            self.kind[i] = CellKind.BLOCKED
        elif role in {"O", "A", "B"}:
            self.rgb[i] = TERM_COLOR
            self.kind[i] = CellKind.TERMINAL
            # net_id assigned later when net is bound
        else:
            # corridor '-' stays empty unless a wire is routed through it
            self.rgb[i] = BLACK
            self.kind[i] = CellKind.EMPTY

    def paint_wire(self, x: int, y: int, nid: int, color: Tuple[int, int, int] = WIRE_COLOR) -> None:
        i = self._idx(x, y)
        if self.kind[i] == CellKind.BLOCKED:
            raise RoutingError(f"Wire collides with blocked pixel at ({x},{y})")
        self.rgb[i] = color
        self.kind[i] = CellKind.WIRE
        self.net_id[i] = nid

    def stamp_gate(self, stamp: GateStamp, origin: Coord, net_map: Dict[str, int]) -> Dict[str, Coord]:
        """Return global terminal coordinates {'O','A','B': (x,y)}."""
        ox, oy = origin
        global_terms: Dict[str, Coord] = {}
        for (lx, ly), sp in stamp.pixels.items():
            gx, gy = ox + lx, oy + ly
            self.paint_gate_pixel(gx, gy, sp.role)
        for name, (lx, ly) in stamp.terminals.items():
            gx, gy = ox + lx, oy + ly
            global_terms[name] = (gx, gy)
            # terminals inherit net later during routing; mark kind already TERMINAL
        return global_terms

    def pad_to_multiple_of(self, multiple: int) -> None:
        new_w = ((self.width + multiple - 1) // multiple) * multiple
        new_h = ((self.height + multiple - 1) // multiple) * multiple
        if new_w == self.width and new_h == self.height:
            return
        new_rgb = [BLACK] * (new_w * new_h)
        new_kind = [CellKind.EMPTY] * (new_w * new_h)
        new_net = [-1] * (new_w * new_h)
        for y in range(self.height):
            for x in range(self.width):
                src = y * self.width + x
                dst = y * new_w + x
                new_rgb[dst] = self.rgb[src]
                new_kind[dst] = self.kind[src]
                new_net[dst] = self.net_id[src]
        self.width, self.height = new_w, new_h
        self.rgb, self.kind, self.net_id = new_rgb, new_kind, new_net

    def to_image(self) -> Image.Image:
        img = Image.new("RGB", (self.width, self.height), BLACK)
        img.putdata(self.rgb)
        return img


class RoutingError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


@dataclass
class PlacedGate:
    gate: NandGate
    stamp: GateStamp
    origin: Coord
    terminals: Dict[str, Coord]


@dataclass
class Placement:
    gates: List[PlacedGate]
    width: int
    height: int
    gate_origins: Dict[int, Coord]
    layer_of: Dict[int, int]
    corridor_xs: List[int] = field(default_factory=list)
    row_corridor_ys: List[int] = field(default_factory=list)
    row_demand: Dict[int, float] = field(default_factory=dict)


class RudyCongestion:
    """Fast routing-demand estimate (RUDY-style) for placement inflation."""

    def __init__(self) -> None:
        self.row_demand: Dict[int, float] = defaultdict(float)
        self.layer_demand: Dict[int, float] = defaultdict(float)

    @classmethod
    def estimate(
        cls, nl: BlifNetlist, ordered: List[NandGate], layers: Dict[int, int]
    ) -> "RudyCongestion":
        gate_row = {g.index: row for row, g in enumerate(ordered)}
        gate_out = nl.gate_by_output()
        primary = {nl.resolve(p) for p in nl.inputs}
        rc = cls()

        def add_bbox_demand(r0: int, r1: int, c0: int, c1: int) -> None:
            lo_r, hi_r = sorted((r0, r1))
            lo_c, hi_c = sorted((c0, c1))
            hp = (hi_r - lo_r) + (hi_c - lo_c) + 1
            if hp <= 0:
                hp = 1
            w = 1.0 / hp
            for r in range(lo_r, hi_r + 1):
                rc.row_demand[r] += w
            for c in range(lo_c, hi_c + 1):
                rc.layer_demand[c] += w

        for g in ordered:
            src_row = gate_row[g.index]
            src_layer = layers[g.index]
            for pin in (g.a, g.b):
                sig = nl.resolve(pin)
                if sig in primary:
                    rc.row_demand[src_row] += 0.5
                    rc.layer_demand[0] += 0.5
                    continue
                prod = gate_out.get(sig)
                if prod is None:
                    continue
                add_bbox_demand(
                    src_row,
                    gate_row[prod.index],
                    layers[prod.index],
                    src_layer,
                )

        for port in nl.outputs:
            sig = nl.resolve(port)
            prod = gate_out.get(sig)
            if prod is None:
                continue
            add_bbox_demand(
                gate_row[prod.index],
                len(ordered) - 1,
                layers[prod.index],
                max(layers.values()) if layers else 0,
            )

        return rc

    def extra_row_gap(self, row: int, base_gap: int) -> int:
        d = self.row_demand.get(row, 0.0)
        if d < 1.5:
            return 0
        if d < 3.0:
            return 2
        if d < 5.0:
            return 4
        return min(base_gap // 2, 6)

    def extra_channel(self, layer: int, base_channel: int) -> int:
        d = self.layer_demand.get(layer, 0.0)
        if d < 2.0:
            return 0
        if d < 4.0:
            return 2
        return min(base_channel // 3, 4)


class Placer:
    """Layered topological placement with routing channels between columns."""

    def __init__(
        self,
        netlist: BlifNetlist,
        channel: int = 12,
        row_gap: int = 14,
        margin: int = 24,
        orientation: Orientation = Orientation.RIGHT,
    ):
        self.nl = netlist
        self.channel = channel
        self.row_gap = row_gap
        self.margin = margin
        self.orientation = orientation
        self.stamp = STAMPS[orientation]

    def place(self) -> Placement:
        layers = self._assign_layers()
        max_layer = max(layers.values()) if layers else 0

        ordered = sorted(
            self.nl.gates,
            key=lambda g: (layers[g.index], g.a, g.b, g.out),
        )
        congestion = RudyCongestion.estimate(self.nl, ordered, layers)

        self.bus_x = self.margin // 2
        input_strip = max(self.channel, len(self.nl.inputs) * 10 + self.channel)
        self.fanin_x = self.margin + input_strip - self.channel // 2
        gate_x0 = self.margin + input_strip

        layer_channel = {
            layer: self.channel + congestion.extra_channel(layer, self.channel)
            for layer in range(max_layer + 1)
        }
        layer_x: Dict[int, int] = {}
        x_cursor = gate_x0
        for layer in range(max_layer + 1):
            layer_x[layer] = x_cursor
            x_cursor += self.stamp.width + layer_channel[layer]
        width = x_cursor + self.margin + self.channel

        row_origins: List[int] = []
        oy = self.margin
        for row in range(len(ordered)):
            row_origins.append(oy)
            extra = congestion.extra_row_gap(row, self.row_gap)
            oy += self.stamp.height + self.row_gap + extra
        height = oy + self.margin

        placed: List[PlacedGate] = []
        origins: Dict[int, Coord] = {}

        for row, gate in enumerate(ordered):
            layer = layers[gate.index]
            ox = layer_x[layer]
            oy = row_origins[row]
            origins[gate.index] = (ox, oy)
            placed.append(
                PlacedGate(
                    gate=gate,
                    stamp=self.stamp,
                    origin=(ox, oy),
                    terminals={},
                )
            )

        corridor_xs = [self.bus_x, self.fanin_x]
        for layer in range(max_layer + 1):
            ox = layer_x[layer]
            corridor_xs.append(ox + self.stamp.width + layer_channel[layer] // 2)
        corridor_xs.append(width - self.margin // 2 - 1)

        row_corridor_ys = [self.margin // 2]
        for row in range(len(ordered) - 1):
            oy = row_origins[row]
            extra = congestion.extra_row_gap(row, self.row_gap)
            mid = oy + self.stamp.height + (self.row_gap + extra) // 2
            row_corridor_ys.append(mid)
        row_corridor_ys.append(height - self.margin // 2 - 1)

        row_demand_y: Dict[int, float] = {}
        for row in range(len(ordered)):
            d = congestion.row_demand.get(row, 0.0)
            oy = row_origins[row]
            row_demand_y[oy] = max(row_demand_y.get(oy, 0.0), d)
            if row < len(ordered) - 1:
                extra = congestion.extra_row_gap(row, self.row_gap)
                mid = oy + self.stamp.height + (self.row_gap + extra) // 2
                row_demand_y[mid] = d

        return Placement(
            placed,
            width,
            height,
            origins,
            layers,
            corridor_xs,
            row_corridor_ys,
            row_demand_y,
        )

    def _assign_layers(self) -> Dict[int, int]:
        gate_out = self.nl.gate_by_output()
        primary = set(self.nl.resolve(i) for i in self.nl.inputs)

        # Build adjacency: producer gate index -> consumer gate indices
        consumers: Dict[int, Set[int]] = defaultdict(set)
        indegree: Dict[int, int] = {g.index: 0 for g in self.nl.gates}

        for g in self.nl.gates:
            producers: Set[int] = set()
            for pin in (g.a, g.b):
                sig = self.nl.resolve(pin)
                if sig in primary:
                    continue
                prod = gate_out.get(sig)
                if prod is None:
                    continue
                producers.add(prod.index)
            for prod_idx in producers:
                consumers[prod_idx].add(g.index)
                indegree[g.index] += 1

        # Kahn topo + longest-path layering from primary inputs.
        layer: Dict[int, int] = {g.index: 0 for g in self.nl.gates}
        q = deque([g.index for g in self.nl.gates if indegree[g.index] == 0])
        while q:
            u = q.popleft()
            for v in consumers[u]:
                layer[v] = max(layer[v], layer[u] + 1)
                indegree[v] -= 1
                if indegree[v] == 0:
                    q.append(v)
        if any(d > 0 for d in indegree.values()):
            # Cycles shouldn't appear in combinational BLIF; fall back to index order.
            for i, g in enumerate(self.nl.gates):
                layer[g.index] = i
        return layer


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


@dataclass
class Net:
    nid: int
    name: str
    sinks: List[Coord] = field(default_factory=list)
    sources: List[Coord] = field(default_factory=list)
    bus_x: Optional[int] = None
    fanin_x: Optional[int] = None
    trunk_row: Optional[int] = None
    trunk_col: Optional[int] = None


@dataclass
class PinAccess:
    terminal: Coord
    approaches: Tuple[Coord, ...]
    committed: Optional[Coord] = None

    def route_target(self) -> Coord:
        if self.committed is not None:
            return self.committed
        if self.approaches:
            return self.approaches[0]
        return self.terminal


class PinAccessOracle:
    """Pre-compute legal gate terminal approach cells (TritonRoute PA)."""

    def __init__(self) -> None:
        self._map: Dict[Coord, PinAccess] = {}

    @classmethod
    def build(cls, placed: List[PlacedGate]) -> "PinAccessOracle":
        oracle = cls()
        for pg in placed:
            ox, oy = pg.origin
            for _name, (lx, ly) in pg.stamp.terminals.items():
                terminal = (ox + lx, oy + ly)
                approaches: List[Coord] = []
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nb = (lx + dx, ly + dy)
                    sp = pg.stamp.pixels.get(nb)
                    if sp is None or sp.role != "-":
                        continue
                    approaches.append((ox + nb[0], oy + nb[1]))
                if terminal not in approaches:
                    approaches.append(terminal)
                oracle._map[terminal] = PinAccess(
                    terminal, tuple(dict.fromkeys(approaches))
                )
        return oracle

    def get(self, terminal: Coord) -> Optional[PinAccess]:
        return self._map.get(terminal)

    def commit(self, terminal: Coord, approach: Coord) -> None:
        pa = self._map.get(terminal)
        if pa is not None:
            pa.committed = approach

    def reset_commit(self, terminal: Coord) -> None:
        pa = self._map.get(terminal)
        if pa is not None:
            pa.committed = None


@dataclass
class RoutePlan:
    trunk_row: Optional[int] = None
    trunk_col: Optional[int] = None


class TrackAllocator:
    """Assign dedicated row/column trunks per net (TritonRoute TA)."""

    def __init__(
        self,
        row_ys: List[int],
        col_xs: List[int],
        port_rows: Set[int],
        row_demand: Dict[int, float],
    ):
        self.row_ys = [y for y in row_ys if y not in port_rows]
        self.col_xs = col_xs
        self.port_rows = port_rows
        self.row_demand = row_demand
        self._used_rows: Dict[int, int] = {}
        self._used_cols: Dict[int, int] = {}

    def _row_cost(self, y: int, nid: int, prefer: Optional[int] = None) -> float:
        if y in self._used_rows and self._used_rows[y] != nid:
            return 1e6
        cost = self.row_demand.get(y, 0.0)
        if prefer is not None:
            cost += abs(y - prefer) * 0.35
        return cost

    def _pick_row(
        self,
        nid: int,
        prefer: Optional[int] = None,
        *,
        rank: int = 0,
        avoid: Optional[Set[int]] = None,
    ) -> Optional[int]:
        blocked = avoid or set()
        candidates = [
            y
            for y in self.row_ys
            if y not in blocked or self._used_rows.get(y) == nid
        ]
        candidates.sort(key=lambda y: self._row_cost(y, nid, prefer))
        picked = 0
        for y in candidates:
            if self._row_cost(y, nid, prefer) >= 1e5:
                continue
            if picked < rank:
                picked += 1
                continue
            self._used_rows[y] = nid
            return y
        return None

    def _pick_col(
        self,
        nid: int,
        sink_xs: List[int],
        *,
        rank: int = 0,
        avoid: Optional[Set[int]] = None,
    ) -> Optional[int]:
        if not self.col_xs:
            return None
        target = sum(sink_xs) // max(1, len(sink_xs)) if sink_xs else self.col_xs[0]
        blocked = avoid or set()

        def col_cost(x: int) -> Tuple[float, int]:
            busy = 1e6 if x in self._used_cols and self._used_cols[x] != nid else 0
            if x in blocked and self._used_cols.get(x) != nid:
                busy += 1e5
            return (busy + abs(x - target), x)

        picked = 0
        for x in sorted(self.col_xs, key=col_cost):
            if x in self._used_cols and self._used_cols[x] != nid:
                continue
            if picked < rank:
                picked += 1
                continue
            self._used_cols[x] = nid
            return x
        return self.col_xs[0]

    def release(self, plan: RoutePlan, nid: int) -> None:
        if plan.trunk_row is not None and self._used_rows.get(plan.trunk_row) == nid:
            del self._used_rows[plan.trunk_row]
        if plan.trunk_col is not None and self._used_cols.get(plan.trunk_col) == nid:
            del self._used_cols[plan.trunk_col]

    def assign(
        self,
        net: Net,
        *,
        is_input: bool,
        is_output: bool,
        sink_xs: List[int],
        repair_rank: int = 0,
        avoid_rows: Optional[Set[int]] = None,
        avoid_cols: Optional[Set[int]] = None,
    ) -> RoutePlan:
        prefer_row = None
        if is_input and self.row_ys:
            prefs: List[int] = []
            if net.sources:
                prefs.append(net.sources[0][1])
            fanin_col = self.col_xs[1] if len(self.col_xs) > 1 else 0
            near_sinks = [s for s in net.sinks if s[0] <= fanin_col + 8]
            far_sinks = [s for s in net.sinks if s[0] > fanin_col + 8]
            if near_sinks:
                prefs.append(sum(s[1] for s in near_sinks) // len(near_sinks))
            elif far_sinks:
                prefs.append(sum(s[1] for s in far_sinks) // len(far_sinks))
            if prefs:
                ty = sum(prefs) // len(prefs)
                prefer_row = min(self.row_ys, key=lambda y: abs(y - ty))
        elif is_output and net.sinks and self.row_ys:
            ys = [s[1] for s in net.sinks]
            ty = sum(ys) // max(1, len(ys))
            prefer_row = min(self.row_ys, key=lambda y: abs(y - ty))
        elif net.sinks and self.row_ys:
            pts = list(net.sources) + list(net.sinks)
            ty = sum(p[1] for p in pts) // max(1, len(pts))
            prefer_row = min(self.row_ys, key=lambda y: abs(y - ty))
        elif net.sources:
            prefer_row = net.sources[0][1]
        trunk_row = net.trunk_row if is_input and net.trunk_row is not None else None
        if trunk_row is None:
            trunk_row = self._pick_row(
                net.nid,
                prefer_row,
                rank=repair_rank,
                avoid=avoid_rows,
            )
        elif trunk_row in self._used_rows and self._used_rows[trunk_row] != net.nid:
            trunk_row = self._pick_row(
                net.nid,
                prefer_row,
                rank=repair_rank,
                avoid=avoid_rows,
            )
        else:
            self._used_rows[trunk_row] = net.nid
        trunk_col = net.bus_x if is_input else None
        if trunk_col is None:
            trunk_col = self._pick_col(
                net.nid,
                sink_xs,
                rank=repair_rank,
                avoid=avoid_cols,
            )
        if is_output and net.bus_x is not None:
            trunk_col = net.bus_x
        plan = RoutePlan(trunk_row=trunk_row, trunk_col=trunk_col)
        net.trunk_row = trunk_row
        net.trunk_col = trunk_col
        return plan


class CorridorGraph:
    """Sparse routing graph on row/column corridor intersections."""

    def __init__(
        self,
        canvas: Canvas,
        row_ys: List[int],
        col_xs: List[int],
        bus_owners: Dict[int, int],
        port_rows: Set[int],
        row_demand: Dict[int, float],
    ):
        self.cv = canvas
        self.row_ys = sorted(set(row_ys))
        self.col_xs = sorted(set(col_xs))
        self.bus_owners = bus_owners
        self.port_rows = port_rows
        self.row_demand = row_demand
        self.nodes: Set[Coord] = set()
        self.adj: Dict[Coord, List[Coord]] = defaultdict(list)
        self._build()

    def _bus_blocked(self, x: int, y: int, nid: int) -> bool:
        owner = self.bus_owners.get(x)
        if owner is None or owner == nid:
            return False
        if y in self.port_rows:
            return False
        for ry in self.row_ys:
            if abs(y - ry) <= 1:
                return False
        return True

    def _segment_clear_topology(self, x0: int, y0: int, x1: int, y1: int) -> bool:
        cv = self.cv
        if x0 == x1:
            step = 1 if y1 >= y0 else -1
            for y in range(y0, y1 + step, step):
                if cv.get_kind(x0, y) == CellKind.BLOCKED:
                    return False
            return True
        if y0 == y1:
            step = 1 if x1 >= x0 else -1
            for x in range(x0, x1 + step, step):
                if cv.get_kind(x, y0) == CellKind.BLOCKED:
                    return False
            return True
        return False

    def _segment_clear(self, x0: int, y0: int, x1: int, y1: int, nid: int) -> bool:
        cv = self.cv
        if x0 == x1:
            step = 1 if y1 >= y0 else -1
            for y in range(y0, y1 + step, step):
                if self._bus_blocked(x0, y, nid):
                    return False
                k = cv.get_kind(x0, y)
                if k == CellKind.BLOCKED:
                    return False
                if k == CellKind.WIRE and cv.get_net(x0, y) != nid:
                    return False
                if k == CellKind.TERMINAL and cv.get_net(x0, y) not in (-1, nid):
                    return False
            return True
        if y0 == y1:
            step = 1 if x1 >= x0 else -1
            for x in range(x0, x1 + step, step):
                if self._bus_blocked(x, y0, nid):
                    return False
                k = cv.get_kind(x, y0)
                if k == CellKind.BLOCKED:
                    return False
                if k == CellKind.WIRE and cv.get_net(x, y0) != nid:
                    return False
                if k == CellKind.TERMINAL and cv.get_net(x, y0) not in (-1, nid):
                    return False
            return True
        return False

    def add_node(self, coord: Coord) -> None:
        self.nodes.add(coord)

    def _build(self) -> None:
        for y in self.row_ys:
            for x in self.col_xs:
                self.nodes.add((x, y))
        xs = sorted({x for x, _ in self.nodes})
        ys = sorted({y for _, y in self.nodes})
        for y in ys:
            row = sorted((x, y) for x in xs if (x, y) in self.nodes)
            for i in range(len(row) - 1):
                a, b = row[i], row[i + 1]
                if self._segment_clear_topology(a[0], a[1], b[0], b[1]):
                    self.adj[a].append(b)
                    self.adj[b].append(a)
        for x in xs:
            col = sorted((x, y) for y in ys if (x, y) in self.nodes)
            for i in range(len(col) - 1):
                a, b = col[i], col[i + 1]
                if self._segment_clear_topology(a[0], a[1], b[0], b[1]):
                    self.adj[a].append(b)
                    self.adj[b].append(a)

    def _edge_cost(self, a: Coord, b: Coord) -> int:
        base = abs(a[0] - b[0]) + abs(a[1] - b[1])
        return base + int(self.row_demand.get(a[1], 0) * 2)

    def route(self, start: Coord, goal: Coord, nid: int) -> Optional[List[Coord]]:
        if start == goal:
            return [start]
        self.add_node(start)
        self.add_node(goal)
        adj: Dict[Coord, List[Coord]] = {n: list(neighbors) for n, neighbors in self.adj.items()}
        for n in list(self.nodes):
            if self._segment_clear(start[0], start[1], n[0], n[1], nid):
                adj.setdefault(start, []).append(n)
                adj.setdefault(n, []).append(start)
            if self._segment_clear(goal[0], goal[1], n[0], n[1], nid):
                adj.setdefault(goal, []).append(n)
                adj.setdefault(n, []).append(goal)
        if self._segment_clear(start[0], start[1], goal[0], goal[1], nid):
            adj.setdefault(start, []).append(goal)
            adj.setdefault(goal, []).append(start)

        open_heap: List[Tuple[int, int, Coord]] = []
        heapq.heappush(open_heap, (0, 0, start))
        came: Dict[Coord, Coord] = {}
        g_score: Dict[Coord, int] = {start: 0}
        counter = 0
        while open_heap:
            _, _, cur = heapq.heappop(open_heap)
            if cur == goal:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                path.reverse()
                return self._expand_path(path)
            for nxt in adj.get(cur, ()):
                if not self._segment_clear(cur[0], cur[1], nxt[0], nxt[1], nid):
                    continue
                tentative = g_score[cur] + self._edge_cost(cur, nxt)
                if tentative < g_score.get(nxt, 1 << 30):
                    came[nxt] = cur
                    g_score[nxt] = tentative
                    h = abs(nxt[0] - goal[0]) + abs(nxt[1] - goal[1])
                    counter += 1
                    heapq.heappush(open_heap, (tentative + h, counter, nxt))
        return None

    def _expand_path(self, nodes: List[Coord]) -> List[Coord]:
        out: List[Coord] = []
        for i in range(len(nodes) - 1):
            x0, y0 = nodes[i]
            x1, y1 = nodes[i + 1]
            if not out:
                out.append((x0, y0))
            cx, cy = x0, y0
            while cx != x1:
                cx += 1 if x1 > cx else -1
                out.append((cx, cy))
            while cy != y1:
                cy += 1 if y1 > cy else -1
                out.append((cx, cy))
        return out


class MazeRouter:
    """Route nets using PA targets and corridor-graph maze paths."""

    def __init__(
        self,
        canvas: Canvas,
        graph: CorridorGraph,
        pa: PinAccessOracle,
        fanin_x: int = 0,
        output_terms: Optional[Set[Coord]] = None,
    ):
        self.cv = canvas
        self.graph = graph
        self.pa = pa
        self.fanin_x = fanin_x
        self.output_terms = output_terms or set()
        self._painted: Dict[int, Set[Coord]] = defaultdict(set)
        self.last_failed_sink: Optional[Coord] = None
        self.input_trunk_rows: Set[int] = set()
        self.avoid_rows: Optional[Set[int]] = None

    def rip_up(self, net: Net) -> None:
        for x, y in self._painted.get(net.nid, ()):
            i = self.cv._idx(x, y)
            if self.cv.kind[i] == CellKind.WIRE:
                self.cv.rgb[i] = BLACK
                self.cv.kind[i] = CellKind.EMPTY
                self.cv.net_id[i] = -1
            elif self.cv.kind[i] == CellKind.TERMINAL:
                self.cv.net_id[i] = -1
        self._painted[net.nid].clear()
        for term in net.sources + net.sinks:
            self.pa.reset_commit(term)

    def _bind_terminal(self, pos: Coord, nid: int) -> None:
        x, y = pos
        i = self.cv._idx(x, y)
        if self.cv.kind[i] == CellKind.BLOCKED:
            raise RoutingError(f"Cannot bind terminal at blocked ({x},{y})")
        self.cv.rgb[i] = TERM_COLOR
        self.cv.kind[i] = CellKind.TERMINAL
        self.cv.net_id[i] = nid

    def _terminal_hop(
        self, staging: Coord, terminal: Coord, nid: int
    ) -> Optional[List[Coord]]:
        if staging == terminal:
            return []
        q: deque[Tuple[Coord, List[Coord]]] = deque([(staging, [])])
        seen: Set[Coord] = {staging}
        while q:
            pos, path = q.popleft()
            if len(path) >= 6:
                continue
            px, py = pos
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (px + dx, py + dy)
                if nxt in seen:
                    continue
                if nxt == terminal:
                    k = self.cv.get_kind(nxt[0], nxt[1])
                    if k != CellKind.BLOCKED:
                        return path + [nxt]
                    continue
                k = self.cv.get_kind(nxt[0], nxt[1])
                if k == CellKind.BLOCKED:
                    continue
                if k == CellKind.WIRE and self.cv.get_net(nxt[0], nxt[1]) != nid:
                    continue
                if k == CellKind.TERMINAL and nxt != terminal:
                    continue
                seen.add(nxt)
                q.append((nxt, path + [nxt]))
        return None

    def _paint_path(self, path: List[Coord], nid: int, terminal: Coord) -> None:
        for x, y in path[1:]:
            if (x, y) == terminal:
                self._bind_terminal((x, y), nid)
                self._painted[nid].add((x, y))
            elif self.cv.get_kind(x, y) == CellKind.EMPTY:
                self.cv.paint_wire(x, y, nid)
                self._painted[nid].add((x, y))

    def _astar(
        self,
        start: Coord,
        goal: Coord,
        nid: int,
        max_nodes: int = 8000,
        *,
        avoid_rows: Optional[Set[int]] = None,
        require_clearance: bool = True,
    ) -> Optional[List[Coord]]:
        cv = self.cv
        graph = self.graph
        explored = 0

        def passable(x: int, y: int) -> bool:
            if not cv.in_bounds(x, y):
                return False
            if graph._bus_blocked(x, y, nid):
                return False
            k = cv.get_kind(x, y)
            if k == CellKind.BLOCKED:
                return False
            if k == CellKind.EMPTY:
                return True
            if k == CellKind.WIRE and cv.get_net(x, y) == nid:
                return True
            if k == CellKind.TERMINAL and cv.get_net(x, y) in (-1, nid):
                return True
            return (x, y) == goal

        def clearance_ok(x: int, y: int) -> bool:
            if cv.get_kind(x, y) != CellKind.EMPTY:
                return True
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if not cv.in_bounds(nx, ny):
                    continue
                if (
                    cv.get_kind(nx, ny) == CellKind.WIRE
                    and cv.get_net(nx, ny) != nid
                ):
                    return False
            return True

        open_heap: List[Tuple[int, int, Coord]] = []
        heapq.heappush(open_heap, (0, 0, start))
        came: Dict[Coord, Coord] = {}
        g_score: Dict[Coord, int] = {start: 0}
        counter = 0
        while open_heap:
            explored += 1
            if explored > max_nodes:
                return None
            _, _, cur = heapq.heappop(open_heap)
            if cur == goal:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                path.reverse()
                return path
            cx, cy = cur
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = cx + dx, cy + dy
                if not passable(nx, ny):
                    continue
                if require_clearance and not clearance_ok(nx, ny):
                    continue
                nxt = (nx, ny)
                step = 1
                if avoid_rows and ny in avoid_rows and cy == ny:
                    step += 500
                tentative = g_score[cur] + step
                if tentative < g_score.get(nxt, 1 << 30):
                    came[nxt] = cur
                    g_score[nxt] = tentative
                    h = abs(nx - goal[0]) + abs(ny - goal[1])
                    counter += 1
                    heapq.heappush(open_heap, (tentative + h, counter, nxt))
        return None

    def _rank_approaches(
        self, terminal: Coord, approaches: Tuple[Coord, ...], peers: Set[Coord], nid: int
    ) -> List[Coord]:
        tx, ty = terminal

        def score(ap: Coord) -> Tuple[int, int]:
            ax, ay = ap
            penalty = 0
            for peer in peers:
                if peer == terminal:
                    continue
                px, py = peer
                if px != tx:
                    continue
                if py < ty and ay >= ty:
                    penalty += 8
                if py > ty and ay <= ty:
                    penalty += 8
            if (
                self.cv.get_kind(ax, ay) == CellKind.WIRE
                and self.cv.get_net(ax, ay) not in (-1, nid)
            ):
                penalty += 50
            return (penalty, abs(ay - ty))

        return sorted(approaches, key=score)

    def _cell_passable(self, x: int, y: int, nid: int, goal: Coord) -> bool:
        if not self.cv.in_bounds(x, y):
            return False
        if self.graph._bus_blocked(x, y, nid):
            return False
        k = self.cv.get_kind(x, y)
        if k == CellKind.BLOCKED:
            return False
        if k == CellKind.EMPTY:
            return True
        if k == CellKind.WIRE and self.cv.get_net(x, y) == nid:
            return True
        if k == CellKind.TERMINAL and self.cv.get_net(x, y) in (-1, nid):
            return True
        return (x, y) == goal

    def _route_bus_vertical_with_jog(
        self,
        bus_x: int,
        y0: int,
        y1: int,
        nid: int,
        *,
        own_trunk_row: Optional[int] = None,
        foreign_trunk_rows: Optional[Set[int]] = None,
    ) -> Optional[List[Coord]]:
        """Vertical bus leg that jogs around foreign trunks on corridor rows."""
        start = (bus_x, y0)
        goal = (bus_x, y1)
        reserved = foreign_trunk_rows or set()

        def bus_step_blocked(x: int, y: int) -> bool:
            if not self._cell_passable(x, y, nid, goal):
                return True
            if y in reserved and y != own_trunk_row:
                return True
            return False

        strict = self._strict_axis_path(start, goal, nid)
        if strict is not None and all(
            not bus_step_blocked(px, py) for px, py in strict
        ):
            return strict

        step = 1 if y1 > y0 else -1
        path = [start]
        y = y0
        while y != y1:
            next_y = y + step
            if not bus_step_blocked(bus_x, next_y):
                y = next_y
                path.append((bus_x, y))
                continue
            detoured = False
            skip_to = next_y + step
            if skip_to == y1 or (
                y1 > y0 and skip_to > y1
            ) or (y1 < y0 and skip_to < y1):
                skip_to = next_y
            for dx in (2, -2, 3, -3, 4, -4, 5, -5, 6, -6):
                alt_x = bus_x + dx
                if not self.cv.in_bounds(alt_x, y):
                    continue
                if bus_step_blocked(alt_x, y):
                    continue
                if skip_to != next_y:
                    if bus_step_blocked(alt_x, skip_to) or bus_step_blocked(
                        bus_x, skip_to
                    ):
                        continue
                    bypass = [
                        (alt_x, y),
                        (alt_x, skip_to),
                        (bus_x, skip_to),
                    ]
                else:
                    if bus_step_blocked(bus_x, skip_to):
                        continue
                    bypass = [(bus_x, skip_to)]
                if all(not bus_step_blocked(px, py) for px, py in bypass):
                    path.extend(bypass)
                    y = skip_to
                    detoured = True
                    break
            if not detoured:
                return None
        return path

    def _strict_axis_path(
        self, start: Coord, goal: Coord, nid: int
    ) -> Optional[List[Coord]]:
        """Manhattan path along a single row or column only (no detours)."""
        x0, y0 = start
        x1, y1 = goal
        if x0 != x1 and y0 != y1:
            return None
        if start == goal:
            return [start]
        path = [start]
        if x0 == x1:
            step = 1 if y1 > y0 else -1
            for y in range(y0 + step, y1 + step, step):
                if not self._cell_passable(x0, y, nid, goal):
                    return None
                path.append((x0, y))
        else:
            step = 1 if x1 > x0 else -1
            for x in range(x0 + step, x1 + step, step):
                if not self._cell_passable(x, y0, nid, goal):
                    return None
                path.append((x, y0))
        return path

    def _route_segment(
        self,
        start: Coord,
        terminal: Coord,
        nid: int,
        peers: Optional[Set[Coord]] = None,
        *,
        avoid_rows: Optional[Set[int]] = None,
    ) -> Optional[List[Coord]]:
        if avoid_rows is None:
            avoid_rows = self.avoid_rows
        pa = self.pa.get(terminal)
        targets: List[Coord] = []
        if pa is not None:
            ranked = self._rank_approaches(
                terminal, pa.approaches, peers or set(), nid
            )
            targets.extend(ranked)
            if pa.committed is not None:
                targets.insert(0, pa.committed)
            targets.append(pa.route_target())
        targets.append(terminal)
        seen_t: Set[Coord] = set()
        unique_targets: List[Coord] = []
        for t in targets:
            if t not in seen_t:
                seen_t.add(t)
                unique_targets.append(t)

        best: Optional[List[Coord]] = None
        best_len = 1 << 30
        for target in unique_targets:
            path = self.graph.route(start, target, nid)
            dist = abs(start[0] - target[0]) + abs(start[1] - target[1])
            if path is None and dist <= 512:
                path = self._astar(
                    start,
                    target,
                    nid,
                    max_nodes=min(24000, dist * 60),
                    avoid_rows=avoid_rows,
                    require_clearance=dist > 64,
                )
            if path is None:
                continue
            full = path
            if target != terminal:
                hop = self._terminal_hop(target, terminal, nid)
                if hop is None:
                    continue
                full = path + hop
            if len(full) < best_len:
                best_len = len(full)
                best = full
                if pa is not None and target in pa.approaches:
                    self.pa.commit(terminal, target)
        term_dist = abs(start[0] - terminal[0]) + abs(start[1] - terminal[1])
        if best is None and term_dist <= 512:
            best = self._astar(
                start,
                terminal,
                nid,
                max_nodes=min(24000, term_dist * 60),
                avoid_rows=avoid_rows,
                require_clearance=term_dist > 64,
            )
        return best

    def route_net(self, net: Net, plan: RoutePlan, *, chain_sinks: bool = True) -> None:
        if not net.sources:
            raise RoutingError(f"Net {net.name!r} has no source")
        if not net.sinks:
            return

        drivers: Set[Coord] = set(net.sources)
        for src in net.sources:
            self._bind_terminal(src, net.nid)
            self._painted[net.nid].add(src)
            self.graph.add_node(src)

        sink_set = set(net.sinks)
        net_fanin = self._net_fanin_x(net)
        if not chain_sinks:
            def input_sink_rank(p: Coord) -> Tuple[int, int, int]:
                if p[0] == net_fanin:
                    return (0, p[1], p[0])
                if p[0] <= net_fanin + 8:
                    return (1, p[1], p[0])
                return (2, p[1], p[0])

            sinks = sorted(net.sinks, key=input_sink_rank)
        else:
            sinks = sorted(net.sinks, key=lambda p: (p[1], p[0]))
        for sink in sinks:
            if sink in drivers:
                self._bind_terminal(sink, net.nid)
                continue

            staging = sink
            pa = self.pa.get(sink)
            if pa is not None:
                staging = pa.route_target()
            self.graph.add_node(staging)

            best: Optional[List[Coord]] = None
            starts = sorted(
                drivers,
                key=lambda p: abs(p[0] - staging[0]) + abs(p[1] - staging[1]),
            )
            nearest = abs(starts[0][0] - staging[0]) + abs(starts[0][1] - staging[1])
            trunk_first = not chain_sinks or (
                nearest > 48 and sink[0] > net_fanin + 8
            )

            def try_input_trunk(start: Coord) -> Optional[List[Coord]]:
                row = plan.trunk_row
                if row is None:
                    return None
                avoid_rows = {
                    y for y in self.input_trunk_rows if y != row
                } or None
                bus_x = net.bus_x if net.bus_x is not None else start[0]
                bus_start = (bus_x, start[1])
                bus_land = (bus_x, row)
                fanin_land = (net_fanin, row)
                far_gate = sink[0] > net_fanin + 8
                trunk_ready = self.cv.get_net(
                    fanin_land[0], fanin_land[1]
                ) == net.nid and self.cv.get_kind(
                    fanin_land[0], fanin_land[1]
                ) in (CellKind.WIRE, CellKind.TERMINAL)
                out: List[Coord] = []
                if not (far_gate and trunk_ready):
                    if start != bus_start:
                        hop = self._strict_axis_path(start, bus_start, net.nid)
                        if hop is None:
                            return None
                        out = hop[:]
                    leg1 = self._route_bus_vertical_with_jog(
                        bus_x,
                        bus_start[1],
                        row,
                        net.nid,
                        own_trunk_row=row,
                        foreign_trunk_rows=self.input_trunk_rows,
                    )
                    if leg1 is None:
                        return None
                    if out:
                        out = out + leg1[1:]
                    else:
                        out = leg1[:]
                    if bus_land != fanin_land:
                        mid = self._strict_axis_path(bus_land, fanin_land, net.nid)
                        if mid is None:
                            return None
                        out = out + mid[1:]
                if far_gate:
                    gate_x0 = net_fanin + 8

                    def _trunk_spill(path: List[Coord]) -> bool:
                        return any(
                            y in self.input_trunk_rows and x > gate_x0
                            for x, y in path
                        )

                    if trunk_ready:
                        dist = abs(fanin_land[0] - sink[0]) + abs(
                            fanin_land[1] - sink[1]
                        )
                        for use_avoid in (self.input_trunk_rows, None):
                            direct = self._astar(
                                fanin_land,
                                sink,
                                net.nid,
                                max_nodes=min(32000, max(dist * 80, 8000)),
                                avoid_rows=use_avoid,
                                require_clearance=False,
                            )
                            if direct is not None and not _trunk_spill(direct):
                                return direct

                    tail = None
                    for delta in (8, -8, 12, -12, 16, -16, 20, -20, 24, -24):
                        escape_y = row + delta
                        if escape_y in self.input_trunk_rows:
                            continue
                        escape = (net_fanin, escape_y)
                        if not self._cell_passable(
                            escape[0], escape[1], net.nid, sink
                        ):
                            continue
                        hop = self._strict_axis_path(
                            fanin_land, escape, net.nid
                        )
                        if hop is None:
                            continue
                        dist = abs(escape[0] - sink[0]) + abs(
                            escape[1] - sink[1]
                        )
                        tail = self._route_segment(
                            escape,
                            sink,
                            net.nid,
                            sink_set,
                            avoid_rows=self.input_trunk_rows,
                        )
                        if tail is not None and _trunk_spill(tail):
                            tail = None
                        if tail is None:
                            tail = self._astar(
                                escape,
                                sink,
                                net.nid,
                                max_nodes=min(32000, dist * 80),
                                avoid_rows=self.input_trunk_rows,
                                require_clearance=False,
                            )
                        if tail is None or _trunk_spill(tail):
                            continue
                        out = out + hop[1:] + tail[1:]
                        return out
                    return None
                else:
                    drop = (net_fanin, sink[1])
                    if fanin_land != drop:
                        tail = self._strict_axis_path(fanin_land, drop, net.nid)
                        if tail is None:
                            tail = self._route_segment(
                                fanin_land,
                                drop,
                                net.nid,
                                sink_set,
                                avoid_rows=avoid_rows,
                            )
                        if tail is None:
                            return None
                        out = out + tail[1:]
                if sink != drop:
                    hop = self._route_segment(drop, sink, net.nid, sink_set)
                    if hop is None:
                        return None
                    out = out + hop[1:]
                return out

            def try_trunk() -> Optional[List[Coord]]:
                if plan.trunk_row is None or plan.trunk_col is None:
                    return None
                if not chain_sinks:
                    bus_x = net.bus_x
                    trunk_starts: List[Coord] = []
                    if bus_x is not None:
                        port_y = next(
                            (s[1] for s in net.sources if s[0] in (0, bus_x)),
                            net.sources[0][1] if net.sources else 0,
                        )
                        trunk_starts = [(bus_x, port_y)]
                    else:
                        trunk_starts = list(net.sources[:1])
                    for start in trunk_starts:
                        path = try_input_trunk(start)
                        if path is not None:
                            return path
                    return None
                rows = [plan.trunk_row]
                if self.graph.row_ys:
                    near_row = min(self.graph.row_ys, key=lambda y: abs(y - sink[1]))
                    if near_row not in rows:
                        rows.insert(0, near_row)
                cols: List[int] = []
                for c in (net_fanin, plan.trunk_col, staging[0]):
                    if c not in cols:
                        cols.append(c)
                cols.extend(
                    sorted(
                        {c for c in self.graph.col_xs if abs(c - sink[0]) < 48},
                        key=lambda c: abs(c - sink[0]),
                    )[:3]
                )
                cols = list(dict.fromkeys(cols))
                for row in rows:
                    for col in cols:
                        via = (col, row)
                        self.graph.add_node(via)
                        for start in starts[:2]:
                            leg1 = self.graph.route(start, via, net.nid)
                            dist = abs(start[0] - via[0]) + abs(start[1] - via[1])
                            if leg1 is None and dist <= 320:
                                leg1 = self._astar(
                                    start,
                                    via,
                                    net.nid,
                                    max_nodes=min(12000, dist * 35),
                                )
                            if leg1 is None:
                                continue
                            if not chain_sinks and sink[0] <= net_fanin + 8:
                                drop = (net_fanin, sink[1])
                                if via[0] == net_fanin:
                                    leg2 = self._route_segment(
                                        via, drop, net.nid, sink_set
                                    )
                                else:
                                    mid = (net_fanin, via[1])
                                    leg_a = self._route_segment(
                                        via, mid, net.nid, sink_set
                                    )
                                    leg_b = (
                                        self._route_segment(
                                            mid, drop, net.nid, sink_set
                                        )
                                        if leg_a
                                        else None
                                    )
                                    leg2 = leg_a + leg_b[1:] if leg_a and leg_b else None
                            else:
                                leg2 = self._route_segment(
                                    via, sink, net.nid, sink_set
                                )
                            if leg2 is None:
                                continue
                            return leg1 + leg2[1:]
                return None

            if trunk_first:
                best = try_trunk()

            if best is None and chain_sinks:
                for start in starts:
                    path = self._route_segment(start, sink, net.nid, sink_set)
                    if path is not None:
                        best = path
                        break

            if best is None and chain_sinks:
                best = try_trunk()

            if best is None:
                self.last_failed_sink = sink
                raise RoutingError(
                    f"Failed to route net {net.name!r} to {sink} from {sorted(drivers)}"
                )
            self._paint_path(best, net.nid, sink)
            if chain_sinks and sink in self.output_terms:
                drivers.add(sink)
            elif not chain_sinks and sink[0] <= self._net_fanin_x(net) + 8:
                drivers.add(sink)

    def _net_fanin_x(self, net: Net) -> int:
        return net.fanin_x if net.fanin_x is not None else self.fanin_x


@dataclass
class RepairState:
    failures: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    routed: List[Net] = field(default_factory=list)
    routed_set: Set[int] = field(default_factory=set)
    input_trunk_rot: Dict[str, int] = field(default_factory=dict)


class CongestionOracle:
    """Find foreign-net congestion in a routing bounding box."""

    def __init__(self, canvas: Canvas):
        self.cv = canvas

    def foreign_nids_in_bbox(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        skip_nid: int,
        *,
        margin: int = 2,
    ) -> Set[int]:
        lo_x = max(0, min(x0, x1) - margin)
        hi_x = min(self.cv.width - 1, max(x0, x1) + margin)
        lo_y = max(0, min(y0, y1) - margin)
        hi_y = min(self.cv.height - 1, max(y0, y1) + margin)
        found: Set[int] = set()
        for y in range(lo_y, hi_y + 1):
            for x in range(lo_x, hi_x + 1):
                if self.cv.get_kind(x, y) != CellKind.WIRE:
                    continue
                owner = self.cv.get_net(x, y)
                if owner not in (-1, skip_nid):
                    found.add(owner)
        return found

    def foreign_nids_for_net(self, net: Net, focus: Optional[Coord] = None) -> Set[int]:
        pts = list(net.sources) + list(net.sinks)
        if focus is not None:
            pts.append(focus)
        if not pts:
            return set()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return self.foreign_nids_in_bbox(min(xs), min(ys), max(xs), max(ys), net.nid)


class RouteEngine:
    """Orchestrates track assignment, maze routing, and global repair (Phase 4)."""

    def __init__(
        self,
        canvas: Canvas,
        placement: Placement,
        pa: PinAccessOracle,
        bus_owners: Dict[int, int],
        port_rows: Set[int],
    ):
        self.cv = canvas
        self.placement = placement
        self.pa = pa
        self.bus_owners = bus_owners
        self.port_rows = port_rows
        gate_cols: Set[int] = set(placement.corridor_xs)
        for pg in placement.gates:
            ox, _oy = pg.origin
            gate_cols.add(ox + pg.stamp.terminals["A"][0])
            gate_cols.add(ox + pg.stamp.terminals["O"][0])
        col_xs = sorted(gate_cols)
        self.ta = TrackAllocator(
            placement.row_corridor_ys,
            col_xs,
            port_rows,
            placement.row_demand,
        )
        self.graph = CorridorGraph(
            canvas,
            placement.row_corridor_ys,
            col_xs,
            bus_owners,
            port_rows,
            placement.row_demand,
        )
        fanin_x = placement.corridor_xs[1] if len(placement.corridor_xs) > 1 else 0
        output_terms: Set[Coord] = set()
        for pg in placement.gates:
            ox, oy = pg.origin
            lx, ly = pg.stamp.terminals["O"]
            output_terms.add((ox + lx, oy + ly))
        self.maze = MazeRouter(canvas, self.graph, pa, fanin_x, output_terms)
        self.congestion = CongestionOracle(canvas)
        self._plans: Dict[int, RoutePlan] = {}
        self._nid_to_net: Dict[int, Net] = {}

    def _is_input(self, net: Net, input_roots: Set[str]) -> bool:
        return net.name in input_roots

    def _is_output(self, net: Net, output_roots: Set[str]) -> bool:
        return net.name in output_roots

    def _is_internal(
        self, net: Net, input_roots: Set[str], output_roots: Set[str]
    ) -> bool:
        return not self._is_input(net, input_roots) and not self._is_output(
            net, output_roots
        )

    def _reset_internal_trunks(self, net: Net, input_roots: Set[str]) -> None:
        if net.name not in input_roots:
            net.trunk_row = None
            net.trunk_col = None

    def _rip_up_net(self, net: Net) -> None:
        plan = self._plans.pop(net.nid, None)
        if plan is not None:
            self.ta.release(plan, net.nid)
        self.maze.rip_up(net)

    def _rotate_input_trunk(self, net: Net, input_roots: Set[str]) -> None:
        if net.name not in input_roots or not self._input_trunk_usable:
            return
        self._state.input_trunk_rot[net.name] = (
            self._state.input_trunk_rot.get(net.name, 0) + 1
        )
        rot = self._state.input_trunk_rot[net.name]
        order_idx = self._input_order.get(net.name, 0)
        ranked = sorted(
            self._input_trunk_usable,
            key=lambda y: (
                abs(y - (net.sources[0][1] if net.sources else y)),
                y,
            ),
        )
        net.trunk_row = ranked[(order_idx + rot) % len(ranked)]

    def _rip_up_batch(
        self,
        nets: Iterable[Net],
        input_roots: Set[str],
    ) -> List[Net]:
        ripped: List[Net] = []
        for net in nets:
            was_routed = net.nid in self._state.routed_set
            self._rip_up_net(net)
            if not was_routed:
                continue
            self._state.routed_set.discard(net.nid)
            if net.name in input_roots:
                self._rotate_input_trunk(net, input_roots)
            else:
                self._reset_internal_trunks(net, input_roots)
            ripped.append(net)
        self._state.routed = [
            n for n in self._state.routed if n.nid in self._state.routed_set
        ]
        return ripped

    def _foreign_routed_nets(self, net: Net, focus: Optional[Coord]) -> List[Net]:
        foreign = self.congestion.foreign_nids_for_net(net, focus)
        found: List[Net] = []
        for nid in foreign:
            other = self._nid_to_net.get(nid)
            if other is None or other.nid == net.nid:
                continue
            if other.nid not in self._state.routed_set:
                continue
            found.append(other)
        return found

    def _conflicting_internals(
        self,
        net: Net,
        focus: Optional[Coord],
        input_roots: Set[str],
        output_roots: Set[str],
    ) -> List[Net]:
        conflicts = [
            n
            for n in self._foreign_routed_nets(net, focus)
            if self._is_internal(n, input_roots, output_roots)
        ]
        conflicts.sort(
            key=lambda n: (self._net_layers.get(n.name, 0), n.nid),
            reverse=True,
        )
        return conflicts

    def _blocking_inputs(
        self,
        net: Net,
        focus: Optional[Coord],
        input_roots: Set[str],
    ) -> List[Net]:
        my_order = self._input_order.get(net.name, 0)
        blockers = [
            n
            for n in self._foreign_routed_nets(net, focus)
            if n.name in input_roots
            and self._input_order.get(n.name, 0) < my_order
        ]
        blockers.sort(key=lambda n: self._input_order.get(n.name, 0))
        return blockers

    def _try_route(
        self,
        net: Net,
        *,
        is_input: bool,
        is_output: bool,
        chain: bool,
        repair_rank: int = 0,
        avoid_rows: Optional[Set[int]] = None,
        avoid_cols: Optional[Set[int]] = None,
    ) -> bool:
        sink_xs = [s[0] for s in net.sinks]
        plan = self.ta.assign(
            net,
            is_input=is_input,
            is_output=is_output,
            sink_xs=sink_xs,
            repair_rank=repair_rank,
            avoid_rows=avoid_rows,
            avoid_cols=avoid_cols,
        )
        self._plans[net.nid] = plan
        self.maze.last_failed_sink = None
        self.maze.avoid_rows = avoid_rows
        try:
            self.maze.route_net(net, plan, chain_sinks=chain)
            return True
        except RoutingError:
            self._rip_up_net(net)
            return False

    def _requeue_after_rip(
        self, pending: deque, ripped: Iterable[Net], failing: Net
    ) -> None:
        """Re-queue ripped nets before the failing net (preserve rip order)."""
        chain = list(ripped) + [failing]
        pending.extendleft(reversed(chain))

    def _repair(
        self,
        net: Net,
        pending: deque,
        input_roots: Set[str],
        output_roots: Set[str],
    ) -> None:
        level = self._state.failures[net.nid]
        focus = self.maze.last_failed_sink
        victims: List[Net] = []

        if level <= 2:
            if self._is_input(net, input_roots):
                victims = self._blocking_inputs(net, focus, input_roots)
            if not victims:
                conflicts = self._conflicting_internals(
                    net, focus, input_roots, output_roots
                )
                victims = conflicts[: max(1, min(3, len(conflicts)))]
            if (
                not victims
                and level >= 2
                and self._is_internal(net, input_roots, output_roots)
            ):
                victims = [
                    n
                    for n in self._foreign_routed_nets(net, focus)
                    if n.name in input_roots
                ]
                victims.sort(
                    key=lambda n: self._input_order.get(n.name, 0),
                    reverse=True,
                )
                victims = victims[:1]
            if victims:
                ripped = self._rip_up_batch(victims, input_roots)
                self._requeue_after_rip(pending, ripped, net)
                return
            level = 3

        if level <= 4:
            layer = self._net_layers.get(net.name, 0)
            victims = [
                n
                for n in self._state.routed
                if self._is_internal(n, input_roots, output_roots)
                and self._net_layers.get(n.name, 0) >= layer
            ]
            ripped = self._rip_up_batch(victims, input_roots)
            self._requeue_after_rip(pending, ripped, net)
            return

        victims = [
            n
            for n in self._state.routed
            if self._is_internal(n, input_roots, output_roots)
        ]
        ripped = self._rip_up_batch(victims, input_roots)
        self._requeue_after_rip(pending, ripped, net)

    def route_all(
        self,
        nets: Dict[str, Net],
        order: List[Net],
        input_roots: Set[str],
        output_roots: Set[str],
        net_layers: Optional[Dict[str, int]] = None,
        input_order: Optional[Dict[str, int]] = None,
    ) -> None:
        self._nid_to_net = {n.nid: n for n in nets.values()}
        self._net_layers = net_layers or {}
        self._input_order = input_order or {}
        self._input_trunk_usable = [
            ry
            for ry in self.placement.row_corridor_ys
            if all(abs(ry - pr) > 3 for pr in self.port_rows)
        ]
        self._state = RepairState()
        self.maze.input_trunk_rows = {
            n.trunk_row
            for n in nets.values()
            if n.name in input_roots and n.trunk_row is not None
        }
        pending: deque = deque(order)
        attempts = 0
        max_attempts = max(len(order) * 25, 80)
        stall = 0

        while pending and attempts < max_attempts:
            attempts += 1
            routed_before = len(self._state.routed_set)
            net = pending.popleft()
            is_input = self._is_input(net, input_roots)
            is_output = self._is_output(net, output_roots)
            chain = not (is_input or is_output)
            fails = self._state.failures[net.nid]
            repair_rank = min(fails, 4)

            foreign = self.congestion.foreign_nids_for_net(
                net, self.maze.last_failed_sink
            )
            avoid_rows: Set[int] = set()
            avoid_cols: Set[int] = set()
            if not is_input and not is_output:
                avoid_rows.update(self.maze.input_trunk_rows)
            for nid in foreign:
                plan = self._plans.get(nid)
                if plan is not None:
                    if plan.trunk_row is not None:
                        avoid_rows.add(plan.trunk_row)
                    if plan.trunk_col is not None:
                        avoid_cols.add(plan.trunk_col)

            if self._try_route(
                net,
                is_input=is_input,
                is_output=is_output,
                chain=chain,
                repair_rank=repair_rank,
                avoid_rows=avoid_rows or None,
                avoid_cols=avoid_cols or None,
            ):
                self._state.routed.append(net)
                self._state.routed_set.add(net.nid)
                stall = 0
                continue

            self._state.failures[net.nid] += 1
            self._repair(net, pending, input_roots, output_roots)
            if len(self._state.routed_set) == routed_before:
                stall += 1
                if stall > len(order):
                    break
            else:
                stall = 0

        if pending:
            failed = pending[0]
            raise RoutingError(f"Unable to route net {failed.name!r}")


# ---------------------------------------------------------------------------
# Top-level place & route driver
# ---------------------------------------------------------------------------


class CaPlaceRoute:
    def __init__(self, netlist: BlifNetlist, channel: int = 8, verbose: bool = False):
        self.nl = netlist
        self.base_channel = channel
        self.verbose = verbose

    def run(self) -> Canvas:
        last_err: Optional[Exception] = None
        for attempt, channel in enumerate(range(self.base_channel, self.base_channel + 16, 4)):
            try:
                if self.verbose and attempt:
                    print(f"Retrying with channel={channel}", file=sys.stderr)
                return self._place_and_route(channel)
            except RoutingError as err:
                last_err = err
                if self.verbose:
                    print(f"Routing failed: {err}", file=sys.stderr)
        raise RoutingError(f"Unable to route design after retries: {last_err}")

    def _place_and_route(self, channel: int) -> Canvas:
        placer = Placer(self.nl, channel=channel)
        self._placer = placer
        placement = placer.place()
        cv = Canvas(placement.width, placement.height)
        self._placement = placement

        # Stamp gates and reserve keep-out around cores.
        gate_terms: Dict[int, Dict[str, Coord]] = {}
        for pg in placement.gates:
            terms = cv.stamp_gate(pg.stamp, pg.origin, {})
            pg.terminals = terms
            gate_terms[pg.gate.index] = terms
            self._reserve_keepout(cv, pg)

        nets = self._build_nets(gate_terms)
        pa = PinAccessOracle.build(placement.gates)
        output_bus_x = placement.width - placer.margin

        # Primary I/O stubs on canvas edges (must exist before routing).
        self._place_input_ports(cv, nets)
        self._place_output_ports(cv, nets, output_bus_x)
        self._prepare_fanin_stubs(cv, nets, placer.fanin_x)
        port_row_list = [4 + i * 8 for i in range(len(self.nl.inputs))]
        self._assign_input_trunk_rows(nets, placement.row_corridor_ys, port_row_list)
        self._extend_input_bus_trunks(cv, nets, placement.row_corridor_ys)

        port_rows: Set[int] = set()
        for i in range(len(self.nl.inputs)):
            port_rows.add(4 + i * 8)
        margin_y = cv.height - placer.margin + 4
        for i in range(len(self.nl.outputs)):
            port_rows.add(margin_y + i * 8)

        bus_owners: Dict[int, int] = {}
        for port in self.nl.inputs:
            net = nets[self.nl.resolve(port)]
            if net.bus_x is not None:
                bus_owners[net.bus_x] = net.nid
        for port in self.nl.outputs:
            net = nets[self.nl.resolve(port)]
            if net.bus_x is not None:
                bus_owners[net.bus_x] = net.nid

        engine = RouteEngine(cv, placement, pa, bus_owners, port_rows)

        input_roots = {self.nl.resolve(p) for p in self.nl.inputs}
        output_roots = {self.nl.resolve(p) for p in self.nl.outputs}

        input_order = {
            self.nl.resolve(p): i for i, p in enumerate(self.nl.inputs)
        }
        out_by_term = {
            pg.terminals["O"]: placement.layer_of[pg.gate.index]
            for pg in placement.gates
        }
        net_layers: Dict[str, int] = {}
        for net in nets.values():
            layers = [out_by_term[s] for s in net.sources if s in out_by_term]
            net_layers[net.name] = min(layers) if layers else 0

        def route_order(net: Net) -> Tuple[int, int, int]:
            if net.name in input_roots:
                trunk = net.trunk_row if net.trunk_row is not None else 0
                return (0, -trunk, input_order.get(net.name, 0), net.nid)
            if net.name in output_roots:
                return (2, 0, net.nid)
            layer = net_layers.get(net.name, 0)
            return (1, layer, len(net.sinks), net.nid)

        order = sorted(nets.values(), key=route_order)
        engine.route_all(
            nets,
            order,
            input_roots,
            output_roots,
            net_layers=net_layers,
            input_order=input_order,
        )

        self._color_output_ports(cv, nets)
        cv.pad_to_multiple_of(8)
        return cv

    def _reserve_keepout(self, cv: Canvas, pg: PlacedGate) -> None:
        """Block wire placement on cores; leave corridors routable."""
        ox, oy = pg.origin
        for (lx, ly), sp in pg.stamp.pixels.items():
            if sp.role == "#":
                cv.set_blocked(ox + lx, oy + ly)

    def _build_nets(self, gate_terms: Dict[int, Dict[str, Coord]]) -> Dict[str, Net]:
        roots: Dict[str, str] = {}
        for g in self.nl.gates:
            for sig in (g.out, g.a, g.b):
                roots[self.nl.resolve(sig)] = self.nl.resolve(sig)
        for port in self.nl.inputs + self.nl.outputs:
            roots[self.nl.resolve(port)] = self.nl.resolve(port)

        nets: Dict[str, Net] = {}
        for i, root in enumerate(sorted(set(roots.values()))):
            nets[root] = Net(i, root)

        def net_for(sig: str) -> Net:
            return nets[self.nl.resolve(sig)]

        for g in self.nl.gates:
            net_for(g.out).sources.append(gate_terms[g.index]["O"])
            for pin in ("a", "b"):
                net_for(getattr(g, pin)).sinks.append(gate_terms[g.index][pin.upper()])

        # Deduplicate terminals within a net.
        for net in nets.values():
            net.sources = list(dict.fromkeys(net.sources))
            net.sinks = list(dict.fromkeys(net.sinks))

        return nets

    def _assign_input_trunk_rows(
        self,
        nets: Dict[str, Net],
        row_corridor_ys: List[int],
        port_rows: List[int],
    ) -> None:
        usable = [
            ry
            for ry in row_corridor_ys
            if all(abs(ry - pr) > 3 for pr in port_rows)
        ]
        if not usable:
            return
        fanin_col = self._placer.fanin_x
        min_gap = max(12, self._placer.channel // 2)
        used: Set[int] = set()
        for i, port in enumerate(self.nl.inputs):
            net = nets[self.nl.resolve(port)]
            gate_sinks = [s for s in net.sinks if s[0] > fanin_col + 8]
            near_sinks = [s for s in net.sinks if s[0] <= fanin_col + 8]
            if near_sinks:
                target_y = sum(s[1] for s in near_sinks) // len(near_sinks)
            elif gate_sinks:
                target_y = sum(s[1] for s in gate_sinks) // len(gate_sinks)
            elif i < len(port_rows):
                target_y = port_rows[i]
            else:
                target_y = usable[0]
            ranked = sorted(usable, key=lambda y: abs(y - target_y))
            chosen = None
            for row in ranked:
                if row in used:
                    continue
                if all(abs(row - u) >= min_gap for u in used):
                    chosen = row
                    break
            if chosen is None:
                for row in ranked:
                    if row not in used:
                        chosen = row
                        break
            if chosen is None:
                chosen = ranked[0]
            net.trunk_row = chosen
            used.add(chosen)

    def _prepare_fanin_stubs(
        self, cv: Canvas, nets: Dict[str, Net], fanin_x: int
    ) -> None:
        """Stage left-column gate inputs on per-input fan-in corridors before routing."""
        gate_x0 = self._placer.margin + max(
            self._placer.channel,
            len(self.nl.inputs) * 10 + self._placer.channel,
        )
        for i, port in enumerate(self.nl.inputs):
            net = nets[self.nl.resolve(port)]
            lane_x = fanin_x + i * 8
            net.fanin_x = lane_x
            extra: List[Coord] = []
            for sink in net.sinks:
                if sink[0] > gate_x0:
                    continue
                stub = (lane_x, sink[1])
                if not cv.in_bounds(*stub):
                    continue
                if cv.get_kind(*stub) == CellKind.EMPTY:
                    cv.paint_wire(stub[0], stub[1], net.nid, INPUT_COLOR)
                if stub not in net.sinks and stub not in extra:
                    extra.append(stub)
            for stub in extra:
                net.sinks.insert(0, stub)

    def _extend_input_bus_trunks(
        self, cv: Canvas, nets: Dict[str, Net], row_corridor_ys: List[int]
    ) -> None:
        """Paint vertical input buses; leave corridor rows open for trunk crossings."""
        margin = self._placer.margin
        corridor_rows = set(row_corridor_ys)
        for port in self.nl.inputs:
            net = nets[self.nl.resolve(port)]
            lane_x = net.bus_x
            trunk_y = net.trunk_row
            if lane_x is None or trunk_y is None:
                continue
            for ty in range(margin, trunk_y + 1):
                if ty in corridor_rows and ty != trunk_y:
                    continue
                if cv.get_kind(lane_x, ty) == CellKind.EMPTY:
                    cv.paint_wire(lane_x, ty, net.nid, INPUT_COLOR)

    def _place_input_ports(self, cv: Canvas, nets: Dict[str, Net]) -> None:
        base_bus = self._placer.bus_x
        y = 4
        for i, port in enumerate(self.nl.inputs):
            net = nets[self.nl.resolve(port)]
            lane_x = base_bus + i * 10
            net.bus_x = lane_x
            cv.paint_wire(0, y, net.nid, INPUT_COLOR)
            if (0, y) not in net.sources:
                net.sources.append((0, y))
            if cv.in_bounds(lane_x, y):
                cv.paint_wire(lane_x, y, net.nid, INPUT_COLOR)
                net.sources.append((lane_x, y))
            y += 8

    def _place_output_ports(
        self, cv: Canvas, nets: Dict[str, Net], output_bus_x: int
    ) -> None:
        """Right-edge output stubs in the bottom margin, away from input bus rows."""
        margin = self._placer.margin
        lane_spacing = 10
        x = cv.width - 1
        base_y = cv.height - margin + 4
        for i, port in enumerate(self.nl.outputs):
            net = nets[self.nl.resolve(port)]
            y = base_y + i * 8
            lane_x = output_bus_x - i * lane_spacing
            net.bus_x = lane_x
            if (x, y) not in net.sinks:
                net.sinks.append((x, y))
            if cv.in_bounds(lane_x, y):
                cv.paint_wire(lane_x, y, net.nid, OUTPUT_COLOR)
                net.sinks.append((lane_x, y))

    def _color_output_ports(self, cv: Canvas, nets: Dict[str, Net]) -> None:
        for port in self.nl.outputs:
            net = nets[self.nl.resolve(port)]
            for px, py in net.sinks:
                if px == cv.width - 1:
                    i = cv._idx(px, py)
                    cv.rgb[i] = OUTPUT_COLOR


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Place and route a NAND-only BLIF netlist into a Circuit Artist PNG"
    )
    parser.add_argument("blif", help="Input BLIF file (.gate NAND2 …)")
    parser.add_argument("-o", "--output", default="circuit.png", help="Output PNG path")
    parser.add_argument(
        "--channel",
        type=int,
        default=16,
        help="Routing channel width between gate columns (pixels); auto-expands on failure",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print retry diagnostics")
    args = parser.parse_args(argv)

    nl = BlifParser().parse(args.blif)
    if args.verbose:
        print(
            f"Parsed {len(nl.gates)} NAND2 gates, "
            f"{len(nl.inputs)} inputs, {len(nl.outputs)} outputs",
            file=sys.stderr,
        )

    cv = CaPlaceRoute(nl, channel=args.channel, verbose=args.verbose).run()
    img = cv.to_image()
    img.save(args.output)
    if args.verbose:
        print(f"Wrote {args.output} ({cv.width}x{cv.height})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
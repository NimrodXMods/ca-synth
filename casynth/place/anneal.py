"""Simulated-annealing row placement.

Moves: swap two cells (same or different rows), move one cell to another row / position, or change a cell's
orientation. A row may run empty (it then takes no space, see rows.layout) and is dropped from the result, so the
anneal can trade rows for row width up to the balance target; it never adds rows. Gaps (row_gap, cell_gap,
left_gap, top_gap) are kept, a cell_gap travelling with its cell. After a move the rows are re-packed with
rows.layout and every net touching a cell whose position or orientation changed is re-evaluated.
Cost = HPWL over net terminals (tile pins at their oriented positions, level pins fixed)
+ w_congestion * RUDY overflow + w_cross * crossing proxy (net pairs whose terminal bounding boxes overlap)
+ w_balance * max(0, longest row width - target_width).
Schedule: VPR's adaptive one as in nextpnr placer1.cc (~lines 325-346): the range limit (in rows and in positions
within a row) follows the acceptance rate, the temperature drops faster the more moves are accepted. Moves are
judged by their cost change relative to the current cost (as nextpnr does), so temperatures are scale-free.
"""

import copy
import math
import random

from casynth.common.geometry import transformed_size
from casynth.common.netlist import IO, Netlist, net_terminals
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile
from casynth.place import PlaceParams
from casynth.place.rows import RowPlan, layout, origin, target_width

SUPPLY = 0.5  # routable wire length per free pixel of area (the 2-px lattice holds 1.0 in h + v; half is usable)
T0_SCALE = 0.3  # start temperature / sigma of relative random-move costs (VPR: 20, from a random start)
INNER_MOVES = 5  # moves per cell per temperature step; params.moves_per_cell caps the moves per cell of a run
P_ORIENT = 0.2  # share of moves that only change the orientation
P_SWAP = 0.5  # share of the other moves that swap two cells (the rest move one cell to another place)
EXIT_EPS = 0.005  # VPR exit: stop once the temperature is below EXIT_EPS / number of nets
REFINE_RANGE = 3  # initial range limit (rows / positions) of a low-temperature refine
REFINE_TEMP = 0.005  # t_start suggested for a refine: a 0.5 % worse move is accepted with p = 1/e
BIN_KEY = 1 << 16  # RUDY bin (bi, bj) is stored as bj * BIN_KEY + bi


def placement_cost(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, plan: RowPlan,
                   params: PlaceParams) -> float:
    """The annealer's cost of a plan, computed from scratch."""
    return _Model(nl, tiles, spec, plan, params).total()


def anneal(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, plan: RowPlan, params: PlaceParams,
           t_start: float | None = None) -> RowPlan:
    """The cheapest plan seen while annealing from `plan` (never costlier than `plan`), without empty rows.

    t_start None: a full anneal from a temperature measured on random moves, range limit = the whole plan.
    t_start given: a low-temperature refine from that temperature with a small range limit.
    Deterministic for params.seed; `plan` is not modified.
    """
    m = _Model(nl, tiles, spec, plan, params)
    n = len(m.names)
    if n == 0:
        return copy.deepcopy(plan)
    rng = random.Random(params.seed)
    span = max(len(m.rows), max(len(row) for row in m.rows))
    if t_start is None:
        deltas = []
        for _ in range(n):
            move = m.random_move(rng, span)
            if move:
                d, undo = m.apply(move)
                deltas.append(d / max(m.total() - d, 1e-9))
                m.undo(undo)
        mean = sum(deltas) / len(deltas) if deltas else 0.0
        temp = T0_SCALE * math.sqrt(sum((d - mean) ** 2 for d in deltas) / len(deltas)) if deltas else 0.0
        rlim = span
    else:
        temp = t_start
        rlim = min(REFINE_RANGE, span)

    cur = m.total()
    best, best_plan = cur, m.plan()
    avg = cur
    budget = max(1, params.moves_per_cell) * n
    step = INNER_MOVES * n
    t_exit = EXIT_EPS / max(1, len(m.bb))
    moves = 0
    while moves < budget:
        tried = accepted = 0
        for _ in range(min(step, budget - moves)):
            moves += 1
            move = m.random_move(rng, rlim)
            if not move:
                continue
            tried += 1
            d, undo = m.apply(move)
            rel = d / max(cur, 1e-9)
            if d <= 0 or (temp > 0 and rng.random() < math.exp(-rel / temp)):
                accepted += 1
                cur += d
                if cur < best - 1e-6:
                    best, best_plan = cur, m.plan()
            else:
                m.undo(undo)
        if temp <= 0 or temp < t_exit:
            break
        ra = accepted / tried if tried else 0.0
        if 0 < cur < 0.95 * avg:
            avg = 0.8 * avg + 0.2 * cur  # still improving quickly: keep the temperature
        else:
            rlim = max(1, min(span, int(rlim * (1.0 - 0.44 + ra) + 0.5)))
            if ra > 0.96:
                temp *= 0.5
            elif ra > 0.8:
                temp *= 0.9
            elif ra > 0.15 and rlim > 1:
                temp *= 0.95
            else:
                temp *= 0.8
    return RowPlan([row for row in best_plan.rows if row],
                   [g for row, g in zip(best_plan.rows, best_plan.row_gap) if row],
                   best_plan.cell_gap, best_plan.left_gap, best_plan.top_gap)


class _Model:
    """Incremental cost of one row plan; cells are indices into names."""

    def __init__(self, nl, tiles, spec, plan, params):
        self.w_cong, self.w_cross, self.w_bal = params.w_congestion, params.w_cross, params.w_balance
        self.gutter = params.gutter_px
        self.names = [c.name for c in nl.cells]
        index = {name: i for i, name in enumerate(self.names)}
        types = [c.type for c in nl.cells]
        oriented = {t: [tiles[t].oriented(o) for o in range(8)] for t in sorted(set(types))}
        self.offsets = [[{p.name: (p.x, p.y) for p in oriented[t][o].pins.values()} for o in range(8)]
                        for t in types]  # cell -> orientation -> pin -> (dx, dy)
        self.raw = [[(oriented[t][o].w, oriented[t][o].h) for o in range(8)] for t in types]
        self.esize = [[transformed_size(tiles[t].w + tiles[t].w % 2, tiles[t].h + tiles[t].h % 2, o)
                       for o in range(8)] for t in types]

        self.rows = [[(index[name], o) for name, o in row] for row in plan.rows]
        self.orient = [0] * len(self.names)
        self.row_of = [0] * len(self.names)
        for r, row in enumerate(self.rows):
            for i, o in row:
                self.orient[i], self.row_of[i] = o, r
        self.row_gap, self.cell_gap = list(plan.row_gap), dict(plan.cell_gap)
        self.left_gap, self.top_gap = plan.left_gap, plan.top_gap
        self.gap = [plan.cell_gap.get(name, 0) for name in self.names]
        self.x0, self.y0 = origin(plan, params)
        self.target = target_width(nl, tiles, params)
        self.pos, self.widths = self._layout()

        pins = pin_positions(spec)
        self.net_cells: list[list[tuple[int, str]]] = []  # net -> (cell, pin) terminals
        self.net_fixed: list[list[tuple[int, int]]] = []  # net -> level-pin terminals
        self.cell_nets: list[set[int]] = [set() for _ in self.names]
        for _net, terms in sorted(net_terminals(nl).items()):
            cells, fixed = [], []
            for t in terms:
                if t.owner == IO:
                    port, bit = t.pin[:-1].rsplit("[", 1)
                    if (port, int(bit)) in pins:
                        fixed.append(pins[(port, int(bit))])
                else:
                    cells.append((index[t.owner], t.pin))
            if len(cells) + len(fixed) < 2:
                continue
            k = len(self.net_cells)
            self.net_cells.append(cells)
            self.net_fixed.append(fixed)
            for i, _pin in cells:
                self.cell_nets[i].add(k)

        # RUDY bins: a uniform grid of one (largest) cell pitch
        self.bin = max((max(s[0]) for s in self.esize), default=8) + self.gutter
        self.supply_full = SUPPLY * self.bin * self.bin
        self.demand: dict[int, float] = {}
        self.occ: dict[int, int] = {}  # bin -> tile pixels in it
        for i in range(len(self.names)):
            for b, a in self._cover(self._rect(i, self.orient[i])):
                self.occ[b] = self.occ.get(b, 0) + a
        self.bb = [self._bbox(k) for k in range(len(self.net_cells))]
        self.rudy = [self._rudy(b) for b in self.bb]
        for parts in self.rudy:
            for b, v in parts:
                self.demand[b] = self.demand.get(b, 0.0) + v
        self.hpwl = sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in self.bb)
        self.overflow = sum(self._over(b) for b in self.demand)
        self.cross = sum(_overlap(self.bb[a], self.bb[b])
                         for a in range(len(self.bb)) for b in range(a + 1, len(self.bb)))
        self.balance = self._balance()

    # --- geometry -------------------------------------------------------------------------------------------------

    def _layout(self):
        pos, widths, _tops, _heights = layout(self.rows, lambda i, o: self.esize[i][o], self.gap.__getitem__,
                                              self.row_gap, self.x0, self.y0, self.gutter)
        return [pos[i] for i in range(len(self.names))], widths

    def _rect(self, i, o):
        x, y = self.pos[i]
        w, h = self.raw[i][o]
        return x, y, x + w, y + h

    def _balance(self):
        return max(0, max(self.widths, default=0) - self.target)

    def _bbox(self, k):
        xs, ys = [], []
        for i, pin in self.net_cells[k]:
            x, y = self.pos[i]
            dx, dy = self.offsets[i][self.orient[i]][pin]
            xs.append(x + dx)
            ys.append(y + dy)
        for x, y in self.net_fixed[k]:
            xs.append(x)
            ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys))

    def _spread(self, x0, y0, x1, y1, scale):
        """[(bin, scale * overlap area)] for the pixel box [x0, x1) x [y0, y1)."""
        s, out = self.bin, []
        for bj in range(y0 // s, (y1 - 1) // s + 1):
            h = min(y1, (bj + 1) * s) - max(y0, bj * s)
            for bi in range(x0 // s, (x1 - 1) // s + 1):
                out.append((bj * BIN_KEY + bi, scale * (min(x1, (bi + 1) * s) - max(x0, bi * s)) * h))
        return out

    def _cover(self, rect):
        return self._spread(*rect, 1)

    def _rudy(self, bb):
        """[(bin, demand)] of one net: wire length (w + h) spread evenly over its bounding box."""
        x0, y0, x1, y1 = bb
        x1 += 1
        y1 += 1
        return self._spread(x0, y0, x1, y1, ((x1 - x0) + (y1 - y0)) / ((x1 - x0) * (y1 - y0)))

    def _over(self, b):
        return max(0.0, self.demand.get(b, 0.0) - (self.supply_full - SUPPLY * self.occ.get(b, 0)))

    def total(self) -> float:
        return (self.hpwl + self.w_cong * self.overflow + self.w_cross * self.cross
                + self.w_bal * self.balance)

    def plan(self) -> RowPlan:
        return RowPlan([[(self.names[i], o) for i, o in row] for row in self.rows], list(self.row_gap),
                       dict(self.cell_gap), self.left_gap, self.top_gap)

    # --- moves ----------------------------------------------------------------------------------------------------

    def _index(self, i):
        r = self.row_of[i]
        return r, next(k for k, (c, _) in enumerate(self.rows[r]) if c == i)

    def random_move(self, rng, rlim):
        """("swap", i, j) | ("move", i, row, position) | ("orient", i, o), or None if the drawn move changes
        nothing. rlim bounds the row distance and the position distance (a swap into an empty row is a move)."""
        i = rng.randrange(len(self.names))
        if rng.random() < P_ORIENT:
            return ("orient", i, (self.orient[i] + rng.randrange(1, 8)) % 8)
        r, k = self._index(i)
        r2 = rng.randint(max(0, r - rlim), min(len(self.rows) - 1, r + rlim))
        if rng.random() < P_SWAP and self.rows[r2]:
            last = len(self.rows[r2]) - 1
            j = self.rows[r2][rng.randint(min(max(0, k - rlim), last), min(last, k + rlim))][0]
            return None if j == i else ("swap", i, j)
        last = len(self.rows[r2]) - (r2 == r)  # insertion positions after taking i out: 0..last
        k2 = rng.randint(min(max(0, k - rlim), last), min(last, k + rlim))
        return None if (r2, k2) == (r, k) else ("move", i, r2, k2)

    def _change(self, move):
        """Make the structural change; return what _restore needs."""
        kind, i = move[0], move[1]
        r, k = self._index(i)
        if kind == "orient":
            saved = {r: list(self.rows[r])}, [(i, self.row_of[i], self.orient[i])]
            self.rows[r][k] = (i, move[2])
            self.orient[i] = move[2]
        elif kind == "swap":
            j = move[2]
            r2, k2 = self._index(j)
            saved = {r: list(self.rows[r]), r2: list(self.rows[r2])}, [(i, r, self.orient[i]),
                                                                        (j, r2, self.orient[j])]
            self.rows[r][k], self.rows[r2][k2] = self.rows[r2][k2], self.rows[r][k]
            self.row_of[i], self.row_of[j] = r2, r
        else:
            r2, k2 = move[2], move[3]
            saved = {r: list(self.rows[r]), r2: list(self.rows[r2])}, [(i, r, self.orient[i])]
            entry = self.rows[r].pop(k)
            self.rows[r2].insert(k2, entry)
            self.row_of[i] = r2
        return saved

    def _restore(self, saved):
        rows, cells = saved
        for r, row in rows.items():
            self.rows[r] = row
        for i, r, o in cells:
            self.row_of[i], self.orient[i] = r, o

    def apply(self, move):
        """Make the move; return (cost change, undo record)."""
        before = (self.hpwl, self.overflow, self.cross, self.balance, self.widths)
        old_total = self.total()
        i = move[1]
        old_o = self.orient[i]
        saved = self._change(move)
        new_pos, widths = self._layout()
        changed = [c for c in range(len(self.names)) if new_pos[c] != self.pos[c] or c == i]
        old_rects = [self._rect(c, old_o if c == i else self.orient[c]) for c in changed]
        old_pos = [self.pos[c] for c in changed]
        for c in changed:
            self.pos[c] = new_pos[c]
        new_rects = [self._rect(c, self.orient[c]) for c in changed]
        nets = sorted(set().union(*(self.cell_nets[c] for c in changed)))
        old_bb = [self.bb[k] for k in nets]
        old_rudy = [self.rudy[k] for k in nets]
        new_bb = [self._bbox(k) for k in nets]
        new_rudy = [self._rudy(b) for b in new_bb]
        old_cover = [self._cover(rc) for rc in old_rects]
        new_cover = [self._cover(rc) for rc in new_rects]

        touched = set()
        for parts in old_rudy + new_rudy + old_cover + new_cover:
            touched.update(b for b, _ in parts)
        bins = [(b, self.demand.get(b), self.occ.get(b)) for b in touched]
        old_over = sum(self._over(b) for b in touched)
        for parts in old_rudy:
            for b, v in parts:
                self.demand[b] -= v
        for parts in new_rudy:
            for b, v in parts:
                self.demand[b] = self.demand.get(b, 0.0) + v
        for parts in old_cover:
            for b, a in parts:
                self.occ[b] -= a
        for parts in new_cover:
            for b, a in parts:
                self.occ[b] = self.occ.get(b, 0) + a
        d_over = sum(self._over(b) for b in touched) - old_over

        moved = set(nets)
        others = [kb for k, kb in enumerate(self.bb) if k not in moved]
        d_cross = 0
        for a, (ob, nb) in enumerate(zip(old_bb, new_bb)):
            d_cross += (_overlaps(nb, others) - _overlaps(ob, others)
                        + _overlaps(nb, new_bb[a + 1:]) - _overlaps(ob, old_bb[a + 1:]))
        for k, b, rd in zip(nets, new_bb, new_rudy):
            self.bb[k] = b
            self.rudy[k] = rd

        self.hpwl += sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in new_bb) - sum(
            x1 - x0 + y1 - y0 for x0, y0, x1, y1 in old_bb)
        self.overflow += d_over
        self.cross += d_cross
        self.widths = widths
        self.balance = self._balance()
        undo = (saved, before, changed, old_pos, nets, old_bb, old_rudy, bins)
        return self.total() - old_total, undo

    def undo(self, undo):
        saved, before, changed, old_pos, nets, old_bb, old_rudy, bins = undo
        self._restore(saved)
        for c, p in zip(changed, old_pos):
            self.pos[c] = p
        for k, b, rd in zip(nets, old_bb, old_rudy):
            self.bb[k] = b
            self.rudy[k] = rd
        for b, dem, occ in bins:
            for store, v in ((self.demand, dem), (self.occ, occ)):
                if v is None:
                    store.pop(b, None)
                else:
                    store[b] = v
        self.hpwl, self.overflow, self.cross, self.balance, self.widths = before


def _overlap(a, b) -> int:
    return int(a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3])


def _overlaps(a, boxes) -> int:
    """Number of boxes that overlap box a (as _overlap)."""
    x0, y0, x1, y1 = a
    return sum(1 for b in boxes if x0 <= b[2] and b[0] <= x1 and y0 <= b[3] and b[1] <= y1)

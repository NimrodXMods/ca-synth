"""Simulated-annealing placement on the site grid.

Moves: displace a cell to a site within the range limit (swapping with the cell there, if any) or change its
orientation. Cost = HPWL over net terminals (tile pins at their oriented positions, level pins fixed)
+ w_congestion * RUDY overflow + w_cross * crossing proxy (net pairs whose terminal bounding boxes overlap).
Schedule: VPR's adaptive one as in nextpnr placer1.cc (~lines 325-346): the range limit follows the acceptance rate,
the temperature drops faster the more moves are accepted. Moves are judged by their cost change relative to the
current cost (as nextpnr does), so temperatures are scale-free.
"""

import math
import random
from bisect import bisect_right

from casynth.common.netlist import IO, Netlist, net_terminals
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile
from casynth.place import Assignment, PlaceParams
from casynth.place.grid import SiteGrid

SUPPLY = 0.5  # routable wire length per free pixel of area (the 2-px lattice holds 1.0 in h + v; half is usable)
T0_SCALE = 0.3  # start temperature / sigma of relative random-move costs (VPR: 20, from a random start)
INNER_MOVES = 5  # moves per cell per temperature step; params.moves_per_cell caps the moves per cell of a run
P_ORIENT = 0.2  # share of moves that only change the orientation
EXIT_EPS = 0.005  # VPR exit: stop once the temperature is below EXIT_EPS / number of nets
REFINE_RANGE = 3  # initial range limit (in sites) of a low-temperature refine
REFINE_TEMP = 0.005  # t_start suggested for a refine: a 0.5 % worse move is accepted with p = 1/e


def cost(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, grid: SiteGrid, assign: Assignment,
         params: PlaceParams) -> float:
    """The annealer's cost of an assignment, computed from scratch."""
    return _Model(nl, tiles, spec, grid, assign, params).total()


def anneal(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, grid: SiteGrid, assign: Assignment,
           params: PlaceParams, t_start: float | None = None) -> Assignment:
    """The cheapest assignment seen while annealing from `assign` (never costlier than `assign`).

    t_start None: a full anneal from a temperature measured on random moves, range limit = whole grid.
    t_start given: a low-temperature refine from that temperature with a small range limit.
    Deterministic for params.seed; `assign` is not modified.
    """
    m = _Model(nl, tiles, spec, grid, assign, params)
    n = len(m.names)
    if n == 0:
        return {}
    rng = random.Random(params.seed)
    span = max(grid.ncols, grid.nrows)
    if t_start is None:
        deltas = []
        for _ in range(n):
            changes = m.random_move(rng, span)
            if changes:
                d, undo = m.apply(changes)
                deltas.append(d / max(m.total() - d, 1e-9))
                m.undo(undo)
        mean = sum(deltas) / len(deltas) if deltas else 0.0
        temp = T0_SCALE * math.sqrt(sum((d - mean) ** 2 for d in deltas) / len(deltas)) if deltas else 0.0
        rlim = span
    else:
        temp = t_start
        rlim = min(REFINE_RANGE, span)

    cur = m.total()
    best, best_pos = cur, list(m.pos)
    avg = cur
    budget = max(1, params.moves_per_cell) * n
    step = INNER_MOVES * n
    t_exit = EXIT_EPS / max(1, len(m.bb))
    moves = 0
    while moves < budget:
        tried = accepted = 0
        for _ in range(min(step, budget - moves)):
            moves += 1
            changes = m.random_move(rng, rlim)
            if not changes:
                continue
            tried += 1
            d, undo = m.apply(changes)
            rel = d / max(cur, 1e-9)
            if d <= 0 or (temp > 0 and rng.random() < math.exp(-rel / temp)):
                accepted += 1
                cur += d
                if cur < best - 1e-6:
                    best, best_pos = cur, list(m.pos)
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
    return {name: best_pos[i] for i, name in enumerate(m.names)}


class _Model:
    """Incremental cost of one assignment on a fixed grid."""

    def __init__(self, nl, tiles, spec, grid, assign, params):
        self.grid, self.w_cong, self.w_cross = grid, params.w_congestion, params.w_cross
        self.names = [c.name for c in nl.cells]
        index = {name: i for i, name in enumerate(self.names)}
        types = [c.type for c in nl.cells]
        offsets = {t: [{p.name: (p.x, p.y) for p in tiles[t].oriented(o).pins.values()} for o in range(8)]
                   for t in sorted(set(types))}
        self.offsets = [offsets[t] for t in types]  # cell -> orientation -> pin -> (dx, dy)
        self.tile_area = [tiles[t].w * tiles[t].h for t in types]
        self.pos = [tuple(assign[name]) for name in self.names]
        self.occ = {(c, r): i for i, (c, r, _o) in enumerate(self.pos)}
        self.col_x = [grid.origin(c, 0)[0] for c in range(grid.ncols)]
        self.row_y = [grid.origin(0, r)[1] for r in range(grid.nrows)]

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
        self.cell_nets_sorted = [sorted(s) for s in self.cell_nets]

        self.bb = [self._bbox(k) for k in range(len(self.net_cells))]
        self._init_bins(pins)
        self.rudy = [self._rudy(b) for b in self.bb]
        for parts in self.rudy:
            for b, v in parts:
                self.demand[b] += v
        self.hpwl = sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in self.bb)
        self.overflow = sum(self._over(b) for b in range(len(self.demand)))
        self.cross = sum(_overlap(self.bb[a], self.bb[b])
                         for a in range(len(self.bb)) for b in range(a + 1, len(self.bb)))

    # --- geometry -------------------------------------------------------------------------------------------------

    def _bbox(self, k):
        xs, ys = [], []
        for i, pin in self.net_cells[k]:
            c, r, o = self.pos[i]
            dx, dy = self.offsets[i][o][pin]
            xs.append(self.col_x[c] + dx)
            ys.append(self.row_y[r] + dy)
        for x, y in self.net_fixed[k]:
            xs.append(x)
            ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys))

    def _init_bins(self, pins):
        """RUDY bins: the strip left of / above the first site, then one bin per site plus the gap after it."""
        g = self.grid
        far_x = max([x for x, _ in pins.values()] + [g.x0], default=g.x0) + 2
        far_y = max([y for _, y in pins.values()] + [g.y0], default=g.y0) + 2
        end_x = self.col_x[-1] + g.site + g.col_gap[-1] if g.ncols else g.x0 + 2
        end_y = self.row_y[-1] + g.site + g.row_gap[-1] if g.nrows else g.y0 + 2
        self.xs = [0] + (self.col_x or [g.x0]) + [max(end_x, far_x)]
        self.ys = [0] + (self.row_y or [g.y0]) + [max(end_y, far_y)]
        self.nbx = len(self.xs) - 1
        nbins = self.nbx * (len(self.ys) - 1)
        self.demand = [0.0] * nbins
        self.supply = [0.0] * nbins
        for bj in range(len(self.ys) - 1):
            for bi in range(self.nbx):
                self.supply[bj * self.nbx + bi] = SUPPLY * self._bin_area(bi, bj)
        for (c, r), i in self.occ.items():
            self.supply[self._site_bin(c, r)] -= SUPPLY * self.tile_area[i]

    def _bin_area(self, bi, bj):
        return (self.xs[bi + 1] - self.xs[bi]) * (self.ys[bj + 1] - self.ys[bj])

    def _site_bin(self, c, r):
        return (r + 1) * self.nbx + c + 1

    def _rudy(self, bb):
        """[(bin, demand)] of one net: wire length (w + h) spread evenly over its bounding box."""
        x0, y0, x1, y1 = bb
        x1 += 1
        y1 += 1
        density = ((x1 - x0) + (y1 - y0)) / ((x1 - x0) * (y1 - y0))
        xs, ys, out = self.xs, self.ys, []
        for bj in range(bisect_right(ys, y0) - 1, min(bisect_right(ys, y1 - 1), len(ys) - 1)):
            h = min(y1, ys[bj + 1]) - max(y0, ys[bj])
            for bi in range(bisect_right(xs, x0) - 1, min(bisect_right(xs, x1 - 1), len(xs) - 1)):
                w = min(x1, xs[bi + 1]) - max(x0, xs[bi])
                out.append((bj * self.nbx + bi, density * w * h))
        return out

    def _over(self, b):
        return max(0.0, self.demand[b] - self.supply[b])

    def total(self) -> float:
        return self.hpwl + self.w_cong * self.overflow + self.w_cross * self.cross

    # --- moves ----------------------------------------------------------------------------------------------------

    def random_move(self, rng, rlim):
        """[(cell, new (c, r, o))] for a random move, or [] if the drawn move changes nothing."""
        g = self.grid
        i = rng.randrange(len(self.pos))
        c, r, o = self.pos[i]
        if rng.random() < P_ORIENT or g.ncols * g.nrows == 1:
            return [(i, (c, r, (o + rng.randrange(1, 8)) % 8))]
        c2 = rng.randint(max(0, c - rlim), min(g.ncols - 1, c + rlim))
        r2 = rng.randint(max(0, r - rlim), min(g.nrows - 1, r + rlim))
        if (c2, r2) == (c, r):
            return []
        j = self.occ.get((c2, r2))
        if j is None:
            return [(i, (c2, r2, o))]
        return [(i, (c2, r2, o)), (j, (c, r, self.pos[j][2]))]

    def apply(self, changes):
        """Make the move; return (cost change, undo record)."""
        cells = [i for i, _ in changes]
        old_pos = [self.pos[i] for i in cells]
        nets = sorted(set().union(*(self.cell_nets[i] for i in cells)))
        old_bb = [self.bb[k] for k in nets]
        old_rudy = [self.rudy[k] for k in nets]

        sites = set()
        for i in cells:
            site = self.pos[i][:2]
            sites.add(site)
            if self.occ.get(site) == i:
                del self.occ[site]
        for i, p in changes:
            self.pos[i] = p
        for i, p in changes:
            self.occ[p[:2]] = i
            sites.add(p[:2])
        new_bb = [self._bbox(k) for k in nets]
        new_rudy = [self._rudy(b) for b in new_bb]

        touched = {self._site_bin(c, r) for c, r in sites}
        for parts in old_rudy + new_rudy:
            touched.update(b for b, _ in parts)
        touched = sorted(touched)
        saved = [(b, self.demand[b], self.supply[b]) for b in touched]
        old_over = sum(self._over(b) for b in touched)
        for parts in old_rudy:
            for b, v in parts:
                self.demand[b] -= v
        for parts in new_rudy:
            for b, v in parts:
                self.demand[b] += v
        for c, r in sites:
            b = self._site_bin(c, r)
            i = self.occ.get((c, r))
            self.supply[b] = SUPPLY * (self._bin_area(c + 1, r + 1) - (self.tile_area[i] if i is not None else 0))
        d_over = sum(self._over(b) for b in touched) - old_over

        d_hpwl = sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in new_bb) - sum(
            x1 - x0 + y1 - y0 for x0, y0, x1, y1 in old_bb)
        moved = set(nets)
        d_cross = 0
        for a, (ob, nb) in enumerate(zip(old_bb, new_bb)):
            for k, kb in enumerate(self.bb):
                if k not in moved:
                    d_cross += _overlap(nb, kb) - _overlap(ob, kb)
            for b in range(a + 1, len(nets)):
                d_cross += _overlap(nb, new_bb[b]) - _overlap(ob, old_bb[b])
        for k, b, rd in zip(nets, new_bb, new_rudy):
            self.bb[k] = b
            self.rudy[k] = rd

        self.hpwl += d_hpwl
        self.overflow += d_over
        self.cross += d_cross
        undo = (cells, old_pos, nets, old_bb, old_rudy, saved, d_hpwl, d_over, d_cross)
        return d_hpwl + self.w_cong * d_over + self.w_cross * d_cross, undo

    def undo(self, undo):
        cells, old_pos, nets, old_bb, old_rudy, saved, d_hpwl, d_over, d_cross = undo
        for i in cells:
            site = self.pos[i][:2]
            if self.occ.get(site) == i:
                del self.occ[site]
        for i, p in zip(cells, old_pos):
            self.pos[i] = p
            self.occ[p[:2]] = i
        for k, b, rd in zip(nets, old_bb, old_rudy):
            self.bb[k] = b
            self.rudy[k] = rd
        for b, dem, sup in saved:
            self.demand[b] = dem
            self.supply[b] = sup
        self.hpwl -= d_hpwl
        self.overflow -= d_over
        self.cross -= d_cross


def _overlap(a, b) -> int:
    return int(a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3])

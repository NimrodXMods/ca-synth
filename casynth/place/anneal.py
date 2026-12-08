"""Simulated-annealing row placement.

Moves: swap two cells (same or different rows; a partner of the same width is preferred, since then no other cell
moves), move one cell to another row / position, or change a cell's orientation; an orientation change must keep
its row's height (rows grow and shrink only by cells moving between rows, which is what makes rows below shift).
In a full anneal a row may run empty (it then takes no space, see rows.layout) and is dropped from the result, so
the anneal can trade rows for row width up to the balance target; it never adds rows. Gaps (row_gap, cell_gap,
left_gap, top_gap) are kept, a cell_gap travelling with its cell. A refine (after widen) keeps what widen gave: no
row runs empty, cells carrying a cell_gap stay put, and no move may shrink the content below the plan's width or
height.
Cost = HPWL over net terminals (tile pins at their oriented positions, level pins fixed)
+ w_congestion * RUDY overflow + w_cross * crossing proxy (net pairs whose terminal bounding boxes overlap)
+ w_balance * max(0, longest row width - target_width).
RUDY bins are row bands (a row plus the gap below it; the top and bottom margins are bands too) by uniform columns,
so when a row's height changes, the rows below and the nets lying wholly in them just translate: their bin
demand, supply and crossings stay as they were. A move re-lays out only the rows it changed and re-evaluates the
nets of cells that moved within a row, the nets spanning the shifted rows and level-pin nets reaching them, skipping
any whose box did not change (when no band edge moved inside it). Crossings are kept as per-net overlap sets.
Schedule: VPR's adaptive one as in nextpnr placer1.cc (~lines 325-346): the range limit (in rows and in positions
within a row) follows the acceptance rate, the temperature drops faster the more moves are accepted. Moves are
judged by their cost change relative to the current cost (as nextpnr does), so temperatures are scale-free.
"""

import copy
import math
import random
from bisect import bisect_right

from casynth.common.geometry import transformed_size
from casynth.common.netlist import IO, Netlist, net_terminals
from casynth.common.ports import PortSpec, pin_positions
from casynth.common.tile import Tile
from casynth.place import PlaceParams
from casynth.place.rows import RowPlan, layout, origin, round_up_even, target_width

SUPPLY = 0.5  # routable wire length per free pixel of area (the 2-px lattice holds 1.0 in h + v; half is usable)
T0_SCALE = 0.3  # start temperature / sigma of relative random-move costs (VPR: 20, from a random start)
INNER_MOVES = 5  # moves per cell per temperature step; params.moves_per_cell caps the moves per cell of a run
P_ORIENT = 0.2  # share of moves that only change the orientation
P_SWAP = 0.7  # share of the other moves that swap two cells (the rest move one cell to another place)
SWAP_TRIES = 4  # draws for a swap partner of the same width (then no other cell moves); the last draw stands
EXIT_EPS = 0.005  # VPR exit: stop once the temperature is below EXIT_EPS / number of nets
REFINE_RANGE = 3  # initial range limit (rows / positions) of a low-temperature refine
REFINE_TEMP = 0.005  # t_start suggested for a refine: a 0.5 % worse move is accepted with p = 1/e
BIN_CELLS = 50  # RUDY columns are one cell pitch wide up to this many cells, sqrt(cells / BIN_CELLS) pitches beyond


def placement_cost(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, plan: RowPlan,
                   params: PlaceParams) -> float:
    """The annealer's cost of a plan, computed from scratch."""
    return _Model(nl, tiles, spec, plan, params).total()


def anneal(nl: Netlist, tiles: dict[str, Tile], spec: PortSpec, plan: RowPlan, params: PlaceParams,
           t_start: float | None = None) -> RowPlan:
    """The cheapest plan seen while annealing from `plan` (never costlier than `plan`), without empty rows.

    t_start None: a full anneal from a temperature measured on random moves, range limit = the whole plan.
    t_start given: a low-temperature refine from that temperature with a small range limit that keeps every row,
    keeps cells with a cell_gap in place and never lets the content width or height drop below the plan's.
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
        m.keep_rows = True
        m.pinned = {i for i, g in enumerate(m.gap) if g}
    floor = m.extent() if t_start is not None else None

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
            if floor and any(a < b for a, b in zip(m.extent(), floor)):
                m.undo(undo)
                continue
            rel = d / max(cur, 1e-9)
            if d <= 0 or (temp > 0 and rng.random() < math.exp(-rel / temp)):
                m.commit(undo)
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
    """Incremental cost of one row plan; cells are indices into names, a cell's y is its row's top."""

    def __init__(self, nl, tiles, spec, plan, params):
        self.w_cong, self.w_cross, self.w_bal = params.w_congestion, params.w_cross, params.w_balance
        self.gutter, self.margin_bottom = params.gutter_px, params.margin_bottom_px
        self.names = [c.name for c in nl.cells]
        index = {name: i for i, name in enumerate(self.names)}
        types = [c.type for c in nl.cells]
        oriented = {t: [tiles[t].oriented(o) for o in range(8)] for t in sorted(set(types))}
        self.offsets = [[{p.name: (p.x, p.y) for p in oriented[t][o].pins.values()} for o in range(8)]
                        for t in types]  # cell -> orientation -> pin -> (dx, dy)
        self.raw = [[(oriented[t][o].w, oriented[t][o].h) for o in range(8)] for t in types]
        self.esize = [[transformed_size(round_up_even(tiles[t].w), round_up_even(tiles[t].h), o)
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
        self.keep_rows = False  # refine: no row may run empty
        self.pinned: set[int] = set()  # refine: cells that neither move nor turn

        pins = pin_positions(spec)
        self.pin_bottom = max((y + 2 for _, y in pins.values()), default=0)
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
        self.fixed_nets = [k for k, f in enumerate(self.net_fixed) if f]

        self.x = [0] * len(self.names)
        self.widths, self.heights = [0] * len(self.rows), [0] * len(self.rows)
        for r in range(len(self.rows)):
            for c, x in self._layout_row(r):
                self.x[c] = x
        self.tops, self.edges = self._stack()

        # RUDY bins: band * ncols + column, in flat lists; ncols covers every cell in one row, plus the pin strip.
        # Column width: one pitch (largest cell's even side + gutter), wider on large designs so the bins per net
        # stay bounded (2 pitches at 200 cells)
        pitch = max((max(s[0]) for s in self.esize), default=8) + self.gutter
        self.bin = round(pitch * max(1.0, math.sqrt(len(self.names) / BIN_CELLS)))
        reach = self.x0 + sum(max(s[0]) + self.gutter for s in self.esize) + sum(self.gap) + self.gutter
        self.ncols = max([reach] + [x + 1 for x, _ in pins.values()]) // self.bin + 1
        self.last_col = 0  # highest column used so far
        self.demand = [0.0] * (len(self.edges) * self.ncols)
        self.occ = [0] * (len(self.edges) * self.ncols)  # tile pixels in a bin
        for i in range(len(self.names)):
            for b, a in self._cover(i, self.x[i], self.row_of[i], self.orient[i]):
                self.occ[b] += a
        self.bb = [self._bbox(k) for k in range(len(self.net_cells))]
        self.rudy = [self._rudy(b) for b in self.bb]
        for parts in self.rudy:
            for b, v in parts:
                self.demand[b] += v
        self.hpwl = sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in self.bb)
        self.overflow = self._overflow(range(len(self.demand)), self.edges)
        self.adj = [_overlapping(b, self.bb) - {k} for k, b in enumerate(self.bb)]  # net -> nets it overlaps
        self.cross = sum(len(a) for a in self.adj) // 2
        self.balance = self._balance()

    # --- geometry -------------------------------------------------------------------------------------------------

    def _layout_row(self, r):
        """Lay out row r (rows.layout's rule): set its width and height, return [(cell, x)]."""
        pos, widths, _tops, heights = layout([self.rows[r]], lambda i, o: self.esize[i][o], self.gap.__getitem__,
                                             [0], self.x0, 0, self.gutter)
        self.widths[r], self.heights[r] = widths[0], heights[0]
        return [(c, pos[c][0]) for c, _ in self.rows[r]]

    def _stack(self):
        """(row tops, band edges): bands are the top margin, each row with its gap, then the bottom margin."""
        tops, y = [], self.y0
        for r, row in enumerate(self.rows):
            tops.append(y)
            if row:
                y += self.heights[r] + self.row_gap[r]
        return tops, [0] + tops + [y]

    def position(self, i):
        return self.x[i], self.tops[self.row_of[i]]

    def extent(self):
        """(longest row width, content bottom): what the canvas size of to_placement grows with."""
        bottom = max((t + h for t, h, row in zip(self.tops, self.heights, self.rows) if row), default=self.y0)
        return max(self.widths, default=0), bottom

    def _balance(self):
        return max(0, max(self.widths, default=0) - self.target)

    def _bbox(self, k):
        xs, ys = [], []
        for i, pin in self.net_cells[k]:
            dx, dy = self.offsets[i][self.orient[i]][pin]
            xs.append(self.x[i] + dx)
            ys.append(self.tops[self.row_of[i]] + dy)
        for x, y in self.net_fixed[k]:
            xs.append(x)
            ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys))

    def _cols(self, x0, x1):
        """[(column, overlap width)] of the pixel span [x0, x1)."""
        s, last = self.bin, (x1 - 1) // self.bin
        if last > self.last_col:
            self.last_col = last
        return [(c, min(x1, (c + 1) * s) - max(x0, c * s)) for c in range(x0 // s, last + 1)]

    def _cover(self, i, x, r, o):
        """[(bin, tile pixels)] of cell i at x in row r, orientation o (a tile lies within its row's band)."""
        w, h = self.raw[i][o]
        key = (r + 1) * self.ncols
        return [(key + c, h * cw) for c, cw in self._cols(x, x + w)]

    def _rudy(self, bb):
        """[(bin, demand)] of one net: wire length (w + h) spread evenly over its bounding box."""
        x0, y0, x1, y1 = bb
        x1 += 1
        y1 += 1
        scale = ((x1 - x0) + (y1 - y0)) / ((x1 - x0) * (y1 - y0))
        cols = self._cols(x0, x1)
        e, out = self.edges, []
        last = len(e) - 1
        for band in range(bisect_right(e, y0) - 1, bisect_right(e, y1 - 1)):
            h = (y1 if band == last else min(y1, e[band + 1])) - max(y0, e[band])
            if h > 0:
                key, f = band * self.ncols, scale * h
                out += [(key + c, f * cw) for c, cw in cols]
        return out

    def _band_heights(self, edges):
        heights = [b - a for a, b in zip(edges, edges[1:])]
        heights.append(max(self.margin_bottom, self.pin_bottom - edges[-1]))  # bottom margin to the canvas edge
        return heights

    def _overflow(self, bins, edges):
        """Sum over bins of max(0, demand - supply); supply = SUPPLY * (band height * column width - tile pixels)."""
        heights = self._band_heights(edges)
        demand, occ, col, n = self.demand, self.occ, self.bin, self.ncols
        total = 0.0
        for b in bins:
            v = demand[b] - SUPPLY * (heights[b // n] * col - occ[b])
            if v > 0:
                total += v
        return total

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
        nothing or is not allowed (a pinned cell; emptying a row under keep_rows; an orientation that changes the
        row height). rlim bounds the row distance and the position distance (a swap into an empty row is a move);
        a swap prefers a partner of the same width, so that no other cell moves."""
        i = rng.randrange(len(self.names))
        if i in self.pinned:
            return None
        r, k = self._index(i)
        if rng.random() < P_ORIENT:  # keeps the row height: rows grow and shrink by moves between rows
            o = (self.orient[i] + rng.randrange(1, 8)) % 8
            h = max([self.esize[i][o][1]] + [self.esize[c][oc][1] for c, oc in self.rows[r] if c != i])
            return ("orient", i, o) if h == self.heights[r] else None
        r2 = rng.randint(max(0, r - rlim), min(len(self.rows) - 1, r + rlim))
        if rng.random() < P_SWAP and self.rows[r2]:
            w = self.esize[i][self.orient[i]][0]
            for t in range(SWAP_TRIES):
                if t:
                    r2 = rng.randint(max(0, r - rlim), min(len(self.rows) - 1, r + rlim))
                    if not self.rows[r2]:
                        continue
                last = len(self.rows[r2]) - 1
                j, oj = self.rows[r2][rng.randint(min(max(0, k - rlim), last), min(last, k + rlim))]
                if self.esize[j][oj][0] == w:
                    break
            return None if j == i or j in self.pinned else ("swap", i, j)
        if self.keep_rows and r2 != r and len(self.rows[r]) == 1:
            return None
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
        before = (self.hpwl, self.overflow, self.cross, self.balance)
        old_total = self.total()
        moved = [move[1], move[2]] if move[0] == "swap" else [move[1]]
        old = {c: (self.x[c], self.row_of[c], self.orient[c]) for c in moved}  # cells whose box changes
        saved = self._change(move)
        geometry = (list(self.widths), list(self.heights), self.tops, self.edges)
        for r in sorted(saved[0]):
            for c, x in self._layout_row(r):
                if x != self.x[c]:
                    old.setdefault(c, (self.x[c], self.row_of[c], self.orient[c]))
                    self.x[c] = x
        nets = set().union(*(self.cell_nets[c] for c in old))
        rigid = {}  # net -> dy: nets whose rows, and every row between them, all shift by the same dy != 0
        grown = [r for r in sorted(saved[0]) if self.heights[r] != geometry[1][r]]
        y_lim = None  # band edges at or below this y moved
        if grown:
            old_tops, old_edges = self.tops, self.edges
            self.tops, self.edges = self._stack()
            shift = [a - b for a, b in zip(self.tops, old_tops)]
            seen = set(nets)
            for r in range(grown[0] + 1, len(self.rows)):
                for c, _ in self.rows[r]:
                    for k in self.cell_nets[c]:
                        if k in seen:
                            continue
                        seen.add(k)
                        rows = [self.row_of[cc] for cc, _ in self.net_cells[k]]
                        span = shift[min(rows):max(rows) + 1]
                        if (self.net_fixed[k] or any(cc in old for cc, _ in self.net_cells[k])
                                or span.count(span[0]) != len(span)):
                            nets.add(k)  # bands inside its box moved relative to each other
                        elif span[0]:
                            rigid[k] = span[0]
            y_lim = old_tops[grown[0]]
            nets.update(k for k in self.fixed_nets if k not in rigid and self.bb[k][3] >= y_lim)  # pins stay

        rigid_old = {k: self.bb[k] for k in rigid}
        for k, dy in rigid.items():
            x0, y0, x1, y1 = self.bb[k]
            self.bb[k] = (x0, y0 + dy, x1, y1 + dy)
        # a net keeps its cost unless its box changed or band edges inside it moved
        new_bb, keep = [], []
        for k in sorted(nets):
            b = self._bbox(k)
            if b != self.bb[k] or (y_lim is not None and b[3] >= y_lim):
                keep.append(k)
                new_bb.append(b)
        nets = keep
        old_bb = [self.bb[k] for k in nets]
        old_rudy = [self.rudy[k] for k in nets]
        new_rudy = [self._rudy(b) for b in new_bb]

        demand, tiles = self.demand, self.occ
        bins = {}  # bin -> (demand, tile pixels) before the move
        for parts, sign in ((old_rudy, -1), (new_rudy, 1)):
            for part in parts:
                for b, v in part:
                    if b not in bins:
                        bins[b] = (demand[b], tiles[b])
                    demand[b] += sign * v
        for c, (x, r, o) in old.items():
            for parts, sign in ((self._cover(c, x, r, o), -1),
                                (self._cover(c, self.x[c], self.row_of[c], self.orient[c]), 1)):
                for b, a in parts:
                    if b not in bins:
                        bins[b] = (demand[b], tiles[b])
                    tiles[b] += sign * a
        if grown:  # band heights changed: those of the grown rows and the bottom margin
            for band in [r + 1 for r in grown] + [len(self.edges) - 1]:
                for b in range(band * self.ncols, band * self.ncols + self.last_col + 1):
                    if b not in bins:
                        bins[b] = (demand[b], tiles[b])
            heights_before = self._band_heights(old_edges)
        else:
            heights_before = self._band_heights(self.edges)
        heights_after = self._band_heights(self.edges)
        d_over, col, n = 0.0, SUPPLY * self.bin, self.ncols
        for b, (dm, oc) in bins.items():
            band = b // n
            over0 = dm - (col * heights_before[band] - SUPPLY * oc)
            over1 = demand[b] - (col * heights_after[band] - SUPPLY * tiles[b])
            d_over += (over1 if over1 > 0 else 0.0) - (over0 if over0 > 0 else 0.0)

        # crossings: a rigid net keeps its overlaps with every net outside `nets` (module docstring), so only the
        # changed nets' overlap sets are rebuilt; commit() passes the differences on to the other nets' sets
        changed = set(nets)
        for k, b, rd in zip(nets, new_bb, new_rudy):
            self.bb[k] = b
            self.rudy[k] = rd
        old_adj = [self.adj[k] for k in nets]
        new_adj = [_overlapping(b, self.bb) - {k} for k, b in zip(nets, new_bb)]
        d_cross = pairs = 0
        for before_k, now in zip(old_adj, new_adj):
            inside_now, inside_before = len(now & changed), len(before_k & changed)
            d_cross += (len(now) - inside_now) - (len(before_k) - inside_before)
            pairs += inside_now - inside_before  # pairs within `nets` count twice
        d_cross += pairs // 2
        for k, now in zip(nets, new_adj):
            self.adj[k] = now

        self.hpwl += sum(x1 - x0 + y1 - y0 for x0, y0, x1, y1 in new_bb) - sum(
            x1 - x0 + y1 - y0 for x0, y0, x1, y1 in old_bb)
        self.overflow += d_over
        self.cross += d_cross
        self.balance = self._balance()
        undo = (saved, before, geometry, old, nets, old_bb, old_rudy, rigid_old, bins, old_adj)
        return self.total() - old_total, undo

    def commit(self, undo):
        """Keep the move apply() made (undo record `undo`): update the overlap sets of the unchanged nets.
        Every apply() must be followed by commit() or undo() before the next one."""
        nets, old_adj = undo[4], undo[9]
        changed = set(nets)
        for k, before_k in zip(nets, old_adj):
            now = self.adj[k]
            for j in before_k - now:
                if j not in changed:
                    self.adj[j].discard(k)
            for j in now - before_k:
                if j not in changed:
                    self.adj[j].add(k)

    def undo(self, undo):
        saved, before, geometry, old, nets, old_bb, old_rudy, rigid_old, bins, old_adj = undo
        self._restore(saved)
        self.widths, self.heights, self.tops, self.edges = geometry
        for c, (x, _r, _o) in old.items():
            self.x[c] = x
        for k, b, rd, a in zip(nets, old_bb, old_rudy, old_adj):
            self.bb[k] = b
            self.rudy[k] = rd
            self.adj[k] = a
        for k, b in rigid_old.items():
            self.bb[k] = b
        for b, (dm, oc) in bins.items():
            self.demand[b], self.occ[b] = dm, oc
        self.hpwl, self.overflow, self.cross, self.balance = before


def _overlapping(a, boxes) -> set[int]:
    """Indices of the boxes whose closed extent overlaps box a's."""
    x0, y0, x1, y1 = a
    return {k for k, b in enumerate(boxes) if x0 <= b[2] and b[0] <= x1 and y0 <= b[3] and b[1] <= y1}

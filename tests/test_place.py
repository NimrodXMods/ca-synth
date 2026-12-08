import copy
import random
import unittest
from dataclasses import replace
from pathlib import Path

from casynth.cells.library import load_library
from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec
from casynth.common.tile import TilePin
from casynth.place import (PlaceParams, RowPlan, initial_placement, pack, row_widths, target_width,
                           to_placement)
from casynth.place.anneal import REFINE_TEMP, _Model, anneal, placement_cost
from casynth.place.initial import depths
from casynth.place.widen import STEP_PX, widen
from casynth.synth.read_json import read_yosys_json

FIX = Path(__file__).parent / "fixtures" / "netlists"


def load(name="halfadder"):
    nl = read_yosys_json(FIX / (name + ".json"))
    spec = PortSpec([Port(p, len(n), True) for p, n in nl.inputs.items()]
                    + [Port(p, len(n), False) for p, n in nl.outputs.items()])
    return nl, spec


def even(n):
    return n + n % 2


def cells_of(plan):
    return sorted(n for row in plan.rows for n, _ in row)


def chain_with_wide_cell(n, wide_at):
    """n cells in one chain (so v1's depth columns put them all in one row): CA_INV, but CA_BUF at wide_at;
    tiles with CA_BUF 4x as wide as CA_INV."""
    cells = [Cell("u%02d" % k, "CA_BUF" if k == wide_at else "CA_INV", {"A": k, "Y": k + 1}) for k in range(n)]
    nl = Netlist(cells, {"a": [0]}, {"y": [n]})
    spec = PortSpec([Port("a", 1, True), Port("y", 1, False)])
    tiles = dict(load_library())
    inv = tiles["CA_INV"]
    w = 4 * inv.w + 1  # odd
    tiles["CA_BUF"] = replace(inv, cell_type="CA_BUF", w=w, wire=frozenset(),
                              pins={"A": TilePin("A", 0, 2, False), "Y": TilePin("Y", w - 1, 2, True)})
    return nl, spec, tiles


class DepthTest(unittest.TestCase):
    def test_depths_iterative_deep_chain(self):
        n = 3000
        cells = [Cell("u%d" % i, "CA_INV", {"A": i, "Y": i + 1}) for i in range(n)]
        nl = Netlist(cells, {"a": [0]}, {"y": [n]})
        d = depths(nl)
        self.assertEqual([d["u%d" % i] for i in range(n)], list(range(n)))

    def test_depths_loop_raises(self):
        nl = Netlist([Cell("u0", "CA_INV", {"A": 1, "Y": 2}), Cell("u1", "CA_INV", {"A": 2, "Y": 1})], {}, {})
        with self.assertRaises(ValueError):
            depths(nl)

    def test_depths_cut_at_sequential_cells(self):
        # A flip-flop with enable: q = e ? d : q, the MUX2 reads the flip-flop's own Q.
        nl = Netlist([Cell("m", "CA_MUX2", {"A": 4, "B": 1, "S": 2, "Y": 5}),
                      Cell("f", "CA_DFF", {"D": 5, "C": 3, "Q": 4}),
                      Cell("i", "CA_INV", {"A": 4, "Y": 6})],
                     {"d": [1], "e": [2], "clk": [3]}, {"q": [4], "nq": [6]})
        self.assertEqual(depths(nl), {"m": 0, "f": 1, "i": 0})
        spec = PortSpec([Port("d", 1, True), Port("e", 1, True), Port("clk", 1, True),
                         Port("q", 1, False), Port("nq", 1, False)])
        plan = initial_placement(nl, load_library(), spec, PlaceParams())
        self.assertEqual(cells_of(plan), ["f", "i", "m"])

    def test_depths_combinational_loop_beside_flip_flop_raises(self):
        nl = Netlist([Cell("f", "CA_DFF", {"D": 1, "C": 2, "Q": 3}),
                      Cell("u0", "CA_NAND2", {"A": 3, "B": 5, "Y": 4}),
                      Cell("u1", "CA_INV", {"A": 4, "Y": 5})], {"d": [1], "c": [2]}, {"y": [5]})
        with self.assertRaises(ValueError):
            depths(nl)

    def test_tie_cell_is_depth_zero(self):
        nl = Netlist([Cell("t", "CA_TIE1", {"Y": 1}), Cell("u", "CA_INV", {"A": 1, "Y": 2})], {}, {"y": [2]})
        self.assertEqual(depths(nl), {"t": 0, "u": 1})


class AnnealTest(unittest.TestCase):
    def setUp(self):
        self.tiles = load_library()
        self.params = PlaceParams()

    def check_plan(self, plan, start, nl):
        self.assertEqual(cells_of(plan), sorted(c.name for c in nl.cells))
        self.assertLessEqual(len(plan.rows), len(start.rows))
        self.assertTrue(all(plan.rows))  # emptied rows are dropped
        self.assertEqual(len(plan.row_gap), len(plan.rows))
        gaps = iter(start.row_gap)
        self.assertTrue(all(g in gaps for g in plan.row_gap))  # the kept rows' gaps, in order
        self.assertEqual((plan.cell_gap, plan.left_gap, plan.top_gap),
                         (start.cell_gap, start.left_gap, start.top_gap))
        self.assertTrue(all(0 <= o < 8 for row in plan.rows for _, o in row))

    def test_anneal_merges_rows(self):
        nl, spec = load("fulladder")
        start = initial_placement(nl, self.tiles, spec, self.params)
        start = RowPlan([[e] for row in start.rows for e in row], [8] * len(nl.cells))  # one cell per row
        final = anneal(nl, self.tiles, spec, start, self.params)
        self.check_plan(final, start, nl)
        self.assertLess(len(final.rows), len(start.rows))

    def test_anneal_reduces_cost(self):
        nl, spec = load("adder4bit")
        start = initial_placement(nl, self.tiles, spec, self.params)
        before = copy.deepcopy(start)
        final = anneal(nl, self.tiles, spec, start, self.params)
        self.assertEqual(start, before)  # the input plan is left alone
        self.check_plan(final, start, nl)
        self.assertLess(placement_cost(nl, self.tiles, spec, final, self.params),
                        placement_cost(nl, self.tiles, spec, start, self.params))

    def test_anneal_deterministic(self):
        nl, spec = load("fulladder")
        start = initial_placement(nl, self.tiles, spec, self.params)
        a = anneal(nl, self.tiles, spec, start, self.params)
        self.assertEqual(a, anneal(nl, self.tiles, spec, start, self.params))

    def test_anneal_refine_not_worse(self):
        nl, spec = load("barrel1")
        start = initial_placement(nl, self.tiles, spec, self.params)
        start.row_gap[0] += 4
        start.cell_gap[start.rows[0][0][0]] = 4
        final = anneal(nl, self.tiles, spec, start, self.params, t_start=0.005)
        self.check_plan(final, start, nl)
        self.assertLessEqual(placement_cost(nl, self.tiles, spec, final, self.params),
                             placement_cost(nl, self.tiles, spec, start, self.params))

    def test_anneal_without_cells(self):
        nl, spec = load("shift2")
        start = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(anneal(nl, self.tiles, spec, start, self.params), start)

    def test_moves_undo_restore(self):
        nl, spec = load("adder4bit")
        plan = initial_placement(nl, self.tiles, spec, self.params)
        plan.cell_gap[plan.rows[1][0][0]] = 4
        plan.row_gap[0] += 4
        m = _Model(nl, self.tiles, spec, plan, self.params)
        rng = random.Random(7)
        kinds = set()
        for _ in range(300):
            before, cost = m.plan(), m.total()
            move = m.random_move(rng, 3)
            if move is None:
                continue
            kinds.add(move[0])
            _d, undo = m.apply(move)
            after = m.plan()
            # incremental cost and positions agree with a from-scratch evaluation of the moved plan
            self.assertAlmostEqual(m.total(), placement_cost(nl, self.tiles, spec, after, self.params), delta=1e-6)
            pos = pack(after, nl, self.tiles, self.params)[0]
            self.assertEqual({n: (*m.position(i), m.orient[i]) for i, n in enumerate(m.names)}, pos)
            if rng.random() < 0.5:
                m.undo(undo)
                self.assertEqual(m.plan(), before)
                self.assertEqual(m.total(), cost)
            else:
                m.commit(undo)
                self.assertEqual(m.adj, _Model(nl, self.tiles, spec, after, self.params).adj)  # crossing sets
        self.assertEqual(kinds, {"swap", "move", "orient"})

    def test_wide_cell_rows_balanced(self):
        params = self.params
        for n, wide_at in ((12, 0), (20, 7), (40, 39), (50, 42), (73, 0)):
            with self.subTest(n=n, wide_at=wide_at):
                nl, spec, tiles = chain_with_wide_cell(n, wide_at)
                widest = even(tiles["CA_BUF"].w) + params.gutter_px
                limit = target_width(nl, tiles, params) + widest
                start = initial_placement(nl, tiles, spec, params)
                self.assertGreater(len(start.rows), 1)  # the chain's one v1 row was split
                self.assertLessEqual(max(row_widths(start, nl, tiles, params)), limit)
                final = anneal(nl, tiles, spec, start, params)
                self.assertLessEqual(max(row_widths(final, nl, tiles, params)), limit)


class RefineTest(unittest.TestCase):
    """The refine after widen keeps what widen gave: no canvas shrink, no lost row, gapped cells in place."""

    def setUp(self):
        self.tiles, self.params = load_library(), PlaceParams()
        self.nl, self.spec = load("adder4bit")
        self.start = anneal(self.nl, self.tiles, self.spec,
                            initial_placement(self.nl, self.tiles, self.spec, self.params), self.params)

    def place(self, plan):
        return to_placement(self.nl, self.tiles, self.spec, plan, self.params)

    def test_widen_refine_never_shrinks_the_canvas(self):
        patterns = {  # overused lattice nodes for a placement
            "centre": lambda pl: [(pl.width // 4 + di, pl.height // 4 + dj) for di in (-3, 0, 3) for dj in (-3, 0, 3)],
            "east": lambda pl: [((pl.width - 2) // 2, j) for j in range(2, pl.height // 2, 5)],
        }
        for name, nodes in patterns.items():
            with self.subTest(pattern=name):
                plan, pl = self.start, self.place(self.start)
                for _ in range(3):
                    widened = widen(plan, pl, nodes(pl), self.nl, self.tiles, self.params)
                    wide = self.place(widened)
                    plan = anneal(self.nl, self.tiles, self.spec, widened, self.params, t_start=REFINE_TEMP)
                    refined = self.place(plan)
                    self.assertGreaterEqual(refined.width, wide.width)
                    self.assertGreaterEqual(refined.height, wide.height)
                    self.assertEqual(len(plan.rows), len(widened.rows))
                    where = {n: (r, k) for r, row in enumerate(widened.rows) for k, (n, _) in enumerate(row)}
                    rows = {n: r for r, row in enumerate(plan.rows) for n, _ in row}
                    for n in widened.cell_gap:  # gapped cells keep their row and orientation
                        self.assertEqual(rows[n], where[n][0])
                    pl = refined

    def test_orient_moves_keep_row_height(self):
        m = _Model(self.nl, self.tiles, self.spec, self.start, self.params)
        rng = random.Random(3)
        for _ in range(500):
            move = m.random_move(rng, 3)
            if move and move[0] == "orient":
                heights = list(m.heights)
                _d, undo = m.apply(move)
                self.assertEqual(m.heights, heights)
                m.undo(undo)


class WidenTest(unittest.TestCase):
    def setUp(self):
        self.tiles, self.params = load_library(), PlaceParams()
        self.nl, self.spec = load("adder4bit")
        self.types = {c.name: c.type for c in self.nl.cells}
        self.plan = initial_placement(self.nl, self.tiles, self.spec, self.params)
        self.pl = to_placement(self.nl, self.tiles, self.spec, self.plan, self.params)

    def box(self, name):
        p = self.pl.cells[name]
        w, h = transformed_size(even(self.tiles[self.types[name]].w), even(self.tiles[self.types[name]].h), p.o)
        return p.x, p.y, w, h

    def bands(self):
        """Per row: (top, bottom) of its cells."""
        out = []
        for row in self.plan.rows:
            boxes = [self.box(n) for n, _ in row]
            out.append((boxes[0][1], max(y + h for _, y, _, h in boxes)))
        return out

    def grown_gaps(self, new):
        """Segments (x0, y0, x1, y1), in the old placement, of the gaps that widen grew."""
        segs, bands = [], self.bands()
        W, H = self.pl.width, self.pl.height
        if new.left_gap > self.plan.left_gap:
            x = PIN_STRIP + self.params.gutter_px + self.plan.left_gap
            segs.append((x, 0, x, H))
        if new.top_gap > self.plan.top_gap:
            segs.append((0, bands[0][0], W, bands[0][0]))
        for r, (old, g) in enumerate(zip(self.plan.row_gap, new.row_gap)):
            if g > old:
                segs.append((0, bands[r][1], W, bands[r][1]))
        for r, row in enumerate(self.plan.rows):
            for name, _ in row:
                if new.cell_gap.get(name, 0) > self.plan.cell_gap.get(name, 0):
                    x, _, w, _ = self.box(name)
                    segs.append((x + w, bands[r][0], x + w, bands[r][1]))
        return segs

    def probe_nodes(self):
        """Overused nodes spread over the canvas: in cells, cell gaps, row gaps, strip, margins, east band."""
        bands = self.bands()
        px = []
        r1 = self.plan.rows[1]
        x, y, w, h = self.box(r1[0][0])
        px.append((x + w // 2, y + h // 2))  # inside the first cell of row 1
        x, y, w, h = self.box(self.plan.rows[0][0][0])
        px.append((x + w + 2, y + 2))  # in the gutter after the first cell of row 0
        px.append((x + 4, bands[0][1] + 2))  # in the row gap below row 0
        px.append((2, bands[1][0] + 2))  # in the pin strip beside row 1
        px.append((40, 4))  # in the top margin
        px.append((20, self.pl.height - 2))  # in the bottom margin
        widths = row_widths(self.plan, self.nl, self.tiles, self.params)
        short = widths.index(min(widths))
        px.append((self.pl.width - 4, bands[short][0] + 2))  # east of the shortest row
        return [(x // 2, y // 2) for x, y in px]

    def test_widen_adds_space_near_overused(self):
        nodes = self.probe_nodes()
        pitch = max(max(even(t.w), even(t.h)) for t in self.tiles.values()) + self.params.gutter_px
        for k in range(len(nodes)):
            with self.subTest(node=nodes[k]):
                new = widen(self.plan, self.pl, [nodes[k]], self.nl, self.tiles, self.params)
                segs = self.grown_gaps(new)
                self.assertTrue(segs)
                i, j = nodes[k]
                dist = min(max(0, x0 - 2 * i, 2 * i - x1, y0 - 2 * j, 2 * j - y1) for x0, y0, x1, y1 in segs)
                self.assertLessEqual(dist, pitch)

    def test_widen_grows_each_gap_once_by_step_and_keeps_input(self):
        before = copy.deepcopy(self.plan)
        nodes = self.probe_nodes()
        new = widen(self.plan, self.pl, nodes + nodes, self.nl, self.tiles, self.params)
        self.assertEqual(self.plan, before)
        self.assertEqual(new.rows, self.plan.rows)
        diffs = [b - a for a, b in zip(self.plan.row_gap, new.row_gap)]
        diffs += [new.cell_gap.get(n, 0) - self.plan.cell_gap.get(n, 0) for n in self.types]
        diffs += [new.left_gap - self.plan.left_gap, new.top_gap - self.plan.top_gap]
        self.assertTrue(set(diffs) <= {0, STEP_PX})
        self.assertIn(STEP_PX, diffs)
        gaps = new.row_gap + list(new.cell_gap.values()) + [new.left_gap, new.top_gap]
        self.assertTrue(all(g % 2 == 0 for g in gaps))
        self.assertEqual(widen(self.plan, self.pl, [], self.nl, self.tiles, self.params), self.plan)

    def test_widen_south_and_east_grow_the_canvas(self):
        south = widen(self.plan, self.pl, [(10, (self.pl.height - 2) // 2)], self.nl, self.tiles, self.params)
        pl_s = to_placement(self.nl, self.tiles, self.spec, south, self.params)
        self.assertEqual(pl_s.height, self.pl.height + STEP_PX)
        east = widen(self.plan, self.pl, [((self.pl.width - 2) // 2, 10)], self.nl, self.tiles, self.params)
        self.assertEqual(to_placement(self.nl, self.tiles, self.spec, east, self.params).width,
                         self.pl.width + STEP_PX)

    def test_widen_left_and_top_shift_all_cells(self):
        new = widen(self.plan, self.pl, [(2, 2)], self.nl, self.tiles, self.params)  # pixel (4, 4)
        self.assertEqual((new.left_gap, new.top_gap), (STEP_PX, STEP_PX))
        pl = to_placement(self.nl, self.tiles, self.spec, new, self.params)
        for n, c in pl.cells.items():
            self.assertEqual((c.x, c.y), (self.pl.cells[n].x + STEP_PX, self.pl.cells[n].y + STEP_PX))

    def test_widen_without_cells_grows_the_canvas(self):
        nl, spec = load("shift2")
        plan = initial_placement(nl, self.tiles, spec, self.params)
        pl = to_placement(nl, self.tiles, spec, plan, self.params)
        new = widen(plan, pl, [(pl.width // 4, pl.height // 4)], nl, self.tiles, self.params)
        pl2 = to_placement(nl, self.tiles, spec, new, self.params)
        self.assertEqual((pl2.width, pl2.height), (pl.width + STEP_PX, pl.height + STEP_PX))


if __name__ == "__main__":
    unittest.main()

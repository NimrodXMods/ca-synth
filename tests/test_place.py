import unittest
from pathlib import Path

from casynth.cells.library import load_library
from casynth.common.layout import PIN_STRIP
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec, pin_positions
from casynth.place import PlaceParams, SiteGrid, initial_placement, to_placement
from casynth.place.anneal import anneal, cost
from casynth.place.widen import widen
from casynth.synth.read_json import read_yosys_json

FIX = Path(__file__).parent / "fixtures" / "netlists"


def load(name="halfadder"):
    nl = read_yosys_json(FIX / (name + ".json"))
    spec = PortSpec([Port(p, len(n), True) for p, n in nl.inputs.items()]
                    + [Port(p, len(n), False) for p, n in nl.outputs.items()])
    return nl, spec


class DepthTest(unittest.TestCase):
    def test_depths_iterative_deep_chain(self):
        from casynth.place.initial import _depths
        n = 3000
        cells = [Cell("u%d" % i, "CA_INV", {"A": i, "Y": i + 1}) for i in range(n)]
        nl = Netlist(cells, {"a": [0]}, {"y": [n]})
        d = _depths(nl)
        self.assertEqual([d["u%d" % i] for i in range(n)], list(range(n)))

    def test_depths_loop_raises(self):
        from casynth.place.initial import _depths
        nl = Netlist([Cell("u0", "CA_INV", {"A": 1, "Y": 2}), Cell("u1", "CA_INV", {"A": 2, "Y": 1})], {}, {})
        with self.assertRaises(ValueError):
            _depths(nl)


class PlaceTest(unittest.TestCase):
    def setUp(self):
        self.tiles = load_library()
        self.params = PlaceParams()

    def test_halfadder_sites_unique_even_and_clear_of_strip(self):
        nl, spec = load()
        grid, assign = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(len(assign), len(nl.cells))
        self.assertEqual(len(set((c, r) for c, r, _ in assign.values())), len(nl.cells))
        pl = to_placement(nl, self.tiles, spec, grid, assign, self.params)
        for pc in pl.cells.values():
            self.assertEqual((pc.x % 2, pc.y % 2), (0, 0))
            self.assertGreaterEqual(pc.x, PIN_STRIP + self.params.gutter_px)
        self.assertEqual(grid.x0, PIN_STRIP + self.params.gutter_px)

    def test_later_depth_is_later_column(self):
        nl, spec = load("adder4bit")
        _, assign = initial_placement(nl, self.tiles, spec, self.params)
        driver = {c.pins["Y"]: c for c in nl.cells if "Y" in c.pins}
        seen = False
        for c in nl.cells:
            for p in ("A", "B", "S"):
                if c.pins.get(p) in driver:
                    seen = True
                    self.assertGreater(assign[c.name][0], assign[driver[c.pins[p]].name][0])
        self.assertTrue(seen)

    def test_deterministic_and_tiles_never_touch(self):
        nl, spec = load()
        a = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(a[1], initial_placement(nl, self.tiles, spec, self.params)[1])
        grid = a[0]
        pl = to_placement(nl, self.tiles, spec, *a, self.params)
        boxes = [(p.x, p.y, p.x + self.tiles[c.type].w, p.y + self.tiles[c.type].h)
                 for c in nl.cells for p in [pl.cells[c.name]]]
        for i, b in enumerate(boxes):
            for d in boxes[i + 1:]:
                self.assertTrue(b[2] < d[0] or d[2] < b[0] or b[3] < d[1] or d[3] < b[1])
        self.assertEqual(grid.origin(1, 0)[0] - grid.origin(0, 0)[0], grid.site + grid.col_gap[0])

    def test_tie_cell_is_depth_zero(self):
        nl = Netlist([Cell("t", "CA_TIE1", {"Y": 1}), Cell("u", "CA_INV", {"A": 1, "Y": 2})], {}, {"y": [2]})
        spec = PortSpec([Port("y", 1, False)])
        _, assign = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual((assign["t"][0], assign["u"][0]), (0, 1))

    def test_canvas_covers_pins(self):
        spec = PortSpec([Port("p%d" % i, 1, i < 10) for i in range(11)])
        nl = Netlist([Cell("u", "CA_NAND2", {"A": 1, "B": 2, "Y": 3})],
                     {"p%d" % i: [i + 1] for i in range(3)}, {})
        grid, assign = initial_placement(nl, self.tiles, spec, self.params)
        pl = to_placement(nl, self.tiles, spec, grid, assign, self.params)
        self.assertGreater(pl.height, max(y for _, y in pin_positions(spec).values()))

    def test_grid_origin_with_gaps(self):
        g = SiteGrid(3, 2, 10, [4, 6, 8], [2, 2], 16, 16)
        self.assertEqual(g.origin(2, 1), (16 + 20 + 10, 16 + 10 + 2))


    def test_anneal_reduces_cost(self):
        nl, spec = load("adder4bit")
        grid, start = initial_placement(nl, self.tiles, spec, self.params)
        before = dict(start)
        final = anneal(nl, self.tiles, spec, grid, start, self.params)
        self.assertEqual(start, before)  # the input assignment is left alone
        self.assertEqual(set(final), {c.name for c in nl.cells})
        self.assertLessEqual(cost(nl, self.tiles, spec, grid, final, self.params),
                             cost(nl, self.tiles, spec, grid, start, self.params))
        sites = [(c, r) for c, r, _ in final.values()]
        self.assertEqual(len(set(sites)), len(sites))
        for c, r, o in final.values():
            self.assertTrue(0 <= c < grid.ncols and 0 <= r < grid.nrows and 0 <= o < 8)
        self.assertEqual(final, anneal(nl, self.tiles, spec, grid, start, self.params))

    def test_anneal_refine_keeps_sites_unique(self):
        nl, spec = load("barrel1")
        grid, start = initial_placement(nl, self.tiles, spec, self.params)
        final = anneal(nl, self.tiles, spec, grid, start, self.params, t_start=0.005)
        self.assertLessEqual(cost(nl, self.tiles, spec, grid, final, self.params),
                             cost(nl, self.tiles, spec, grid, start, self.params))
        self.assertEqual(len({(c, r) for c, r, _ in final.values()}), len(nl.cells))

    def test_anneal_without_cells(self):
        nl, spec = load("shift2")
        grid, start = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(anneal(nl, self.tiles, spec, grid, start, self.params), {})


class WidenTest(unittest.TestCase):
    def setUp(self):
        # columns at x = 16, 42, 70 (site 20, gaps 6, 8); rows at y = 16, 38 (gap 2)
        self.grid = SiteGrid(3, 2, 20, [6, 8, 8], [2, 8], 16, 16)

    def test_widen_grows_gap(self):
        x = self.grid.origin(1, 0)[0] + self.grid.site + 2  # inside the gap between columns 1 and 2
        g = widen(self.grid, [(x // 2, 15)])
        self.assertEqual(g.col_gap, [6, 12, 8])
        self.assertEqual(self.grid.col_gap, [6, 8, 8])  # the input grid is left alone
        self.assertEqual((g.row_gap, g.y0), ([6, 8], 16))  # pixel y 30: row 0, nearer row_gap[0] than the top

    def test_widen_grows_each_gap_once_and_stays_even(self):
        g = widen(self.grid, [(29, 18), (30, 18), (19, 9)])
        self.assertEqual(g.col_gap, [10, 12, 8])
        self.assertEqual((g.row_gap, g.x0, g.y0), ([6, 8], 16, 20))
        self.assertTrue(all(v % 2 == 0 for v in g.col_gap + g.row_gap + [g.x0, g.y0]))

    def test_widen_before_first_site_moves_the_origin(self):
        g = widen(self.grid, [(5, 5)])  # pixel (10, 10): left of column 0 and above row 0
        self.assertEqual((g.x0, g.y0), (20, 20))
        self.assertEqual((g.col_gap, g.row_gap), (self.grid.col_gap, self.grid.row_gap))

    def test_widen_after_last_site_grows_trailing_gap(self):
        g = widen(self.grid, [(60, 40)])  # pixel (120, 80): east of column 2 and south of row 1
        self.assertEqual((g.col_gap, g.row_gap), ([6, 8, 12], [2, 12]))

    def test_widen_south_and_east_grow_the_canvas(self):
        tiles, params = load_library(), PlaceParams()
        nl, spec = load("adder4bit")
        grid, assign = initial_placement(nl, tiles, spec, params)
        pl = to_placement(nl, tiles, spec, grid, assign, params)
        south = widen(grid, [(grid.x0 // 2, (pl.height - 2) // 2)])  # bottom margin, left of the cells
        self.assertEqual(south.row_gap[-1], grid.row_gap[-1] + 4)
        pl_s = to_placement(nl, tiles, spec, south, assign, params)
        self.assertEqual(pl_s.height, pl.height + 4)
        self.assertEqual({n: c.y for n, c in pl_s.cells.items()}, {n: c.y for n, c in pl.cells.items()})
        east = widen(grid, [((pl.width - 2) // 2, 20)])  # right gutter, beside row 0
        self.assertEqual(east.col_gap[-1], grid.col_gap[-1] + 4)
        self.assertEqual(to_placement(nl, tiles, spec, east, assign, params).width, pl.width + 4)


if __name__ == "__main__":
    unittest.main()

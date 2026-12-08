import unittest
from pathlib import Path

from casynth.cells.library import load_library
from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec, pin_positions
from casynth.place import PlaceParams, RowPlan, initial_placement, pack, target_width, to_placement
from casynth.place.initial import depths
from casynth.synth.read_json import read_yosys_json

FIX = Path(__file__).parent / "fixtures" / "netlists"
NAMES = sorted(p.stem for p in FIX.glob("*.json"))


def load(name):
    nl = read_yosys_json(FIX / (name + ".json"))
    spec = PortSpec([Port(p, len(n), True) for p, n in nl.inputs.items()]
                    + [Port(p, len(n), False) for p, n in nl.outputs.items()])
    return nl, spec


class RowsTest(unittest.TestCase):
    def setUp(self):
        self.tiles = load_library()
        self.params = PlaceParams()

    def test_pack_positions(self):
        nl = Netlist([Cell("a", "CA_NAND2", {}), Cell("b", "CA_NOR2", {}), Cell("c", "CA_XOR2", {})], {}, {})
        plan = RowPlan([[("a", 0), ("b", 0)], [("c", 0)]], [10, 8], {"a": 2})
        pos, right, bottom = pack(plan, nl, self.tiles, self.params)
        x0 = PIN_STRIP + 8
        # NAND2 9x7 -> 10x8, NOR2 17x9 -> 18x10, XOR2 17x9 -> 18x10
        self.assertEqual(pos["a"], (x0, 16, 0))
        self.assertEqual(pos["b"], (x0 + 10 + 8 + 2, 16, 0))
        self.assertEqual(pos["c"], (x0, 16 + 10 + 10, 0))
        self.assertEqual(right, x0 + 10 + 8 + 2 + 18)
        self.assertEqual(bottom, 36 + 10)
        for x, y, _ in pos.values():
            self.assertEqual((x % 2, y % 2), (0, 0))

    def test_pack_orientation_swaps_size(self):
        nl = Netlist([Cell("a", "CA_NOR2", {}), Cell("b", "CA_INV", {})], {}, {})
        pos, right, bottom = pack(RowPlan([[("a", 1), ("b", 0)]], [8]), nl, self.tiles, self.params)
        self.assertEqual(pos["b"][0], PIN_STRIP + 8 + 10 + 8)  # rotated NOR2 is 10 wide
        self.assertEqual(bottom, 16 + 18)  # and 18 tall

    def test_pack_empty_row_takes_no_space(self):
        nl = Netlist([Cell("a", "CA_NAND2", {}), Cell("c", "CA_XOR2", {})], {}, {})
        full = pack(RowPlan([[("a", 0)], [("c", 0)]], [10, 8]), nl, self.tiles, self.params)
        holed = pack(RowPlan([[("a", 0)], [], [("c", 0)], []], [10, 12, 8, 6]), nl, self.tiles, self.params)
        self.assertEqual(holed, full)

    def test_initial_covers_all_cells_once(self):
        for name in NAMES:
            nl, spec = load(name)
            plan = initial_placement(nl, self.tiles, spec, self.params)
            placed = [n for row in plan.rows for n, _ in row]
            self.assertEqual(sorted(placed), sorted(c.name for c in nl.cells), name)
            self.assertEqual(len(plan.row_gap), len(plan.rows))
            limit = target_width(nl, self.tiles, self.params)
            for row in plan.rows:
                self.assertTrue(row)
                widths = [(self.tiles[{c.name: c.type for c in nl.cells}[n]].w + 1) // 2 * 2 + self.params.gutter_px
                          for n, _ in row]
                self.assertLessEqual(sum(widths[:-1]), limit, name)

    def test_initial_depth_left_to_right(self):
        for name in NAMES:
            nl, spec = load(name)
            depth = depths(nl)
            for row in initial_placement(nl, self.tiles, spec, self.params).rows:
                ds = [depth[n] for n, _ in row]
                self.assertEqual(ds, sorted(ds), name)

    def test_empty_netlist(self):
        nl, spec = load("shift2")
        plan = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(plan.rows, [])
        pl = to_placement(nl, self.tiles, spec, plan, self.params)
        self.assertEqual(pl.cells, {})
        self.assertGreater(pl.height, max(y for _, y in pin_positions(spec).values()))

    def test_single_cell(self):
        spec = PortSpec([Port("p%d" % i, 1, i < 10) for i in range(11)])
        nl = Netlist([Cell("u", "CA_NAND2", {"A": 1, "B": 2, "Y": 3})], {"p%d" % i: [i + 1] for i in range(3)}, {})
        plan = initial_placement(nl, self.tiles, spec, self.params)
        self.assertEqual(plan.rows, [[("u", 0)]])
        pl = to_placement(nl, self.tiles, spec, plan, self.params)
        self.assertEqual(pl.cells["u"].x, PIN_STRIP + 8)
        self.assertGreater(pl.height, max(y for _, y in pin_positions(spec).values()))
        self.assertGreaterEqual(pl.width, pl.cells["u"].x + 9)

    def test_to_placement_no_overlap(self):
        g = self.params.gutter_px
        for name in NAMES:
            nl, spec = load(name)
            pl = to_placement(nl, self.tiles, spec, initial_placement(nl, self.tiles, spec, self.params), self.params)
            types = {c.name: c.type for c in nl.cells}
            boxes = []
            for n, p in pl.cells.items():
                w, h = transformed_size(self.tiles[types[n]].w, self.tiles[types[n]].h, p.o)
                boxes.append((p.x, p.y, p.x + w, p.y + h))
                self.assertLessEqual(p.x + w, pl.width, name)
                self.assertLessEqual(p.y + h, pl.height, name)
            for i, b in enumerate(boxes):
                for d in boxes[i + 1:]:
                    self.assertTrue(b[2] + g <= d[0] or d[2] + g <= b[0] or b[3] + g <= d[1] or d[3] + g <= b[1], name)


if __name__ == "__main__":
    unittest.main()

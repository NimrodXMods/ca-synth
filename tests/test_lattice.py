import unittest

from casynth.cells.library import load_library
from casynth.common.layout import PIN_STRIP, PlacedCell, Placement
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec
from casynth.route.lattice import build_lattice


class LatticeTest(unittest.TestCase):
    def setUp(self):
        self.tiles = load_library()
        self.tile = self.tiles["CA_NAND2"]
        # nets: a=1, b=2, y=3 ; level pins a[0] (0,4), b[0] (0,12), y[0] (0,20)
        self.nl = Netlist([Cell("u1", "CA_NAND2", {"A": 1, "B": 2, "Y": 3})],
                          {"a": [1], "b": [2]}, {"y": [3]})
        self.spec = PortSpec([Port("a", 1, True), Port("b", 1, True), Port("y", 1, False)])
        self.pl = Placement({"u1": PlacedCell("u1", 10, 10, 0)}, 60, 40)
        self.lat = build_lattice(self.pl, self.tiles, self.nl, self.spec)

    def test_size_and_strip_constant(self):
        self.assertEqual((self.lat.ni, self.lat.nj), (30, 20))
        self.assertEqual(PIN_STRIP, 8)

    def test_tile_interior_blocked_pins_reserved(self):
        t = self.tile
        pa = t.pins["A"]
        node = ((10 + pa.x) // 2, (10 + pa.y) // 2)
        self.assertFalse(self.lat.blocked(node))
        self.assertEqual(self.lat.reserved(node), 1)
        for i in range(5, 5 + (t.w + 1) // 2):
            for j in range(5, 5 + (t.h + 1) // 2):
                if (i, j) not in {((10 + p.x) // 2, (10 + p.y) // 2) for p in t.pins.values()}:
                    self.assertTrue(self.lat.blocked((i, j)), (i, j))

    def test_edge_ok_only_from_pin_outward_for_its_net(self):
        pa = self.tile.pins["A"]
        node = ((10 + pa.x) // 2, (10 + pa.y) // 2)
        outside = (node[0] - 1, node[1]) if pa.x == 0 else None
        self.assertIsNotNone(outside)
        self.assertTrue(self.lat.edge_ok(outside, node, 1))
        self.assertFalse(self.lat.edge_ok(outside, node, 2))
        inner = (node[0] + 1, node[1])
        self.assertFalse(self.lat.edge_ok(node, inner, 1))
        self.assertFalse(self.lat.edge_ok((node[0], node[1] - 1), (node[0] + 1, node[1] - 1), 1))

    def test_level_pin_strip(self):
        for i in range(4):
            self.assertEqual(self.lat.reserved((i, 2)), 1)
            self.assertFalse(self.lat.blocked((i, 2)))
        self.assertTrue(self.lat.blocked((1, 3)))
        self.assertFalse(self.lat.blocked((4, 3)))
        self.assertIn((0, 2), self.lat.terminals[1])
        self.assertTrue(self.lat.edge_ok((3, 2), (4, 2), 1))
        self.assertFalse(self.lat.edge_ok((3, 2), (4, 2), 2))

    def test_terminals_cover_all_nets(self):
        self.assertEqual(set(self.lat.terminals), {1, 2, 3})
        self.assertEqual(len(self.lat.terminals[1]), 2)  # tile pin + level pin

    def test_band_and_io_kind(self):
        self.assertEqual(self.lat.band((20, 0)), "north")
        self.assertEqual(self.lat.band((20, 19)), "south")
        self.assertIsNone(self.lat.band((20, 7)))
        self.assertEqual(self.lat.io_kind(1), "in")
        self.assertEqual(self.lat.io_kind(3), "out")

    def test_io_kind_mixed_and_none(self):
        nl = Netlist([], {"a": [1]}, {"y": [1], "z": [2]})
        spec = PortSpec([Port("a", 1, True), Port("y", 1, False), Port("z", 1, False)])
        lat = build_lattice(Placement({}, 40, 40), self.tiles, nl, spec)
        self.assertIsNone(lat.io_kind(1))
        self.assertEqual(lat.io_kind(2), "out")
        self.assertIsNone(lat.band((10, 10)))


if __name__ == "__main__":
    unittest.main()

import unittest

from casynth.cells.library import load_library
from casynth.common.layout import PIN_STRIP, PlacedCell, Placement
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec
from casynth.route import astar
from casynth.route.lattice import build_lattice
from tests.test_astar import GridLattice
from tests.test_e2e import HAVE_CA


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
        node = lambda x, y: ((10 + x) // 2, (10 + y) // 2)  # noqa: E731
        pa = t.pins["A"]
        self.assertFalse(self.lat.blocked(node(pa.x, pa.y)))
        self.assertEqual(self.lat.reserved(node(pa.x, pa.y)), 1)
        self.assertTrue(t.copies)
        for c in t.copies:  # copies: open, reserved for their pin's net
            self.assertFalse(self.lat.blocked(node(c.x, c.y)))
            self.assertEqual(self.lat.reserved(node(c.x, c.y)), self.nl.cells[0].pins[c.pin])
        access = {node(p.x, p.y) for p in t.pins.values()} | {node(c.x, c.y) for c in t.copies}
        for i in range(5, 5 + (t.w + 1) // 2):
            for j in range(5, 5 + (t.h + 1) // 2):
                if (i, j) not in access:
                    self.assertTrue(self.lat.blocked((i, j)), (i, j))

    def test_edge_ok_only_from_pin_outward_for_its_net(self):
        pa = self.tile.pins["A"]
        self.assertEqual(pa.y, 0)  # A on the north edge
        node = ((10 + pa.x) // 2, (10 + pa.y) // 2)
        outside = (node[0], node[1] - 1)
        self.assertTrue(self.lat.edge_ok(outside, node, 1))
        self.assertFalse(self.lat.edge_ok(outside, node, 2))
        inner = (node[0], node[1] + 1)
        self.assertFalse(self.lat.edge_ok(node, inner, 1))
        # along the tile edge, even between two access points of the same pin (copy (0,0) and primary (2,0))
        corner = ((10 + 0) // 2, node[1])
        self.assertEqual(self.lat.reserved(corner), 1)
        self.assertFalse(self.lat.edge_ok(corner, node, 1))
        self.assertTrue(self.lat.edge_ok((corner[0] - 1, corner[1]), corner, 1))  # a copy is left outward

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


class LatticeFlagsTest(unittest.TestCase):
    @unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
    def test_edge_flags_match_edge_ok(self):
        from tests.test_route_reference import fixture_lattice
        lat = fixture_lattice("npu1")
        flags = lat.flags()
        io_nets = [n for n in sorted(lat.terminals) if lat.io_kind(n) is not None]
        self.assertTrue(io_nets)
        nets = io_nets[:1] + [n for n in sorted(lat.terminals) if n != io_nets[0]][:4]
        self.assertEqual(len(set(nets)), 5)
        for net in nets:
            checked = 0
            for i in range(lat.ni):
                for j in range(lat.nj):
                    ku = i * lat.nj + j
                    for _d, kv in astar._neighbours(flags, ku):
                        v = divmod(kv, lat.nj)
                        self.assertEqual(astar._step_allowed(flags, ku, kv, net), lat.edge_ok((i, j), v, net),
                                         (net, (i, j), v))
                        checked += 1
            self.assertEqual(checked, 2 * (2 * lat.ni * lat.nj - lat.ni - lat.nj))  # every ordered pair

    def test_border_steps_do_not_wrap(self):
        lat = GridLattice(3, 4, [])
        flags = lat.flags()
        steps = {}
        for i in range(3):
            for j in range(4):
                k = i * 4 + j
                steps[(i, j)] = {astar.DIRECTIONS[d]: divmod(k2, 4) for d, k2 in astar._neighbours(flags, k)}
                expect = {d: (i + d[0], j + d[1]) for d in astar.DIRECTIONS
                          if 0 <= i + d[0] < 3 and 0 <= j + d[1] < 4}
                self.assertEqual(steps[(i, j)], expect, (i, j))
        for i in range(3):
            self.assertNotIn((0, -1), steps[(i, 0)])
            self.assertNotIn((0, 1), steps[(i, 3)])
        for j in range(4):
            self.assertNotIn((-1, 0), steps[(0, j)])
            self.assertNotIn((1, 0), steps[(2, j)])

    def test_flags_cached_per_instance(self):
        lat = GridLattice(3, 4, [], blocked={(1, 1)})
        self.assertIs(lat.flags(), lat.flags())
        other = GridLattice(3, 4, [], blocked={(2, 3)})
        self.assertNotEqual(lat.flags().blocked, other.flags().blocked)
        self.assertEqual(lat.flags().blocked[1 * 4 + 1], 1)
        self.assertEqual(other.flags().blocked[1 * 4 + 1], 0)

    def test_flags_mirror_lattice_fields(self):
        lat = build_lattice(Placement({"u1": PlacedCell("u1", 10, 10, 0)}, 60, 40), load_library(),
                            Netlist([Cell("u1", "CA_NAND2", {"A": 1, "B": 2, "Y": 3})], {"a": [1], "b": [2]},
                                    {"y": [3]}),
                            PortSpec([Port("a", 1, True), Port("b", 1, True), Port("y", 1, False)]))
        f = lat.flags()
        self.assertEqual((f.ni, f.nj), (lat.ni, lat.nj))
        for i in range(lat.ni):
            for j in range(lat.nj):
                k = i * lat.nj + j
                self.assertEqual(bool(f.blocked[k]), lat.blocked((i, j)))
                self.assertEqual(bool(f.tile[k]), (i, j) in lat._tile_nodes)
                self.assertEqual(f.reserved[k], -1 if lat.reserved((i, j)) is None else lat.reserved((i, j)))
                self.assertEqual(f.band[k], {None: 0, "north": 1, "south": 2}[lat.band((i, j))])


if __name__ == "__main__":
    unittest.main()

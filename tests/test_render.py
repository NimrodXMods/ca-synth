import unittest

from casynth.cells.library import load_library
from casynth.checker.check import check, format_report
from casynth.common.layout import Layout, PlacedCell, Placement, RoutedNet
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec
from casynth.render import render

A, Y = 1, 2  # net ids


def path(*nodes):
    """Edges of the lattice path through `nodes`; consecutive nodes share a row or a column."""
    edges = set()
    for (i0, j0), (i1, j1) in zip(nodes, nodes[1:]):
        di, dj = (i1 > i0) - (i1 < i0), (j1 > j0) - (j1 < j0)
        while (i0, j0) != (i1, j1):
            u, v = (i0, j0), (i0 + di, j0 + dj)
            edges.add((min(u, v), max(u, v)))
            i0, j0 = v
    return edges


def inverter():
    """y = NOT a: one CA_INV tile at pixel (16, 2), pin a (0, 4) -> A, Y -> pin y (0, 12)."""
    spec = PortSpec([Port("a", 1, True), Port("y", 1, False)],
                    [{"a": 0, "y": 1}, {"a": 1, "y": 0}], ["a=0", "a=1"])
    nl = Netlist([Cell("u1", "CA_INV", {"A": A, "Y": Y})], {"a": [A]}, {"y": [Y]})
    # Tile pins (7x5 tile): A at (0, 2) -> pixel (16, 4) = node (8, 2); Y at (6, 2) -> pixel (22, 4) = node (11, 2).
    pl = Placement({"u1": PlacedCell("u1", 16, 2, 0)}, 32, 16)
    routes = {A: RoutedNet(A, path((0, 2), (8, 2))),
              Y: RoutedNet(Y, path((11, 2), (13, 2), (13, 6), (0, 6)))}
    return Layout(pl, routes), nl, spec


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tiles = load_library()

    def test_inverter_passes_check(self):
        layout, nl, spec = inverter()
        bmp = render(layout, self.tiles, nl, spec)
        r = check(bmp, spec)
        self.assertTrue(r.ok, format_report(r))

    def test_canvas_padded_and_colour_classes(self):
        layout, nl, spec = inverter()
        bmp = render(layout, self.tiles, nl, spec)
        self.assertEqual((bmp.w % 8, bmp.h % 8), (0, 0))
        self.assertEqual((bmp.w, bmp.h), (32, 16))
        self.assertEqual(bmp.get(0, 4), 4)  # level pin a
        self.assertEqual(bmp.get(0, 12), 4)  # level pin y
        self.assertEqual(bmp.get(3, 4), 3)  # routed edge middle pixel
        self.assertEqual(bmp.get(26, 8), 3)  # routed node pixel
        self.assertEqual(bmp.get(17, 4), 2)  # tile wire next to pin A
        self.assertEqual(bmp.get(5, 6), 0)

    def test_route_outside_canvas_raises(self):
        layout, nl, spec = inverter()
        layout.routes[Y].edges |= path((13, 6), (16, 6))  # pixel x = 32 is outside a 32-wide canvas
        with self.assertRaises(ValueError):
            render(layout, self.tiles, nl, spec)

    def test_non_adjacent_edge_raises(self):
        layout, nl, spec = inverter()
        layout.routes[A].edges.add(((0, 2), (2, 2)))
        with self.assertRaises(ValueError):
            render(layout, self.tiles, nl, spec)


if __name__ == "__main__":
    unittest.main()

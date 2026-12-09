"""Pin copies in routing and rendering: terminal groups, copy usage, the search box and the drawn stubs.

Uses the fixture inverter tests/fixtures/tiles/CA_INV.tile (7x5): primary A (0,2) with copies (0,0), (0,4);
primary Y (6,2) with copies (6,0), (6,4)."""

import unittest
from pathlib import Path

from casynth.cells.library import load_library, load_tile
from casynth.checker.check import check
from casynth.common.layout import Layout
from casynth.common.netlist import Cell, Netlist
from casynth.place import PlaceParams, RowPlan, to_placement
from casynth.portspec.parse import parse_ports_arg
from casynth.render import render
from casynth.route.lattice import build_lattice
from casynth.route.pathfinder import RouteParams, _Negotiation, route_all

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tiles"


def inv_tiles() -> dict:
    return {**load_library(), "CA_INV": load_tile(FIXTURES / "CA_INV.tile")}


def design(rows: list[list[tuple[str, int]]], ports: str, cells: list[Cell], inputs: dict, outputs: dict):
    """(netlist, spec, tiles, placement, lattice) for hand-placed `rows` of fixture inverters."""
    tiles = inv_tiles()
    nl = Netlist(cells, inputs, outputs)
    spec = parse_ports_arg(ports)
    params = PlaceParams()
    plan = RowPlan(rows=rows, row_gap=[params.gutter_px] * len(rows))
    pl = to_placement(nl, tiles, spec, plan, params)
    return nl, spec, tiles, pl, build_lattice(pl, tiles, nl, spec)


def one_inverter(o: int = 0):
    return design([[("u0", o)]], "a:in:1,y:out:1", [Cell("u0", "CA_INV", {"A": 1, "Y": 2})], {"a": [1]}, {"y": [2]})


def two_inverters():
    """u0 above u1, mirrored (A on the east edge, Y facing the level pins); both A on net 1 (port a), Y on nets 2
    and 3. The cheapest tree runs from u0's south A copy straight down to u1's north A copy."""
    cells = [Cell("u0", "CA_INV", {"A": 1, "Y": 2}), Cell("u1", "CA_INV", {"A": 1, "Y": 3})]
    return design([[("u0", 4)], [("u1", 4)]], "a:in:1,y0:out:1,y1:out:1", cells,
                  {"a": [1]}, {"y0": [2], "y1": [3]})


def access_nodes(pl, tiles, nl, cell: str, pin: str) -> tuple[tuple[int, int], list[tuple[int, int]]]:
    """(primary node, copy nodes) of `pin` of `cell` in the placement."""
    pc = pl.cells[cell]
    t = tiles[next(c.type for c in nl.cells if c.name == cell)].oriented(pc.o)
    p = t.pins[pin]
    node = lambda x, y: ((pc.x + x) // 2, (pc.y + y) // 2)  # noqa: E731
    return node(p.x, p.y), [node(c.x, c.y) for c in t.copies if c.pin == pin]


def endpoints(edges) -> set:
    return {n for e in edges for n in e}


class RouteCopiesTest(unittest.TestCase):
    def test_lattice_maps_primaries_to_copies(self):
        nl, _spec, tiles, pl, lat = one_inverter()
        for pin, net in (("A", 1), ("Y", 2)):
            prim, copies = access_nodes(pl, tiles, nl, "u0", pin)
            self.assertEqual(lat.copies[prim], tuple(sorted(copies)))
            for c in copies:
                self.assertEqual(lat.reserved(c), net)
                self.assertFalse(lat.blocked(c))
                self.assertNotIn(c, lat.terminals[net])  # terminals keep primaries only

    def test_route_uses_nearer_copy(self):
        nl, _spec, tiles, pl, lat = one_inverter()
        routes = route_all(lat, RouteParams())
        prim, copies = access_nodes(pl, tiles, nl, "u0", "A")
        north = min(copies, key=lambda n: n[1])
        used = endpoints(routes[1].edges)
        self.assertIn(north, used)
        self.assertNotIn(prim, used)

    def test_feedthrough_extracts_as_one_net(self):
        nl, spec, tiles, pl, lat = two_inverters()
        routes = route_all(lat, RouteParams())
        used = endpoints(routes[1].edges)
        prim, copies = access_nodes(pl, tiles, nl, "u0", "A")
        self.assertGreaterEqual(len(used & {prim, *copies}), 2)  # the net enters u0's A and leaves it again
        bmp = render(Layout(pl, routes), tiles, nl, spec)
        r = check(bmp, spec, nl)
        self.assertTrue(r.ok, (r.issues, r.failures))

    def test_mid_route_group_passes_through(self):
        # three mirrored inverters on one A net, stacked: the middle one is reached mid-route (not the first group)
        # and a later branch sources from its other copy, so the net enters and leaves it
        cells = [Cell(f"u{i}", "CA_INV", {"A": 1, "Y": 2 + i}) for i in range(3)]
        nl, spec, tiles, pl, lat = design([[("u0", 4)], [("u1", 4)], [("u2", 4)]],
                                          "a:in:1,y0:out:1,y1:out:1,y2:out:1", cells,
                                          {"a": [1]}, {"y0": [2], "y1": [3], "y2": [4]})
        routes = route_all(lat, RouteParams())
        used = endpoints(routes[1].edges)
        prim, copies = access_nodes(pl, tiles, nl, "u1", "A")
        self.assertEqual(len(used & set(copies)), 2)
        self.assertNotIn(prim, used)
        r = check(render(Layout(pl, routes), tiles, nl, spec), spec, nl)
        self.assertTrue(r.ok, (r.issues, r.failures))

    def test_bbox_covers_copies(self):
        nl, _spec, tiles, pl, lat = two_inverters()
        neg = _Negotiation(lat, RouteParams(bbox_margin=0))
        i0, j0, i1, j1 = neg._bbox(1)
        for cell in ("u0", "u1"):
            for i, j in access_nodes(pl, tiles, nl, cell, "A")[1]:
                self.assertTrue(i0 <= i <= i1 and j0 <= j <= j1, (cell, (i, j), (i0, j0, i1, j1)))

    def test_unused_copies_not_drawn(self):
        nl, spec, tiles, pl, lat = one_inverter()
        routes = route_all(lat, RouteParams())
        bmp = render(Layout(pl, routes), tiles, nl, spec)
        pc = pl.cells["u0"]
        t = tiles["CA_INV"].oriented(pc.o)
        unused = [c for c in t.copies
                  if ((pc.x + c.x) // 2, (pc.y + c.y) // 2) not in endpoints(routes[nl.cells[0].pins[c.pin]].edges)]
        used = [c for c in t.copies if c not in unused]
        self.assertTrue(unused and used)
        for c in unused:
            for x, y in c.stub - t.wire:
                self.assertEqual(bmp.get(pc.x + x, pc.y + y), 0, (c, (x, y)))
        for c in used:
            for x, y in c.stub:
                self.assertNotEqual(bmp.get(pc.x + x, pc.y + y), 0, (c, (x, y)))

    def test_render_copies_all_orientations(self):
        used_any = 0
        for o in range(8):
            with self.subTest(o=o):
                nl, spec, tiles, pl, lat = one_inverter(o)
                routes = route_all(lat, RouteParams())
                for pin, net in (("A", 1), ("Y", 2)):
                    used_any += len(endpoints(routes[net].edges) & set(access_nodes(pl, tiles, nl, "u0", pin)[1]))
                r = check(render(Layout(pl, routes), tiles, nl, spec), spec, nl)
                self.assertTrue(r.ok, (r.issues, r.failures))
        self.assertGreater(used_any, 0)


if __name__ == "__main__":
    unittest.main()

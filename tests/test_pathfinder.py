import unittest
from collections import defaultdict

from casynth.cells.library import load_library
from casynth.common.layout import PlacedCell, Placement
from casynth.common.netlist import Cell, Netlist
from casynth.common.ports import Port, PortSpec
from casynth.route.astar import resources_used
from casynth.route.lattice import Lattice, build_lattice
from casynth.route.pathfinder import RouteParams, RoutingFailed, route_all


class GridLattice(Lattice):
    """Hand-built lattice: a bare grid with blocked nodes and several nets' terminals."""

    def __init__(self, ni, nj, terminals, blocked=(), open_only=None):
        super().__init__(ni, nj)
        self.terminals = {net: list(t) for net, t in terminals.items()}
        self._blocked = set(blocked)
        if open_only is not None:
            self._blocked |= {(i, j) for i in range(ni) for j in range(nj)} - set(open_only)


def adjacency(edges):
    adj = defaultdict(set)
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    return adj


def corridor_lattice():
    """Three W-E nets on rows 3, 4, 5; a 3-node-thick wall (i = 5..7) open only at rows 0, 4 and 8."""
    gaps = {0, 4, 8}
    wall = {(i, j) for i in range(5, 8) for j in range(9) if j not in gaps}
    terms = {1: [(0, 4), (12, 4)], 2: [(0, 3), (12, 3)], 3: [(0, 5), (12, 5)]}
    return GridLattice(13, 9, terms, blocked=wall)


class RouteAllTest(unittest.TestCase):
    def assertLegal(self, lat, routes):
        """Every net is a forest that touches each terminal group (a primary pin node or one of its copies) and is
        connected through those groups (a pin's access points are joined inside its tile); no h or v resource holds
        two nets."""
        self.assertEqual(set(routes), set(lat.terminals))
        holders = defaultdict(set)
        for net, rn in routes.items():
            self.assertEqual(rn.net, net)
            terms = list(dict.fromkeys(lat.terminals[net]))
            if len(terms) < 2:
                continue
            adj = adjacency(rn.edges)
            nodes = set(adj)
            groups = [(t,) + lat.copies.get(t, ()) for t in terms]
            for g in groups:
                self.assertTrue(nodes & set(g), (net, g))
            comp = {}
            for start in sorted(nodes):
                if start in comp:
                    continue
                stack = [start]
                while stack:
                    n = stack.pop()
                    if n not in comp:
                        comp[n] = start
                        stack.extend(adj[n])
            self.assertEqual(len(rn.edges), len(nodes) - len(set(comp.values())))  # a forest
            joined = {comp[next(iter(nodes & set(groups[0])))]}
            grew = True
            while grew:
                grew = False
                for g in groups:
                    cs = {comp[n] for n in g if n in nodes}
                    if cs & joined and not cs <= joined:
                        joined |= cs
                        grew = True
            self.assertEqual(joined, set(comp.values()), net)
            self.assertLessEqual(max(len(nb) for nb in adj.values()), 3)
            for u, v in rn.edges:
                self.assertTrue(lat.edge_ok(u, v, net), (net, u, v))
            for n, res in resources_used(rn.edges, terms).items():
                for r in res:
                    holders[(n, r)].add(net)
        shared = {k: v for k, v in holders.items() if len(v) > 1}
        self.assertEqual(shared, {})

    def crossings(self, lat, routes):
        """Nodes used by more than one net."""
        users = defaultdict(list)
        for net, rn in routes.items():
            for n, res in resources_used(rn.edges, lat.terminals[net]).items():
                users[n].append((net, res))
        return {n: sorted(u) for n, u in users.items() if len(u) > 1}

    def test_two_nets_cross_once(self):
        # W-E net 1 must pass a wall (i = 4) through its 1-node gap at (4, 4); N-S net 2 lives left of the wall
        wall = {(4, j) for j in range(9) if j != 4}
        lat = GridLattice(9, 9, {1: [(0, 4), (8, 4)], 2: [(2, 0), (2, 8)]}, blocked=wall)
        routes = route_all(lat, RouteParams())
        self.assertLegal(lat, routes)
        cross = self.crossings(lat, routes)
        self.assertEqual(len(cross), 1, cross)
        self.assertEqual(next(iter(cross.values())), [(1, "h"), (2, "v")])

    def test_forced_crossing_in_plus_region(self):
        open_only = {(i, 4) for i in range(9)} | {(4, j) for j in range(9)}
        lat = GridLattice(9, 9, {1: [(0, 4), (8, 4)], 2: [(4, 0), (4, 8)]}, open_only=open_only)
        routes = route_all(lat, RouteParams())
        self.assertLegal(lat, routes)
        self.assertEqual(self.crossings(lat, routes), {(4, 4): [(1, "h"), (2, "v")]})

    def test_three_nets_share_corridor_without_overuse(self):
        lat = corridor_lattice()
        with self.assertRaises(RoutingFailed):  # the first pass alone overuses the middle gap (negotiation only)
            route_all(lat, RouteParams(max_iters=1, cleanup_after=None))
        routes = route_all(lat, RouteParams())
        self.assertLegal(lat, routes)
        gap_rows = sorted(j for net in routes for (a, b) in routes[net].edges
                          if a[0] == 5 and b[0] == 6 for j in [a[1]])
        self.assertEqual(gap_rows, [0, 4, 8])

    def test_io_only_net(self):
        tiles = load_library()
        nl = Netlist([], {"a": [1]}, {"y": [1]})  # output wired straight to the input; pins at j = 2 and 6
        spec = PortSpec([Port("a", 1, True), Port("y", 1, False)])
        lat = build_lattice(Placement({}, 40, 40), tiles, nl, spec)
        self.assertEqual(sorted(lat.terminals[1]), [(0, 2), (0, 6)])
        routes = route_all(lat, RouteParams())
        self.assertLegal(lat, routes)
        self.assertEqual(len(routes[1].edges), 4 + 4 + 4)

    def test_placed_nand_routes(self):
        tiles = load_library()
        nl = Netlist([Cell("u1", "CA_NAND2", {"A": 1, "B": 2, "Y": 3})], {"a": [1], "b": [2]}, {"y": [3]})
        spec = PortSpec([Port("a", 1, True), Port("b", 1, True), Port("y", 1, False)])
        lat = build_lattice(Placement({"u1": PlacedCell("u1", 20, 10, 0)}, 60, 40), tiles, nl, spec)
        routes = route_all(lat, RouteParams())
        self.assertLegal(lat, routes)

    def band_lattice(self, kind):
        """A ring: terminals at mid-left and mid-right, equal routes over row 0 (north) and row 6 (south)."""
        ring = ({(i, 0) for i in range(7)} | {(i, 6) for i in range(7)}
                | {(0, j) for j in range(7)} | {(6, j) for j in range(7)})
        lat = GridLattice(7, 7, {1: [(0, 3), (6, 3)]}, open_only=ring)
        lat._north_below, lat._south_above = 1, 6
        if kind is not None:
            lat._io_kind[1] = kind
        return lat

    def test_band_bias(self):
        for kind, row in (("in", 0), ("out", 6)):
            with self.subTest(kind=kind):
                lat = self.band_lattice(kind)
                routes = route_all(lat, RouteParams())
                self.assertLegal(lat, routes)
                rows = {n[1] for e in routes[1].edges for n in e}
                self.assertIn(row, rows)
                self.assertNotIn(6 - row, rows)

    def test_impossible_demand_raises(self):
        # both nets need the h resource of the single gap node (3, 2)
        wall = {(3, j) for j in range(5) if j != 2}
        lat = GridLattice(7, 5, {1: [(0, 1), (6, 1)], 2: [(0, 3), (6, 3)]}, blocked=wall)
        with self.assertRaises(RoutingFailed) as ctx:
            route_all(lat, RouteParams(max_iters=8))
        self.assertIn((3, 2), ctx.exception.overused)
        self.assertEqual(ctx.exception.overused, sorted(set(ctx.exception.overused)))

    def test_unroutable_net_raises(self):
        wall = {(3, j) for j in range(5)}
        lat = GridLattice(7, 5, {1: [(0, 2), (6, 2)]}, blocked=wall)
        with self.assertRaises(RoutingFailed) as ctx:
            route_all(lat, RouteParams(max_iters=3))
        self.assertTrue(ctx.exception.overused)

    def test_failing_net_bbox_grows(self):
        # the wall's only opening (3, 5) lies 3 rows off the terminals' row: margins 0 and 2 miss it, 4 reaches it
        wall = {(3, j) for j in range(7) if j != 5}
        lat = GridLattice(7, 7, {1: [(0, 2), (6, 2)]}, blocked=wall)
        with self.assertRaises(RoutingFailed):
            route_all(lat, RouteParams(bbox_margin=0, max_iters=2))
        routes = route_all(lat, RouteParams(bbox_margin=0))
        self.assertLegal(lat, routes)

    def test_deterministic(self):
        a = route_all(corridor_lattice(), RouteParams())
        b = route_all(corridor_lattice(), RouteParams())
        self.assertEqual(list(a), list(b))
        self.assertEqual({n: r.edges for n, r in a.items()}, {n: r.edges for n, r in b.items()})


    def _impossible_lattice(self):
        wall = {(3, j) for j in range(5) if j != 2}
        return GridLattice(7, 5, {1: [(0, 1), (6, 1)], 2: [(0, 3), (6, 3)]}, blocked=wall)

    def test_patience_stops_a_stuck_attempt(self):
        rounds = []
        with self.assertRaises(RoutingFailed):
            route_all(self._impossible_lattice(), RouteParams(patience=3, max_iters=60),
                      on_round=lambda r, score: rounds.append((r, score)))
        best_round = min(range(len(rounds)), key=lambda i: (rounds[i][1], i))
        self.assertLess(rounds[-1][0], 59)
        self.assertEqual(rounds[-1][0], best_round + 3)

    def test_patience_none_runs_all_rounds(self):
        rounds = []
        with self.assertRaises(RoutingFailed):
            route_all(self._impossible_lattice(), RouteParams(patience=None, max_iters=12),
                      on_round=lambda r, score: rounds.append(r))
        self.assertEqual(rounds, list(range(12)))

    def test_patience_zero_never_stops_on_a_new_best_round(self):
        # stall 0 means the round just set a new best: patience=0 must not stop at round 0 (old behaviour: it stops
        # at the first round that is not a new best)
        rounds = []
        with self.assertRaises(RoutingFailed):
            route_all(self._impossible_lattice(), RouteParams(patience=0, max_iters=12, cleanup_after=None),
                      on_round=lambda r, score: rounds.append((r, score)))
        self.assertGreater(len(rounds), 1)
        self.assertTrue(all(rounds[i][1] < min(s for _r, s in rounds[:i]) for i in range(1, len(rounds) - 1)))
        self.assertGreaterEqual(rounds[-1][1], min(s for _r, s in rounds[:-1]))  # stopped on a non-improving round

    def test_patience_counts_unrouted_nets(self):
        wall = {(3, j) for j in range(5)}
        lat = GridLattice(7, 5, {1: [(0, 2), (6, 2)]}, blocked=wall)
        scores = []
        with self.assertRaises(RoutingFailed):
            route_all(lat, RouteParams(patience=2, max_iters=10), on_round=lambda r, score: scores.append(score))
        self.assertTrue(scores)
        self.assertTrue(all(s >= 1 for s in scores))
        self.assertLess(len(scores), 10)

    def test_on_round_reports_the_converging_round(self):
        scores = []
        route_all(corridor_lattice(), RouteParams(), on_round=lambda r, score: scores.append((r, score)))
        self.assertEqual(scores, [(0, 5), (1, 8), (2, 7), (3, 0)])

    def test_patience_does_not_change_a_converging_route(self):
        a = route_all(corridor_lattice(), RouteParams(patience=3))
        b = route_all(corridor_lattice(), RouteParams(patience=None))
        self.assertEqual({n: r.edges for n, r in a.items()}, {n: r.edges for n, r in b.items()})


if __name__ == "__main__":
    unittest.main()

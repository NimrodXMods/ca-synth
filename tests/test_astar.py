import math
import random
import unittest
from collections import defaultdict

from casynth.route.astar import resources_used, route_net
from casynth.route.lattice import Lattice

NET = 7


class GridLattice(Lattice):
    """Hand-built lattice: a bare grid with blocked nodes and one net's terminals."""

    def __init__(self, ni, nj, terminals, blocked=(), open_only=None):
        super().__init__(ni, nj)
        self.terminals = {NET: list(terminals)}
        self._blocked = set(blocked)
        if open_only is not None:
            self._blocked |= {(i, j) for i in range(ni) for j in range(nj)} - set(open_only)


def unit(node, resource):
    return 1.0


def full_bbox(lat):
    return (0, 0, lat.ni - 1, lat.nj - 1)


def adjacency(edges):
    adj = defaultdict(set)
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    return adj


def bends(edges):
    """Number of degree-2 nodes whose two neighbours are not in line."""
    count = 0
    for (i, j), nb in adjacency(edges).items():
        if len(nb) == 2:
            (ai, aj), (bi, bj) = nb
            count += not (ai == bi == i or aj == bj == j)
    return count


class RouteNetTest(unittest.TestCase):
    def assertTree(self, edges, terminals):
        """edges form one acyclic connected tree containing every terminal, max degree 3."""
        for u, v in edges:
            self.assertEqual(abs(u[0] - v[0]) + abs(u[1] - v[1]), 1)
            self.assertLess(u, v)
        adj = adjacency(edges)
        nodes = set(adj)
        self.assertTrue(set(terminals) <= nodes, (terminals, nodes))
        self.assertEqual(len(edges), len(nodes) - 1)  # acyclic given connected
        seen, stack = set(), [next(iter(nodes))]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(adj[n])
        self.assertEqual(seen, nodes)
        self.assertLessEqual(max(len(nb) for nb in adj.values()), 3)

    def test_straight_two_terminal_route_has_no_bends(self):
        lat = GridLattice(8, 5, [(1, 2), (6, 2)])
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertTree(edges, [(1, 2), (6, 2)])
        self.assertEqual(edges, {((i, 2), (i + 1, 2)) for i in range(1, 6)})
        self.assertEqual(bends(edges), 0)

    def test_bend_penalty_gives_single_bend_l_route(self):
        lat = GridLattice(6, 6, [(0, 0), (4, 3)])
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertTree(edges, [(0, 0), (4, 3)])
        self.assertEqual(len(edges), 7)
        self.assertEqual(bends(edges), 1)

    def test_three_terminal_net_forms_one_tree(self):
        terms = [(1, 1), (7, 1), (4, 6)]
        lat = GridLattice(9, 8, terms)
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertIsNotNone(edges)
        self.assertTree(edges, terms)
        # Steiner growth: the third terminal drops straight onto the trunk (6 + 5), not back to a terminal (6 + 8)
        self.assertEqual(len(edges), 11)

    def test_tree_never_has_degree_four(self):
        centre = (3, 3)
        terms = [(3, 2), (2, 3), (4, 3), (3, 4)]
        lat = GridLattice(7, 7, terms)
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertIsNotNone(edges)
        self.assertTree(edges, terms)
        self.assertLessEqual(len(adjacency(edges)[centre]), 3)

    def test_blocked_wall_forces_detour(self):
        wall = {(4, j) for j in range(4)}
        lat = GridLattice(9, 6, [(1, 1), (7, 1)], blocked=wall)
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertTree(edges, [(1, 1), (7, 1)])
        self.assertFalse(set(adjacency(edges)) & wall)
        self.assertIn((4, 4), adjacency(edges))
        self.assertEqual(len(edges), 6 + 2 * 3)

    def test_unreachable_terminal_returns_none(self):
        wall = {(4, j) for j in range(6)}
        lat = GridLattice(9, 6, [(1, 1), (7, 1)], blocked=wall)
        self.assertIsNone(route_net(lat, NET, unit, full_bbox(lat), 0.5))

    def test_one_unreachable_of_three_returns_none(self):
        box = {(6, 4), (8, 4), (7, 3), (7, 5)}
        lat = GridLattice(9, 6, [(1, 1), (5, 1), (7, 4)], blocked=box)
        self.assertIsNone(route_net(lat, NET, unit, full_bbox(lat), 0.5))

    def test_single_or_missing_terminals_route_empty(self):
        lat = GridLattice(4, 4, [(1, 1), (1, 1)])
        self.assertEqual(route_net(lat, NET, unit, full_bbox(lat), 0.5), set())
        self.assertEqual(route_net(lat, NET + 1, unit, full_bbox(lat), 0.5), set())

    def test_infinite_cost_is_forbidden(self):
        lat = GridLattice(8, 5, [(1, 2), (6, 2)])
        cost = lambda n, r: math.inf if n == (3, 2) else 1.0
        edges = route_net(lat, NET, cost, full_bbox(lat), 0.5)
        self.assertTree(edges, [(1, 2), (6, 2)])
        self.assertNotIn((3, 2), adjacency(edges))

    def test_crossing_resource_only_allows_straight_pass(self):
        # (3, 2) may be used only straight vertically, so a W-E route cannot pass through it
        lat = GridLattice(7, 5, [(3, 0), (3, 4)], blocked={(2, 2), (4, 2)})
        cost = lambda n, r: (1.0 if r == "v" else math.inf) if n == (3, 2) else 1.0
        edges = route_net(lat, NET, cost, full_bbox(lat), 0.5)
        self.assertEqual(edges, {((3, j), (3, j + 1)) for j in range(4)})
        lat2 = GridLattice(7, 5, [(0, 2), (6, 2)], blocked={(3, 1), (3, 3)})
        lat2._blocked |= {(3, 0), (3, 4)}
        self.assertIsNone(route_net(lat2, NET, cost, full_bbox(lat2), 0.5))

    def test_search_limited_to_bbox(self):
        wall = {(4, j) for j in range(4)}
        lat = GridLattice(9, 6, [(1, 1), (7, 1)], blocked=wall)
        self.assertIsNone(route_net(lat, NET, unit, (0, 0, 8, 3), 0.5))
        self.assertIsNotNone(route_net(lat, NET, unit, (0, 0, 8, 4), 0.5))  # bbox is inclusive

    def test_respects_edge_ok_reservations(self):
        lat = GridLattice(8, 5, [(1, 2), (6, 2)])
        lat._reserved[(3, 2)] = NET + 1  # another net's pin
        edges = route_net(lat, NET, unit, full_bbox(lat), 0.5)
        self.assertTree(edges, [(1, 2), (6, 2)])
        self.assertNotIn((3, 2), adjacency(edges))

    def test_path_never_crosses_itself(self):
        # Only open: row j=3 for i=0..3, column i=3 for j=3..5, and a loop (4,3),(4,2),(3,2).
        # With a turn at (3,3) priced at 1000, a self-crossing (h then v through (3,3)) would be cheaper.
        open_nodes = ({(i, 3) for i in range(4)} | {(3, j) for j in range(3, 6)}
                      | {(4, 3), (4, 2), (3, 2)})
        lat = GridLattice(6, 6, [(0, 3), (3, 5)], open_only=open_nodes)
        cost = lambda n, r: 1000.0 if (n, r) == ((3, 3), "hv") else 1.0
        edges = route_net(lat, NET, cost, full_bbox(lat), 0.5)
        self.assertTree(edges, [(0, 3), (3, 5)])
        self.assertEqual(adjacency(edges)[(3, 3)], {(2, 3), (3, 4)})
        cost_inf = lambda n, r: math.inf if (n, r) == ((3, 3), "hv") else 1.0
        self.assertIsNone(route_net(lat, NET, cost_inf, full_bbox(lat), 0.5))

    def test_random_costs_keep_tree_invariants_and_determinism(self):
        rng = random.Random(1234)
        for _ in range(25):
            ni, nj = rng.randint(6, 12), rng.randint(6, 12)
            nodes = [(i, j) for i in range(ni) for j in range(nj)]
            terms = rng.sample(nodes, rng.randint(2, 6))
            blocked = set(rng.sample([n for n in nodes if n not in terms], len(nodes) // 6))
            lat = GridLattice(ni, nj, terms, blocked=blocked)
            # prices >= 1 keep the Manhattan heuristic admissible; continuous values make the optimum unique
            prices = {(n, r): rng.uniform(1, 20) for n in nodes for r in ("h", "v")}
            cost = lambda n, r: (prices[(n, "h")] * prices[(n, "v")] if r == "hv" else prices[(n, r)])
            edges = route_net(lat, NET, cost, full_bbox(lat), 0.5)
            self.assertEqual(edges, route_net(lat, NET, cost, full_bbox(lat), 0.5))
            if edges is None:
                continue
            self.assertTree(edges, terms)
            self.assertFalse(set(adjacency(edges)) & blocked)
            # every resource the router charged is covered by what resources_used reports (a straight
            # pass may later become a T, so "hv" covers "h" and "v"): forbidding everything else keeps the route
            used = resources_used(edges, set(terms))
            only_used = lambda n, r: cost(n, r) if used.get(n) in (r, "hv") else math.inf
            self.assertEqual(route_net(lat, NET, only_used, full_bbox(lat), 0.5), edges)


class ResourcesUsedTest(unittest.TestCase):
    def test_straight_turn_branch_and_terminal(self):
        # T at (2,0): arms west to (0,0), east to (4,0), south to (2,2) turning east to (3,2)
        edges = {((0, 0), (1, 0)), ((1, 0), (2, 0)), ((2, 0), (3, 0)), ((3, 0), (4, 0)),
                 ((2, 0), (2, 1)), ((2, 1), (2, 2)), ((2, 2), (3, 2))}
        used = resources_used(edges, {(0, 0), (4, 0), (3, 2)})
        self.assertEqual(used, {(0, 0): "hv", (1, 0): "h", (2, 0): "hv", (3, 0): "h", (4, 0): "hv",
                                (2, 1): "v", (2, 2): "hv", (3, 2): "hv"})

    def test_lone_terminal_is_hv(self):
        self.assertEqual(resources_used(set(), {(1, 1)}), {(1, 1): "hv"})


if __name__ == "__main__":
    unittest.main()

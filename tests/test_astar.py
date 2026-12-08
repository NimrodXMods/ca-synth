import math
import random
import unittest
from collections import defaultdict

from casynth.route import astar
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
                # every price is finite, so here only a terminal cut off by blocked nodes stops it
                self.assertTrue(any(t not in open_component(lat, terms[0]) for t in terms[1:]), terms)
                continue
            self.assertTree(edges, terms)
            self.assertFalse(set(adjacency(edges)) & blocked)
            # every resource the router charged is covered by what resources_used reports (a straight
            # pass may later become a T, so "hv" covers "h" and "v"): forbidding everything else keeps the route
            used = resources_used(edges, set(terms))
            only_used = lambda n, r: cost(n, r) if used.get(n) in (r, "hv") else math.inf
            self.assertEqual(route_net(lat, NET, only_used, full_bbox(lat), 0.5), edges)

    # Review fix round 1: per-state dominance must not hide a route that only a costlier path can complete.
    REVIEW_OPEN = ({(i, 3) for i in range(5)} | {(3, j) for j in range(2, 6)}
                   | {(4, 2), (0, 2), (0, 1), (5, 1), (5, 2)} | {(i, 0) for i in range(6)})
    REVIEW_DETOUR = [(0, 3), (0, 2), (0, 1), (0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (5, 1), (5, 2),
                     (4, 2), (3, 2), (3, 3), (3, 4), (3, 5)]

    def review_route(self, hv_price):
        lat = GridLattice(6, 6, [(0, 3), (3, 5)], open_only=self.REVIEW_OPEN)
        cost = lambda n, r: hv_price if (n, r) == ((3, 3), "hv") else 1.0
        return route_net(lat, NET, cost, (0, 0, 5, 5), 0.5), cost

    def test_review_detour_found_when_turn_forbidden(self):
        edges, _cost = self.review_route(math.inf)
        self.assertIsNotNone(edges)
        self.assertEqual(edges, {_sorted_edge(u, v) for u, v in zip(self.REVIEW_DETOUR, self.REVIEW_DETOUR[1:])})

    def test_review_cheap_detour_beats_expensive_turn(self):
        edges, cost = self.review_route(1000.0)
        self.assertEqual(len(edges), 15)
        self.assertAlmostEqual(tree_cost(edges, {(0, 3), (3, 5)}, cost, 0.5), 18.0)  # 16 nodes + 4 bends

    def test_review_two_claim_loss_finds_cheapest_detour(self):
        # Fix round 2: the loss passes through two claimed states, so only checking the refused chain misses it
        open_nodes = ({(i, 5) for i in range(7)} | {(3, 6), (3, 7)} | {(0, j) for j in range(6)}
                      | {(i, 0) for i in range(8)} | {(7, j) for j in range(4)} | {(i, 3) for i in range(3, 8)}
                      | {(6, 4), (3, 4), (5, 4)})
        prices = {((3, 5), "hv"): 27.0, ((6, 4), "v"): 9.0, ((6, 4), "hv"): 9.0, ((5, 5), "hv"): 10.0,
                  ((5, 4), "h"): math.inf, ((5, 4), "hv"): math.inf}
        cost = lambda n, r: prices.get((n, r), 1.0)
        terms = [(0, 5), (3, 7)]
        lat = GridLattice(9, 8, terms, open_only=open_nodes)
        edges = route_net(lat, NET, cost, (0, 0, 8, 7), 0.5)
        self.assertEqual(len(edges), 23)
        self.assertAlmostEqual(tree_cost(edges, set(terms), cost, 0.5), 26.0)
        self.assertAlmostEqual(brute_force_cost(lat, *terms, cost, 0.5), 26.0)

    def test_fallback_cap_keeps_first_pass_result(self):
        cap = astar.FALLBACK_PUSH_CAP
        astar.FALLBACK_PUSH_CAP = 0
        try:
            edges, _cost = self.review_route(1000.0)
            self.assertEqual(len(edges), 5)  # the expensive turn the first pass found
            self.assertIsNone(self.review_route(math.inf)[0])
        finally:
            astar.FALLBACK_PUSH_CAP = cap

    def test_two_terminal_route_is_cheapest_simple_path(self):
        # brute force over every simple path on small grids, with turns sometimes priced to provoke self-crossing
        rng = random.Random(99)
        checked = 0
        for _ in range(60):
            ni, nj = rng.randint(3, 5), rng.randint(3, 5)
            nodes = [(i, j) for i in range(ni) for j in range(nj)]
            terms = rng.sample(nodes, 2)
            blocked = set(rng.sample([n for n in nodes if n not in terms], rng.randint(0, len(nodes) // 4)))
            lat = GridLattice(ni, nj, terms, blocked=blocked)
            prices = {(n, r): rng.uniform(1, 10) for n in nodes for r in ("h", "v")}
            hv = {n: rng.choice([None, None, 1000.0, math.inf]) for n in nodes}
            cost = lambda n, r: ((hv[n] or prices[(n, "h")] * prices[(n, "v")]) if r == "hv"
                                 else prices[(n, r)])
            best = brute_force_cost(lat, terms[0], terms[1], cost, 0.5)
            edges = route_net(lat, NET, cost, full_bbox(lat), 0.5)
            if best == math.inf:
                self.assertIsNone(edges, terms)
                continue
            self.assertIsNotNone(edges, terms)
            self.assertAlmostEqual(tree_cost(edges, set(terms), cost, 0.5), best, msg=str(terms))
            checked += 1
        self.assertGreater(checked, 30)


def _sorted_edge(u, v):
    return (u, v) if u < v else (v, u)


def tree_cost(edges, terminals, cost, bend_cost):
    return sum(cost(n, r) for n, r in resources_used(edges, terminals).items()) + bend_cost * bends(edges)


def open_component(lat, start):
    seen, stack = {start}, [start]
    while stack:
        i, j = stack.pop()
        for n in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if n not in seen and lat.edge_ok((i, j), n, NET):
                seen.add(n)
                stack.append(n)
    return seen


def brute_force_cost(lat, s, t, cost, bend_cost):
    """Cheapest simple path s -> t under route_net's charging, by exhaustive search."""
    best = math.inf

    def dfs(path):
        nonlocal best
        u = path[-1]
        if u == t:
            best = min(best, tree_cost({_sorted_edge(a, b) for a, b in zip(path, path[1:])}, {s, t},
                                       cost, bend_cost))
            return
        for v in ((u[0] + 1, u[1]), (u[0] - 1, u[1]), (u[0], u[1] + 1), (u[0], u[1] - 1)):
            if v not in path and lat.edge_ok(u, v, NET):
                dfs(path + [v])

    dfs([s])
    return best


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

"""The router's clean-up pass (spec section 1): transactional reroutes with other nets' resources forbidden."""

import copy
import math
import unittest

from casynth.route.astar import route_net
from casynth.route.pathfinder import RouteParams, RoutingFailed, _Negotiation, route_all
from tests import test_pathfinder as tp
from tests.test_pathfinder import GridLattice


def stuck_lattice():
    """Negotiation alone fails here within 20 rounds; a clean-up finds a legal routing.

    Picked by a random search over small grids (seeded, scratch script): the case where `max_iters=20` without
    clean-up raises and `cleanup_after=3` converges through a clean-up (the first one, at round 3, fails
    and restores; the second, at round 6, succeeds).
    """
    return GridLattice(5, 6, {1: [(3, 1), (3, 4)], 2: [(1, 0), (2, 3)], 3: [(1, 2), (2, 0)], 4: [(0, 3), (2, 4)]})


def impossible_lattice():
    """Both nets need the h resource of the single gap node (3, 2) (as in test_pathfinder)."""
    wall = {(3, j) for j in range(5) if j != 2}
    return GridLattice(7, 5, {1: [(0, 1), (6, 1)], 2: [(0, 3), (6, 3)]}, blocked=wall)


def unroutable_lattice():
    """Net 1 is cut off by a full wall (as in test_pathfinder.test_unroutable_net_raises)."""
    wall = {(3, j) for j in range(5)}
    return GridLattice(7, 5, {1: [(0, 2), (6, 2)]}, blocked=wall)


def stuck_negotiation(lat, max_iters):
    """A _Negotiation left in its last state by a run that failed without clean-up."""
    neg = _Negotiation(lat, RouteParams(max_iters=max_iters, cleanup_after=None))
    with unittest.TestCase().assertRaises(RoutingFailed):
        neg.run()
    return neg


def state(neg):
    return copy.deepcopy((neg.occ, neg.hist, neg.used, neg.edges, neg.pres_fac))


class CleanupTest(unittest.TestCase):
    def test_stuck_without_cleanup(self):
        with self.assertRaises(RoutingFailed):
            route_all(stuck_lattice(), RouteParams(max_iters=20, cleanup_after=None))

    def test_cleanup_resolves_stuck_state(self):
        lat = stuck_lattice()
        seen = []
        routes = route_all(lat, RouteParams(max_iters=20, cleanup_after=3),
                           on_cleanup=lambda *a: seen.append(a))
        tp.RouteAllTest.assertLegal(self, lat, routes)
        self.assertEqual([(r, ok) for r, ok, _n, _s in seen], [(3, False), (6, True)])
        rnd, ok, reroutes, secs = seen[-1]
        self.assertTrue(ok)
        self.assertGreater(reroutes, 0)
        self.assertGreaterEqual(secs, 0.0)

    def test_failed_cleanup_restores_state(self):
        neg = stuck_negotiation(impossible_lattice(), 8)
        before = state(neg)
        self.assertTrue(any(n > 1 for n in neg.occ.values()))
        self.assertFalse(neg._cleanup())
        self.assertEqual(state(neg), before)

    def test_cleanup_includes_unrouted_nets(self):
        neg = stuck_negotiation(unroutable_lattice(), 3)
        self.assertIn(1, neg._cleanup_set())
        before = state(neg)
        self.assertFalse(neg._cleanup())
        self.assertEqual(state(neg), before)

    def test_unroutable_still_raises_with_cleanup(self):
        seen = []
        with self.assertRaises(RoutingFailed) as ctx:
            route_all(unroutable_lattice(), RouteParams(max_iters=3), on_cleanup=lambda *a: seen.append(a))
        self.assertTrue(ctx.exception.overused)
        self.assertEqual([ok for _r, ok, _n, _s in seen], [False])  # only the final attempt (stall < 8)

    def test_step_c_starts_from_the_snapshot_with_round_one_blockers(self):
        # Step A/B is made to report failure with net 1 as a blocker it gathered (leaving its reroutes in place);
        # Step C must start from the state before the clean-up, on a set that holds net 1
        neg = stuck_negotiation(stuck_lattice(), 3)
        self.assertEqual(neg._cleanup_set(), [2, 3])
        before = state(neg)
        real = neg._cleanup_round
        calls = []

        def spy(nets):
            calls.append((list(nets), state(neg)))
            if len(calls) == 1:
                _ok, group = real(nets)
                self.assertNotEqual(state(neg), before)  # round one changed the routes
                neg._rip_up(1)  # a blocker that round one left unrouted
                return False, group | {1}
            return False, set(nets)

        neg._cleanup_round = spy
        neg._neighbours = lambda region, used, exclude: []
        self.assertFalse(neg._cleanup())
        self.assertEqual([c[0] for c in calls], [[2, 3], [1, 2, 3]])
        self.assertEqual(calls[1][1], before)
        self.assertEqual(state(neg), before)

    def test_cleanup_respects_budget(self):
        neg = stuck_negotiation(impossible_lattice(), 8)
        neg.p.cleanup_budget = 1
        before = state(neg)
        self.assertFalse(neg._cleanup())
        self.assertLessEqual(neg.cleanup_reroutes, 1)
        self.assertEqual(state(neg), before)

    def test_cleanup_deterministic(self):
        a = route_all(stuck_lattice(), RouteParams(max_iters=20, cleanup_after=3))
        b = route_all(stuck_lattice(), RouteParams(max_iters=20, cleanup_after=3))
        self.assertEqual(list(a), list(b))
        self.assertEqual({n: r.edges for n, r in a.items()}, {n: r.edges for n, r in b.items()})

    def test_cleanup_never_runs_on_a_quick_route(self):
        # the corridor converges at round 3 with stall < 8: no clean-up, same result as without it
        seen = []
        a = route_all(tp.corridor_lattice(), RouteParams(), on_cleanup=lambda *x: seen.append(x))
        b = route_all(tp.corridor_lattice(), RouteParams(cleanup_after=None))
        self.assertEqual(seen, [])
        self.assertEqual(a, b)


class HardCostTest(unittest.TestCase):
    def test_route_net_returns_none_when_walled_in_by_inf(self):
        # every node of column i = 3 is priced inf: no legal route, and route_net returns None (no loop)
        lat = GridLattice(7, 5, {1: [(0, 2), (6, 2)]})
        cost = lambda n, r: math.inf if n[0] == 3 else 1.0
        self.assertIsNone(route_net(lat, 1, cost, (0, 0, 6, 4), 0.5))

    def test_route_net_crosses_where_only_one_resource_is_inf(self):
        # column i = 3 forbids h-free use: only straight "h" passes are finite, so the route crosses straight
        lat = GridLattice(7, 5, {1: [(0, 2), (6, 2)]})
        cost = lambda n, r: 1.0 if n[0] != 3 or r == "h" else math.inf
        edges = route_net(lat, 1, cost, (0, 0, 6, 4), 0.5)
        self.assertIsNotNone(edges)
        through = {n for e in edges for n in e if n[0] == 3}
        self.assertEqual(len(through), 1)


if __name__ == "__main__":
    unittest.main()

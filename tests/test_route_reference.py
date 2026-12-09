"""The frozen reference router (tests/reference) must agree with the current router."""

import dataclasses
import math
import os
import random
import unittest
from collections import Counter

from casynth.cells.library import load_library
from casynth.place import PlaceParams, initial_placement, to_placement
from casynth.place.anneal import anneal
from casynth.portspec import load_level
from casynth.route.lattice import Lattice, build_lattice
from casynth.route.astar import route_net
from casynth.route.pathfinder import RouteParams, RoutingFailed, route_all
from casynth.__main__ import _read_netlist
from tests.reference import astar_ref, pathfinder_ref
from tests.test_astar import GridLattice, NET
from tests.test_e2e import FIX, HAVE_CA, KERNELS


def fixture_lattice(name: str, seed: int = 1) -> Lattice:
    """The lattice `casynth build` routes first for a fixture netlist and its kernel level (same calls as build),
    with the pin copies stripped from the tiles: the frozen reference router predates terminal groups."""
    spec = load_level(os.path.join(KERNELS, name + ".lua"))
    nl = _read_netlist(FIX / (name + ".json"), "top")
    tiles = {k: dataclasses.replace(t, copies=()) for k, t in load_library().items()}
    params = PlaceParams(seed=seed)
    plan = initial_placement(nl, tiles, spec, params)
    plan = anneal(nl, tiles, spec, plan, params, None)
    pl = to_placement(nl, tiles, spec, plan, params)
    return build_lattice(pl, tiles, nl, spec)


@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class ReferenceTest(unittest.TestCase):
    # cleanup_after=None: the reference router predates the clean-up pass (adder4bit stalls long enough to trigger it)
    def test_reference_matches_current_router(self):
        for name in ("halfadder", "fulladder", "adder4bit"):
            with self.subTest(level=name):
                lat = fixture_lattice(name)
                self.assertEqual(route_all(lat, RouteParams(cleanup_after=None)),
                                 pathfinder_ref.route_all(lat, RouteParams()))

    def test_route_all_matches_reference_on_fixtures(self):
        for name in ("halfadder", "decoder_2bit", "adder4bit", "register4"):
            with self.subTest(level=name):
                lat = fixture_lattice(name)
                try:
                    got = route_all(lat, RouteParams(cleanup_after=None))
                except RoutingFailed as e:
                    with self.assertRaises(RoutingFailed) as ref:
                        pathfinder_ref.route_all(lat, RouteParams())
                    self.assertEqual(e.overused, ref.exception.overused)
                    continue
                self.assertEqual(got, pathfinder_ref.route_all(lat, RouteParams()))

    def test_cost_asked_at_most_once_per_call(self):
        lat = fixture_lattice("adder4bit")
        rng = random.Random(5)
        prices = {}

        def price(n, r):  # pure: a fixed random price per (node, resource)
            if (n, r) not in prices:
                prices[(n, r)] = rng.choice((1.0, 1.5, 2.0, 4.0))
            return prices[(n, r)]

        bbox = (0, 0, lat.ni - 1, lat.nj - 1)
        nets = sorted(lat.terminals)[:8]
        self.assertGreaterEqual(len(nets), 4)
        for net in nets:
            with self.subTest(net=net):
                asked = Counter()

                def cost(n, r):
                    asked[(n, r)] += 1
                    return price(n, r)

                self.assertIsNotNone(route_net(lat, net, cost, bbox, 0.5))
                self.assertTrue(asked)
                self.assertEqual(max(asked.values()), 1, asked.most_common(3))


def random_lattice(rng: random.Random) -> tuple[Lattice, int]:
    """A bare random lattice: blocked nodes, a few tile nodes and other nets' reservations, one net's terminals."""
    net = 7
    ni, nj = rng.randint(4, 12), rng.randint(4, 12)
    nodes = [(i, j) for i in range(ni) for j in range(nj)]
    lat = Lattice(ni, nj)
    terms = rng.sample(nodes, rng.randint(2, 4))
    lat.terminals = {net: terms}
    free = [n for n in nodes if n not in terms]
    lat._blocked = set(rng.sample(free, rng.randint(0, len(free) // 4)))
    for n in rng.sample(nodes, rng.randint(0, 3)):  # tile nodes: pins of this or another net
        lat._tile_nodes.add(n)
        lat._reserved[n] = rng.choice([net, net + 1])
        if n not in terms and rng.random() < 0.5:
            lat._blocked.add(n)
    for n in rng.sample(free, rng.randint(0, 3)):
        lat._reserved.setdefault(n, net + 1)
    return lat, net


class RandomReferenceTest(unittest.TestCase):
    def test_matches_reference_on_random_lattices(self):
        rng = random.Random(2026)
        for case in range(200):
            lat, net = random_lattice(rng)
            # inf rarely, so most cases route; about half still refuse a step and run the fallback search
            table = {((i, j), r): rng.choices((1.0, 2.0, 3.0, math.inf), (6, 6, 6, 1))[0]
                     for i in range(lat.ni) for j in range(lat.nj) for r in ("h", "v", "hv")}
            cost = lambda n, r, table=table: table[(n, r)]

            i0, j0 = rng.randint(-1, lat.ni // 2), rng.randint(-1, lat.nj // 2)
            i1, j1 = rng.randint(lat.ni // 2, lat.ni), rng.randint(lat.nj // 2, lat.nj)
            bbox = rng.choice([(0, 0, lat.ni - 1, lat.nj - 1), (max(0, i0), max(0, j0), i1 - 1, j1 - 1),
                               (i0, j0, i1, j1)])
            bend = rng.choice([0.0, 0.5, 1.0])
            with self.subTest(case=case):
                self.assertEqual(route_net(lat, net, cost, bbox, bend), astar_ref.route_net(lat, net, cost, bbox, bend))

    def test_matches_reference_on_many_routed_cases(self):
        # costs below 1 make Manhattan inadmissible in some cases; few blocked nodes, so most cases route
        rng = random.Random(2027)
        routed = cases = 0
        while routed < 1000:
            cases += 1
            self.assertLess(cases, 3000, "too few cases route")
            ni, nj = rng.randint(4, 12), rng.randint(4, 12)
            nodes = [(i, j) for i in range(ni) for j in range(nj)]
            terms = rng.sample(nodes, rng.randint(2, 4))
            free = [n for n in nodes if n not in terms]
            lat = GridLattice(ni, nj, terms, blocked=rng.sample(free, rng.randint(0, len(nodes) // 10)))
            table = {((i, j), r): rng.choice((0.25, 1.0, 2.0, 3.0))
                     for i in range(ni) for j in range(nj) for r in ("h", "v", "hv")}
            cost = lambda n, r, table=table: table[(n, r)]
            kind = cases % 3
            if kind == 0:
                bbox = (0, 0, ni - 1, nj - 1)
            elif kind == 1:  # past the border
                bbox = (-rng.randint(1, 3), -rng.randint(1, 3), ni - 1 + rng.randint(1, 3), nj - 1 + rng.randint(1, 3))
            else:  # clipped: may cut a terminal off
                i0, j0 = rng.randint(0, ni // 3), rng.randint(0, nj // 3)
                bbox = (i0, j0, rng.randint(max(i0, 2 * ni // 3), ni - 1), rng.randint(max(j0, 2 * nj // 3), nj - 1))
            bend = rng.choice([0.0, 0.5, 1.0])
            want = astar_ref.route_net(lat, NET, cost, bbox, bend)
            with self.subTest(case=cases):
                self.assertEqual(route_net(lat, NET, cost, bbox, bend), want)
            routed += want is not None


if __name__ == "__main__":
    unittest.main()

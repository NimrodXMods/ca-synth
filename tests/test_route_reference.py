"""The frozen reference router (tests/reference) must agree with the current router."""

import math
import os
import random
import unittest

from casynth.cells.library import load_library
from casynth.place import PlaceParams, initial_placement, to_placement
from casynth.place.anneal import anneal
from casynth.portspec import load_level
from casynth.route.lattice import Lattice, build_lattice
from casynth.route.astar import route_net
from casynth.route.pathfinder import RouteParams, RoutingFailed, route_all
from casynth.__main__ import _read_netlist
from tests.reference import astar_ref, pathfinder_ref
from tests.test_e2e import FIX, HAVE_CA, KERNELS


def fixture_lattice(name: str, seed: int = 1) -> Lattice:
    """The lattice `casynth build` routes first for a fixture netlist and its kernel level (same calls as build)."""
    spec = load_level(os.path.join(KERNELS, name + ".lua"))
    nl = _read_netlist(FIX / (name + ".json"), "top")
    tiles = load_library()
    params = PlaceParams(seed=seed)
    plan = initial_placement(nl, tiles, spec, params)
    plan = anneal(nl, tiles, spec, plan, params, None)
    pl = to_placement(nl, tiles, spec, plan, params)
    return build_lattice(pl, tiles, nl, spec)


@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class ReferenceTest(unittest.TestCase):
    def test_reference_matches_current_router(self):
        for name in ("halfadder", "fulladder", "adder4bit"):
            with self.subTest(level=name):
                lat = fixture_lattice(name)
                self.assertEqual(route_all(lat, RouteParams()), pathfinder_ref.route_all(lat, RouteParams()))


    def test_route_all_matches_reference_on_fixtures(self):
        for name in ("halfadder", "decoder_2bit", "adder4bit", "register4"):
            with self.subTest(level=name):
                lat = fixture_lattice(name)
                try:
                    got = route_all(lat, RouteParams())
                except RoutingFailed as e:
                    with self.assertRaises(RoutingFailed) as ref:
                        pathfinder_ref.route_all(lat, RouteParams())
                    self.assertEqual(e.overused, ref.exception.overused)
                    continue
                self.assertEqual(got, pathfinder_ref.route_all(lat, RouteParams()))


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


if __name__ == "__main__":
    unittest.main()

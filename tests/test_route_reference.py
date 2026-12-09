"""The frozen reference router (tests/reference) must agree with the current router."""

import os
import unittest

from casynth.cells.library import load_library
from casynth.place import PlaceParams, initial_placement, to_placement
from casynth.place.anneal import anneal
from casynth.portspec import load_level
from casynth.route.lattice import Lattice, build_lattice
from casynth.route.pathfinder import RouteParams, route_all
from casynth.__main__ import _read_netlist
from tests.reference import pathfinder_ref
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


if __name__ == "__main__":
    unittest.main()

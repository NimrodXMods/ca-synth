"""Real-game check of the sequential tiles: one cell per design, in every orientation, run via ca_cli.

Skipped unless CASYNTH_CA_CLI names the ca_cli executable (needs a desktop session)."""

import tempfile
import unittest
from pathlib import Path

from casynth.cagame import find_ca_cli, run_ca_cli
from casynth.cells.library import load_library
from casynth.checker.drc import drc
from casynth.checker.extract import extract
from casynth.common.bitmap import Bitmap
from casynth.common.celltypes import CELL_TYPES
from casynth.common.layout import Layout
from casynth.common.netlist import Cell, Netlist
from casynth.place import PlaceParams, RowPlan, to_placement
from casynth.portspec import load_level
from casynth.render import render
from casynth.route.lattice import build_lattice
from casynth.route.pathfinder import RouteParams, route_all
from tests.test_e2e import HAVE_CA, KERNELS, ROOT

CLI = find_ca_cli()
CA_MOD = Path(KERNELS).parents[1]  # <CA>/assets/default_mod
LEVELS = ROOT / "tests" / "ca_levels"
CELLS = {"CA_DFF": "cell_dff", "CA_DLATCH": "cell_dlatch", "CA_RSLATCH": "cell_rslatch"}


def one_cell_png(cell_type: str, o: int, spec, tiles, path: Path) -> None:
    """Place one `cell_type` cell in orientation o, route it to the level's pins, and save the RGBA PNG.

    Level ports follow the cell's pin order, so port i is pin i of the cell (inputs, then outputs)."""
    ct = CELL_TYPES[cell_type]
    pins = ct.inputs + ct.outputs
    names = [p.name for p in spec.ports]
    assert len(names) == len(pins), (names, pins)
    net = {pin: i for i, pin in enumerate(pins)}
    nl = Netlist([Cell("u0", cell_type, net)],
                 {names[i]: [net[p]] for i, p in enumerate(ct.inputs)},
                 {names[len(ct.inputs) + i]: [net[p]] for i, p in enumerate(ct.outputs)})
    params = PlaceParams()
    plan = RowPlan(rows=[[("u0", o)]], row_gap=[params.gutter_px])
    pl = to_placement(nl, tiles, spec, plan, params)
    routes = route_all(build_lattice(pl, tiles, nl, spec), RouteParams())
    render(Layout(pl, routes), tiles, nl, spec).save_png(path)


@unittest.skipUnless(CLI, "CASYNTH_CA_CLI not set")
@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class CaCellsTest(unittest.TestCase):
    def test_cell_in_game(self):
        tiles = load_library()
        for cell_type, level_name in CELLS.items():
            level = LEVELS / (level_name + ".lua")
            spec = load_level(level)
            for o in range(8):
                with self.subTest(cell=cell_type, o=o), tempfile.TemporaryDirectory() as tmp:
                    png = Path(tmp) / f"{level_name}_o{o}.png"
                    one_cell_png(cell_type, o, spec, tiles, png)
                    errors = [i for i in drc(extract(Bitmap.from_png(png).padded(8)), spec) if i.level == "error"]
                    self.assertEqual(errors, [])
                    r = run_ca_cli(png, level, CLI, root=CA_MOD)
                    self.assertEqual(r.verdict, "PASS", f"{png}\n{r.stdout}{r.stderr}")


if __name__ == "__main__":
    unittest.main()

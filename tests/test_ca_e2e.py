"""Real-game check: build the v1 and v2 levels from fixture netlists and run them in Circuit Artist via ca_cli.

Skipped unless CASYNTH_CA_CLI names the ca_cli executable (needs a desktop session)."""

import tempfile
import unittest
from pathlib import Path

from casynth.cagame import find_ca_cli, run_ca_cli
from tests.test_e2e import FIX, HAVE_CA, KERNELS, ROOT, run_main

CLI = find_ca_cli()
CA_MOD = Path(KERNELS).parents[1]  # <CA>/assets/default_mod
LEVELS = ["halfadder", "fulladder", "adder4bit", "decoder1", "decoder2", "decoder_2bit", "sevenseg",
          "shift1", "shift2", "barrel1"]
V2_LEVELS = ["latch_door", "dlatch", "dflipflop_with_enable", "dff_w_r", "register4", "photo", "combo_detector",
             "registerfile", "npu1"]


@unittest.skipUnless(CLI, "CASYNTH_CA_CLI not set")
@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class CaGameTest(unittest.TestCase):
    def test_v1_levels_pass_in_game(self):
        for name in LEVELS:
            with self.subTest(level=name), tempfile.TemporaryDirectory() as tmp:
                level = Path(KERNELS) / (name + ".lua")
                png = Path(tmp) / (name + ".png")
                code, out = run_main("build", ROOT / "examples" / (name + ".v"), "--level", level,
                                     "--netlist", FIX / (name + ".json"), "-o", png)
                self.assertEqual(code, 0, out)
                r = run_ca_cli(png, level, CLI)
                self.assertEqual(r.verdict, "PASS", r.stdout + r.stderr)

    def test_v2_memory_levels_pass_in_game(self):
        for name in V2_LEVELS:
            with self.subTest(level=name), tempfile.TemporaryDirectory() as tmp:
                level = Path(KERNELS) / (name + ".lua")
                png = Path(tmp) / (name + ".png")
                code, out = run_main("build", ROOT / "examples" / (name + ".v"), "--level", level,
                                     "--netlist", FIX / (name + ".json"), "-o", png)
                self.assertEqual(code, 0, out)  # build itself runs the game when CASYNTH_CA_CLI is set
                r = run_ca_cli(png, level, CLI)
                self.assertEqual(r.verdict, "PASS", r.stdout + r.stderr)

    def test_gates_extra_passes_in_game(self):
        ports = "a:in:1,b:in:1,y_or:out:1,y_nor:out:1,y_xnor:out:1,y_buf:out:1,y_one:out:1"
        level = ROOT / "tests" / "ca_levels" / "gates_extra.lua"
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "gates_extra.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", ports,
                                 "--netlist", FIX / "gates_extra.json", "-o", png)
            self.assertEqual(code, 0, out)
            r = run_ca_cli(png, level, CLI, root=CA_MOD)
            self.assertEqual(r.verdict, "PASS", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

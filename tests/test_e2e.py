"""End-to-end: the CLI builds level PNGs that pass the checker; the CLI check rejects what v1 can't read."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from PIL import Image

from casynth.__main__ import main
from casynth.checker.check import check, format_report
from casynth.common.bitmap import Bitmap
from casynth.portspec import load_level

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "netlists"
CA_REPO = os.environ.get("CASYNTH_CA_REPO", str(ROOT.parent / "circuit-artist"))
KERNELS = os.path.join(CA_REPO, "assets", "default_mod", "levels", "kernels")
SOLUTIONS = os.path.join(CA_REPO, "campaign_solutions")
HAVE_CA = os.path.isdir(KERNELS)


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "casynth", *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def run_main(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main([str(a) for a in args])
    return code, out.getvalue()


@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class BuildTest(unittest.TestCase):
    def test_halfadder(self):
        level = os.path.join(KERNELS, "halfadder.lua")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "halfadder.png"
            p = run_cli("build", ROOT / "examples" / "halfadder.v", "--level", level,
                        "--netlist", FIX / "halfadder.json", "-o", png)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("check: PASS", p.stdout)
            bmp = Bitmap.from_png(png)
            self.assertEqual((bmp.w % 8, bmp.h % 8), (0, 0))
            r = check(bmp, load_level(level))
            self.assertTrue(r.ok, format_report(r))

            p = run_cli("check", png, "--level", level)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("check: PASS", p.stdout)

    def test_check_rejects_ca_multilayer_solution(self):
        png = os.path.join(SOLUTIONS, "02_sevseg1", "decoder_2bit.png")
        if not os.path.isfile(png):
            self.skipTest("decoder_2bit reference solution not in the CA repo")
        code, out = run_main("check", png, "--level", os.path.join(KERNELS, "decoder_2bit.lua"))
        self.assertNotEqual(code, 0)
        self.assertIn("multi-layer PNG not supported in v1", out)


class CliTest(unittest.TestCase):
    def test_check_rejects_multilayer_magic(self):
        img = Image.new("RGBA", (8, 8), (0, 0, 0, 255))
        for x, m in enumerate((7, 11, 17, 1, 2)):  # magic 7, 11, 17; version 1; 2 layers
            img.putpixel((x, 0), (0, 0, 0, 255 - m))
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "layers.png"
            img.save(png)
            code, out = run_main("check", png, "--ports", "a:in:1,y:out:1")
        self.assertNotEqual(code, 0)
        self.assertIn("multi-layer PNG not supported in v1", out)

    def test_port_mismatch_writes_no_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "out.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v",
                                 "--ports", "a:in:1,bb:in:1,sum_a_b:out:1,carry:in:1",
                                 "--netlist", FIX / "halfadder.json", "-o", png)
            self.assertNotEqual(code, 0)
            self.assertIn("bb", out)
            self.assertIn("carry", out)
            self.assertFalse(png.exists())

    def test_build_with_ports_spec_checks_against_netlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "out.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v",
                                 "--ports", "a:in:1,b:in:1,sum_a_b:out:1,carry:out:1",
                                 "--netlist", FIX / "halfadder.json", "-o", png)
            self.assertEqual(code, 0, out)
            self.assertIn("check: PASS", out)
            self.assertTrue(png.exists())


if __name__ == "__main__":
    unittest.main()

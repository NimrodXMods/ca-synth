"""End-to-end: the CLI builds level PNGs that pass the checker; the CLI check rejects what v1 can't read."""

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from PIL import Image

from casynth.__main__ import main
from casynth.checker.check import check, format_report
from casynth.common.bitmap import Bitmap
from casynth.common.ports import Port, PortSpec
from casynth.portspec import load_level
from casynth.route.pathfinder import RoutingFailed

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

    def test_cells_dir(self):
        # --cells loads the tiles from a directory: the default library given explicitly builds the same PNG
        level = os.path.join(KERNELS, "halfadder.lua")
        with tempfile.TemporaryDirectory() as tmp:
            pngs = []
            for extra in ((), ("--cells", ROOT / "cells")):
                png = Path(tmp) / f"ha{len(pngs)}.png"
                code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", level,
                                     "--netlist", FIX / "halfadder.json", "-o", png, *extra)
                self.assertEqual(code, 0, out)
                self.assertIn("check: PASS", out)
                pngs.append(png.read_bytes())
            self.assertEqual(pngs[0], pngs[1])
            empty, broken = Path(tmp) / "empty", Path(tmp) / "broken"
            empty.mkdir()
            broken.mkdir()
            (broken / "CA_INV.tile").write_text("\n".join(["# cell: CA_INV", "# pins: A=in Y=out", "A#.#..Y"]),
                                                encoding="utf-8")  # edge wire that is no pin: not a valid tile
            for d in (empty, broken, Path(tmp) / "missing"):
                with self.subTest(cells=d.name):
                    code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", level,
                                         "--netlist", FIX / "halfadder.json", "-o", Path(tmp) / "x.png",
                                         "--cells", d)
                    self.assertEqual(code, 1, out)
                    self.assertIn("error:", out)
                    self.assertFalse((Path(tmp) / "x.png").exists())

    def test_port_mismatch_is_error(self):
        with open(os.path.join(KERNELS, "halfadder.lua"), encoding="utf-8") as f:
            text = f.read()
        text, n = re.subn(r"\bconn out 1 b\b", "conn out 1 b_renamed", text)
        self.assertEqual(n, 1)
        with tempfile.TemporaryDirectory() as tmp:
            level = Path(tmp) / "halfadder.lua"
            level.write_text(text, encoding="utf-8")
            png = Path(tmp) / "out.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", level,
                                 "--netlist", FIX / "halfadder.json", "-o", png)
            self.assertNotEqual(code, 0)
            self.assertIn("port 'b'", out)
            self.assertFalse(png.exists())

    def test_check_rejects_ca_multilayer_solution(self):
        png = os.path.join(SOLUTIONS, "02_sevseg1", "decoder_2bit.png")
        if not os.path.isfile(png):
            self.skipTest("decoder_2bit reference solution not in the CA repo")
        code, out = run_main("check", png, "--level", os.path.join(KERNELS, "decoder_2bit.lua"))
        self.assertNotEqual(code, 0)
        self.assertIn("multi-layer PNG not supported in v1", out)

LEVELS = ("halfadder", "fulladder", "adder4bit", "decoder1", "decoder2", "decoder_2bit",
          "sevenseg", "shift1", "shift2", "barrel1")
HAVE_YOSYS = bool(os.environ.get("CASYNTH_YOSYS") or shutil.which("yosys"))


@unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
class AllLevelsTest(unittest.TestCase):
    def test_build_all_v1_fixtures(self):
        for name in LEVELS:
            with self.subTest(level=name), tempfile.TemporaryDirectory() as tmp:
                level = os.path.join(KERNELS, name + ".lua")
                png = Path(tmp) / (name + ".png")
                code, out = run_main("build", ROOT / "examples" / (name + ".v"), "--level", level,
                                     "--netlist", FIX / (name + ".json"), "-o", png)
                self.assertEqual(code, 0, out)
                self.assertIn("check: PASS", out)
                r = check(Bitmap.from_png(png), load_level(level))
                self.assertTrue(r.ok, format_report(r))

    @unittest.skipUnless(HAVE_YOSYS, "yosys not available (set CASYNTH_YOSYS)")
    def test_nand_only_halfadder(self):
        level = os.path.join(KERNELS, "halfadder.lua")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "halfadder_nand.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", level,
                                 "--nand-only", "-o", png)
            self.assertEqual(code, 0, out)
            self.assertIn("check: PASS", out)
            self.assertTrue(png.exists())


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

    def test_routing_failure_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "out.png"
            with mock.patch("casynth.__main__.route_all", side_effect=RoutingFailed([(5, 5)])) as route:
                code, out = run_main("build", ROOT / "examples" / "halfadder.v",
                                     "--ports", "a:in:1,b:in:1,sum_a_b:out:1,carry:out:1",
                                     "--netlist", FIX / "halfadder.json", "-o", png, "--max-retries", 2)
            self.assertEqual(code, 2, out)
            self.assertEqual(route.call_count, 3)
            self.assertIn("1 overused node(s)", out)
            self.assertIn("(10, 10)", out)  # lattice node (5, 5) reported as its pixel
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

HA_PORTS = "a:in:1,b:in:1,sum_a_b:out:1,carry:out:1"
HA_NETLIST = FIX / "halfadder.json"


def build_halfadder(png):
    code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", HA_PORTS,
                         "--netlist", HA_NETLIST, "-o", png)
    assert code == 0, out


class CheckRobustnessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.png = Path(self._tmp.name) / "ha.png"
        build_halfadder(self.png)

    def test_check_with_netlist_passes(self):
        code, out = run_main("check", self.png, "--ports", HA_PORTS, "--netlist", HA_NETLIST)
        self.assertEqual(code, 0, out)
        self.assertIn("check: PASS", out)

    def test_renamed_outputs_fail(self):
        code, out = run_main("check", self.png, "--ports", "a:in:1,b:in:1,s:out:1,c:out:1",
                             "--netlist", HA_NETLIST)
        self.assertEqual(code, 1, out)
        self.assertNotIn("PASS", out)
        self.assertIn("'s'", out)
        self.assertIn("sum_a_b", out)

    def test_renamed_inputs_fail_without_traceback(self):
        p = run_cli("check", self.png, "--ports", "x:in:1,y:in:1,sum_a_b:out:1,carry:out:1",
                    "--netlist", HA_NETLIST)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertIn("'x'", p.stdout)

    def test_case_missing_output_port_fails(self):
        spec = PortSpec([Port("a", 1, True), Port("b", 1, True), Port("sum_a_b", 1, False),
                         Port("carry", 1, False)],
                        [{"a": 1, "b": 1, "sum_a_b": 0}], ["partial"])
        r = check(Bitmap.from_png(self.png), spec)
        self.assertFalse(r.ok)
        self.assertTrue(any("carry" in f and "partial" in f for f in r.failures), r.failures)

    def test_case_missing_input_value_is_clear_error(self):
        spec = PortSpec([Port("a", 1, True), Port("b", 1, True), Port("sum_a_b", 1, False),
                         Port("carry", 1, False)],
                        [{"a": 1, "sum_a_b": 1, "carry": 0}], ["noB"])
        r = check(Bitmap.from_png(self.png), spec)
        self.assertFalse(r.ok)
        self.assertTrue(any("'b'" in f for f in r.failures), r.failures)

    def test_non_rgba_png_rejected(self):
        msg = "PNG must be 8-bit RGBA: Circuit Artist misreads other formats (see BUGS.md)"
        for mode in ("RGB", "L"):
            with self.subTest(mode=mode):
                png = Path(self._tmp.name) / (mode + ".png")
                Image.open(self.png).convert(mode).save(png)
                code, out = run_main("check", png, "--ports", HA_PORTS, "--netlist", HA_NETLIST)
                self.assertEqual(code, 1, out)
                self.assertIn(msg, out)

    def test_build_out_must_be_png(self):
        for name in ("out.bmp", "out", "out.png.txt"):
            with self.subTest(name=name):
                out_path = Path(self._tmp.name) / name
                code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", HA_PORTS,
                                     "--netlist", HA_NETLIST, "-o", out_path)
                self.assertEqual(code, 1, out)
                self.assertIn(".png", out)
                self.assertFalse(out_path.exists())

    def test_build_out_uppercase_png_ok(self):
        out_path = Path(self._tmp.name) / "OUT.PNG"
        code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", HA_PORTS,
                             "--netlist", HA_NETLIST, "-o", out_path)
        self.assertEqual(code, 0, out)

    def test_build_unwritable_out_is_clean_error(self):
        blocker = Path(self._tmp.name) / "blocker.png"
        blocker.mkdir()  # a directory where the file should go
        p = run_cli("build", ROOT / "examples" / "halfadder.v", "--ports", HA_PORTS,
                    "--netlist", HA_NETLIST, "-o", blocker)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_negative_max_retries_is_usage_error(self):
        p = run_cli("build", ROOT / "examples" / "halfadder.v", "--ports", HA_PORTS,
                    "--netlist", HA_NETLIST, "-o", Path(self._tmp.name) / "x.png", "--max-retries", "-1")
        self.assertEqual(p.returncode, 2)
        self.assertIn("max-retries", p.stderr)

    def test_unsupported_level_form_suggests_ports(self):
        lua = Path(self._tmp.name) / "weird.lua"
        lua.write_text("-- nothing recognisable\n", encoding="utf-8")
        code, out = run_main("check", self.png, "--level", lua)
        self.assertEqual(code, 1, out)
        self.assertIn("--ports", out)
        self.assertIn("name:in|out:width", out)


class GatesExtraTest(unittest.TestCase):
    """OR2, NOR2, XNOR2, BUF and TIE1 through place, route, render and check."""

    def test_gates_extra(self):
        ports = "a:in:1,b:in:1,y_or:out:1,y_nor:out:1,y_xnor:out:1,y_buf:out:1,y_one:out:1"
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "gates_extra.png"
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", ports,
                                 "--netlist", FIX / "gates_extra.json", "-o", png)
            self.assertEqual(code, 0, out)
            self.assertIn("check: PASS", out)
            code, out = run_main("check", png, "--ports", ports, "--netlist", FIX / "gates_extra.json")
            self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()

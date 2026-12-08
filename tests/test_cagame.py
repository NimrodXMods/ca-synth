import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from casynth.cagame import find_ca_cli, run_ca_cli
from casynth.checker.check import has_feedback
from casynth.common.bitmap import Bitmap
from tests.test_e2e import FIX, HAVE_CA, KERNELS, ROOT, run_main

FAKE = """import json, sys
args = sys.argv[1:]
open(args[0] + ".argv", "w").write(json.dumps(args[1:]))
sys.stdout.write(open(args[0]).read())
sys.exit(int(open(args[0] + ".code").read()))
"""


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        # fake.py <stdout-file> ...: replays the file's text and exits with <stdout-file>.code; logs the rest of argv
        (self.tmp / "fake.py").write_text(FAKE, encoding="utf-8")
        self.cli = [sys.executable, str(self.tmp / "fake.py"), str(self.tmp / "out.txt")]

    def run_fake(self, text, code, **kw):
        (self.tmp / "out.txt").write_text(text, encoding="utf-8")
        (self.tmp / "out.txt.code").write_text(str(code))
        return run_ca_cli(self.tmp / "d.png", self.tmp / "l.lua", self.cli, **kw)

    def test_pass(self):
        r = self.run_fake("hello\nRESULT: PASS ticks=42\n", 0)
        self.assertEqual((r.code, r.verdict, r.result_line), (0, "PASS", "RESULT: PASS ticks=42"))

    def test_last_result_wins(self):
        r = self.run_fake("RESULT: PASS ticks=1\nRESULT: FAIL case 2\n", 1)
        self.assertEqual((r.code, r.verdict), (1, "FAIL"))

    def test_no_result(self):
        r = self.run_fake("boom\n", 3)
        self.assertEqual((r.code, r.verdict, r.result_line), (3, "NO_RESULT", ""))

    def argv(self):
        return json.loads((self.tmp / "out.txt.argv").read_text())

    def test_argv(self):
        self.run_fake("RESULT: PASS\n", 0)
        a = self.argv()
        self.assertEqual(a, ["--hidden", "--quiet", str(self.tmp / "l.lua"), str(self.tmp / "d.png")])
        self.run_fake("RESULT: PASS\n", 0, root=Path("D"))
        a = self.argv()
        self.assertEqual(a[:4], ["--hidden", "--quiet", "--root", "D"])
        self.assertLess(a.index(str(self.tmp / "l.lua")), a.index(str(self.tmp / "d.png")))

    def test_root_inferred_from_default_mod_ancestor(self):
        script = self.tmp / "x" / "default_mod" / "levels" / "kernels" / "k.lua"
        (self.tmp / "out.txt").write_text("RESULT: PASS\n", encoding="utf-8")
        (self.tmp / "out.txt.code").write_text("0")
        run_ca_cli(self.tmp / "d.png", script, self.cli)
        a = self.argv()
        self.assertEqual(a[2:4], ["--root", str(self.tmp / "x" / "default_mod")])

    def test_no_root_when_script_elsewhere(self):
        self.run_fake("RESULT: PASS\n", 0)
        self.assertNotIn("--root", self.argv())

    def test_explicit_root_wins_over_inferred(self):
        script = self.tmp / "x" / "default_mod" / "levels" / "k.lua"
        (self.tmp / "out.txt").write_text("RESULT: PASS\n", encoding="utf-8")
        (self.tmp / "out.txt.code").write_text("0")
        run_ca_cli(self.tmp / "d.png", script, self.cli, root=Path("D"))
        a = self.argv()
        self.assertEqual(a[2:4], ["--root", "D"])
        self.assertEqual(a.count("--root"), 1)

    def test_timeout(self):
        (self.tmp / "slow.py").write_text("import time; time.sleep(30)", encoding="utf-8")
        r = run_ca_cli(self.tmp / "d.png", self.tmp / "l.lua", [sys.executable, str(self.tmp / "slow.py")],
                       timeout_sec=0.5)
        self.assertEqual((r.code, r.verdict), (-1, "TIMEOUT"))


class EnvAndFlagsTest(unittest.TestCase):
    def test_find_unset_or_empty(self):
        with mock.patch.dict(os.environ, {"CASYNTH_CA_CLI": ""}):
            self.assertIsNone(find_ca_cli())
        with mock.patch.dict(os.environ):
            os.environ.pop("CASYNTH_CA_CLI", None)
            self.assertIsNone(find_ca_cli())

    def test_ca_without_level(self):
        code, out = run_main("check", "x.png", "--ports", "a:in:1,y:out:1", "--ca")
        self.assertEqual(code, 1, out)
        self.assertIn("--level", out)

    def test_ca_env_unset(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("CASYNTH_CA_CLI", None)
            code, out = run_main("check", "x.png", "--level", "x.lua", "--ca")
        self.assertEqual(code, 1, out)
        self.assertIn("CASYNTH_CA_CLI is not set", out)


class CheckCaTest(unittest.TestCase):
    """`check --ca` end to end in-process, with the Python checker stubbed to pass and a fake ca_cli."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def check(self, stdout, code, stderr=""):
        (self.tmp / "out.txt").write_text(stdout, encoding="utf-8")
        (self.tmp / "out.txt.code").write_text(str(code))
        real = run_ca_cli

        def run_fake(png, script, cli, **kw):
            return real(png, script, self.fake_cli, **kw)

        # like FAKE (replays out.txt, exits with out.txt.code) and also writes `stderr`
        script = self.tmp / "fake_err.py"
        script.write_text(FAKE.replace("import json, sys\n", "import json, sys\nsys.stderr.write(%r)\n" % stderr),
                          encoding="utf-8")
        self.fake_cli = [sys.executable, str(script), str(self.tmp / "out.txt")]
        with mock.patch("casynth.__main__._check_python", return_value=0), \
                mock.patch("casynth.__main__.find_ca_cli", return_value="fake"), \
                mock.patch("casynth.__main__.run_ca_cli", side_effect=run_fake):
            return run_main("check", "x.png", "--level", "x.lua", "--ca")

    def test_pass(self):
        code, out = self.check("RESULT: PASS ticks=3\n", 0)
        self.assertEqual(code, 0, out)
        self.assertNotIn("CA|", out)

    def test_verdict_pass_but_exit_nonzero_fails(self):  # C1
        code, out = self.check("RESULT: PASS ticks=3\n", 1)
        self.assertEqual(code, 1, out)

    def test_details_printed_when_not_pass(self):  # C2
        code, out = self.check("FAIL case 3: port y expected 1 got 0\nRESULT: FAIL ticks=9\n", 1,
                               stderr="WARNING: something\n")
        self.assertEqual(code, 1, out)
        self.assertIn("CA| FAIL case 3: port y expected 1 got 0", out)
        self.assertIn("CA| WARNING: something", out)
        self.assertLess(out.index("CA| FAIL case 3"), out.index("CA: RESULT: FAIL"))
        self.assertNotIn("CA| RESULT", out)

    def test_no_result_shows_stderr(self):
        code, out = self.check("", 64, stderr="error: Circuit Artist assets not found\n")
        self.assertEqual(code, 1, out)
        self.assertIn("CA| error: Circuit Artist assets not found", out)
        self.assertIn("no result (exit 64)", out)

    def test_missing_exe(self):  # C3
        missing = str(self.tmp / "no_such_ca_cli.exe")
        with mock.patch("casynth.__main__._check_python", return_value=0), \
                mock.patch.dict(os.environ, {"CASYNTH_CA_CLI": missing}):
            code, out = run_main("check", "x.png", "--level", "x.lua", "--ca")
        self.assertEqual(code, 1, out)
        self.assertIn("cannot run CASYNTH_CA_CLI " + missing, out)
        self.assertNotIn("Traceback", out)

    def test_timeout_message(self):  # C4
        from casynth.cagame import CaResult
        with mock.patch("casynth.__main__._check_python", return_value=0), \
                mock.patch("casynth.__main__.find_ca_cli", return_value="x"), \
                mock.patch("casynth.__main__.run_ca_cli", return_value=CaResult(-1, "TIMEOUT", "", "", "")):
            code, out = run_main("check", "x.png", "--level", "x.lua", "--ca")
        self.assertEqual(code, 1, out)
        self.assertIn("CA: timed out after 300 s", out)
        self.assertNotIn("no result", out)


DFF_LEVEL = ROOT / "tests" / "ca_levels" / "cell_dff.lua"
DFF_NETLIST = FIX / "cell_dff.json"


class BuildGameTest(unittest.TestCase):
    """`build` of designs with state (and `build --ca`), judged by a fake ca_cli."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        (self.tmp / "fake.py").write_text(FAKE, encoding="utf-8")
        self.png = self.tmp / "out.png"

    def fake(self, stdout, code):
        """A fake ca_cli (an argv list) that prints `stdout` and exits with `code`."""
        (self.tmp / "out.txt").write_text(stdout, encoding="utf-8")
        (self.tmp / "out.txt.code").write_text(str(code))
        return [sys.executable, str(self.tmp / "fake.py"), str(self.tmp / "out.txt")]

    def run_with(self, cli, *args):
        """run_main(*args) with CASYNTH_CA_CLI unset (cli None), or naming an existing exe while run_ca_cli runs cli."""
        with mock.patch.dict(os.environ, {"CASYNTH_CA_CLI": sys.executable} if cli else {}):
            if not cli:
                os.environ.pop("CASYNTH_CA_CLI", None)
                return run_main(*args)
            real = run_ca_cli
            with mock.patch("casynth.__main__.run_ca_cli",
                            side_effect=lambda png, script, c, **kw: real(png, script, cli, **kw)):
                return run_main(*args)

    def build(self, *extra, cli=None, netlist=DFF_NETLIST, level=DFF_LEVEL):
        return self.run_with(cli, "build", ROOT / "examples" / "halfadder.v", "--level", level,
                             "--netlist", netlist, "-o", self.png, *extra)

    def test_sequential_skips_functional(self):
        code, out = self.build()
        self.assertEqual(code, 3, out)
        self.assertIn("functional: not checked (sequential design; judged by the game)", out)
        self.assertIn("check: PASS", out)
        self.assertTrue(self.png.exists())

    def test_sequential_needs_level(self):
        code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", "d:in:1,c:in:1,q:out:1",
                             "--netlist", DFF_NETLIST, "-o", self.png)
        self.assertEqual(code, 1, out)
        self.assertIn("error: a design with state needs --level (the game judges it)", out)
        self.assertFalse(self.png.exists())

    def test_build_sequential_unverified_exit3(self):
        code, out = self.build()
        self.assertEqual(code, 3, out)
        self.assertIn("UNVERIFIED: set CASYNTH_CA_CLI to judge this design in the game", out)
        self.assertTrue(self.png.exists())

    def test_build_sequential_game_pass_exit0(self):
        code, out = self.build(cli=self.fake("RESULT: PASS ticks=42\n", 0))
        self.assertEqual(code, 0, out)
        self.assertIn("CA: RESULT: PASS ticks=42", out)
        self.assertNotIn("UNVERIFIED", out)

    def test_build_sequential_game_fail_exit1(self):
        code, out = self.build(cli=self.fake("case 3: q = 0, expected 1\nRESULT: FAIL ticks=5\n", 1))
        self.assertEqual(code, 1, out)
        self.assertIn("CA: RESULT: FAIL ticks=5", out)
        self.assertIn("CA| case 3: q = 0, expected 1", out)

    @unittest.skipUnless(HAVE_CA, "CA repo not available (set CASYNTH_CA_REPO)")
    def test_build_ca_flag_combinational(self):
        level = Path(KERNELS) / "halfadder.lua"
        code, out = self.build("--ca", cli=self.fake("RESULT: PASS ticks=7\n", 0),
                               netlist=FIX / "halfadder.json", level=level)
        self.assertEqual(code, 0, out)
        self.assertIn("check: PASS", out)
        self.assertNotIn("functional: not checked", out)
        self.assertIn("CA: RESULT: PASS ticks=7", out)

    def test_build_ca_flag_needs_level(self):
        code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--ports", "a:in:1,y:out:1",
                             "--ca", "-o", self.png)
        self.assertEqual(code, 1, out)
        self.assertIn("--level", out)

    def test_check_ca_without_netlist_skips_functional_on_loop(self):
        self.build()  # writes the one-DFF PNG (exit 3, no game)
        self.assertTrue(has_feedback(Bitmap.from_png(self.png)))
        code, out = self.run_with(self.fake("RESULT: PASS ticks=9\n", 0),
                                  "check", self.png, "--level", DFF_LEVEL, "--ca")
        self.assertEqual(code, 0, out)
        self.assertIn("functional: not checked", out)
        self.assertIn("CA: RESULT: PASS ticks=9", out)

    def test_check_netlist_with_state_unverified_exit3(self):  # I1
        self.build()
        code, out = self.run_with(None, "check", self.png, "--level", DFF_LEVEL, "--netlist", DFF_NETLIST)
        self.assertEqual(code, 3, out)
        self.assertIn("check: PASS", out)
        self.assertIn("functional: not checked", out)
        self.assertIn("UNVERIFIED: set CASYNTH_CA_CLI and rerun with --ca to judge this design in the game", out)

    def test_check_netlist_with_state_ca_runs_game(self):  # I1, with --ca
        self.build()
        code, out = self.run_with(self.fake("RESULT: PASS ticks=4\n", 0),
                                  "check", self.png, "--level", DFF_LEVEL, "--netlist", DFF_NETLIST, "--ca")
        self.assertEqual(code, 0, out)
        self.assertIn("CA: RESULT: PASS ticks=4", out)
        self.assertNotIn("UNVERIFIED", out)

    def test_check_without_netlist_loop_unverified_exit3(self):  # I2
        self.build()
        code, out = self.run_with(None, "check", self.png, "--level", DFF_LEVEL)
        self.assertEqual(code, 3, out)
        self.assertNotIn("combinational loop", out)
        self.assertIn("functional: not checked", out)
        self.assertIn("UNVERIFIED", out)

    def test_check_ports_without_cases_loop_unverified_exit3(self):  # I2: no test cases, no netlist (as npu1)
        self.build()
        code, out = self.run_with(None, "check", self.png, "--ports", "d:in:1,c:in:1,q:out:1")
        self.assertEqual(code, 3, out)
        self.assertNotIn("no test cases", out)
        self.assertIn("UNVERIFIED", out)

    def test_build_state_missing_ca_cli_fails_up_front(self):  # m1
        missing = str(self.tmp / "no_such_ca_cli.exe")
        with mock.patch.dict(os.environ, {"CASYNTH_CA_CLI": missing}):
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", DFF_LEVEL,
                                 "--netlist", DFF_NETLIST, "-o", self.png)
        self.assertEqual(code, 1, out)
        self.assertIn("error: CASYNTH_CA_CLI " + missing + " does not exist", out)
        self.assertNotIn("cells:", out)  # stopped before place and route
        self.assertFalse(self.png.exists())

    def test_build_ca_missing_ca_cli_fails_up_front(self):  # m1, --ca
        missing = str(self.tmp / "no_such_ca_cli.exe")
        with mock.patch.dict(os.environ, {"CASYNTH_CA_CLI": missing}):
            code, out = run_main("build", ROOT / "examples" / "halfadder.v", "--level", DFF_LEVEL,
                                 "--netlist", DFF_NETLIST, "-o", self.png, "--ca")
        self.assertEqual(code, 1, out)
        self.assertIn("error: CASYNTH_CA_CLI " + missing + " does not exist", out)
        self.assertFalse(self.png.exists())


if __name__ == "__main__":
    unittest.main()

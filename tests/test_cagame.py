import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from casynth.cagame import find_ca_cli, run_ca_cli
from tests.test_e2e import run_main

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


if __name__ == "__main__":
    unittest.main()

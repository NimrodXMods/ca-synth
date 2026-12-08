import json
import os
import tempfile
import unittest
from pathlib import Path

from casynth.common.celltypes import CELL_TYPES
from casynth.common.netlist import evaluate
from casynth.portspec import load_level
from casynth.synth import run
from casynth.synth.read_json import read_yosys_json

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "netlists"
EXAMPLES = ROOT / "examples"
CA_REPO = os.environ.get("CASYNTH_CA_REPO", str(ROOT.parent / "circuit-artist"))
KERNELS = Path(CA_REPO) / "assets" / "default_mod" / "levels" / "kernels"
HAVE_CA = KERNELS.is_dir()
HAVE_YOSYS = run.find_yosys() is not None


def assert_matches_level(tc, nl, spec, label):
    in_ports = [p.name for p in spec.ports if p.is_input]
    out_ports = [p.name for p in spec.ports if not p.is_input]
    tc.assertTrue(spec.cases, label)
    for i, case in enumerate(spec.cases):
        got = evaluate(nl, {n: case[n] for n in in_ports})
        tc.assertEqual(got, {n: case[n] for n in out_ports}, "%s case %d %r" % (label, i, case))


class TestReader(unittest.TestCase):
    def test_read_fixture_halfadder(self):
        nl = read_yosys_json(FIXTURES / "halfadder.json")
        got = evaluate(nl, {"a": 1, "b": 1})
        self.assertEqual(got, {"sum_a_b": 0, "carry": 1})
        if HAVE_CA:
            assert_matches_level(self, nl, load_level(KERNELS / "halfadder.lua"), "halfadder")

    def test_output_wired_to_input_shares_net(self):
        nl = read_yosys_json(FIXTURES / "shift1.json")
        self.assertEqual(nl.outputs["shifted_a"][:3], nl.inputs["a"][1:])
        self.assertEqual(evaluate(nl, {"a": 0b1101}), {"shifted_a": 0b0110})

    def test_constant_bits_become_tie_cells(self):
        mod = {"modules": {"top": {
            "ports": {"a": {"direction": "input", "bits": [2]},
                      "y": {"direction": "output", "bits": [3, "0"]}},
            "cells": {"g": {"type": "CA_NAND2", "connections": {"A": [2], "B": ["1"], "Y": [3]}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            p.write_text(json.dumps(mod), encoding="utf-8")
            nl = read_yosys_json(p)
        types = sorted(c.type for c in nl.cells)
        self.assertEqual(types, ["CA_NAND2", "CA_TIE0", "CA_TIE1"])
        self.assertEqual(evaluate(nl, {"a": 1}), {"y": 0})
        self.assertEqual(evaluate(nl, {"a": 0}), {"y": 1})

    def test_unknown_cell_type_rejected(self):
        mod = {"modules": {"top": {"ports": {}, "cells": {
            "g": {"type": "$_AND_", "connections": {"A": [2]}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            p.write_text(json.dumps(mod), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_yosys_json(p)


@unittest.skipUnless(HAVE_CA, "CA repo not available")
class TestFixtures(unittest.TestCase):
    def test_all_fixtures_match_levels(self):
        fixtures = sorted(f for f in FIXTURES.glob("*.json") if f.stem != "gates_extra")  # gates_extra has no level
        self.assertEqual(len(fixtures), 10)
        for fx in fixtures:
            nl = read_yosys_json(fx)
            assert_matches_level(self, nl, load_level(KERNELS / (fx.stem + ".lua")), fx.stem)


@unittest.skipUnless(HAVE_YOSYS and HAVE_CA, "yosys or CA repo not available")
class TestSynthesize(unittest.TestCase):
    def test_synthesize_roundtrip(self):
        spec = load_level(KERNELS / "fulladder.lua")
        with tempfile.TemporaryDirectory() as tmp:
            for nand_only in (False, True):
                out = Path(tmp) / ("fa_%s.json" % nand_only)
                run.synthesize(EXAMPLES / "fulladder.v", out, nand_only=nand_only)
                nl = read_yosys_json(out)
                assert_matches_level(self, nl, spec, "fulladder nand_only=%s" % nand_only)
                if nand_only:
                    allowed = {"CA_NAND2", "CA_INV", "CA_TIE0", "CA_TIE1"}
                    self.assertLessEqual({c.type for c in nl.cells}, allowed)

    def test_synth_error_carries_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.v"
            bad.write_text("module top(; endmodule\n", encoding="utf-8")
            with self.assertRaises(run.SynthError):
                run.synthesize(bad, Path(tmp) / "o.json")


if __name__ == "__main__":
    unittest.main()

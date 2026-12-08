import json
import os
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from casynth.common.celltypes import CELL_TYPES
from casynth.common.netlist import evaluate
from casynth.common.ports import match_netlist
from casynth.portspec import load_level
from casynth.synth import run
from casynth.synth.read_json import read_yosys_json
from casynth.synth.rsmatch import recognize_rs_latches

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "netlists"
EXAMPLES = ROOT / "examples"
CA_REPO = os.environ.get("CASYNTH_CA_REPO", str(ROOT.parent / "circuit-artist"))
KERNELS = Path(CA_REPO) / "assets" / "default_mod" / "levels" / "kernels"
HAVE_CA = KERNELS.is_dir()
V2_STATEFUL = {"latch_door", "dlatch", "dflipflop_with_enable", "dff_w_r", "register4", "registerfile",
               "combo_detector", "photo", "npu1"}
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

    def test_sequential_and_instantiated_types_accepted(self):
        mod = {"modules": {"top": {
            "ports": {"d": {"direction": "input", "bits": [2]}, "c": {"direction": "input", "bits": [3]},
                      "q": {"direction": "output", "bits": [6]}},
            "cells": {"f": {"type": "CA_DFF", "connections": {"D": [2], "C": [3], "Q": [4]}},
                      "l": {"type": "CA_DLATCH", "connections": {"D": [4], "E": [3], "Q": [5]}},
                      "r": {"type": "CA_RSLATCH", "connections": {"S": [5], "R": [2], "Q": [6]}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            p.write_text(json.dumps(mod), encoding="utf-8")
            nl = read_yosys_json(p)
        self.assertEqual({c.name: (c.type, c.pins) for c in nl.cells},
                         {"f": ("CA_DFF", {"D": 2, "C": 3, "Q": 4}), "l": ("CA_DLATCH", {"D": 4, "E": 3, "Q": 5}),
                          "r": ("CA_RSLATCH", {"S": 5, "R": 2, "Q": 6})})

    def test_unconnected_pin_rejected(self):
        mod = {"modules": {"top": {"ports": {}, "cells": {
            "r": {"type": "CA_RSLATCH", "connections": {"S": [2], "R": [3]}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            p.write_text(json.dumps(mod), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Q"):
                read_yosys_json(p)

    def test_unknown_cell_type_rejected(self):
        mod = {"modules": {"top": {"ports": {}, "cells": {
            "g": {"type": "$_AND_", "connections": {"A": [2]}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "n.json"
            p.write_text(json.dumps(mod), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_yosys_json(p)


class TestCellLib(unittest.TestCase):
    def test_blackboxes_match_cell_types(self):
        text = (ROOT / "casynth" / "synth" / "ca_cells_lib.v").read_text(encoding="utf-8")
        got = {}
        for name, ports in re.findall(r"^module (\w+)\(([^)]*)\);", text, re.M):
            ports = [p.split() for p in ports.split(",") if p.strip()]
            got[name] = (tuple(p[1] for p in ports if p[0] == "input"), tuple(p[1] for p in ports if p[0] == "output"))
        self.assertEqual(got, {n: (t.inputs, t.outputs) for n, t in CELL_TYPES.items()})


@unittest.skipUnless(HAVE_CA, "CA repo not available")
class TestFixtures(unittest.TestCase):
    def test_all_fixtures_match_levels(self):
        fixtures = sorted(f for f in FIXTURES.glob("*.json") if f.stem not in ("gates_extra", "cell_dff"))
        # gates_extra and cell_dff have no kernel level
        self.assertEqual(len(fixtures), 19)
        for fx in fixtures:
            nl = read_yosys_json(fx)
            spec = load_level(KERNELS / (fx.stem + ".lua"))
            if fx.stem in V2_STATEFUL:  # judged by the game; here only the ports must match
                self.assertEqual(match_netlist(spec, nl), [], fx.stem)
            else:
                assert_matches_level(self, nl, spec, fx.stem)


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


def synth_text(verilog, nand_only=False):
    """Synthesize Verilog source text; the netlist read back."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "d.v"
        src.write_text(verilog, encoding="utf-8")
        out = Path(tmp) / "d.json"
        run.synthesize(src, out, nand_only=nand_only)
        return read_yosys_json(out)


def of_type(nl, t):
    return [c for c in nl.cells if c.type == t]


COMB = {n for n, t in CELL_TYPES.items() if not t.sequential}
NAND_ONLY = {"CA_NAND2", "CA_INV", "CA_TIE0", "CA_TIE1"}


@unittest.skipUnless(HAVE_YOSYS, "yosys not available")
class TestSynthSequential(unittest.TestCase):
    def test_synth_dff(self):
        src = ("module top(input clk, input rst, input e, input d, output reg q);\n"
               "always @(posedge clk) if (rst) q <= 0; else if (e) q <= d;\nendmodule\n")
        for nand_only in (False, True):
            nl = synth_text(src, nand_only)
            dffs = of_type(nl, "CA_DFF")
            self.assertEqual(len(dffs), 1, nand_only)
            f = dffs[0]
            self.assertEqual(f.pins["C"], nl.inputs["clk"][0])
            self.assertEqual(f.pins["Q"], nl.outputs["q"][0])
            self.assertNotIn(f.pins["D"], [n[0] for n in nl.inputs.values()])  # enable/reset logic in front
            rest = {c.type for c in nl.cells if c is not f}
            self.assertTrue(rest, nand_only)
            self.assertLessEqual(rest, NAND_ONLY if nand_only else COMB)

    def test_synth_dlatch(self):
        nl = synth_text("module top(input e, input d, output reg q);\n"
                        "always @* if (e) q = d;\nendmodule\n")
        self.assertEqual([(c.type, c.pins) for c in nl.cells],
                         [("CA_DLATCH", {"D": nl.inputs["d"][0], "E": nl.inputs["e"][0], "Q": nl.outputs["q"][0]})])

    def test_synth_rs_inferred(self):
        nl = synth_text("module top(input S, input R, output reg Q);\n"
                        "always @* if (S) Q = 1; else if (R) Q = 0;\nendmodule\n")
        self.assertEqual(len(of_type(nl, "CA_DLATCH")), 1)
        nl = recognize_rs_latches(nl)
        self.assertEqual([(c.type, c.pins) for c in nl.cells],
                         [("CA_RSLATCH", {"S": nl.inputs["S"][0], "R": nl.inputs["R"][0],
                                          "Q": nl.outputs["Q"][0]})])

    def test_synth_primitive_instance(self):
        # CA_BUF would be optimised away if abc saw it; instantiated cells must pass through untouched.
        nl = synth_text("module top(input s, input r, output q, output y);\n"
                        "CA_RSLATCH u(.S(s), .R(r), .Q(q));\n"
                        "CA_BUF b(.A(s), .Y(y));\nendmodule\n")
        s, r = nl.inputs["s"][0], nl.inputs["r"][0]
        self.assertEqual(sorted((c.type, sorted(c.pins.items())) for c in nl.cells),
                         [("CA_BUF", [("A", s), ("Y", nl.outputs["y"][0])]),
                          ("CA_RSLATCH", [("Q", nl.outputs["q"][0]), ("R", r), ("S", s)])])

    def test_synth_async_reset_rejected(self):
        src = ("module top(input clk, input rst, input d, output reg q);\n"
               "always @(posedge clk or posedge rst) if (rst) q <= 0; else q <= d;\nendmodule\n")
        with self.assertRaisesRegex(run.SynthError, r"unsupported sequential cell \$_DFF_PP0_"):
            synth_text(src)

    def test_synth_negedge_rejected(self):
        for body, cell in (("q <= d;", "$_DFF_N_"), ("if (r) q <= 0; else if (e) q <= d;", "$_SDFFE_NP0P_")):
            src = ("module top(input clk, input r, input e, input d, output reg q);\n"
                   "always @(negedge clk) %s\nendmodule\n" % body)
            for nand_only in (False, True):
                with self.assertRaises(run.SynthError) as cm:
                    synth_text(src, nand_only)
                self.assertIn("unsupported sequential cell %s: negative-edge" % cell, str(cm.exception))

    def test_synth_negative_enable_latch(self):
        # Latches of either enable polarity map: the inverted enable is logic in front of CA_DLATCH.E.
        nl = synth_text("module top(input e, input d, output reg q);\n"
                        "always @* if (!e) q = d;\nendmodule\n")
        latches = of_type(nl, "CA_DLATCH")
        self.assertEqual(len(latches), 1)
        self.assertEqual(latches[0].pins["D"], nl.inputs["d"][0])
        inv = [c for c in nl.cells if c.pins.get("Y") == latches[0].pins["E"]]
        self.assertEqual([(c.type, c.pins["A"]) for c in inv], [("CA_INV", nl.inputs["e"][0])])


@unittest.skipUnless(HAVE_YOSYS, "yosys not available")
class TestResynthesis(unittest.TestCase):
    def test_examples_match_fixtures(self):
        examples = sorted(EXAMPLES.glob("*.v"))
        self.assertEqual(len(examples), 19)
        with tempfile.TemporaryDirectory() as tmp:
            for v in examples:
                out = Path(tmp) / (v.stem + ".json")
                run.synthesize(v, out)
                got = Counter(c.type for c in read_yosys_json(out).cells)
                want = Counter(c.type for c in read_yosys_json(FIXTURES / (v.stem + ".json")).cells)
                self.assertEqual(got, want, v.stem)


if __name__ == "__main__":
    unittest.main()

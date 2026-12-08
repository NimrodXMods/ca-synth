import os
import unittest

from casynth.common.netlist import Netlist
from casynth.common.ports import Port, PortSpec, match_netlist, pin_positions
from casynth.portspec import PortSpecError, load_level, parse_level, parse_ports_arg

CA_REPO = os.environ.get(
    "CASYNTH_CA_REPO",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "circuit-artist"))
KERNELS = os.path.join(CA_REPO, "assets", "default_mod", "levels", "kernels")
HAVE = os.path.isdir(KERNELS)


def sig(spec):
    return [(p.name, p.is_input, p.width) for p in spec.ports]


@unittest.skipUnless(HAVE, "CA repo not available")
class TestRealLevels(unittest.TestCase):
    def load(self, name):
        return load_level(os.path.join(KERNELS, name))

    def test_halfadder(self):
        s = self.load("halfadder.lua")
        self.assertEqual(sig(s), [("a", True, 1), ("b", True, 1),
                                  ("sum_a_b", False, 1), ("carry", False, 1)])
        self.assertEqual(len(s.cases), 4)
        self.assertEqual(s.cases[3], {"a": 1, "b": 1, "sum_a_b": 0, "carry": 1})

    def test_shift1_multibit(self):
        s = self.load("shift1.lua")
        self.assertEqual(sig(s), [("a", True, 4), ("shifted_a", False, 4)])
        i = s.case_names.index("n=13")
        self.assertEqual(s.cases[i], {"a": 0b1101, "shifted_a": 0b0110})

    def test_sevenseg_paren_form(self):
        s = self.load("sevenseg.lua")
        self.assertEqual(len(s.ports), 8)
        self.assertEqual(s.ports[0], Port("n", 4, True))
        self.assertEqual(len(s.cases), 10)

    def test_adder4bit_easyaddtest(self):
        s = self.load("adder4bit.lua")
        self.assertEqual(sig(s), [("a", True, 4), ("b", True, 4), ("sum_a_b", False, 4)])
        i = s.case_names.index("1+7")
        self.assertEqual(s.cases[i], {"a": 1, "b": 7, "sum_a_b": 8})

    def test_all_kernels_parse_or_reject_cleanly(self):
        for fn in sorted(os.listdir(KERNELS)):
            if not fn.endswith(".lua"):
                continue
            try:
                s = self.load(fn)
            except PortSpecError:
                continue
            self.assertTrue(s.ports, fn)


class TestInline(unittest.TestCase):
    def test_addport_calls(self):
        s = parse_level("function _Setup()\n PORT_A = AddPortOut(7, 'a', LEFT)\n"
                        " PORT_B = AddPortIn(7, 'b')\nend")
        self.assertEqual(sig(s), [("a", True, 7), ("b", False, 7)])
        self.assertEqual(s.cases, [])

    def test_right_side_rejected(self):
        with self.assertRaises(PortSpecError):
            parse_level("AddPortIn(1, 'q', RIGHT)")

    def test_pin_positions(self):
        s = PortSpec([Port("a", 7, True), Port("b", 7, False)], [])
        p = pin_positions(s)
        self.assertEqual(p[("a", 0)], (0, 4))
        self.assertEqual(p[("a", 6)], (0, 16))
        self.assertEqual(p[("b", 0)], (0, 24))
        self.assertEqual(p[("b", 6)], (0, 36))

    def test_ports_arg(self):
        s = parse_ports_arg("a:in:4,s:out:1")
        self.assertEqual(s.ports, [Port("a", 4, True), Port("s", 1, False)])

    def test_ports_arg_bad(self):
        with self.assertRaises(PortSpecError):
            parse_ports_arg("a:sideways:4")

    def test_comb_level_form_with_case_name(self):
        s = parse_level("comb_level[[\nconn out 2 x\nconn in 1 y\ntest 10 1 two words\n]]")
        self.assertEqual(s.cases, [{"x": 2, "y": 1}])
        self.assertEqual(s.case_names, ["two words"])

    def test_easyaddtest_generated_cases_empty(self):
        s = parse_level('easyAddTest({ ports = { {name="a", width=2, input=false} },'
                        ' cases = makeCases() })')
        self.assertEqual(s.cases, [])
        self.assertEqual(sig(s), [("a", True, 2)])


class TestMatchNetlist(unittest.TestCase):
    NL = Netlist([], {"a": [1, 2], "b": [3]}, {"y": [4]})

    def test_exact_match_is_clean(self):
        spec = PortSpec([Port("a", 2, True), Port("b", 1, True), Port("y", 1, False)])
        self.assertEqual(match_netlist(spec, self.NL), [])

    def test_one_message_per_problem(self):
        spec = PortSpec([Port("a", 3, True), Port("b", 1, False), Port("z", 1, False)])
        msgs = match_netlist(spec, self.NL)
        self.assertEqual(len(msgs), 4, msgs)
        for name, word in (("a", "width"), ("b", "direction"), ("z", "missing"), ("y", "extra")):
            self.assertEqual(len([m for m in msgs if f"'{name}'" in m and word in m]), 1, (name, msgs))


class TestDontCare(unittest.TestCase):
    def comb(self, *lines):
        return parse_level("comb_level[[" + chr(10) + chr(10).join(lines) + chr(10) + "]]")

    def test_dont_care_output(self):
        s = self.comb("conn out 1 CLK", "conn out 1 D", "conn out 1 E", "conn in 1 Q", "test 1 0 1 2")
        self.assertEqual(s.cases, [{"CLK": 1, "D": 0, "E": 1, "Q": 0}])
        self.assertEqual(s.masks, [{"Q": 1}])

    def test_dont_care_per_bit(self):
        s = self.comb("conn out 1 E", "conn in 4 Q", "test 1 1022", "test 1 2222", "test 1 0110")
        self.assertEqual(s.cases[0]["Q"], 0b1000)
        self.assertEqual(s.masks[0], {"Q": 0b0011})
        self.assertEqual(s.masks[1], {"Q": 0b1111})
        self.assertEqual(s.masks[2], {})
        self.assertEqual(len(s.masks), len(s.cases))

    def test_dont_care_input_rejected(self):
        with self.assertRaises(PortSpecError) as cm:
            self.comb("conn out 1 CLK", "conn in 1 Q", "test 2 0")
        self.assertIn("CLK", str(cm.exception))

    def test_width_zero_rejected(self):
        with self.assertRaises(PortSpecError):
            self.comb("conn out 0 A", "conn in 1 Q", "test 0 0")
        with self.assertRaises(PortSpecError):
            parse_ports_arg("a:in:0,y:out:1")


@unittest.skipUnless(HAVE, "CA repo not available")
class TestV2Levels(unittest.TestCase):
    NAMES = ["latch_door", "dlatch", "dflipflop_with_enable", "dff_w_r", "register4",
             "registerfile", "combo_detector", "photo", "npu1"]

    def test_v2_levels_parse(self):
        for n in self.NAMES:
            with self.subTest(level=n):
                spec = load_level(os.path.join(KERNELS, n + ".lua"))
                self.assertTrue(spec.ports)
                self.assertTrue(all(p.width > 0 for p in spec.ports))
                if spec.cases:
                    self.assertEqual(len(spec.masks), len(spec.cases))

    def test_npu1_and_registerfile_ports(self):
        npu = load_level(os.path.join(KERNELS, "npu1.lua"))
        self.assertEqual(sig(npu), [("rst", True, 1), ("clk", True, 1), ("op", True, 2), ("data", True, 1),
                                    ("reg1", True, 2), ("reg2", True, 2), ("y", False, 1)])
        rf = load_level(os.path.join(KERNELS, "registerfile.lua"))
        self.assertEqual(sig(rf), [("rst", True, 1), ("clk", True, 1), ("data", True, 1), ("waddr", True, 2),
                                   ("write_enable", True, 1), ("y0", False, 1), ("y1", False, 1),
                                   ("y2", False, 1), ("y3", False, 1)])


if __name__ == "__main__":
    unittest.main()

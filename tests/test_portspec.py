import os
import unittest

from casynth.common.ports import Port, PortSpec, pin_positions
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


if __name__ == "__main__":
    unittest.main()

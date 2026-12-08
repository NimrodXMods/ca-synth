import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from casynth.checker.check import check, main
from casynth.checker.drc import drc
from casynth.checker.evaluate import CombLoop, evaluate_circuit
from casynth.checker.extract import extract
from casynth.common.bitmap import Bitmap
from casynth.common.netlist import Cell, Netlist, Terminal, evaluate, net_terminals
from casynth.common.ports import Port, PortSpec

# One RIGHT NAND (box top-left (3, 3)) with both inputs on pin a (0, 4) and its output
# routed down and back to pin y (0, 12): y = NOT a.
INVERTER = [
    "..........",
    "..........",
    "..........",
    "..........",
    "###.#.....",
    "..#..#.#..",
    "..#.#..#..",
    ".......#..",
    ".......#..",
    ".......#..",
    ".......#..",
    ".......#..",
    "########..",
    "..........",
]
OUT_SOCKET = (7, 5)

# Two RIGHT NANDs in a ring: N1 (box (1, 1)) drives both inputs of N2 (box (7, 1)),
# whose output runs around the bottom back to both inputs of N1.
RING = [
    ".............",
    ".............",
    "#.#...#.#....",
    "#..#.##..#.##",
    "#.#...#.#...#",
    "#...........#",
    "#...........#",
    "#############",
]


def inv_spec(cases=True):
    ports = [Port("a", 1, True), Port("y", 1, False)]
    if not cases:
        return PortSpec(ports)
    return PortSpec(ports, [{"a": 0, "y": 1}, {"a": 1, "y": 0}], ["a=0", "a=1"])


def codes(issues):
    return [i.code for i in issues]


class CheckTests(unittest.TestCase):
    def test_inverter_passes(self):
        r = check(Bitmap.from_rows(INVERTER), inv_spec())
        self.assertTrue(r.ok, (r.issues, r.failures))
        self.assertEqual(r.issues, [])
        self.assertEqual(r.failures, [])

    def test_cut_output_socket(self):
        bmp = Bitmap.from_rows(INVERTER)
        bmp.set(*OUT_SOCKET, 0)
        r = check(bmp, inv_spec())
        self.assertFalse(r.ok)
        self.assertIn("SOCKET_UNCONNECTED", codes(r.issues))
        issue = next(i for i in r.issues if i.code == "SOCKET_UNCONNECTED")
        self.assertEqual((issue.level, issue.at), ("error", OUT_SOCKET))

    def test_input_pins_wired_together(self):
        spec = PortSpec([Port("a", 1, True), Port("b", 1, True), Port("y", 1, False)],
                        [{"a": 0, "b": 0, "y": 0}])
        rows = ["." * 4] * 4 + ["#..."] * 9  # x=0 from y=4 (pin a) to y=12 (pin b)
        bmp = Bitmap.from_rows(rows)
        issues = drc(extract(bmp.padded(8)), spec)
        self.assertEqual(codes(issues).count("MULTIPLE_DRIVERS"), 1)
        self.assertEqual(next(i for i in issues if i.code == "MULTIPLE_DRIVERS").level, "error")
        # pin y at (0, 20) is outside the drawing
        self.assertIn(("PIN_UNCOVERED", "warning"), [(i.code, i.level) for i in issues])
        self.assertFalse(check(bmp, spec).ok)

    def test_output_may_share_net_with_input(self):
        spec = PortSpec([Port("a", 1, True), Port("y", 1, False)],
                        [{"a": 0, "y": 0}, {"a": 1, "y": 1}])
        rows = ["." * 4] * 4 + ["#..."] * 9  # pin a (0, 4) wired straight to pin y (0, 12)
        r = check(Bitmap.from_rows(rows), spec)
        self.assertTrue(r.ok, (r.issues, r.failures))

    def test_driverless_is_zero(self):
        rows = ["." * 4] * 12 + ["##.."]  # bare stub on pin y (0, 12); pin a uncovered
        c = extract(Bitmap.from_rows(rows).padded(8))
        self.assertEqual(evaluate_circuit(c, inv_spec(), {"a": 1}), {"y": 0})

    def test_uncovered_output_is_none(self):
        rows = ["#..."] * 5  # pin a covered, pin y (0, 12) not
        c = extract(Bitmap.from_rows(rows).padded(8))
        self.assertEqual(evaluate_circuit(c, inv_spec(), {"a": 1}), {"y": None})

    def test_comb_loop_raises(self):
        spec = PortSpec([Port("y", 1, False)], [{"y": 0}])
        c = extract(Bitmap.from_rows(RING).padded(8))
        self.assertEqual(len(c.nands), 2)
        with self.assertRaises(CombLoop):
            evaluate_circuit(c, spec, {})
        r = check(Bitmap.from_rows(RING), spec)
        self.assertFalse(r.ok)
        self.assertEqual(len(r.failures), 1)
        self.assertIn("loop", r.failures[0])

    def test_check_ignores_dont_care(self):
        # INVERTER gives y = not a; case a=0 expects y=0 (wrong) but the bit is don't-care
        spec = PortSpec([Port("a", 1, True), Port("y", 1, False)], [{"a": 0, "y": 0}], ["dc"], [{"y": 1}])
        r = check(Bitmap.from_rows(INVERTER), spec)
        self.assertTrue(r.ok, (r.issues, r.failures))
        spec = PortSpec(spec.ports, spec.cases, spec.case_names, [{}])
        self.assertFalse(check(Bitmap.from_rows(INVERTER), spec).ok)

    def test_wrong_function_fails(self):
        spec = PortSpec([Port("a", 1, True), Port("y", 1, False)], [{"a": 0, "y": 0}], ["zero"])
        r = check(Bitmap.from_rows(INVERTER), spec)
        self.assertFalse(r.ok)
        self.assertEqual(r.issues, [])
        self.assertEqual(len(r.failures), 1)
        self.assertIn("zero", r.failures[0])

    def test_against_netlist(self):
        nl = Netlist([Cell("u0", "CA_INV", {"A": 0, "Y": 1})], {"a": [0]}, {"y": [1]})
        self.assertTrue(check(Bitmap.from_rows(INVERTER), inv_spec(cases=False), nl).ok)
        buf = Netlist([Cell("u0", "CA_BUF", {"A": 0, "Y": 1})], {"a": [0]}, {"y": [1]})
        self.assertFalse(check(Bitmap.from_rows(INVERTER), inv_spec(cases=False), buf).ok)

    def test_no_cases_no_netlist(self):
        with self.assertRaises(ValueError):
            check(Bitmap.from_rows(INVERTER), inv_spec(cases=False))

    def test_main(self):
        with tempfile.TemporaryDirectory() as d:
            png = os.path.join(d, "inv.png")
            Bitmap.from_rows(INVERTER).save_png(png)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([png], inv_spec()), 0)
            self.assertEqual(out.getvalue().strip(), "check: PASS")
            bad = PortSpec(inv_spec().ports, [{"a": 0, "y": 0}], ["zero"])
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([png], bad), 1)
            self.assertIn("FAIL", out.getvalue())
            self.assertTrue(out.getvalue().isascii())


class NetlistTests(unittest.TestCase):
    def setUp(self):
        self.nl = Netlist(
            [Cell("x0", "CA_XOR2", {"A": 0, "B": 1, "Y": 2}),
             Cell("i0", "CA_INV", {"A": 2, "Y": 3})],
            {"a": [0], "b": [1]}, {"y": [3]})

    def test_netlist_evaluate(self):
        for a in (0, 1):
            for b in (0, 1):
                with self.subTest(a=a, b=b):
                    self.assertEqual(evaluate(self.nl, {"a": a, "b": b}), {"y": 1 - (a ^ b)})

    def test_evaluate_refuses_sequential(self):
        nl = Netlist([Cell("ff", "CA_DFF", {"D": 0, "C": 1, "Q": 2})], {"d": [0], "c": [1]}, {"q": [2]})
        with self.assertRaisesRegex(ValueError, "sequential cell"):
            evaluate(nl, {"d": 1, "c": 1})

    def test_net_terminals(self):
        t = net_terminals(self.nl)
        self.assertEqual(set(t[2]), {Terminal("x0", "Y"), Terminal("i0", "A")})
        self.assertEqual(set(t[0]), {Terminal("$io", "a[0]"), Terminal("x0", "A")})
        self.assertEqual(set(t[3]), {Terminal("i0", "Y"), Terminal("$io", "y[0]")})

    def test_cell_types(self):
        from casynth.common.celltypes import CELL_TYPES
        mux = CELL_TYPES["CA_MUX2"]
        self.assertEqual(mux.inputs, ("A", "B", "S"))
        self.assertEqual(mux.func({"A": 1, "B": 0, "S": 1}), {"Y": 0})
        self.assertEqual(mux.func({"A": 1, "B": 0, "S": 0}), {"Y": 1})
        self.assertEqual(CELL_TYPES["CA_XNOR2"].nands, 5)
        self.assertEqual(CELL_TYPES["CA_TIE1"].func({}), {"Y": 1})


if __name__ == "__main__":
    unittest.main()

import unittest
from pathlib import Path

from casynth.__main__ import _read_netlist
from casynth.common.netlist import Cell, Netlist
from casynth.synth.rsmatch import recognize_rs_latches

S, R, Q = 1, 2, 3  # nets of the circuit inputs s, r and the output q


def netlist(cells, extra_inputs=None, extra_outputs=None):
    inputs = {"s": [S], "r": [R]}
    inputs.update(extra_inputs or {})
    outputs = {"q": [Q]}
    outputs.update(extra_outputs or {})
    return Netlist(cells, inputs, outputs)


def summary(nl):
    return sorted((c.name, c.type, sorted(c.pins.items())) for c in nl.cells)


class RsMatchTest(unittest.TestCase):
    # Latches yosys maps get `$`-prefixed names (`$auto$ff.cc:...`); a user's instance keeps its own name.
    def assert_rs(self, nl, s=S, r=R, q=Q, name="$l"):
        rs = [c for c in nl.cells if c.type == "CA_RSLATCH"]
        self.assertEqual(len(rs), 1, summary(nl))
        self.assertEqual((rs[0].name, rs[0].pins), (name, {"S": s, "R": r, "Q": q}))
        self.assertFalse([c for c in nl.cells if c.type == "CA_DLATCH"])

    def test_rs_match_basic(self):
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})])
        out = recognize_rs_latches(nl)
        self.assert_rs(out)
        self.assertEqual(len(out.cells), 1)  # the OR cone is gone
        self.assertEqual((out.inputs, out.outputs), (nl.inputs, nl.outputs))

    def test_rs_match_nor_inverted_form(self):
        nl = netlist([Cell("n", "CA_NOR2", {"A": S, "B": R, "Y": 10}),
                      Cell("i", "CA_INV", {"A": 10, "Y": 11}),
                      Cell("ir", "CA_INV", {"A": R, "Y": 12}),
                      Cell("a", "CA_AND2", {"A": S, "B": 12, "Y": 13}),
                      Cell("$l", "CA_DLATCH", {"D": 13, "E": 11, "Q": Q})])
        out = recognize_rs_latches(nl)
        self.assert_rs(out)
        self.assertEqual(len(out.cells), 1)

    def test_rs_match_swapped_roles(self):
        # D = !s: the latch sets when r alone is high, so r is S and s is R.
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("i", "CA_INV", {"A": S, "Y": 11}),
                      Cell("$l", "CA_DLATCH", {"D": 11, "E": 10, "Q": Q})])
        out = recognize_rs_latches(nl)
        self.assert_rs(out, s=R, r=S)
        self.assertEqual(len(out.cells), 1)

    def test_rs_match_ignores_q_feedback(self):
        # D = s ? 1 : (r ? 0 : q): q is read only while the latch is closed, so it does not count.
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("t0", "CA_TIE0", {"Y": 11}),
                      Cell("t1", "CA_TIE1", {"Y": 12}),
                      Cell("m1", "CA_MUX2", {"A": Q, "B": 11, "S": R, "Y": 13}),
                      Cell("m2", "CA_MUX2", {"A": 13, "B": 12, "S": S, "Y": 14}),
                      Cell("$l", "CA_DLATCH", {"D": 14, "E": 10, "Q": Q})])
        out = recognize_rs_latches(nl)
        self.assert_rs(out)
        self.assertEqual(len(out.cells), 1)

    def test_rs_no_match_three_signals(self):
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("a", "CA_AND2", {"A": S, "B": 4, "Y": 11}),
                      Cell("$l", "CA_DLATCH", {"D": 11, "E": 10, "Q": Q})], extra_inputs={"t": [4]})
        self.assertEqual(summary(recognize_rs_latches(nl)), summary(nl))

    def test_rs_keeps_shared_logic(self):
        # The NOR also drives the output o: the latch becomes an RS latch, the NOR stays, the INV goes.
        nl = netlist([Cell("n", "CA_NOR2", {"A": S, "B": R, "Y": 10}),
                      Cell("i", "CA_INV", {"A": 10, "Y": 11}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 11, "Q": Q})], extra_outputs={"o": [10]})
        out = recognize_rs_latches(nl)
        self.assert_rs(out)
        self.assertEqual(sorted(c.name for c in out.cells), ["$l", "n"])

    def test_rs_keeps_logic_read_by_another_cell(self):
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("x", "CA_INV", {"A": 10, "Y": 11}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})], extra_outputs={"o": [11]})
        out = recognize_rs_latches(nl)
        self.assert_rs(out)
        self.assertEqual(sorted(c.name for c in out.cells), ["$l", "g", "x"])

    def test_rs_two_latches_share_cone(self):
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q}),
                      Cell("$l2", "CA_DLATCH", {"D": S, "E": 10, "Q": 5})], extra_outputs={"q2": [5]})
        out = recognize_rs_latches(nl)
        self.assertEqual(summary(out), [("$l", "CA_RSLATCH", [("Q", Q), ("R", R), ("S", S)]),
                                        ("$l2", "CA_RSLATCH", [("Q", 5), ("R", R), ("S", S)])])

    def test_rs_no_match_dlatch(self):
        nl = netlist([Cell("$l", "CA_DLATCH", {"D": R, "E": S, "Q": Q})])
        self.assertEqual(summary(recognize_rs_latches(nl)), summary(nl))

    def test_rs_no_match_wrong_function(self):
        # E = s & r is not "enabled iff s or r".
        nl = netlist([Cell("g", "CA_AND2", {"A": S, "B": R, "Y": 10}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})])
        self.assertEqual(summary(recognize_rs_latches(nl)), summary(nl))

    def test_rs_cone_limit(self):
        # E = OR(s, r) through 8 buffers: 9 cone cells.
        cells = [Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10})]
        cells += [Cell("b%d" % k, "CA_BUF", {"A": 10 + k, "Y": 11 + k}) for k in range(8)]
        cells.append(Cell("$l", "CA_DLATCH", {"D": S, "E": 18, "Q": Q}))
        nl = netlist(cells)
        self.assertEqual(summary(recognize_rs_latches(nl)), summary(nl))
        out = recognize_rs_latches(nl, max_cone=9)
        self.assert_rs(out)
        self.assertEqual(len(out.cells), 1)

    def test_rs_stops_at_sequential_outputs(self):
        # s comes from a flip-flop: its Q is a leaf, the flip-flop stays.
        nl = netlist([Cell("f", "CA_DFF", {"D": 4, "C": 5, "Q": 6}),
                      Cell("g", "CA_OR2", {"A": 6, "B": R, "Y": 10}),
                      Cell("$l", "CA_DLATCH", {"D": 6, "E": 10, "Q": Q})], extra_inputs={"d": [4], "c": [5]})
        out = recognize_rs_latches(nl)
        self.assert_rs(out, s=6)
        self.assertEqual(sorted(c.name for c in out.cells), ["$l", "f"])

    def test_rs_loop_in_cone_no_crash(self):
        nl = netlist([Cell("n1", "CA_NOR2", {"A": S, "B": 11, "Y": 10}),
                      Cell("n2", "CA_NOR2", {"A": R, "B": 10, "Y": 11}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})])
        out = recognize_rs_latches(nl)  # no KeyError; the latch is left alone
        self.assertEqual(summary(out), summary(nl))

    def test_rs_leaves_user_instance_alone(self):
        # A CA_DLATCH the user instantiated by name (no `$` prefix) passes through untouched (spec section 5.2).
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("u_latch", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})])
        self.assertEqual(summary(recognize_rs_latches(nl)), summary(nl))

    def test_input_netlist_unchanged(self):
        nl = netlist([Cell("g", "CA_OR2", {"A": S, "B": R, "Y": 10}),
                      Cell("$l", "CA_DLATCH", {"D": S, "E": 10, "Q": Q})])
        before = summary(nl)
        recognize_rs_latches(nl)
        self.assertEqual(summary(nl), before)


class LatchDoorFixtureTest(unittest.TestCase):
    def test_latch_door_is_mapped_to_rslatch(self):
        fx = Path(__file__).parent / "fixtures" / "netlists" / "latch_door.json"
        nl = _read_netlist(fx, "top")  # the netlist preparation build uses (runs recognize_rs_latches)
        types = [c.type for c in nl.cells]
        self.assertEqual(types.count("CA_RSLATCH"), 1, types)
        self.assertNotIn("CA_DLATCH", types)


if __name__ == "__main__":
    unittest.main()

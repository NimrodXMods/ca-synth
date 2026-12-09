import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import bench_routes as bench  # noqa: E402

OUT = """\
route: 4 net(s) in 0.04 s after 2 widening(s)
cells:   3 (CA_NAND2 3)
nets:    4 routed, 7 crossing(s)
canvas:  48x56 px -> out/x.png
"""


def rec(canvas, cross, wall=10.0, wire=100, wid=0, exit=0):
    return {"exit": exit, "wall_s": wall, "canvas_px": canvas, "crossings": cross, "wire_px": wire,
            "widenings": wid, "sha256": "x"}


class BenchTest(unittest.TestCase):
    def test_parse_build_output(self):
        self.assertEqual(bench.parse_build_output(OUT), {"canvas_px": 48 * 56, "crossings": 7, "widenings": 2})
        self.assertEqual(bench.parse_build_output("route: 1 net(s) in 0.1 s\n")["widenings"], 0)

    def test_cells_path_is_made_absolute(self):
        cmd = bench._build_cmd("lbl", "halfadder", None, "rel/cells")
        self.assertEqual(cmd[cmd.index("--cells") + 1], str(Path("rel/cells").resolve()))

    def test_report_totals(self):
        a = {"l1@1": rec(100, 5, 10), "l2@1": rec(200, 5, 10)}
        b = {"l1@1": rec(90, 6, 11), "l2@1": rec(190, 4, 13)}
        tot = bench.totals(a), bench.totals(b)
        self.assertEqual(tot[0]["canvas_px"], 300)
        self.assertEqual(tot[1]["crossings"], 10)
        text, regress = bench.report(a, b, "A", "B")
        self.assertIn("**Verdict**", text)
        self.assertIn("canvas", text)
        self.assertEqual(regress, ["l1"])  # more crossings; l2 improved on both
        self.assertIn("time: FAIL", text)  # l2 13 vs 10 is +30%

    def test_report_compares_level_medians_not_seed_pairs(self):
        # Seeds are not paired across tile sets (different placements), so a level regresses only when its
        # median over the seeds is worse; here every seed pair differs but the medians are equal.
        a = {"l@1": rec(100, 5), "l@2": rec(120, 9), "l@3": rec(110, 7)}
        b = {"l@1": rec(120, 9), "l@2": rec(100, 5), "l@3": rec(110, 7)}
        text, regress = bench.report(a, b, "A", "B")
        self.assertEqual(regress, [])
        self.assertIn("| l | 3 | 110 | 110 |", text)  # level, seeds, median canvas A, B
        b["l@3"] = rec(130, 7)
        self.assertEqual(bench.report(a, b, "A", "B")[1], ["l"])  # median canvas 110 -> 120


if __name__ == "__main__":
    unittest.main()

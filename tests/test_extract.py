import unittest

from casynth.checker.extract import extract
from casynth.common.bitmap import Bitmap

# ca-rules.md section 3 grids with the box top-left at (1, 1), '?' drawn black,
# and every socket pixel drawn as a one-pixel wire stub.
RIGHT = [
    "......",
    "......",
    "#.#...",
    "...#.#",
    "#.#...",
    "......",
]
LEFT = [
    "......",
    "......",
    "...#.#",
    "#.#...",
    "...#.#",
    "......",
]
UP = [
    "...#...",
    ".......",
    "...#...",
    "..#.#..",
    ".......",
    "..#.#..",
]
DOWN = [
    "..#.#..",
    ".......",
    "..#.#..",
    "...#...",
    ".......",
    "...#...",
]
# (grid, orient, A socket, B socket, output, core pixels)
CASES = [
    (RIGHT, "right", (0, 2), (0, 4), (5, 3), [(2, 2), (3, 3), (2, 4)]),
    (LEFT, "left", (5, 2), (5, 4), (0, 3), [(3, 2), (2, 3), (3, 4)]),
    (UP, "up", (2, 5), (4, 5), (3, 0), [(3, 2), (2, 3), (4, 3)]),
    (DOWN, "down", (2, 0), (4, 0), (3, 5), [(2, 2), (4, 2), (3, 3)]),
]


class ExtractTests(unittest.TestCase):
    def test_each_orientation_detected(self):
        for rows, orient, a, b, o, _core in CASES:
            with self.subTest(orient=orient):
                c = extract(Bitmap.from_rows(rows))
                self.assertEqual(len(c.nands), 1)
                n = c.nands[0]
                self.assertEqual((n.x, n.y, n.orient), (1, 1, orient))
                self.assertEqual(n.a, c.net_at(*a))
                self.assertEqual(n.b, c.net_at(*b))
                self.assertEqual(n.out, c.net_at(*o))
                self.assertEqual(len({n.a, n.b, n.out}), 3)
                self.assertNotIn(-1, (n.a, n.b, n.out))
                self.assertEqual(c.nnets, 3)

    def test_core_is_not_wire(self):
        for rows, orient, _a, _b, _o, core in CASES:
            with self.subTest(orient=orient):
                c = extract(Bitmap.from_rows(rows))
                for x, y in core:
                    self.assertEqual(c.net_at(x, y), -1)
                    self.assertEqual(c.h_net[y * c.w + x], -1)
                    self.assertEqual(c.v_net[y * c.w + x], -1)

    def test_input_bitmap_not_modified(self):
        bmp = Bitmap.from_rows(RIGHT)
        before = bytes(bmp.data)
        extract(bmp)
        self.assertEqual(bytes(bmp.data), before)

    def test_colour_class_is_wire(self):
        bmp = Bitmap.from_rows(RIGHT)
        for i, v in enumerate(bmp.data):
            if v:
                bmp.data[i] = 2
        c = extract(bmp)
        self.assertEqual([n.orient for n in c.nands], ["right"])

    def test_crossing(self):
        c = extract(Bitmap.from_rows([".#.", "###", ".#."]))
        centre = 1 * c.w + 1
        self.assertNotEqual(c.h_net[centre], c.v_net[centre])
        self.assertEqual(c.nnets, 2)

    def test_terminal_on_crossing_reads_vertical_net(self):
        # CA resolves sockets/pins through its painted wire map, where the
        # vertical segment through a 4-way pixel is painted last
        # (wire_graph.c gen_wire_map).
        c = extract(Bitmap.from_rows([".#.", "###", ".#."]))
        self.assertEqual(c.net_at(1, 1), c.v_net[1 * c.w + 1])
        self.assertEqual(c.net_at(1, 1), c.net_at(1, 0))
        self.assertNotEqual(c.net_at(1, 1), c.net_at(0, 1))

    def test_diagonal_does_not_connect(self):
        c = extract(Bitmap.from_rows(["#.", ".#"]))
        self.assertEqual(c.nnets, 2)

    def test_t_junction_connects(self):
        c = extract(Bitmap.from_rows(["###", ".#."]))
        self.assertEqual(c.nnets, 1)

    def test_same_net_four_way_splits(self):
        c = extract(Bitmap.from_rows(
            ["..#..", "..#..", "#####", "..#..", "..#.."]))
        left, right = c.net_at(0, 2), c.net_at(4, 2)
        top, bottom = c.net_at(2, 0), c.net_at(2, 4)
        self.assertEqual(left, right)
        self.assertEqual(top, bottom)
        self.assertNotEqual(left, top)
        self.assertEqual(c.nnets, 2)

    def test_socket_missing(self):
        rows = list(RIGHT)
        rows[2] = "." + rows[2][1:]
        c = extract(Bitmap.from_rows(rows))
        self.assertEqual(len(c.nands), 1)
        n = c.nands[0]
        self.assertEqual(n.a, -1)
        self.assertNotEqual(n.b, -1)
        self.assertNotEqual(n.out, -1)

    def test_socket_off_image_is_not_a_nand(self):
        # RIGHT box at (0, 0): sockets A and B would sit at x = -1.
        c = extract(Bitmap.from_rows(
            [".....", ".#...", "..#.#", ".#...", "....."]))
        self.assertEqual(c.nands, [])
        self.assertNotEqual(c.net_at(1, 1), -1)  # core is not erased
        self.assertEqual(c.nnets, 4)

    def test_pattern_cell_rules(self):
        # RIGHT box at (1, 1): cell (3, 0) of the box is don't-care, cell (0, 0)
        # must be black (it is not a neighbour of any core pixel).
        dont_care = [list(r) for r in RIGHT]
        dont_care[1][4] = "#"
        c = extract(Bitmap.from_rows(["".join(r) for r in dont_care]))
        self.assertEqual([n.orient for n in c.nands], ["right"])
        must_black = [list(r) for r in RIGHT]
        must_black[1][1] = "#"
        c = extract(Bitmap.from_rows(["".join(r) for r in must_black]))
        self.assertEqual(c.nands, [])

    def test_box_may_extend_off_image(self):
        # Pattern cells outside the image read as black; only the sockets
        # must be inside. RIGHT box at (1, -1): its row 0 is off-image.
        c = extract(Bitmap.from_rows(RIGHT[2:]))
        self.assertEqual([(n.x, n.y) for n in c.nands], [(1, -1)])

    def test_net_at_outside_image(self):
        c = extract(Bitmap.from_rows(["#"]))
        self.assertEqual(c.net_at(-1, 0), -1)
        self.assertEqual(c.net_at(0, 1), -1)
        self.assertEqual(c.net_at(0, 0), 0)


if __name__ == "__main__":
    unittest.main()

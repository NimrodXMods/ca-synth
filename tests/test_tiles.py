import itertools
import random
import tempfile
import unittest
from pathlib import Path

from casynth.cells.library import load_library, load_tile
from casynth.checker.extract import extract
from casynth.common.bitmap import Bitmap
from casynth.common.celltypes import CELL_TYPES
from casynth.common.tile import Tile, TileCopy, TilePin

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tiles"

BORDER = 4


def copy_subsets(tile: Tile):
    """Subsets (tuples) of `tile.copies` to test: all of them up to 2^10, else all-used, none-used,
    each single copy, every pair and a fixed-seed sample of 256 subsets."""
    copies = tile.copies
    n = len(copies)
    if n <= 10:
        for mask in range(1 << n):
            yield tuple(c for i, c in enumerate(copies) if mask >> i & 1)
        return
    rng = random.Random(0)
    yield copies
    yield ()
    for c in copies:
        yield (c,)
    yield from itertools.combinations(copies, 2)
    for _ in range(256):
        yield tuple(c for c in copies if rng.random() < 0.5)


def exit_pixels(tile: Tile, x: int, y: int) -> list[tuple[int, int]]:
    """The pixels just outside `tile` that the router paints when it leaves access point (x, y): one per
    edge the point is on, at most 3 (no lattice node reaches degree 4)."""
    out = []
    if x == 0:
        out.append((-1, y))
    if x == tile.w - 1:
        out.append((tile.w, y))
    if y == 0:
        out.append((x, -1))
    if y == tile.h - 1:
        out.append((x, tile.h))
    return out[:3]


def _wired(tile: Tile, used=(), exits: bool = False):
    """Draw `tile` (plus the stubs of `used` copies) with a black border, extract it like CA, and
    return (circuit, pin -> net). Fails if a used copy is not on its pin's net.

    exits=True also draws the exit pixels of the primaries and the used copies (every outward direction, as
    if routed); each pin's net is then its exit pixels' net, and all of them must be one net (a 4-way
    crossing at an access point must not cut it off)."""
    bmp = Bitmap(tile.w + 2 * BORDER, tile.h + 2 * BORDER)
    access = [(p.name, p.x, p.y) for p in tile.pins.values()] + [(c.pin, c.x, c.y) for c in used]
    px = set(tile.drawn(used))
    if exits:
        px |= {e for _, x, y in access for e in exit_pixels(tile, x, y)}
    for x, y in px:
        bmp.set(x + BORDER, y + BORDER, 1)
    c = extract(bmp.padded(8))
    pin_net = {name: c.net_at(p.x + BORDER, p.y + BORDER) for name, p in tile.pins.items()}
    if exits:
        pin_net = {name: c.net_at(*(v + BORDER for v in exit_pixels(tile, p.x, p.y)[0]))
                   for name, p in tile.pins.items()}
    for name, x, y in access:
        points = exit_pixels(tile, x, y) if exits else [(x, y)]
        for ex, ey in points:
            if c.net_at(ex + BORDER, ey + BORDER) != pin_net[name]:
                raise AssertionError(f"{tile.cell_type}: access point of {name} at ({x}, {y}) "
                                     f"{'(exit) ' if exits else ''}is on another net")
    return c, pin_net


def eval_tile(tile: Tile, inputs: dict[str, int], used=(), exits: bool = False) -> dict[str, int]:
    """Output pin values of `tile` with its input-pin nets held at `inputs` (see _wired for `exits`)."""
    return evaluate(tile, *_wired(tile, used, exits), inputs, exits)


def evaluate(tile: Tile, c, pin_net: dict[str, int], inputs: dict[str, int], exits: bool = False) -> dict[str, int]:
    """Output pin values of the extracted `tile` (circuit `c`, pin -> net) with its input-pin nets held at `inputs`.

    Strict: fails on unwired pins or sockets, shorted or driven input pins, multiple drivers,
    internal crossings (exits=True skips the whole-tile crossing check; functional checks still catch a harmful
    crossing), and outputs that never settle
    to 0/1. A net with no driver reads 0.
    """
    ct = CELL_TYPES[tile.cell_type]
    if not exits and c.h_net != c.v_net:
        raise AssertionError(f"{tile.cell_type}: tile contains a 4-way crossing")
    for name, net in pin_net.items():
        if net == -1:
            raise AssertionError(f"{tile.cell_type}: pin {name} is not on a wire")
    in_nets = [pin_net[p] for p in ct.inputs]
    if len(set(in_nets)) != len(in_nets):
        raise AssertionError(f"{tile.cell_type}: input pins are shorted")
    drivers: dict[int, int] = {}
    for n in c.nands:
        if -1 in (n.a, n.b, n.out):
            raise AssertionError(f"{tile.cell_type}: NAND at ({n.x}, {n.y}) has an unwired socket")
        drivers[n.out] = drivers.get(n.out, 0) + 1
    if any(d > 1 for d in drivers.values()):
        raise AssertionError(f"{tile.cell_type}: net with several drivers")
    if any(net in drivers for net in in_nets):
        raise AssertionError(f"{tile.cell_type}: input pin net driven inside the tile")

    val: dict[int, int] = {net: 0 for net in range(c.nnets) if net not in drivers}
    for p in ct.inputs:
        val[pin_net[p]] = inputs[p]
    pending = list(c.nands)
    while pending:
        ready = [n for n in pending if n.a in val and n.b in val]
        if not ready:
            raise AssertionError(f"{tile.cell_type}: combinational loop")
        for n in ready:
            val[n.out] = 1 - (val[n.a] & val[n.b])
        pending = [n for n in pending if n not in ready]
    return {p: val[pin_net[p]] for p in ct.outputs}


def check_tile_copies(tile: Tile) -> int:
    """Every copy subset (copy_subsets) x every orientation x exits off/on: NAND count, one net per pin and
    different nets for different pins, and (combinational cells) the truth table. Returns the cases checked;
    raises AssertionError naming the first failing case."""
    ct = CELL_TYPES[tile.cell_type]
    cases = 0
    for o in range(8):
        ot = tile.oriented(o)
        ot.validate()
        for used in copy_subsets(ot):
            for exits in (False, True):
                where = f"{tile.cell_type} o={o} exits={exits} used={sorted((c.pin, c.x, c.y) for c in used)}"
                try:
                    c, pin_net = _wired(ot, used, exits)
                    if len(c.nands) != ct.nands:
                        raise AssertionError(f"{len(c.nands)} NANDs, expected {ct.nands}")
                    if len(set(pin_net.values())) != len(pin_net):
                        raise AssertionError(f"pins share a net: {pin_net}")
                    if not ct.sequential:
                        for bits in itertools.product((0, 1), repeat=len(ct.inputs)):
                            v = dict(zip(ct.inputs, bits))
                            got = evaluate(ot, c, pin_net, v, exits)
                            if got != ct.func(v):
                                raise AssertionError(f"inputs {v}: got {got}, expected {ct.func(v)}")
                except AssertionError as e:
                    raise AssertionError(f"{where}: {e}") from None
                cases += 1
    return cases


class TileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = load_library()

    def test_nand2_tile_validates(self):
        t = self.lib["CA_NAND2"]
        t.validate()
        self.assertEqual((t.w, t.h), (9, 5))
        self.assertEqual(t.pins["A"], TilePin("A", 2, 0, False))
        self.assertEqual(t.pins["B"], TilePin("B", 2, 4, False))
        self.assertEqual(t.pins["Y"], TilePin("Y", 8, 2, True))

    def test_inv_is_the_spec_example(self):
        # cells/CA_INV.tile is the spec's worked 7x5 inverter (the fixture)
        self.assertEqual(self.lib["CA_INV"], load_tile(FIXTURES / "CA_INV.tile"))

    def test_library_copies_every_subset_every_orientation(self):
        # every library tile: every copy subset (copy_subsets: sampled above 10 copies, i.e. XOR2 (13), XNOR2 (13) and
        # MUX2 (12): all, none, singles, every pair, 256 random) x 8 orientations, with and without exit pixels at the
        # access points
        for name, t in sorted(self.lib.items()):
            with self.subTest(cell=name):
                check_tile_copies(t)

    def test_all_tiles_validate(self):
        self.assertEqual(set(self.lib), set(CELL_TYPES))
        for name, t in self.lib.items():
            for o in range(8):
                with self.subTest(cell=name, o=o):
                    self.assertEqual(t.cell_type, name)
                    t.oriented(o).validate()

    def test_validate_rejects_bad_tiles(self):
        good = self.lib["CA_INV"]  # 7x5: A (0,2), Y (6,2)
        pins, wire = good.pins, good.wire
        bad = {
            "even width": Tile("CA_INV", 8, 5, wire, pins),
            "pin not on boundary": Tile("CA_INV", 7, 5, wire | {(2, 2)},
                                        {**pins, "A": TilePin("A", 2, 2, False)}),
            "pin at odd coordinate": Tile("CA_INV", 7, 5, wire - {(0, 2)} | {(0, 3)},
                                          {**pins, "A": TilePin("A", 0, 3, False)}),
            "boundary wire not a pin": Tile("CA_INV", 7, 5, wire | {(2, 4)}, pins),
            "missing pin": Tile("CA_INV", 7, 5, wire, {"Y": pins["Y"]}),
            "wrong direction": Tile("CA_INV", 7, 5, wire, {**pins, "Y": TilePin("Y", 6, 2, False)}),
        }
        msgs = {"even width": "odd", "pin not on boundary": "boundary", "pin at odd coordinate": "even",
                "boundary wire not a pin": "not a pin", "missing pin": "pins", "wrong direction": "direction"}
        good.validate()
        for why, t in bad.items():
            with self.subTest(why):
                with self.assertRaisesRegex(ValueError, msgs[why]):
                    t.validate()

    def test_tile_function_all_orientations(self):
        for name, t in self.lib.items():
            ct = CELL_TYPES[name]
            if ct.sequential:
                continue  # NAND feedback loops: judged in the game (tests/test_ca_cells_e2e.py)
            for o in range(8):
                ot = t.oriented(o)
                c, _ = _wired(ot)
                with self.subTest(cell=name, o=o):
                    self.assertEqual(len(c.nands), ct.nands)
                for bits in itertools.product((0, 1), repeat=len(ct.inputs)):
                    v = dict(zip(ct.inputs, bits))
                    with self.subTest(cell=name, o=o, inputs=v):
                        self.assertEqual(eval_tile(ot, v), ct.func(v))

    def test_seq_tiles_valid(self):
        expected = {"CA_DFF": (("D", "C"), ("Q",)), "CA_DLATCH": (("D", "E"), ("Q",)),
                    "CA_RSLATCH": (("S", "R"), ("Q",))}
        for name, (ins, outs) in expected.items():
            with self.subTest(cell=name):
                ct = CELL_TYPES[name]
                self.assertTrue(ct.sequential)
                self.assertEqual((ct.inputs, ct.outputs), (ins, outs))
                with self.assertRaisesRegex(ValueError, "sequential cell"):
                    ct.func({p: 0 for p in ins})
                t = self.lib[name]
                self.assertEqual(set(t.pins), set(ins) | set(outs))
                for p in ins:
                    self.assertEqual(t.pins[p].x, 0)  # inputs on the west edge
                for p in outs:
                    self.assertEqual(t.pins[p].x, t.w - 1)  # output on the east edge
                for o in range(8):
                    ot = t.oriented(o)
                    ot.validate()
                    c, pin_net = _wired(ot)
                    self.assertEqual(len(c.nands), ct.nands)
                    self.assertNotIn(-1, pin_net.values())
                    self.assertEqual(len(set(pin_net.values())), len(pin_net))  # no shorted pins
        self.assertFalse(CELL_TYPES["CA_NAND2"].sequential)

    def test_nand_count_matches(self):
        for name, ct in CELL_TYPES.items():
            with self.subTest(cell=name):
                self.assertIn(name, sorted(self.lib))
                c, _ = _wired(self.lib[name])
                self.assertEqual(len(c.nands), ct.nands)

    def test_oriented_pins_stay_even(self):
        for name, t in self.lib.items():
            for o in range(8):
                for p in t.oriented(o).pins.values():
                    with self.subTest(cell=name, o=o, pin=p.name):
                        self.assertEqual((p.x % 2, p.y % 2), (0, 0))


def _tile_text(*rows: str, header: bool = True) -> str:
    head = ["# cell: CA_INV", "# pins: A=in Y=out"] if header else []
    return "\n".join(head + list(rows)) + "\n"


INV_ROWS = ("a.....y", "a#.#..y", "A#..#.Y", "a#.#..y", "a.....y")


class PinCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv = load_tile(FIXTURES / "CA_INV.tile")

    def _load(self, text: str) -> Tile:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "T.tile"
            path.write_text(text, encoding="utf-8")
            return load_tile(path)

    def test_loads_copies(self):
        t = self.inv
        self.assertEqual({(c.pin, c.x, c.y) for c in t.copies},
                         {("A", 0, 0), ("A", 0, 4), ("Y", 6, 0), ("Y", 6, 4)})
        by_xy = {(c.x, c.y): c for c in t.copies}
        self.assertEqual(by_xy[(0, 0)].stub, frozenset({(0, 0), (0, 1)}))
        self.assertEqual(by_xy[(0, 4)].stub, frozenset({(0, 4), (0, 3)}))
        self.assertEqual(t.wire, frozenset({(0, 2), (1, 1), (1, 2), (1, 3), (3, 1), (4, 2), (3, 3), (6, 2)}))
        self.assertEqual(t.drawn(()), t.wire)
        self.assertEqual(t.drawn((by_xy[(0, 0)],)), t.wire | {(0, 0), (0, 1)})

    def test_comment_lines_ignored(self):
        text = _tile_text("# a note", *INV_ROWS)
        self.assertEqual(len(self._load(text).copies), 4)

    def test_copies_every_subset_every_orientation(self):
        ct = CELL_TYPES["CA_INV"]
        for o in range(8):
            ot = self.inv.oriented(o)
            ot.validate()
            self.assertEqual(len(ot.copies), 4)
            for used in copy_subsets(ot):
                with self.subTest(o=o, used=sorted((c.pin, c.x, c.y) for c in used)):
                    c, pin_net = _wired(ot, used)
                    self.assertEqual(len(c.nands), ct.nands)
                    self.assertNotEqual(pin_net["A"], pin_net["Y"])
                    for bit in (0, 1):
                        self.assertEqual(eval_tile(ot, {"A": bit}, used), ct.func({"A": bit}))

    def test_exit_crossing_that_cuts_copies_off_is_caught(self):
        # Y copies with stubs straight above/below the primary Y, which the NAND output feeds from the west: once
        # routed, Y has wire on all four sides and becomes a crossing, so the copies lose the driver
        rows = ("aaA.....y", ".a#.#...y", "aa...#.#Y", "..#.#...y", "bbB.....y")
        t = self._load("\n".join(("# cell: CA_NAND2", "# pins: A=in B=in Y=out") + rows) + "\n")
        with self.assertRaisesRegex(AssertionError, r"exits=True .*\(exit\) is on another net"):
            check_tile_copies(t)

    def test_ambiguous_stub_rejected(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self._load(_tile_text("aa....y", *INV_ROWS[1:]))

    def test_unconnected_copy_rejected(self):
        with self.assertRaisesRegex(ValueError, "not connected"):
            self._load(_tile_text("a.....y", ".#.#..y", *INV_ROWS[2:]))

    def test_orphan_stub_pixel_rejected(self):
        # (5,4) is an 'a' pixel in no copy's stub (a typo or a leftover)
        with self.assertRaisesRegex(ValueError, "in no copy's stub"):
            self._load(_tile_text(*INV_ROWS[:4], "a....ay"))
        # an interior lowercase pixel of a pin that has no copies at all
        with self.assertRaisesRegex(ValueError, "in no copy's stub"):
            self._load(_tile_text(".......", ".#.#...", "A#..#.Y", ".#.#y..", "......."))

    def test_copy_at_odd_coordinate_rejected(self):
        t = self.inv
        bad = Tile("CA_INV", t.w, t.h, t.wire, t.pins,
                   t.copies + (TileCopy("A", 0, 1, frozenset({(0, 1)})),))
        with self.assertRaises(ValueError):
            bad.validate()

    def test_stub_edge_rules(self):
        t = self.inv
        # a stub pixel on the edge at an odd coordinate is fine (the inverter has them);
        # always-drawn wire there is not
        bad = Tile("CA_INV", t.w, t.h, t.wire | {(0, 1)}, t.pins, t.copies)
        with self.assertRaises(ValueError):
            bad.validate()

    def test_oriented_copies_and_stubs_transform(self):
        ot = self.inv.oriented(1)  # one clockwise rotation: (x, y) -> (h-1-y, x)
        self.assertEqual((ot.w, ot.h), (5, 7))
        by_xy = {(c.pin, c.x, c.y): c for c in ot.copies}
        self.assertEqual(by_xy[("A", 4, 0)].stub, frozenset({(4, 0), (3, 0)}))


if __name__ == "__main__":
    unittest.main()

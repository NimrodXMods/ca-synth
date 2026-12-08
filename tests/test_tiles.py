import itertools
import unittest

from casynth.cells.library import load_library
from casynth.checker.extract import extract
from casynth.common.bitmap import Bitmap
from casynth.common.celltypes import CELL_TYPES
from casynth.common.tile import Tile, TilePin

BORDER = 4


def _wired(tile: Tile):
    """Draw `tile` with a black border, extract it like CA, and return (circuit, pin -> net)."""
    bmp = Bitmap(tile.w + 2 * BORDER, tile.h + 2 * BORDER)
    for x, y in tile.wire:
        bmp.set(x + BORDER, y + BORDER, 1)
    c = extract(bmp.padded(8))
    pin_net = {name: c.net_at(p.x + BORDER, p.y + BORDER) for name, p in tile.pins.items()}
    return c, pin_net


def eval_tile(tile: Tile, inputs: dict[str, int]) -> dict[str, int]:
    """Output pin values of `tile` with its input-pin nets held at `inputs`.

    Strict: fails on unwired pins or sockets, shorted or driven input pins, multiple drivers,
    internal crossings, and outputs that never settle to 0/1. A net with no driver reads 0.
    """
    ct = CELL_TYPES[tile.cell_type]
    c, pin_net = _wired(tile)
    if c.h_net != c.v_net:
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


class TileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = load_library()

    def test_nand2_tile_validates(self):
        t = self.lib["CA_NAND2"]
        t.validate()
        self.assertEqual((t.w, t.h), (9, 7))
        self.assertEqual(t.pins["A"], TilePin("A", 0, 2, False))
        self.assertEqual(t.pins["B"], TilePin("B", 0, 4, False))
        self.assertEqual(t.pins["Y"], TilePin("Y", 8, 2, True))

    def test_all_tiles_validate(self):
        self.assertEqual(set(self.lib), set(CELL_TYPES))
        for name, t in self.lib.items():
            for o in range(8):
                with self.subTest(cell=name, o=o):
                    self.assertEqual(t.cell_type, name)
                    t.oriented(o).validate()

    def test_validate_rejects_bad_tiles(self):
        good = self.lib["CA_INV"]
        pins = good.pins
        bad = {
            "even width": Tile("CA_INV", 10, 7, good.wire, pins),
            "pin not on boundary": Tile("CA_INV", 9, 7, good.wire,
                                        {**pins, "A": TilePin("A", 2, 2, False)}),
            "pin at odd coordinate": Tile("CA_INV", 9, 7, good.wire - {(0, 2)} | {(0, 3)},
                                          {**pins, "A": TilePin("A", 0, 3, False)}),
            "boundary wire not a pin": Tile("CA_INV", 9, 7, good.wire | {(0, 6)}, pins),
            "missing pin": Tile("CA_INV", 9, 7, good.wire, {"Y": pins["Y"]}),
            "wrong direction": Tile("CA_INV", 9, 7, good.wire,
                                    {**pins, "Y": TilePin("Y", 8, 2, False)}),
        }
        for why, t in bad.items():
            with self.subTest(why):
                with self.assertRaises(ValueError):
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


if __name__ == "__main__":
    unittest.main()

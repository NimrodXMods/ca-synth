"""Regression: Circuit Artist's own campaign solutions must pass the checker."""

import os
import unittest

from PIL import Image

from casynth.checker.check import check
from casynth.common.bitmap import Bitmap
from casynth.portspec import load_level

CA_REPO = os.environ.get(
    "CASYNTH_CA_REPO",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "circuit-artist"))
SOLUTIONS = os.path.join(CA_REPO, "campaign_solutions")
KERNELS = os.path.join(CA_REPO, "assets", "default_mod", "levels", "kernels")
HAVE = os.path.isdir(SOLUTIONS) and os.path.isdir(KERNELS)
LAYER_MAGIC = (7, 11, 17)  # img.c:14-16; stored as 255 - m in the alpha of pixels 0..2


def layer_count(path):
    """Number of CA layers encoded in a PNG (img.c image_decode_layers_const)."""
    img = Image.open(path).convert("RGBA")
    if img.width * img.height <= 4:
        return 1
    alpha = [255 - img.getpixel((i, 0))[3] for i in range(5)]
    return alpha[4] if tuple(alpha[:3]) == LAYER_MAGIC else 1


LEVELS = [
    ("05_aplusb", "halfadder"),
    ("05_aplusb", "fulladder"),
    ("05_aplusb", "adder4bit"),
    ("02_sevseg1", "decoder1"),
    ("02_sevseg1", "decoder2"),
    ("02_sevseg1", "decoder_2bit"),
    ("02_sevseg1", "sevenseg"),
    ("06_shifter", "shift1"),
    ("06_shifter", "shift2"),
    ("06_shifter", "barrel1"),
]
# CA's own solution for these is a multi-layer image (pixel layers + vias); v1 reads one layer.
MULTI_LAYER = {"decoder_2bit"}


@unittest.skipUnless(HAVE, "CA repo not available (set CASYNTH_CA_REPO)")
class ReferenceSolutionTests(unittest.TestCase):
    def test_reference_solutions_pass(self):
        for group, level in LEVELS:
            with self.subTest(level=level):
                png = os.path.join(SOLUTIONS, group, level + ".png")
                if level in MULTI_LAYER:
                    self.assertGreater(layer_count(png), 1)
                    self.skipTest("%s: multi-layer CA image, outside v1" % level)
                self.assertEqual(layer_count(png), 1)
                spec = load_level(os.path.join(KERNELS, level + ".lua"))
                self.assertTrue(spec.cases)
                bmp = Bitmap.from_png(png)
                r = check(bmp, spec)
                self.assertTrue(r.ok, (r.issues, r.failures[:5]))
                self.assertEqual([i for i in r.issues if i.level == "error"], [])


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest

from PIL import Image

from casynth.common.bitmap import Bitmap


class TestBitmap(unittest.TestCase):
    def test_from_png_gray_threshold(self):
        pixels = [(0, 0, 0, 255), (0, 0, 1, 255), (0, 0, 3, 255),
                  (0, 0, 9, 255), (255, 0, 0, 0)]
        img = Image.new("RGBA", (5, 1))
        for i, p in enumerate(pixels):
            img.putpixel((i, 0), p)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.png")
            img.save(path)
            bm = Bitmap.from_png(path)
        self.assertEqual([bm.get(i, 0) != 0 for i in range(5)],
                         [False, False, False, True, True])

    def test_save_png_is_rgba_alpha_255(self):
        bm = Bitmap(4, 3)
        bm.set(1, 1, 2)
        bm.set(2, 0, 3)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.png")
            bm.save_png(path)
            with Image.open(path) as img:
                img.load()
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.getchannel("A").getextrema(), (255, 255))
            self.assertEqual([bool(v) for v in Bitmap.from_png(path).data], [bool(v) for v in bm.data])

    def test_padded(self):
        bm = Bitmap(10, 3)
        bm.set(9, 2)
        bm.set(0, 0)
        p = bm.padded()
        self.assertEqual((p.w, p.h), (16, 8))
        self.assertEqual(p.get(9, 2), 1)
        self.assertEqual(p.get(0, 0), 1)
        self.assertEqual(p.get(10, 2), 0)

    def test_get_outside_and_from_rows(self):
        bm = Bitmap.from_rows(["#.", " #"])
        self.assertEqual([bm.get(0, 0), bm.get(1, 0), bm.get(0, 1), bm.get(1, 1)], [1, 0, 0, 1])
        self.assertEqual(bm.get(-1, 0), 0)
        self.assertEqual(bm.get(5, 5), 0)

    def test_save_png_roundtrip(self):
        bm = Bitmap.from_rows(["#.#"])
        bm.set(1, 0, 3)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.png")
            bm.save_png(path)
            img = Image.open(path).convert("RGB")
            self.assertEqual(img.getpixel((0, 0)), (200, 200, 200))
            self.assertEqual(img.getpixel((1, 0)), (40, 140, 255))
            back = Bitmap.from_png(path)
        self.assertEqual([back.get(i, 0) != 0 for i in range(3)], [True, True, True])


if __name__ == "__main__":
    unittest.main()

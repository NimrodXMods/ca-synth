import unittest

from casynth.common.geometry import transform, transformed_size


class TestGeometry(unittest.TestCase):
    def test_transform_identity(self):
        self.assertEqual(transform(1, 2, 5, 7, 0), (1, 2))

    def test_rotate_once(self):
        self.assertEqual(transform(0, 2, 9, 7, 1), (4, 0))
        self.assertEqual(transformed_size(9, 7, 1), (7, 9))

    def test_eight_orientations_distinct(self):
        images = {transform(0, 1, 3, 5, o) for o in range(8)}
        self.assertEqual(len(images), 8)

    def test_odd_box_keeps_even_parity(self):
        w, h = 9, 7
        for o in range(8):
            for x in range(0, w, 2):
                for y in range(0, h, 2):
                    tx, ty = transform(x, y, w, h, o)
                    self.assertEqual((tx % 2, ty % 2), (0, 0))


if __name__ == "__main__":
    unittest.main()

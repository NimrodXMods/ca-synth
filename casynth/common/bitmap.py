"""Pixel bitmap: 0 = black, 1..255 = wire colour class."""

from PIL import Image

PALETTE = {
    1: (200, 200, 200),  # generic
    2: (255, 170, 40),   # cell wire
    3: (40, 140, 255),   # routed wire
    4: (120, 220, 120),  # level pin
}


class Bitmap:
    def __init__(self, w: int, h: int):
        self.w = w
        self.h = h
        self.data = bytearray(w * h)

    def get(self, x: int, y: int) -> int:
        if 0 <= x < self.w and 0 <= y < self.h:
            return self.data[y * self.w + x]
        return 0

    def set(self, x: int, y: int, v: int = 1) -> None:
        self.data[y * self.w + x] = v

    @classmethod
    def from_rows(cls, rows: list[str]) -> "Bitmap":
        bm = cls(max((len(r) for r in rows), default=0), len(rows))
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                if ch not in ". ":
                    bm.set(x, y, 1)
        return bm

    @classmethod
    def from_png(cls, path) -> "Bitmap":
        img = Image.open(path).convert("RGB")
        bm = cls(img.width, img.height)
        for y in range(img.height):
            for x in range(img.width):
                r, g, b = img.getpixel((x, y))
                if int(0.299 * r + 0.587 * g + 0.114 * b) > 0:
                    bm.set(x, y, 1)
        return bm

    def save_png(self, path) -> None:
        img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 255))  # RGBA: CA misreads RGB PNGs (BUGS.md)
        for y in range(self.h):
            for x in range(self.w):
                v = self.data[y * self.w + x]
                if v:
                    img.putpixel((x, y), PALETTE.get(v, PALETTE[1]) + (255,))
        img.save(path, format="PNG")

    def padded(self, mult: int = 8) -> "Bitmap":
        nw = -(-self.w // mult) * mult
        nh = -(-self.h // mult) * mult
        out = Bitmap(nw, nh)
        for y in range(self.h):
            out.data[y * nw:y * nw + self.w] = self.data[y * self.w:(y + 1) * self.w]
        return out

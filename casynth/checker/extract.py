"""Turn a single-layer CA image into NAND gates and nets, exactly as CA does.

Sources (circuit-artist/src):
- NAND detection: nand_detection.c `pd_list`, `find_nands`, `remove_nand_pixels`.
- Connectivity: pixel_graph.c `build_graph_from_code` (H/V node per pixel, joined at L/T only).
- Terminal lookup: wire_graph.c `gen_wire_map` + `wire_graph_init` (sockets and pins read a
  painted wire map; at a 4-way pixel the vertical segment is painted last).
"""

from dataclasses import dataclass

from casynth.common.bitmap import Bitmap


@dataclass(frozen=True)
class _Pattern:
    orient: str
    ox: int  # candidate offset inside the box
    oy: int
    pw: int
    ph: int
    a: tuple[int, int]  # sockets relative to box top-left (w1, w2, w3 in CA)
    b: tuple[int, int]
    out: tuple[int, int]
    data: tuple[int, ...]  # 0 black, 1 wire, -1 don't care; row-major pw x ph


# nand_detection.c pd_list, same order (Right, Left, Up, Down).
_PATTERNS = (
    _Pattern("right", 1, 1, 4, 5, (-1, 1), (-1, 3), (4, 2), (
        0, 0, 0, -1,
        0, 1, 0, 0,
        0, 0, 1, 0,
        0, 1, 0, 0,
        0, 0, 0, -1,
    )),
    _Pattern("left", 2, 1, 4, 5, (4, 1), (4, 3), (-1, 2), (
        -1, 0, 0, 0,
        0, 0, 1, 0,
        0, 1, 0, 0,
        0, 0, 1, 0,
        -1, 0, 0, 0,
    )),
    _Pattern("up", 2, 1, 5, 4, (1, 4), (3, 4), (2, -1), (
        -1, 0, 0, 0, -1,
        0, 0, 1, 0, 0,
        0, 1, 0, 1, 0,
        0, 0, 0, 0, 0,
    )),
    _Pattern("down", 1, 1, 5, 4, (1, -1), (3, -1), (2, 4), (
        0, 0, 0, 0, 0,
        0, 1, 0, 1, 0,
        0, 0, 1, 0, 0,
        -1, 0, 0, 0, -1,
    )),
)


@dataclass
class Nand:
    x: int  # box top-left (may lie outside the image; only sockets must be inside)
    y: int
    orient: str
    a: int  # net ids; -1 if the socket pixel is not wire
    b: int
    out: int


@dataclass
class Circuit:
    nnets: int
    nands: list[Nand]
    h_net: list[int]  # per pixel, row-major; -1 for black or NAND core
    v_net: list[int]  # equal to h_net except at 4-way crossings
    w: int
    h: int

    def net_at(self, x: int, y: int) -> int:
        """Net a socket, driver or pin at (x, y) belongs to in CA; -1 if none.

        Equal to both halves except at a 4-way crossing, where CA's wire-map lookup
        (wire_graph.c gen_wire_map) yields the vertical segment's net.
        """
        if not (0 <= x < self.w and 0 <= y < self.h):
            return -1
        return self.v_net[y * self.w + x]


_BY_ORIENT = {pd.orient: pd for pd in _PATTERNS}


def socket_positions(n: Nand) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Pixel positions of the A, B and output sockets of `n`."""
    pd = _BY_ORIENT[n.orient]
    return tuple((n.x + sx, n.y + sy) for sx, sy in (pd.a, pd.b, pd.out))


def _find_nands(w: int, h: int, img: bytearray) -> list[tuple[_Pattern, int, int]]:
    """find_nands: all matches on the unmodified image, pattern-major, candidates raster."""

    def px(x: int, y: int) -> int:
        return img[y * w + x] if 0 <= x < w and 0 <= y < h else 0

    cand = [(x, y) for y in range(h) for x in range(w)
            if img[y * w + x] and not (px(x, y - 1) or px(x + 1, y)
                                       or px(x, y + 1) or px(x - 1, y))]
    found = []
    for pd in _PATTERNS:
        for cx, cy in cand:
            x, y = cx - pd.ox, cy - pd.oy
            if any(p != -1 and px(x + i % pd.pw, y + i // pd.pw) != p
                   for i, p in enumerate(pd.data)):
                continue
            if all(0 <= x + sx < w and 0 <= y + sy < h for sx, sy in (pd.a, pd.b, pd.out)):
                found.append((pd, x, y))
    return found


def extract(bmp: Bitmap) -> Circuit:
    w, h = bmp.w, bmp.h
    img = bytearray(1 if v else 0 for v in bmp.data)
    found = _find_nands(w, h, img)
    # remove_nand_pixels: erase the core (the pattern's 1-cells) after all matching.
    for pd, x, y in found:
        for i, p in enumerate(pd.data):
            if p == 1:
                img[(y + i // pd.pw) * w + x + i % pd.pw] = 0

    def wire(x: int, y: int) -> bool:
        return 0 <= x < w and 0 <= y < h and img[y * w + x] == 1

    # Union-find over 2 nodes per pixel: H = 2*idx, V = 2*idx + 1.
    parent = list(range(2 * w * h))

    def find(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    def union(p: int, q: int) -> None:
        parent[find(p)] = find(q)

    for y in range(h):
        for x in range(w):
            if not wire(x, y):
                continue
            idx = y * w + x
            if wire(x + 1, y):
                union(2 * idx, 2 * (idx + 1))
            if wire(x, y + 1):
                union(2 * idx + 1, 2 * (idx + w) + 1)
            crossing = wire(x - 1, y) and wire(x + 1, y) and wire(x, y - 1) and wire(x, y + 1)
            if not crossing:
                union(2 * idx, 2 * idx + 1)

    ids: dict[int, int] = {}
    h_net = [-1] * (w * h)
    v_net = [-1] * (w * h)
    for idx in range(w * h):
        if img[idx]:
            h_net[idx] = ids.setdefault(find(2 * idx), len(ids))
            v_net[idx] = ids.setdefault(find(2 * idx + 1), len(ids))

    c = Circuit(len(ids), [], h_net, v_net, w, h)
    for pd, x, y in found:
        a, b, o = ((x + sx, y + sy) for sx, sy in (pd.a, pd.b, pd.out))
        c.nands.append(Nand(x, y, pd.orient, c.net_at(*a), c.net_at(*b), c.net_at(*o)))
    return c

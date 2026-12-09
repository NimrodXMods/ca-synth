"""Read tile source files (`cells/*.tile`) into validated Tiles.

Format: header lines `# cell: CA_NAND2` and `# pins: A=in B=in Y=out`, then grid rows of equal
length: `.` black, `#` wire, a pin's capital letter = the wire pixel that is that pin (its primary access
point). Lines starting with `# ` (hash, space) are headers or comments; other `# ...` lines are ignored.

Pin copies: a lowercase pin letter at an even coordinate on the tile edge is a copy of that pin, drawn
only when the routing uses it; any other lowercase pin letter is a stub pixel. A copy's stub is the
smallest set of that letter's lowercase pixels (copy included) that 4-connects the copy to the pin's
always-drawn wire; no such set, or two different ones, is a ValueError, and so is a lowercase pixel that
is in no copy's stub.
"""

from collections import deque
from pathlib import Path

from casynth.common.tile import Tile, TileCopy, TilePin

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "cells"
_DIRECTIONS = {"in": False, "out": True}


def load_tile(path) -> Tile:
    path = Path(path)
    cell = None
    pin_dirs: dict[str, bool] = {}
    rows: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# ") and not line.startswith(("# cell:", "# pins:")):
            continue  # comment
        if line.startswith("# cell:"):
            cell = line[len("# cell:"):].strip()
        elif line.startswith("# pins:"):
            for item in line[len("# pins:"):].split():
                name, _, d = item.partition("=")
                if (d not in _DIRECTIONS or len(name) != 1 or name in ".#" or not name.isupper()
                        or name in pin_dirs):
                    raise ValueError(f"{path}: bad pin declaration {item!r}")
                pin_dirs[name] = _DIRECTIONS[d]
        else:
            rows.append(line)
    if cell is None:
        raise ValueError(f"{path}: missing '# cell:' header")
    if not rows or any(len(r) != len(rows[0]) for r in rows):
        raise ValueError(f"{path}: grid rows missing or of unequal length")

    wire = set()
    pins: dict[str, TilePin] = {}
    lower: dict[str, set] = {}  # pin letter -> its lowercase pixels
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            if ch.islower() and ch.upper() in pin_dirs:
                lower.setdefault(ch.upper(), set()).add((x, y))
                continue
            if ch != "#":
                if ch not in pin_dirs:
                    raise ValueError(f"{path}: unknown character {ch!r} at ({x}, {y})")
                if ch in pins:
                    raise ValueError(f"{path}: pin {ch} drawn more than once")
                pins[ch] = TilePin(ch, x, y, pin_dirs[ch])
            wire.add((x, y))
    missing = set(pin_dirs) - set(pins)
    if missing:
        raise ValueError(f"{path}: declared pins not drawn: {sorted(missing)}")

    w, h = len(rows[0]), len(rows)
    copies = []
    for name, px in sorted(lower.items()):
        for x, y in sorted(px):
            if (x in (0, w - 1) or y in (0, h - 1)) and not (x % 2 or y % 2):
                copies.append(_copy(path, name, (x, y), px, pins[name], wire))
        orphans = px - {p for c in copies if c.pin == name for p in c.stub}
        if orphans:
            raise ValueError(f"{path}: {name.lower()!r} pixel {min(orphans)} is in no copy's stub")
    tile = Tile(cell, w, h, frozenset(wire), pins, tuple(copies))
    tile.validate()
    return tile


def _copy(path, name: str, at: tuple, lowercase: set, pin: TilePin, wire: set) -> TileCopy:
    """The copy of pin `name` at `at` with its stub: the smallest set of `lowercase` pixels that
    4-connects `at` to the always-drawn wire of the pin's net (ValueError if none or ambiguous)."""
    # the pin's always-drawn net: the wire component holding its primary pixel
    net = {(pin.x, pin.y)}
    todo = [(pin.x, pin.y)]
    while todo:
        x, y = todo.pop()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n in wire and n not in net:
                net.add(n)
                todo.append(n)

    def touches(p) -> bool:
        x, y = p
        return any(n in net for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))

    # BFS over the letter's lowercase pixels; count shortest paths' pixel sets
    dist = {at: 0}
    order = deque([at])
    while order:
        p = order.popleft()
        for n in ((p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)):
            if n in lowercase and n not in dist:
                dist[n] = dist[p] + 1
                order.append(n)
    goals = [p for p in dist if touches(p)]
    where = f"{path}: copy of {name} at {at}"
    if not goals:
        raise ValueError(f"{where} is not connected to the pin's wire")
    best = min(dist[g] for g in goals)
    stubs = set()
    for g in (g for g in goals if dist[g] == best):
        stubs |= _shortest_paths(dist, g, at)
    if len(stubs) > 1:
        raise ValueError(f"{where} has an ambiguous stub ({len(stubs)} different smallest sets)")
    return TileCopy(name, at[0], at[1], next(iter(stubs)))


def _shortest_paths(dist: dict, goal: tuple, start: tuple) -> set:
    """Pixel sets (frozensets) of every shortest path start..goal in the BFS distance map `dist`."""
    if goal == start:
        return {frozenset({start})}
    out = set()
    x, y = goal
    for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
        if dist.get(n) == dist[goal] - 1:
            out |= {s | {goal} for s in _shortest_paths(dist, n, start)}
    return out


def load_library(dir: Path | None = None) -> dict[str, Tile]:
    """All tiles in `dir` (default `<repo>/cells`), keyed by cell type."""
    lib: dict[str, Tile] = {}
    for path in sorted(Path(dir or DEFAULT_DIR).glob("*.tile")):
        tile = load_tile(path)
        if tile.cell_type in lib:
            raise ValueError(f"{path}: second tile for {tile.cell_type}")
        lib[tile.cell_type] = tile
    return lib

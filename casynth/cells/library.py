"""Read tile source files (`cells/*.tile`) into validated Tiles.

Format: header lines `# cell: CA_NAND2` and `# pins: A=in B=in Y=out`, then grid rows of equal
length: `.` black, `#` wire, a pin's letter = the wire pixel that is that pin.
"""

from pathlib import Path

from casynth.common.tile import Tile, TilePin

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
        if line.startswith("# cell:"):
            cell = line[len("# cell:"):].strip()
        elif line.startswith("# pins:"):
            for item in line[len("# pins:"):].split():
                name, _, d = item.partition("=")
                if d not in _DIRECTIONS or len(name) != 1 or name in ".#" or name in pin_dirs:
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
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == ".":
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

    tile = Tile(cell, len(rows[0]), len(rows), frozenset(wire), pins)
    tile.validate()
    return tile


def load_library(dir: Path | None = None) -> dict[str, Tile]:
    """All tiles in `dir` (default `<repo>/cells`), keyed by cell type."""
    lib: dict[str, Tile] = {}
    for path in sorted(Path(dir or DEFAULT_DIR).glob("*.tile")):
        tile = load_tile(path)
        if tile.cell_type in lib:
            raise ValueError(f"{path}: second tile for {tile.cell_type}")
        lib[tile.cell_type] = tile
    return lib

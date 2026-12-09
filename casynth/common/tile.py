"""Cell tile: a prebuilt pixel drawing of one logic cell with its pins on the edge."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from casynth.common.celltypes import CELL_TYPES
from casynth.common.geometry import transform, transformed_size


@dataclass(frozen=True)
class TilePin:
    name: str
    x: int
    y: int
    is_output: bool


@dataclass(frozen=True)
class TileCopy:
    """An alternative access point of pin `pin`, drawn only when the routing uses it.

    `stub` is the wire that joins the copy to the pin's always-drawn wire; it includes the copy pixel.
    """
    pin: str
    x: int
    y: int
    stub: frozenset[tuple[int, int]]


@dataclass(frozen=True)
class Tile:
    cell_type: str
    w: int
    h: int
    wire: frozenset[tuple[int, int]]  # always-drawn wire pixels, primary pins included
    pins: dict[str, TilePin] = field(hash=False)
    copies: tuple[TileCopy, ...] = ()  # pin copies, drawn only when used

    def oriented(self, o: int) -> "Tile":
        """This tile under orientation o (0..7), see geometry.transform."""
        w, h = transformed_size(self.w, self.h, o)
        wire = frozenset(transform(x, y, self.w, self.h, o) for x, y in self.wire)
        pins = {}
        for name, p in self.pins.items():
            x, y = transform(p.x, p.y, self.w, self.h, o)
            pins[name] = TilePin(name, x, y, p.is_output)
        copies = tuple(
            TileCopy(c.pin, *transform(c.x, c.y, self.w, self.h, o),
                     frozenset(transform(x, y, self.w, self.h, o) for x, y in c.stub))
            for c in self.copies)
        return Tile(self.cell_type, w, h, wire, pins, copies)

    def drawn(self, used: Iterable[TileCopy]) -> frozenset[tuple[int, int]]:
        """The pixels to draw: `wire` plus the stubs of the `used` copies (taken from this tile)."""
        px = set(self.wire)
        for c in used:
            px |= c.stub
        return frozenset(px)

    def validate(self) -> None:
        """Raise ValueError unless the tile meets the lattice and keep-out-ring rules."""
        ct = CELL_TYPES.get(self.cell_type)
        if ct is None:
            raise ValueError(f"unknown cell type {self.cell_type!r}")
        tag = self.cell_type
        if self.w % 2 == 0 or self.h % 2 == 0:
            raise ValueError(f"{tag}: size {self.w}x{self.h} must be odd in both dimensions")
        outside = [(x, y) for x, y in self.wire if not (0 <= x < self.w and 0 <= y < self.h)]
        if outside:
            raise ValueError(f"{tag}: wire pixel {outside[0]} outside the tile")
        expected = set(ct.inputs) | set(ct.outputs)
        if set(self.pins) != expected:
            raise ValueError(f"{tag}: pins {sorted(self.pins)} != cell pins {sorted(expected)}")
        for name, p in self.pins.items():
            if p.name != name:
                raise ValueError(f"{tag}: pin key {name!r} holds pin {p.name!r}")
            if p.is_output != (name in ct.outputs):
                raise ValueError(f"{tag}: pin {name} has the wrong direction")
            if p.x % 2 or p.y % 2:
                raise ValueError(f"{tag}: pin {name} at ({p.x}, {p.y}) is not at even coordinates")
            if not self._on_boundary(p.x, p.y):
                raise ValueError(f"{tag}: pin {name} at ({p.x}, {p.y}) is not on the tile boundary")
            if (p.x, p.y) not in self.wire:
                raise ValueError(f"{tag}: pin {name} at ({p.x}, {p.y}) is not a wire pixel")
        pin_px = {(p.x, p.y) for p in self.pins.values()}
        stray = sorted(px for px in self.wire if self._on_boundary(*px) and px not in pin_px)
        if stray:
            raise ValueError(f"{tag}: boundary pixel {stray[0]} is wire but not a pin")
        self._validate_copies(tag, pin_px)

    def _validate_copies(self, tag: str, pin_px: set) -> None:
        copy_px = {(c.x, c.y) for c in self.copies}
        if len(copy_px) != len(self.copies):
            raise ValueError(f"{tag}: two copies at the same pixel")
        for c in self.copies:
            where = f"{tag}: copy of {c.pin} at ({c.x}, {c.y})"
            if c.pin not in self.pins:
                raise ValueError(f"{where} names no pin")
            if c.x % 2 or c.y % 2:
                raise ValueError(f"{where} is not at even coordinates")
            if not self._on_boundary(c.x, c.y):
                raise ValueError(f"{where} is not on the tile boundary")
            if (c.x, c.y) in self.wire or (c.x, c.y) in pin_px:
                raise ValueError(f"{where} overlaps always-drawn wire")
            if (c.x, c.y) not in c.stub:
                raise ValueError(f"{where} is missing from its own stub")
            for x, y in c.stub:
                if not (0 <= x < self.w and 0 <= y < self.h):
                    raise ValueError(f"{where}: stub pixel ({x}, {y}) outside the tile")
                # edge pixels of a stub: odd coordinates are allowed, even ones must be a copy
                if (self._on_boundary(x, y) and not (x % 2 or y % 2)
                        and (x, y) not in copy_px and (x, y) not in pin_px):
                    raise ValueError(f"{where}: stub pixel ({x}, {y}) on the edge is not a pin or copy")

    def _on_boundary(self, x: int, y: int) -> bool:
        return x in (0, self.w - 1) or y in (0, self.h - 1)

"""Placement and routing result types shared by the place, route and render components."""

from dataclasses import dataclass, field

PIN_STRIP = 8  # px reserved at the left edge for level-pin escapes

Node = tuple[int, int]  # lattice (i, j) <-> pixel (2i, 2j)
Edge = tuple[Node, Node]  # sorted pair of adjacent nodes


@dataclass(frozen=True)
class PlacedCell:
    cell: str
    x: int  # top-left pixel, even
    y: int  # top-left pixel, even
    o: int  # orientation 0..7, see geometry.transform


@dataclass
class Placement:
    cells: dict[str, PlacedCell]
    width: int  # pixels
    height: int  # pixels


@dataclass
class RoutedNet:
    net: int
    edges: set[Edge] = field(default_factory=set)


@dataclass
class Layout:
    placement: Placement
    routes: dict[int, RoutedNet]

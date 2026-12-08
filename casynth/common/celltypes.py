"""Logic cell types of the CA cell library: pins, NAND cost and 0/1 behaviour."""

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class CellType:
    name: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    nands: int  # NAND gates in the tile
    func: Callable[[dict[str, int]], dict[str, int]]
    sequential: bool = False  # holds state (NAND feedback in the tile); func raises ValueError


def _nand(a: int, b: int) -> int:
    return 1 - (a & b)


def _stateful(v: dict[str, int]) -> dict[str, int]:
    raise ValueError("sequential cell")


CELL_TYPES: dict[str, CellType] = {t.name: t for t in (
    CellType("CA_NAND2", ("A", "B"), ("Y",), 1, lambda v: {"Y": _nand(v["A"], v["B"])}),
    CellType("CA_INV", ("A",), ("Y",), 1, lambda v: {"Y": 1 - v["A"]}),
    CellType("CA_BUF", ("A",), ("Y",), 2, lambda v: {"Y": v["A"]}),
    CellType("CA_AND2", ("A", "B"), ("Y",), 2, lambda v: {"Y": v["A"] & v["B"]}),
    CellType("CA_OR2", ("A", "B"), ("Y",), 3, lambda v: {"Y": v["A"] | v["B"]}),
    CellType("CA_NOR2", ("A", "B"), ("Y",), 4, lambda v: {"Y": 1 - (v["A"] | v["B"])}),
    CellType("CA_XOR2", ("A", "B"), ("Y",), 4, lambda v: {"Y": v["A"] ^ v["B"]}),
    CellType("CA_XNOR2", ("A", "B"), ("Y",), 5, lambda v: {"Y": 1 - (v["A"] ^ v["B"])}),
    CellType("CA_MUX2", ("A", "B", "S"), ("Y",), 4, lambda v: {"Y": v["B"] if v["S"] else v["A"]}),
    CellType("CA_TIE0", (), ("Y",), 0, lambda v: {"Y": 0}),
    CellType("CA_TIE1", (), ("Y",), 1, lambda v: {"Y": 1}),
    # Tiles copied from the single-layer designs (first row; the second row is the 2-layer variant) of the
    # user's docs/research/seq-cells-ref.png.
    CellType("CA_DFF", ("D", "C"), ("Q",), 11, _stateful, sequential=True),  # rising-edge D flip-flop
    CellType("CA_DLATCH", ("D", "E"), ("Q",), 5, _stateful, sequential=True),  # transparent while E=1
    # Set/reset latch, set-dominant: Q = S | (!R & Q). Releasing S = R = 1 to 0, 0 races (Q is then undefined).
    CellType("CA_RSLATCH", ("S", "R"), ("Q",), 4, _stateful, sequential=True),
)}

"""Placement: site grid, initial placement and conversion to pixel placements."""

from dataclasses import dataclass

Assignment = dict[str, tuple[int, int, int]]  # cell -> (column, row, orientation)


@dataclass
class PlaceParams:
    gutter_px: int = 8
    margin_top_px: int = 16
    margin_bottom_px: int = 16
    seed: int = 1
    moves_per_cell: int = 200
    w_congestion: float = 1.0
    w_cross: float = 0.2


from casynth.place.grid import SiteGrid  # noqa: E402
from casynth.place.initial import initial_placement, to_placement  # noqa: E402

from casynth.place.rows import (RowPlan, cell_sizes, initial_rows, pack,  # noqa: E402
                               rows_to_placement, target_width)

__all__ = ["Assignment", "PlaceParams", "SiteGrid", "initial_placement", "to_placement", "RowPlan", "cell_sizes", "initial_rows", "pack",
           "rows_to_placement", "target_width"]

"""Placement: rows of cells, initial placement, annealing, widening and conversion to pixel placements."""

from dataclasses import dataclass


@dataclass
class PlaceParams:
    gutter_px: int = 8
    margin_top_px: int = 16
    margin_bottom_px: int = 16
    seed: int = 1
    moves_per_cell: int = 200
    w_congestion: float = 1.0
    w_cross: float = 0.2
    w_balance: float = 2.0  # cost per px of the longest row beyond target_width


from casynth.place.rows import (RowPlan, cell_sizes, initial_placement, pack, row_widths,  # noqa: E402
                               target_width, to_placement)

__all__ = ["PlaceParams", "RowPlan", "cell_sizes", "initial_placement", "pack", "row_widths", "target_width",
           "to_placement"]

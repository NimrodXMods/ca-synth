"""Site grid: equally sized sites separated by per-column and per-row routing gaps."""

from dataclasses import dataclass


@dataclass
class SiteGrid:
    ncols: int
    nrows: int
    site: int  # side of one (square) site in pixels, even
    col_gap: list[int]  # gap in pixels after each column, even; the last one: see to_placement
    row_gap: list[int]  # gap in pixels after each row, even; the last one: see to_placement
    x0: int  # pixel x of column 0
    y0: int  # pixel y of row 0

    def origin(self, c: int, r: int) -> tuple[int, int]:
        """Top-left pixel (even) of the site in column c, row r."""
        return (self.x0 + c * self.site + sum(self.col_gap[:c]),
                self.y0 + r * self.site + sum(self.row_gap[:r]))

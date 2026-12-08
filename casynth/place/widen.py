"""Gutter widening after a routing failure: grow the gaps nearest the overused lattice nodes."""

import math
from dataclasses import replace

from casynth.common.layout import Node
from casynth.place.grid import SiteGrid

STEP_PX = 4  # growth of one gap per widening round (even, so sites stay on even pixels)


def _gaps(start: int, n: int, site: int, gap: list[int]) -> list[tuple[int, float]]:
    """Pixel spans [lo, hi) of the gap before the first site (index 0) and the gaps after each site (1..n).

    The gap after the last site is open-ended: everything east of the last column / south of the last row maps
    to it (to_placement adds its growth to the canvas).
    """
    spans: list[tuple[int, float]] = [(0, start)]
    pos = start
    for k in range(n):
        pos += site
        spans.append((pos, pos + gap[k] if k < n - 1 else math.inf))
        pos += gap[k]
    return spans


def _nearest(p: int, spans: list[tuple[int, float]]) -> int:
    """Index into spans (0 = the gap before the first site) of the span nearest pixel p; first one on ties."""
    def dist(span):
        lo, hi = span
        return lo - p if p < lo else max(0, p - (hi - 1))
    return min(range(len(spans)), key=lambda k: dist(spans[k]))


def widen(grid: SiteGrid, overused: list[Node]) -> SiteGrid:
    """A copy of grid with STEP_PX more in every column gap and row gap nearest an overused node.

    Node (i, j) is pixel (2i, 2j). Per node one column gap and one row gap grow (each gap at most once per call);
    the gap before the first column / row is grown by moving x0 / y0, the one after the last column / row widens
    the canvas (see to_placement). With no overused node the copy is unchanged.
    """
    col_gap, row_gap = list(grid.col_gap), list(grid.row_gap)
    x0, y0 = grid.x0, grid.y0
    cols = _gaps(grid.x0, grid.ncols, grid.site, grid.col_gap)
    rows = _gaps(grid.y0, grid.nrows, grid.site, grid.row_gap)
    grow_cols = {_nearest(2 * i, cols) for i, _ in overused}
    grow_rows = {_nearest(2 * j, rows) for _, j in overused}
    for k in grow_cols:
        if k == 0:
            x0 += STEP_PX
        else:
            col_gap[k - 1] += STEP_PX
    for k in grow_rows:
        if k == 0:
            y0 += STEP_PX
        else:
            row_gap[k - 1] += STEP_PX
    return replace(grid, col_gap=col_gap, row_gap=row_gap, x0=x0, y0=y0)

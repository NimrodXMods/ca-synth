"""Row placement model: rows of cells, each cell in its own rectangle, packed to even pixel positions."""

import math
from dataclasses import dataclass, field

from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP, PlacedCell, Placement
from casynth.common.ports import pin_positions
from casynth.place.initial import _depth_order, _depths


@dataclass
class RowPlan:
    rows: list[list[tuple[str, int]]]  # per row, left to right: (cell name, orientation 0..7)
    row_gap: list[int]  # px below each row, even, >= gutter_px (widen grows these)
    cell_gap: dict[str, int] = field(default_factory=dict)  # extra px after a cell, even, default 0


def _even(n: int) -> int:
    return n + (n % 2)


def cell_sizes(nl, tiles) -> dict[str, tuple[int, int]]:
    """Cell name -> (tile width, tile height) in orientation 0."""
    return {c.name: (tiles[c.type].w, tiles[c.type].h) for c in nl.cells}


def target_width(nl, tiles, params) -> int:
    """Target content width in px (cell pitches, excluding the pin strip) for a roughly square canvas.

    sqrt of the summed pitch areas, sum of (even w + gutter) * (even h + gutter) over all cells, but never
    less than the widest single cell pitch.
    """
    sizes = cell_sizes(nl, tiles).values()
    g = params.gutter_px
    area = sum((_even(w) + g) * (_even(h) + g) for w, h in sizes)
    widest = max((_even(w) + g for w, _ in sizes), default=0)
    return max(int(math.sqrt(area)), widest)


def pack(plan, nl, tiles, params):
    """Return ({cell: (x, y, o)}, right, bottom): even top-left pixels, content right and bottom edge.

    right includes a cell's trailing cell_gap but not the gutter; bottom is the last row's lower edge without
    its row_gap.
    """
    sizes = cell_sizes(nl, tiles)
    pos = {}
    right = 0
    y = params.margin_top_px
    bottom = y
    for r, row in enumerate(plan.rows):
        x = PIN_STRIP + params.gutter_px
        height = 0
        for name, o in row:
            w, h = transformed_size(_even(sizes[name][0]), _even(sizes[name][1]), o)
            pos[name] = (x, y, o)
            gap = plan.cell_gap.get(name, 0)
            right = max(right, x + w + gap)
            height = max(height, h)
            x += w + params.gutter_px + gap
        bottom = y + height
        y += height + (plan.row_gap[r] if r < len(plan.row_gap) else params.gutter_px)
    return pos, right, bottom


def initial_rows(nl, tiles, spec, params) -> RowPlan:
    """Rows from v1's depth columns: v1 row r becomes a row, cells ordered by depth; long rows are split."""
    sizes = cell_sizes(nl, tiles)
    depth = _depths(nl)
    pitch_y = max((_even(h) for _, h in sizes.values()), default=2) + params.gutter_px
    order = _depth_order(nl, spec, depth, params.margin_top_px, pitch_y)
    by_row: dict[int, list] = {}
    for name, (c, r) in order.items():
        by_row.setdefault(r, []).append((c, name))
    target = target_width(nl, tiles, params)
    rows = []
    for r in sorted(by_row):
        names = [n for _, n in sorted(by_row[r])]
        pitch = {n: _even(sizes[n][0]) + params.gutter_px for n in names}
        total = sum(pitch.values())
        chunks = max(1, math.ceil(total / target))
        share = total / chunks
        cur, width, made = [], 0, 0
        for n in names:
            # start the next chunk once this one reached its even share (never more than `chunks` rows)
            if cur and made < chunks - 1 and width + pitch[n] / 2 > share:
                rows.append(cur)
                cur, width, made = [], 0, made + 1
            cur.append((n, 0))
            width += pitch[n]
        rows.append(cur)
    return RowPlan(rows, [params.gutter_px] * len(rows))


def rows_to_placement(nl, tiles, spec, plan, params) -> Placement:
    """Pixel Placement: width = widest content right + gutter, height = bottom + bottom margin.

    Covers every level pin; trailing row_gap / cell_gap grown past the gutter (by widen) extend the canvas.
    """
    pos, right, bottom = pack(plan, nl, tiles, params)
    cells = {n: PlacedCell(n, x, y, o) for n, (x, y, o) in pos.items()}
    width = max(right, PIN_STRIP + params.gutter_px) + params.gutter_px
    height = bottom + params.margin_bottom_px
    pins = pin_positions(spec)
    if pins:
        height = max(height, max(y for _, y in pins.values()) + 2)
    if plan.rows and plan.row_gap:
        height += max(0, plan.row_gap[len(plan.rows) - 1] - params.gutter_px)
    return Placement(cells, width, height)

"""Row placement model: rows of cells, each cell in its own rectangle, packed to even pixel positions."""

import math
from dataclasses import dataclass, field

from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP, PlacedCell, Placement
from casynth.common.ports import pin_positions
from casynth.place.initial import depth_order, depths


@dataclass
class RowPlan:
    rows: list[list[tuple[str, int]]]  # per row, left to right: (cell name, orientation 0..7)
    row_gap: list[int]  # px below each row, even, >= gutter_px (widen grows these)
    cell_gap: dict[str, int] = field(default_factory=dict)  # extra px after a cell, even, default 0
    left_gap: int = 0  # extra px before every row's first cell, even (widen grows it)
    top_gap: int = 0  # extra px above the first row, even (widen grows it)


def round_up_even(n: int) -> int:
    """n rounded up to an even number (cells sit on the 2-px routing lattice)."""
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
    area = sum((round_up_even(w) + g) * (round_up_even(h) + g) for w, h in sizes)
    widest = max((round_up_even(w) + g for w, _ in sizes), default=0)
    return max(int(math.sqrt(area)), widest)


def origin(plan, params) -> tuple[int, int]:
    """Pixel (x, y) of the first row's first cell."""
    return PIN_STRIP + params.gutter_px + plan.left_gap, params.margin_top_px + plan.top_gap


def layout(rows, size, gap, row_gap, x0, y0, gutter):
    """Pack rows of (key, o) from (x0, y0): the one packing rule, shared by pack and the annealer.

    size(key, o) -> (w, h), even, in orientation o; gap(key) -> extra px after the cell. Returns
    (pos {key: (x, y)}, widths, tops, heights) with, per row, its width (sum of w + gutter + gap over its
    cells), top y and height (its tallest cell). The gap below row r is row_gap[r]; an empty row (the annealer
    can empty one) takes no space, its row_gap included.
    """
    pos = {}
    widths, tops, heights = [], [], []
    y = y0
    for r, row in enumerate(rows):
        x, height = x0, 0
        for key, o in row:
            w, h = size(key, o)
            pos[key] = (x, y)
            x += w + gutter + gap(key)
            height = max(height, h)
        widths.append(x - x0)
        tops.append(y)
        heights.append(height)
        if row:
            y += height + row_gap[r]
    return pos, widths, tops, heights


def _layout_plan(plan, nl, tiles, params):
    sizes = cell_sizes(nl, tiles)
    x0, y0 = origin(plan, params)

    def size(name, o):
        return transformed_size(round_up_even(sizes[name][0]), round_up_even(sizes[name][1]), o)

    return layout(plan.rows, size, lambda name: plan.cell_gap.get(name, 0), plan.row_gap, x0, y0,
                  params.gutter_px)


def row_widths(plan, nl, tiles, params) -> list[int]:
    """Per row: sum of (even width in its orientation + gutter + cell_gap) over its cells (see target_width)."""
    return _layout_plan(plan, nl, tiles, params)[1]


def pack(plan, nl, tiles, params):
    """Return ({cell: (x, y, o)}, right, bottom): even top-left pixels, content right and bottom edge.

    right includes a cell's trailing cell_gap but not the gutter (0 without cells); bottom is the last row's
    lower edge without its row_gap (the first row's top without rows).
    """
    pos, widths, tops, heights = _layout_plan(plan, nl, tiles, params)
    x0, y0 = origin(plan, params)
    orient = {name: o for row in plan.rows for name, o in row}
    right = max((x0 + w - params.gutter_px for w in widths if w), default=0)
    bottom = max((t + h for t, h, row in zip(tops, heights, plan.rows) if row), default=y0)
    return {n: (x, y, orient[n]) for n, (x, y) in pos.items()}, right, bottom


def initial_placement(nl, tiles, spec, params) -> RowPlan:
    """Rows from v1's depth columns: v1 row r becomes a row, cells ordered by depth; long rows are split."""
    sizes = cell_sizes(nl, tiles)
    pitch_y = max((round_up_even(h) for _, h in sizes.values()), default=2) + params.gutter_px
    order = depth_order(nl, spec, depths(nl), params.margin_top_px, pitch_y)
    by_row: dict[int, list] = {}
    for name, (c, r) in order.items():
        by_row.setdefault(r, []).append((c, name))
    target = target_width(nl, tiles, params)
    rows = []
    for r in sorted(by_row):
        names = [n for _, n in sorted(by_row[r])]
        pitch = {n: round_up_even(sizes[n][0]) + params.gutter_px for n in names}
        total = sum(pitch.values())
        chunks = max(1, math.ceil(total / target))
        share = total / chunks
        cur, done, made = [], 0, 0
        for n in names:
            # chunk k ends where the running width passes (k + 1) * share (cut before the cell whose centre is
            # past it), so short chunks don't push their shortfall into the last one; never more than `chunks`
            if cur and made < chunks - 1 and done + pitch[n] / 2 > (made + 1) * share:
                rows.append(cur)
                cur, made = [], made + 1
            cur.append((n, 0))
            done += pitch[n]
        rows.append(cur)
    return RowPlan(rows, [params.gutter_px] * len(rows))


def to_placement(nl, tiles, spec, plan, params) -> Placement:
    """Pixel Placement: width = widest content right + gutter, height = bottom + bottom margin.

    Covers every level pin; trailing row_gap grown past the gutter (by widen) extends the canvas, and so does
    top_gap when there are no rows (it then has no cells to push down).
    """
    pos, right, bottom = pack(plan, nl, tiles, params)
    cells = {n: PlacedCell(n, x, y, o) for n, (x, y, o) in pos.items()}
    width = max(right, origin(plan, params)[0]) + params.gutter_px
    pin_bottom = max((y + 2 for _, y in pin_positions(spec).values()), default=0)
    if plan.rows:
        height = max(bottom + params.margin_bottom_px, pin_bottom)
        height += max(0, plan.row_gap[len(plan.rows) - 1] - params.gutter_px)
    else:
        height = max(params.margin_top_px + params.margin_bottom_px, pin_bottom) + plan.top_gap
    return Placement(cells, width, height)

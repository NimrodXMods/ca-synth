"""Gap widening after a routing failure: grow the gaps nearest the overused lattice nodes."""

import copy

from casynth.common.geometry import transformed_size
from casynth.common.layout import PIN_STRIP, Node
from casynth.place.rows import RowPlan, round_up_even

STEP_PX = 4  # growth of one gap per widening round (even, so cells stay on even pixels)


def widen(plan: RowPlan, pl, overused: list[Node], nl, tiles, params) -> RowPlan:
    """A copy of plan with STEP_PX more in the gaps nearest each overused node (each gap at most once per call).

    Node (i, j) is pixel (2i, 2j); pl is the placement of plan that failed to route. Per node one horizontal and
    one vertical gap grow:
    - horizontal, in the node's row (the row whose band, cells plus the gap below, holds the node; the first row
      for a node above it): left of the first cell -> left_gap; inside a cell -> the gap on its nearer side
      (cell_gap of the cell to its left, or left_gap); in the gap after a cell -> that cell's cell_gap; east of
      the row's last cell -> cell_gap of the last cell of the longest row, which widens the canvas;
    - vertical: above the first row -> top_gap; inside a row's cells -> the nearer of the gaps above and below
      (top_gap or row_gap); in the gap below a row or the bottom margin -> that row's row_gap (the last one
      extends the canvas, see to_placement).
    Without rows, left_gap and top_gap grow (both extend the canvas). Without overused nodes the copy is unchanged.
    """
    new = copy.deepcopy(plan)
    if not overused:
        return new
    if not plan.rows:
        new.left_gap += STEP_PX
        new.top_gap += STEP_PX
        return new
    types = {c.name: c.type for c in nl.cells}

    def box(name):
        c = pl.cells[name]
        t = tiles[types[name]]
        w, h = transformed_size(round_up_even(t.w), round_up_even(t.h), c.o)
        return c.x, c.y, w, h

    boxes = [[box(name) for name, _ in row] for row in plan.rows]
    tops = [row[0][1] for row in boxes]
    bottoms = [max(y + h for _, y, _, h in row) for row in boxes]
    ends = [x + w for x, _, w, _ in (row[-1] for row in boxes)]
    longest = max(range(len(ends)), key=lambda r: (ends[r] + plan.cell_gap.get(plan.rows[r][-1][0], 0), -r))
    x0 = PIN_STRIP + params.gutter_px + plan.left_gap

    grow_cells, grow_rows = set(), set()  # cell names; row index, -1 = top_gap
    grow_left = False
    for i, j in overused:
        px, py = 2 * i, 2 * j
        r = max([k for k, t in enumerate(tops) if t <= py], default=None)
        if r is None:
            grow_rows.add(-1)
            r = 0
        elif py >= bottoms[r]:
            grow_rows.add(r)
        else:
            grow_rows.add(r - 1 if py - tops[r] <= bottoms[r] - py else r)
        row = plan.rows[r]
        if px < x0:
            grow_left = True
        elif px >= ends[r]:
            grow_cells.add(plan.rows[longest][-1][0])
        else:
            k = max(k for k, (x, _, _, _) in enumerate(boxes[r]) if x <= px)
            x, _, w, _ = boxes[r][k]
            if px >= x + w or px - x > x + w - px:
                grow_cells.add(row[k][0])
            elif k:
                grow_cells.add(row[k - 1][0])
            else:
                grow_left = True
    for name in grow_cells:
        new.cell_gap[name] = new.cell_gap.get(name, 0) + STEP_PX
    for r in grow_rows:
        if r < 0:
            new.top_gap += STEP_PX
        else:
            new.row_gap[r] += STEP_PX
    if grow_left:
        new.left_gap += STEP_PX
    return new

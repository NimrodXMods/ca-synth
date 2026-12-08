"""Orientation transforms for placing rectangular boxes on the pixel grid."""


def transform(x: int, y: int, w: int, h: int, o: int) -> tuple[int, int]:
    """Map (x, y) in a w-by-h box under orientation o (0..7).

    If o & 4, mirror horizontally first; then rotate clockwise (o & 3) times,
    each rotation mapping (x, y) in a w-by-h box to (h-1-y, x) in an h-by-w box.
    """
    if o & 4:
        x = w - 1 - x
    for _ in range(o & 3):
        x, y = h - 1 - y, x
        w, h = h, w
    return x, y


def transformed_size(w: int, h: int, o: int) -> tuple[int, int]:
    """Box size after orientation o."""
    return (h, w) if o & 1 else (w, h)

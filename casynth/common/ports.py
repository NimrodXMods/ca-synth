"""Port descriptions of a level and their pin layout."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Port:
    name: str
    width: int
    is_input: bool  # True = input of the circuit under design


@dataclass
class PortSpec:
    ports: list
    cases: list = field(default_factory=list)  # list[dict[str, int]]: port name -> value (LSB = bit 0)
    case_names: list = field(default_factory=list)  # parallel to cases (may be empty)


def pin_positions(spec):
    """Return {(port name, bit): (x, y)} following the CA level_api.c layout rule."""
    pos = {}
    y = 0
    last_y = None
    for port in spec.ports:
        y = 4 if last_y is None else last_y + 8
        for bit in range(port.width):
            pos[(port.name, bit)] = (0, y + 2 * bit)
        last_y = y + 2 * (port.width - 1)
    return pos

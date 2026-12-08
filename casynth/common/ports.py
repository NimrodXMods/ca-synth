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
    # parallel to cases when there are cases: port name -> don't-care bit mask (bit set = don't care; those
    # bits are 0 in `cases`). Only output ports appear; empty dict = the case has no don't-care bits.
    masks: list = field(default_factory=list)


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


def match_netlist(spec, nl):
    """One message per level port the netlist lacks or gets wrong, and per netlist port the level lacks."""
    msgs = []
    for port in spec.ports:
        want = "input" if port.is_input else "output"
        if port.name in nl.inputs:
            have, nets = "input", nl.inputs[port.name]
        elif port.name in nl.outputs:
            have, nets = "output", nl.outputs[port.name]
        else:
            msgs.append(f"port '{port.name}' ({want}, {port.width} bit) is missing from the design")
            continue
        if have != want:
            msgs.append(f"port '{port.name}' has the wrong direction: level says {want}, design has {have}")
        elif len(nets) != port.width:
            msgs.append(f"port '{port.name}' has the wrong width: level says {port.width}, design has {len(nets)}")
    known = {p.name for p in spec.ports}
    for kind, ports in (("input", nl.inputs), ("output", nl.outputs)):
        for name, nets in ports.items():
            if name not in known:
                msgs.append(f"port '{name}' ({kind}, {len(nets)} bit) is extra: the level has no such port")
    return msgs

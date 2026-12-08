"""Design-rule checks that CA itself enforces before simulating (wire_graph.c wire_graph_init)."""

from dataclasses import dataclass

from casynth.checker.extract import Circuit, socket_positions
from casynth.common.ports import PortSpec, pin_positions


@dataclass
class Issue:
    level: str  # "error" or "warning"
    code: str
    msg: str
    at: tuple[int, int] | None


def drc(c: Circuit, spec: PortSpec) -> list[Issue]:
    issues: list[Issue] = []
    # driver net -> [(description, pixel)]; drivers are NAND outputs and circuit-input pins.
    drivers: dict[int, list[tuple[str, tuple[int, int]]]] = {}

    # Unconnected NAND socket or output: hard error (wire_graph.c:168-180, 203-210).
    for i, n in enumerate(c.nands):
        for name, net, at in zip(("input A", "input B", "output"), (n.a, n.b, n.out),
                                 socket_positions(n)):
            if net == -1:
                issues.append(Issue("error", "SOCKET_UNCONNECTED",
                                    f"NAND {i} ({n.orient}) {name} at {at} touches no wire", at))
        if n.out != -1:
            drivers.setdefault(n.out, []).append((f"NAND {i} output", socket_positions(n)[2]))

    # Level pins: an uncovered pin is only a soft error in CA (wire_graph.c:176-179, 208-210).
    ports = {p.name: p for p in spec.ports}
    for (port, bit), at in pin_positions(spec).items():
        net = c.net_at(*at)
        if net == -1:
            kind = "input" if ports[port].is_input else "output"
            issues.append(Issue("warning", "PIN_UNCOVERED",
                                f"{kind} pin {port}[{bit}] at {at} touches no wire", at))
        elif ports[port].is_input:
            drivers.setdefault(net, []).append((f"input pin {port}[{bit}]", at))

    # Two drivers on one wire: hard error (wire_graph.c:183-191).
    for net, drv in sorted(drivers.items()):
        if len(drv) > 1:
            names = ", ".join(f"{d} at {at}" for d, at in drv)
            issues.append(Issue("error", "MULTIPLE_DRIVERS",
                                f"net {net} has {len(drv)} drivers: {names}", drv[1][1]))
    # Keep a stable order: socket errors, driver conflicts, pin warnings.
    order = {"SOCKET_UNCONNECTED": 0, "MULTIPLE_DRIVERS": 1, "PIN_UNCOVERED": 2}
    issues.sort(key=lambda i: order[i.code])
    return issues

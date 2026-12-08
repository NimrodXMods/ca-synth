"""Settled 0/1/X value of an extracted circuit, as CA's simulator would reach it.

Rules (circuit-artist/src): NAND(X,0)=1, NAND(X,1)=X (sim.c:269-296); a net with no driver is
0 (dispatch_lone_wires, sim.c:65-77); an unconnected socket or level output pin stays X
(sim.c:375-377). A net with two drivers is a DRC error; it is read as X here.
CA's Lua side reads only the low bit of an output pin, so it sees X as 0 (sim.c:94-96); this
checker reports X instead, and check() counts it as a failure (spec section 6.10, stricter than CA).

All vectors are simulated at once: each net holds two bit masks over the vectors, `one` (known 1)
and `zero` (known 0); a bit set in neither is X.
"""

from collections import deque

from casynth.checker.extract import Circuit, socket_positions
from casynth.common.ports import PortSpec, pin_positions


class CombLoop(Exception):
    pass


def _nand_order(c: Circuit) -> list[int]:
    readers: dict[int, list[int]] = {}
    for i, n in enumerate(c.nands):
        for net in {n.a, n.b} - {-1}:
            readers.setdefault(net, []).append(i)
    indeg = [0] * len(c.nands)
    for n in c.nands:
        for j in readers.get(n.out, ()):  # no reader list exists for -1
            indeg[j] += 1
    ready = deque(i for i, d in enumerate(indeg) if d == 0)
    order = []
    while ready:
        i = ready.popleft()
        order.append(i)
        for j in readers.get(c.nands[i].out, ()):
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
    if len(order) != len(c.nands):
        stuck = [i for i, d in enumerate(indeg) if d]
        at = socket_positions(c.nands[stuck[0]])[2]
        raise CombLoop(f"{len(stuck)} NANDs on or behind a combinational loop, e.g. the one "
                       f"with output at {at}")
    return order


def evaluate_vectors(c: Circuit, spec: PortSpec,
                     vectors: list[dict[str, int]]) -> list[dict[str, int | None]]:
    """Output port values per input vector; a port with any X bit is None."""
    order = _nand_order(c)
    pins = pin_positions(spec)
    n = len(vectors)
    full = (1 << n) - 1

    in_pins = [(c.net_at(*pins[(p.name, b)]), p.name, b)
               for p in spec.ports if p.is_input for b in range(p.width)]
    ndrv = [0] * c.nnets
    for net, _, _ in in_pins:
        if net != -1:
            ndrv[net] += 1
    for nd in c.nands:
        if nd.out != -1:
            ndrv[nd.out] += 1

    one = [0] * c.nnets
    zero = [0 if d else full for d in ndrv]  # driverless nets are 0; driven ones start X
    for net, port, bit in in_pins:
        if net != -1 and ndrv[net] == 1:
            m = 0
            for i, v in enumerate(vectors):
                m |= ((v[port] >> bit) & 1) << i
            one[net], zero[net] = m, full ^ m
    for i in order:
        nd = c.nands[i]
        if nd.out == -1 or ndrv[nd.out] != 1:
            continue
        a1, a0 = (one[nd.a], zero[nd.a]) if nd.a != -1 else (0, 0)
        b1, b0 = (one[nd.b], zero[nd.b]) if nd.b != -1 else (0, 0)
        one[nd.out], zero[nd.out] = a0 | b0, a1 & b1

    def bits(mask: int) -> str:  # character i = vector i
        return format(mask, "b").zfill(n)[::-1] if n else ""

    results: list[dict[str, int | None]] = [{} for _ in vectors]
    for p in spec.ports:
        if p.is_input:
            continue
        per_bit = []
        for b in range(p.width):
            net = c.net_at(*pins[(p.name, b)])
            per_bit.append((bits(one[net]), bits(zero[net])) if net != -1 else None)
        for i in range(n):
            val = 0
            for b, ob in enumerate(per_bit):
                if ob is None or (ob[0][i] == "0" and ob[1][i] == "0"):
                    val = None
                    break
                val |= (ob[0][i] == "1") << b
            results[i][p.name] = val
    return results


def evaluate_circuit(c: Circuit, spec: PortSpec, values: dict[str, int]) -> dict[str, int | None]:
    """Output port values for one input vector; a port with any X bit is None.

    CA's level would read such an X bit as 0; the checker deliberately treats an X output as a
    failure instead (spec section 6.10), which is stricter than CA.
    """
    return evaluate_vectors(c, spec, [values])[0]

"""Read a yosys `write_json` netlist of CA cells (mapped or instantiated, any CELL_TYPES key) into a casynth Netlist."""

import json
from pathlib import Path

from casynth.common.celltypes import CELL_TYPES
from casynth.common.netlist import Cell, Netlist

_CONST_TIE = {"0": "CA_TIE0", "1": "CA_TIE1", "x": "CA_TIE0"}


def read_yosys_json(path: Path, top: str = "top") -> Netlist:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    modules = data.get("modules", {})
    if top not in modules:
        raise ValueError("module %r not found in %s" % (top, path))
    mod = modules[top]

    ids = [b for p in mod.get("ports", {}).values() for b in p["bits"] if isinstance(b, int)]
    ids += [b for c in mod.get("cells", {}).values()
            for bits in c["connections"].values() for b in bits if isinstance(b, int)]
    next_id = max(ids, default=0) + 1
    ties: list[Cell] = []

    def net(bit) -> int:
        nonlocal next_id
        if isinstance(bit, int):
            return bit
        if bit not in _CONST_TIE:
            raise ValueError("unsupported constant bit %r" % (bit,))
        nid = next_id
        next_id += 1
        ties.append(Cell("tie$%d" % nid, _CONST_TIE[bit], {"Y": nid}))
        return nid

    cells = []
    for name, c in mod.get("cells", {}).items():
        if c["type"] not in CELL_TYPES:
            raise ValueError("unknown cell type %r (cell %s)" % (c["type"], name))
        ct = CELL_TYPES[c["type"]]
        missing = [p for p in ct.inputs + ct.outputs if p not in c["connections"]]
        if missing:
            raise ValueError("cell %s (%s): pin(s) %s not connected" % (name, c["type"], ", ".join(missing)))
        pins = {}
        for pin, bits in c["connections"].items():
            if len(bits) != 1:
                raise ValueError("cell %s pin %s is %d bits wide" % (name, pin, len(bits)))
            pins[pin] = net(bits[0])
        cells.append(Cell(name, c["type"], pins))

    inputs: dict[str, list[int]] = {}
    outputs: dict[str, list[int]] = {}
    for pname, p in mod.get("ports", {}).items():
        if p["direction"] not in ("input", "output"):
            raise ValueError("port %s has unsupported direction %r" % (pname, p["direction"]))
        (inputs if p["direction"] == "input" else outputs)[pname] = [net(b) for b in p["bits"]]
    return Netlist(cells + ties, inputs, outputs)

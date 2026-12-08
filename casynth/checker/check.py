"""Check a CA image against a level: DRC plus functional comparison."""

import argparse
import random
from dataclasses import dataclass

from casynth.checker.drc import Issue, drc
from casynth.checker.evaluate import CombLoop, _nand_order, evaluate_vectors
from casynth.checker.extract import extract
from casynth.common import netlist as nlmod
from casynth.common.bitmap import Bitmap
from casynth.common.ports import PortSpec

EXHAUSTIVE_MAX_BITS = 16


@dataclass
class Report:
    ok: bool
    issues: list[Issue]
    failures: list[str]
    functional: bool = True  # False: vector evaluation was skipped (a design with state)


def _vectors(spec: PortSpec, netlist, count: int, seed: int):
    """(name, input values, expected output values, don't-care masks, problem) per test vector.

    `problem` is None, or why the vector cannot be run: an input value or an expected output is missing."""
    inputs = [p for p in spec.ports if p.is_input]
    outputs = [p.name for p in spec.ports if not p.is_input]

    def problem(name, values, expect):
        no_in = [p.name for p in inputs if p.name not in values]
        if no_in:
            return "case %s: no value for input port(s) %s" % (name, ", ".join("'%s'" % n for n in no_in))
        no_out = [n for n in outputs if n not in expect]
        if no_out:
            return ("case %s: no expected value for output port(s) %s, so they cannot be checked"
                    % (name, ", ".join("'%s'" % n for n in no_out)))
        return None

    if spec.cases:
        for i, case in enumerate(spec.cases):
            name = spec.case_names[i] if i < len(spec.case_names) and spec.case_names[i] else f"#{i}"
            values = {p.name: case[p.name] for p in inputs if p.name in case}
            expect = {k: v for k, v in case.items() if k in outputs}
            masks = spec.masks[i] if i < len(spec.masks) else {}
            yield name, values, expect, masks, problem(name, values, expect)
        return
    if netlist is None:
        raise ValueError("level has no test cases and no reference netlist was given")
    total = sum(p.width for p in inputs)
    if total <= EXHAUSTIVE_MAX_BITS:
        raws = range(1 << total)
    else:
        rng = random.Random(seed)
        raws = (rng.getrandbits(total) for _ in range(count))
    for raw in raws:
        values = {}
        for p in inputs:
            values[p.name] = raw & ((1 << p.width) - 1)
            raw >>= p.width
        name = " ".join(f"{k}={v}" for k, v in values.items())
        try:
            expect = nlmod.evaluate(netlist, values)
        except (KeyError, ValueError) as e:
            yield name, values, {}, {}, f"case {name}: the reference netlist cannot be evaluated ({e!r})"
            continue
        expect = {k: v for k, v in expect.items() if k in outputs}
        yield name, values, expect, {}, problem(name, values, expect)


def check(bmp: Bitmap, spec: PortSpec, netlist: nlmod.Netlist | None = None,
          vectors: int = 256, seed: int = 0, functional: bool | None = True) -> Report:
    """Extraction + DRC, and (functional=True) evaluation of the test vectors. A design with state cannot be
    evaluated as NAND logic: functional=False skips the vectors; the game judges it. functional=None decides from
    the image: a loop through NAND gates (state, or a combinational loop) skips them."""
    c = extract(bmp.padded(8))  # CA pads to a multiple of 8 before NAND detection
    if functional is None:
        functional = not _has_loop(c)
    all_tests = list(_vectors(spec, netlist, vectors, seed)) if functional else []
    failures = [prob for *_, prob in all_tests if prob]
    tests = [(n, v, e, m) for n, v, e, m, prob in all_tests if not prob]
    issues = drc(c, spec)
    try:
        got = evaluate_vectors(c, spec, [values for _, values, _, _ in tests]) if functional else []
    except CombLoop as e:
        failures.append(f"combinational loop: {e}")
        got = []
    widths = {p.name: p.width for p in spec.ports}
    for (name, _, expect, masks), result in zip(tests, got):
        for port, want in expect.items():
            have = result[port]
            mask = masks.get(port, 0)
            if mask == (1 << widths[port]) - 1:
                continue  # fully don't-care: anything passes, even an uncovered pin
            if have is None or (have ^ want) & ~mask:
                shown = "X" if have is None else format(have, "0%db" % widths[port])
                failures.append(f"case {name}: {port} = {shown}, expected "
                                f"{format(want, '0%db' % widths[port])}")
    ok = not failures and not any(i.level == "error" for i in issues)
    return Report(ok, issues, failures, functional)


def has_feedback(bmp: Bitmap) -> bool:
    """True if the extracted circuit has a loop through NAND gates (state, or a combinational loop)."""
    return _has_loop(extract(bmp.padded(8)))


def _has_loop(c) -> bool:
    try:
        _nand_order(c)
    except CombLoop:
        return True
    return False


def format_report(r: Report, limit: int = 20) -> str:
    lines = ["check: " + ("PASS" if r.ok else "FAIL")]
    if not r.functional:
        lines.append("  functional: not checked (sequential design; judged by the game)")
    lines += [f"  {i.level} {i.code}: {i.msg}" for i in r.issues]
    lines += [f"  fail {f}" for f in r.failures[:limit]]
    if len(r.failures) > limit:
        lines.append(f"  ... {len(r.failures) - limit} more failures")
    return "\n".join(lines)


def main(argv: list[str], spec: PortSpec, netlist: nlmod.Netlist | None = None,
         functional: bool | None = True) -> int:
    """`check <png>`; the CLI resolves --level/--ports/--netlist into `spec` and `netlist`."""
    ap = argparse.ArgumentParser(prog="casynth check")
    ap.add_argument("png")
    ap.add_argument("--vectors", type=int, default=256)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)
    r = check(Bitmap.from_png(args.png), spec, netlist, args.vectors, args.seed, functional)
    print(format_report(r))
    return 0 if r.ok else 1

"""Build the 19 kernel levels and record result hashes and wall times, or compare two recordings.

  python tools/bench_routes.py run --label L [--levels a,b] [--jobs N]   -> out/bench/L.json
  python tools/bench_routes.py run --label L --stalls [--jobs N]          -> per-attempt PathFinder stall table
  python tools/bench_routes.py compare A B                                (exit 1 if any PNG hash differs)

Builds run `python -m casynth build` from fixture netlists with CASYNTH_CA_CLI removed (no game). Exit 0 or 3 is success.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_ca_e2e import LEVELS, V2_LEVELS  # noqa: E402
from tests.test_e2e import FIX, KERNELS  # noqa: E402

ALL_LEVELS = LEVELS + V2_LEVELS
BENCH = ROOT / "out" / "bench"


def _build_cmd(label: str, name: str) -> list[str]:
    png = BENCH / label / (name + ".png")
    png.parent.mkdir(parents=True, exist_ok=True)
    png.unlink(missing_ok=True)
    return ["build", f"examples/{name}.v", "--netlist", str(FIX / (name + ".json")),
            "--level", os.path.join(KERNELS, name + ".lua"), "-o", str(png), "-v"]


def build_level(label: str, name: str) -> dict:
    png = BENCH / label / (name + ".png")
    env = {k: v for k, v in os.environ.items() if k != "CASYNTH_CA_CLI"}
    cmd = [sys.executable, "-m", "casynth"] + _build_cmd(label, name)
    t0 = time.monotonic()
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    wall = time.monotonic() - t0
    sha = hashlib.sha256(png.read_bytes()).hexdigest() if png.is_file() else ""
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("route:")]
    layout = [ln for ln in p.stdout.splitlines() if ln.startswith(("canvas:", "nets:"))]
    return {"sha256": sha, "exit": p.returncode, "wall_s": round(wall, 2), "route_lines": lines,
            "layout_lines": layout}


def stall_level(label: str, name: str) -> list[dict]:
    """Build one level in this process; per routing attempt: converged?, rounds run, longest stall.

    A stall is the number of rounds since the last new best score. The converging round (score 0, a new best,
    stall 0) is reported too, so `rounds` counts it and the longest stall is that before convergence: patience
    must exceed it.
    """
    import casynth.__main__ as cli_main

    os.environ.pop("CASYNTH_CA_CLI", None)  # no game, as in build_level (this runs in its own worker process)
    attempts: list[dict] = []
    real = cli_main.route_all

    def wrapped(lat, params, on_round=None, **kw):
        rec = {"converged": False, "rounds": 0, "max_stall": 0}
        state = {"best": None, "best_round": 0}
        attempts.append(rec)

        def hook(r, score):
            if state["best"] is None or score < state["best"]:
                state["best"], state["best_round"] = score, r
            rec["rounds"] = r + 1
            rec["max_stall"] = max(rec["max_stall"], r - state["best_round"])

        routes = real(lat, params, on_round=hook, **kw)
        rec["converged"] = True
        return routes

    cli_main.route_all = wrapped
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            code = cli_main.main(_build_cmd(label, name))
    finally:
        cli_main.route_all = real
    for rec in attempts:
        rec["exit"] = code
    return attempts


def run(args) -> int:
    levels = args.levels.split(",") if args.levels else ALL_LEVELS
    unknown = [n for n in levels if n not in ALL_LEVELS]
    if unknown:
        print("error: unknown level(s): " + ", ".join(unknown))
        return 1
    if args.stalls:
        return run_stalls(args, levels)
    results = {}
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = {n: ex.submit(build_level, args.label, n) for n in levels}
        for n in levels:
            r = results[n] = futs[n].result()
            print(f"{n:24s} exit {r['exit']} {r['wall_s']:8.1f} s  {r['sha256'][:12]}", flush=True)
    BENCH.mkdir(parents=True, exist_ok=True)
    out = BENCH / (args.label + ".json")
    out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"wrote {out}")
    bad = [n for n, r in results.items() if r["exit"] not in (0, 3)]
    if bad:
        print("FAILED (exit not 0 or 3): " + ", ".join(f"{n}={results[n]['exit']}" for n in bad))
        return 1
    return 0


def run_stalls(args, levels) -> int:
    """In-process builds (one process per level, --jobs at a time); prints and stores the stall table."""
    results = {}
    with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = {n: ex.submit(stall_level, args.label, n) for n in levels}
        for n in levels:
            results[n] = futs[n].result()
    print(f"{'level':24s} {'attempt':>7s} {'converged':>9s} {'rounds':>6s} {'max_stall':>9s}")
    for n in levels:
        for i, rec in enumerate(results[n], 1):
            print(f"{n:24s} {i:7d} {str(rec['converged']):>9s} {rec['rounds']:6d} {rec['max_stall']:9d}")
    BENCH.mkdir(parents=True, exist_ok=True)
    out = BENCH / (args.label + ".json")
    out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"wrote {out}")
    conv = [rec["max_stall"] for recs in results.values() for rec in recs if rec["converged"]]
    if conv:
        print(f"max stall over converging attempts: {max(conv)}")
    return 0


def compare(args) -> int:
    a, b = (json.loads((BENCH / (x + ".json")).read_text(encoding="utf-8")) for x in (args.a, args.b))
    for label, d in ((args.a, a), (args.b, b)):
        if not isinstance(d, dict) or not all(isinstance(v, dict) and "sha256" in v for v in d.values()):
            print(f"error: {label}.json is not a per-level run recording (a --stalls output?)")
            return 2
    differ = 0
    ta = tb = 0.0
    for n in sorted(set(a) | set(b), key=lambda n: (list(a) + list(b)).index(n)):
        if n not in a or n not in b:
            differ += 1
            print(f"{n:24s} MISSING from {args.a if n not in a else args.b}")
            continue
        same = a[n]["sha256"] == b[n]["sha256"] and a[n]["exit"] == b[n]["exit"]
        differ += not same
        ta += a[n]["wall_s"]
        tb += b[n]["wall_s"]
        print(f"{n:24s} {'same' if same else 'DIFF'}  {a[n]['wall_s']:8.1f} s  {b[n]['wall_s']:8.1f} s")
    print(f"{'total':24s} {differ} differ  {ta:8.1f} s  {tb:8.1f} s")
    return 1 if differ else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--levels", help="comma-separated subset (default: all 19)")
    r.add_argument("--jobs", type=int, default=1)
    r.add_argument("--stalls", action="store_true",
                   help="build in-process and report per routing attempt: converged, rounds, longest stall")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    args = ap.parse_args(argv)
    return run(args) if args.cmd == "run" else compare(args)


if __name__ == "__main__":
    sys.exit(main())

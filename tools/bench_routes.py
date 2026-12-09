"""Build the 19 kernel levels and record result hashes and wall times, or compare two recordings.

  python tools/bench_routes.py run --label L [--levels a,b] [--jobs N] [--seeds 1,2,3] [--repo PATH] [--cells DIR]
                                                                          -> out/bench/L.json
                          (--seeds: keys "<level>@<seed>"; --repo: build with cwd=PATH, e.g. a checkpoint worktree)
  python tools/bench_routes.py report A B [--timing-a TA --timing-b TB]   (markdown: per-level table, totals, verdict)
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
import re
import statistics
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


def _build_cmd(label: str, name: str, seed: int | None = None, cells: str | None = None) -> list[str]:
    stem = name if seed is None else f"{name}@{seed}"
    png = BENCH / label / (stem + ".png")
    png.parent.mkdir(parents=True, exist_ok=True)
    png.unlink(missing_ok=True)
    cmd = ["build", f"examples/{name}.v", "--netlist", str(FIX / (name + ".json")),
           "--level", os.path.join(KERNELS, name + ".lua"), "-o", str(png), "-v"]
    if seed is not None:
        cmd += ["--seed", str(seed)]
    if cells:
        cmd += ["--cells", str(Path(cells).resolve())]  # not relative to the --repo worktree
    return cmd


def parse_build_output(text: str) -> dict:
    """canvas_px (w*h), crossings and widenings from a `build -v` output."""
    m = re.search(r"^canvas:\s+(\d+)x(\d+) px", text, re.M)
    c = re.search(r"^nets:\s+\d+ routed, (\d+) crossing", text, re.M)
    w = re.search(r"after (\d+) widening", text)
    return {"canvas_px": int(m.group(1)) * int(m.group(2)) if m else None,
            "crossings": int(c.group(1)) if c else None,
            "widenings": int(w.group(1)) if w else 0}


def wire_pixels(png: Path) -> int | None:
    """Non-black pixels of a PNG."""
    if not png.is_file():
        return None
    from PIL import Image
    im = Image.open(png).convert("RGBA")
    return sum(1 for r, g, b, a in im.getdata() if (r, g, b) != (0, 0, 0))


def build_level(label: str, name: str, seed: int | None = None, repo: str | None = None,
                cells: str | None = None) -> dict:
    stem = name if seed is None else f"{name}@{seed}"
    png = BENCH / label / (stem + ".png")
    env = {k: v for k, v in os.environ.items() if k != "CASYNTH_CA_CLI"}
    cmd = [sys.executable, "-m", "casynth"] + _build_cmd(label, name, seed, cells)
    t0 = time.monotonic()
    p = subprocess.run(cmd, cwd=repo or ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    wall = time.monotonic() - t0
    sha = hashlib.sha256(png.read_bytes()).hexdigest() if png.is_file() else ""
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("route:")]
    layout = [ln for ln in p.stdout.splitlines() if ln.startswith(("canvas:", "nets:"))]
    rec = {"sha256": sha, "exit": p.returncode, "wall_s": round(wall, 2), "route_lines": lines,
           "layout_lines": layout}
    rec.update(parse_build_output(p.stdout))
    rec["wire_px"] = wire_pixels(png)
    return rec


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
    seeds = [int(x) for x in args.seeds.split(",")] if args.seeds else [None]
    keys = [(n, sd, n if sd is None else f"{n}@{sd}") for sd in seeds for n in levels]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = {k: ex.submit(build_level, args.label, n, sd, args.repo, args.cells) for n, sd, k in keys}
        for _, _, k in keys:
            r = results[k] = futs[k].result()
            print(f"{k:24s} exit {r['exit']} {r['wall_s']:8.1f} s  {r['sha256'][:12]}", flush=True)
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


TIME_TOL = 1.2   # acceptance: no level's build time more than 20% worse
TIME_FLOOR = 0.5  # seconds; smaller absolute differences are timer noise


def totals(d: dict) -> dict:
    t = {"canvas_px": 0, "crossings": 0, "wire_px": 0, "widenings": 0, "wall_s": 0.0}
    for r in d.values():
        for k in t:
            t[k] += r.get(k) or 0
    return t


def report(a: dict, b: dict, la: str, lb: str, ta: dict | None = None, tb: dict | None = None):
    """Markdown comparison of two recordings. `ta`/`tb` optionally override wall_s for the time check
    (e.g. --jobs 1 runs). Returns (text, levels regressing on canvas or crossings).

    Builds are compared per level, by the median over the level's seeds (keys `<level>@<seed>`), never seed by
    seed: a change to tiles or placement sends the annealer down a different path, so the same seed gives an
    unrelated placement and per-seed pairs are noise (2026-12-09: 12-seed sweep, docs/reports)."""
    keys = [k for k in a if k in b]
    ta, tb = ta or {}, tb or {}
    def wall(d, over, k):
        return (over[k] if k in over else d[k])["wall_s"]
    out = [f"### Totals ({len(keys)} builds)", "", f"| | {la} | {lb} |", "|---|---:|---:|"]
    A, B = totals({k: a[k] for k in keys}), totals({k: b[k] for k in keys})
    for k in ("canvas_px", "crossings", "wire_px", "widenings", "wall_s"):
        out.append(f"| {k} | {A[k]:g} | {B[k]:g} |")
    levels: dict[str, list[str]] = {}
    for k in keys:
        levels.setdefault(k.split("@")[0], []).append(k)
    out += ["", "Per level: medians over the seeds (widenings: sum).", "",
            f"| level | seeds | canvas {la} | {lb} | crossings {la} | {lb} | wire {la} | {lb} | widen {la} | {lb} "
            f"| wall_s {la} | {lb} |", "|---|" + "---:|" * 11]
    regress, slow, rows = [], [], {}
    for lv, ks in levels.items():
        med = lambda d, f: statistics.median(d[k][f] for k in ks)
        x = {f: med(a, f) for f in ("canvas_px", "crossings", "wire_px")}
        y = {f: med(b, f) for f in ("canvas_px", "crossings", "wire_px")}
        wa = statistics.median(wall(a, ta, k) for k in ks)
        wb = statistics.median(wall(b, tb, k) for k in ks)
        wid = sum(a[k]["widenings"] for k in ks), sum(b[k]["widenings"] for k in ks)
        rows[lv] = x, y
        out.append(f"| {lv} | {len(ks)} | {x['canvas_px']:g} | {y['canvas_px']:g} | {x['crossings']:g} | "
                   f"{y['crossings']:g} | {x['wire_px']:g} | {y['wire_px']:g} | {wid[0]} | {wid[1]} | "
                   f"{wa:.1f} | {wb:.1f} |")
        if y["canvas_px"] > x["canvas_px"] or y["crossings"] > x["crossings"]:
            regress.append(lv)
        if wb > wa * TIME_TOL and wb - wa > TIME_FLOOR:
            slow.append(f"{lv} ({wa:.1f} -> {wb:.1f} s median, +{(wb / wa - 1) * 100:.0f}%)")
    out += ["", "### Regressions (worse median canvas or crossings)", ""]
    out += [f"- {lv}: canvas {rows[lv][0]['canvas_px']:g} -> {rows[lv][1]['canvas_px']:g}, crossings "
            f"{rows[lv][0]['crossings']:g} -> {rows[lv][1]['crossings']:g}" for lv in regress] or ["- none"]
    out += ["", "### Slow levels (median build time more than 20% slower)", ""] + ([f"- {s}" for s in slow] or ["- none"])
    ok = lambda v: "PASS" if v else "FAIL"
    out += ["", f"**Verdict** vs {la}: canvas: {ok(B['canvas_px'] <= A['canvas_px'])} "
            f"({A['canvas_px']} -> {B['canvas_px']}); crossings: {ok(B['crossings'] <= A['crossings'])} "
            f"({A['crossings']} -> {B['crossings']}); time: {ok(not slow)} "
            f"({len(slow)} level(s) over +20%)"]
    return "\n".join(out) + "\n", regress


def report_cmd(args) -> int:
    load = lambda x: json.loads((BENCH / (x + ".json")).read_text(encoding="utf-8"))
    text, _ = report(load(args.a), load(args.b), args.a, args.b,
                     load(args.timing_a) if args.timing_a else None, load(args.timing_b) if args.timing_b else None)
    print(text, end="")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--levels", help="comma-separated subset (default: all 19)")
    r.add_argument("--jobs", type=int, default=1)
    r.add_argument("--stalls", action="store_true",
                   help="build in-process and report per routing attempt: converged, rounds, longest stall")
    r.add_argument("--seeds", help="comma-separated placement seeds; keys become <level>@<seed>")
    r.add_argument("--repo", help="build with cwd=PATH (e.g. a checkpoint worktree) instead of this repo")
    r.add_argument("--cells", help="cell tile directory passed to build --cells")
    rp = sub.add_parser("report")
    rp.add_argument("a")
    rp.add_argument("b")
    rp.add_argument("--timing-a", help="recording whose wall_s replaces A's for the time check (e.g. --jobs 1)")
    rp.add_argument("--timing-b")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    args = ap.parse_args(argv)
    return {"run": run, "compare": compare, "report": report_cmd}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

"""casynth CLI: `build` a Verilog design into a CA PNG for a level, or `check` a PNG against a level.

The only module that imports several components. Messages and reports go to stdout, ASCII only (argparse usage errors go to stderr).
Exit codes: 0 = the final check passes; 1 = bad input, port mismatch, synthesis error, failed check or a game
verdict other than PASS; 2 = routing did not converge; 3 = a design with state passed extraction and DRC but was not judged by the game
(`build`: CASYNTH_CA_CLI unset; `check`: no `--ca`).
Designs with state (sequential cells, or a NAND loop in a PNG checked without --netlist) skip the Python functional
check; the game judges them.
"""

import argparse
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from PIL import Image

from casynth.cagame import DEFAULT_TIMEOUT_SEC, CaCliError, find_ca_cli, run_ca_cli
from casynth.cells.library import load_library
from casynth.checker import check as checker
from casynth.common.bitmap import Bitmap
from casynth.common.celltypes import CELL_TYPES
from casynth.common.layout import Layout
from casynth.common.ports import match_netlist
from casynth.place import PlaceParams, initial_placement, row_widths, target_width, to_placement
from casynth.place.anneal import REFINE_TEMP, anneal, placement_cost
from casynth.place.widen import widen
from casynth.portspec import PortSpecError, load_level, parse_ports_arg
from casynth.render import render
from casynth.route.astar import resources_used
from casynth.route.lattice import build_lattice
from casynth.route.pathfinder import RouteParams, RoutingFailed, route_all
from casynth.synth.read_json import read_yosys_json
from casynth.synth.rsmatch import recognize_rs_latches
from casynth.synth.run import SynthError, synthesize

LAYER_MAGIC = (7, 11, 17)  # CA img.c:14-16, stored as 255 - alpha of the first pixels of row 0
MULTILAYER_MSG = "multi-layer PNG not supported in v1"
RGBA_MSG = "PNG must be 8-bit RGBA: Circuit Artist misreads other formats (see BUGS.md)"
MAX_REPORTED = 40  # overused node locations listed when routing fails


class CliError(Exception):
    pass


def say(msg: str = "") -> None:
    print(str(msg).encode("ascii", "backslashreplace").decode("ascii"))


def is_multilayer_png(path) -> bool:
    """True if the PNG carries CA's multi-layer magic (see docs/research/ca-rules.md section 1)."""
    with Image.open(path) as img:
        if img.width * img.height <= 4:
            return False
        rgba = img.convert("RGBA")
        alpha = [rgba.getpixel((k % rgba.width, k // rgba.width))[3] for k in range(3)]  # first pixels in memory
    return tuple(255 - a for a in alpha) == LAYER_MAGIC


def png_mode(path) -> str:
    with Image.open(path) as img:
        return img.mode


def non_negative(text: str) -> int:
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return n


def count_crossings(routes, terminals) -> int:
    """Nodes where one net passes straight horizontally and a different net straight vertically."""
    passes: dict = {}
    for net, rn in routes.items():
        for node, res in resources_used(rn.edges, terminals.get(net, ())).items():
            if len(res) == 1:
                passes.setdefault(node, set()).add(res)
    return sum(1 for res in passes.values() if len(res) == 2)


def _add_spec_args(ap: argparse.ArgumentParser) -> None:
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--level", help="CA level script (.lua) giving the ports and test cases")
    src.add_argument("--ports", help='port list "name:in|out:width,..." in declaration order')
    ap.add_argument("--netlist", help="yosys JSON netlist of CA cells")
    ap.add_argument("--top", default="top", help="top module (default: top)")


def _load_spec(args):
    try:
        return load_level(args.level) if args.level else parse_ports_arg(args.ports)
    except (OSError, PortSpecError) as e:
        raise CliError(f"cannot read the port spec: {e}")


def _read_netlist(path, top):
    """The netlist (synthesised or --netlist), with set/reset-pattern D latches turned into CA_RSLATCH."""
    try:
        nl = read_yosys_json(Path(path), top)
    except (OSError, ValueError, KeyError) as e:
        raise CliError(f"cannot read netlist {path}: {e}")
    return recognize_rs_latches(nl)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="casynth", description="Verilog -> Circuit Artist PNG")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="synthesize, place and route a design into a PNG, then check it")
    b.add_argument("design", help="Verilog source")
    _add_spec_args(b)
    b.add_argument("-o", "--out", required=True, help="output PNG")
    b.add_argument("--nand-only", action="store_true", help="map to NAND2 (plus ties) only")
    b.add_argument("--seed", type=int, default=1, help="placement seed (default: 1)")
    b.add_argument("--max-retries", type=non_negative, default=6,
                   help="widen-and-retry rounds after a routing failure (default: 6)")
    b.add_argument("--ca", action="store_true",
                   help="also judge the PNG in the real game via ca_cli (needs --level and env CASYNTH_CA_CLI; "
                        "designs with state always are)")
    b.add_argument("--ca-root", help="--root for ca_cli (a mod dir, e.g. <CA>/assets/default_mod) "
                                     "when the level imports shared scripts")
    b.add_argument("--cells", help="directory of cell tiles (*.tile) to build with (default: the repo's cells/)")
    b.add_argument("-v", "--verbose", action="store_true")

    c = sub.add_parser("check", help="check a PNG against a level")
    c.add_argument("png")
    _add_spec_args(c)
    c.add_argument("--vectors", type=int, default=256,
                   help="random vectors when checking against --netlist beyond 16 input bits (default: 256)")
    c.add_argument("--seed", type=int, default=0, help="seed of those vectors (default: 0)")
    c.add_argument("--ca", action="store_true",
                   help="also run the real game via ca_cli (needs --level and env CASYNTH_CA_CLI; "
                        "needs a desktop session)")
    c.add_argument("--ca-root", help="--root for ca_cli (a mod dir, e.g. <CA>/assets/default_mod) "
                                     "when the level imports shared scripts")
    return ap


def _cleanup_reporter(verbose: bool):
    """With -v, one line per successful router clean-up; None (nothing reported) otherwise."""
    if not verbose:
        return None

    def report(rnd: int, ok: bool, reroutes: int, seconds: float) -> None:
        if ok:
            say(f"route: clean-up at round {rnd} fixed it in {reroutes} reroute(s), {seconds:.2f} s")
    return report


def build(args) -> int:
    if Path(args.out).suffix.lower() != ".png":
        raise CliError(f"output file {args.out} must have a .png extension")
    spec = _load_spec(args)
    cli = None
    if args.ca:
        if not args.level:
            raise CliError("--ca needs --level (the game runs the level script)")
        cli = _game_cli(required=True)
    if args.netlist:
        nl = _read_netlist(args.netlist, args.top)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / "netlist.json"
            try:
                synthesize(Path(args.design), json_path, args.top, args.nand_only)
            except SynthError as e:
                raise CliError(str(e))
            nl = _read_netlist(json_path, args.top)
    stateful = _has_state(nl)
    if stateful:  # the game judges it: check what it needs before place and route
        if not args.level:
            raise CliError("a design with state needs --level (the game judges it)")
        cli = cli or _game_cli(required=False)

    mismatch = match_netlist(spec, nl)
    if mismatch:
        say("error: the design's ports do not match the level:")
        for m in mismatch:
            say("  " + m)
        return 1

    if args.cells is not None and not Path(args.cells).is_dir():
        raise CliError(f"--cells: no such directory: {args.cells}")
    try:
        tiles = load_library(Path(args.cells) if args.cells else None)
    except ValueError as e:
        raise CliError(f"bad tile: {e}") from None
    missing = sorted({c.type for c in nl.cells} - set(tiles))
    if missing:
        raise CliError("no tile for cell type(s): " + ", ".join(missing))
    params = PlaceParams(seed=args.seed)
    plan = initial_placement(nl, tiles, spec, params)
    plan = _anneal(nl, tiles, spec, plan, params, None, args.verbose)
    if args.verbose:
        say(f"place: {len(plan.rows)} row(s), widths "
            + " ".join(str(w) for w in row_widths(plan, nl, tiles, params))
            + f" px (target {target_width(nl, tiles, params)} px)")
    attempt = 0
    while True:
        pl = to_placement(nl, tiles, spec, plan, params)
        lat = build_lattice(pl, tiles, nl, spec)
        t0 = time.monotonic()
        try:
            routes = route_all(lat, RouteParams(), on_cleanup=_cleanup_reporter(args.verbose))
            break
        except RoutingFailed as e:
            failure = e
        if args.verbose:
            say(f"route: attempt {attempt + 1} failed in {time.monotonic() - t0:.2f} s, "
                f"{len(failure.overused)} overused node(s)")
        if attempt >= args.max_retries:
            say(f"error: routing did not converge after {attempt + 1} attempt(s); "
                f"{len(failure.overused)} overused node(s) at pixel(s):")
            say("  " + " ".join(f"({2 * i}, {2 * j})" for i, j in failure.overused[:MAX_REPORTED]))
            if len(failure.overused) > MAX_REPORTED:
                say(f"  ... and {len(failure.overused) - MAX_REPORTED} more")
            return 2
        attempt += 1
        plan = widen(plan, pl, failure.overused, nl, tiles, params)
        plan = _anneal(nl, tiles, spec, plan, params, REFINE_TEMP, args.verbose)
    if args.verbose:
        say(f"route: {len(routes)} net(s) in {time.monotonic() - t0:.2f} s"
            + (f" after {attempt} widening(s)" if attempt else ""))

    bmp = render(Layout(pl, routes), tiles, nl, spec)
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        bmp.save_png(out)
    except (OSError, ValueError) as e:
        raise CliError(f"cannot write {out}: {e}")
    report = checker.check(Bitmap.from_png(out), spec, nl, functional=not stateful)

    types = Counter(c.type for c in nl.cells)
    say(f"cells:   {len(nl.cells)} (" + ", ".join(f"{t} {n}" for t, n in sorted(types.items())) + ")")
    say(f"nets:    {len(routes)} routed, {count_crossings(routes, lat.terminals)} crossing(s)")
    say(f"canvas:  {bmp.w}x{bmp.h} px -> {out}")
    say(checker.format_report(report))
    if not report.ok:
        return 1
    if stateful and cli is None:
        say("UNVERIFIED: set CASYNTH_CA_CLI to judge this design in the game")
        return 3
    if cli is None:
        return 0
    return 0 if _run_game(out, Path(args.level), cli, args.ca_root) else 1


def _has_state(nl) -> bool:
    return any(CELL_TYPES[c.type].sequential for c in nl.cells)


def _game_cli(required: bool):
    """CASYNTH_CA_CLI, checked to name an existing program; None if unset and not required."""
    cli = find_ca_cli()
    if not cli:
        if required:
            raise CliError("CASYNTH_CA_CLI is not set (path to ca_cli)")
        return None
    if not (Path(cli).is_file() or shutil.which(cli)):
        raise CliError(f"CASYNTH_CA_CLI {cli} does not exist (path to ca_cli)")
    return cli


def _anneal(nl, tiles, spec, plan, params, t_start, verbose):
    t0 = time.monotonic()
    out = anneal(nl, tiles, spec, plan, params, t_start)
    if verbose:
        say(f"anneal{' (refine)' if t_start is not None else ''}: cost "
            f"{placement_cost(nl, tiles, spec, plan, params):.0f} -> "
            f"{placement_cost(nl, tiles, spec, out, params):.0f} in {time.monotonic() - t0:.2f} s")
    return out


def check_png(args) -> int:
    cli = None
    if args.ca:
        if not args.level:
            raise CliError("--ca needs --level (the game runs the level script)")
        cli = find_ca_cli()
        if not cli:
            raise CliError("CASYNTH_CA_CLI is not set (path to ca_cli)")
    code = _check_python(args)
    if cli is None:
        return code
    return 0 if code == 0 and _run_game(Path(args.png), Path(args.level), cli, args.ca_root) else 1


def _run_game(png: Path, level: Path, cli, ca_root) -> bool:
    """Runs the PNG in the game, prints `CA: <result line>` (and the `CA| ` details unless it passed); True on PASS."""
    try:
        res = run_ca_cli(png, level, cli, root=Path(ca_root) if ca_root else None)
    except CaCliError as e:
        raise CliError(f"cannot run CASYNTH_CA_CLI {cli}: {e}")
    passed = res.code == 0 and res.verdict == "PASS"
    if not passed:
        _say_ca_details(res)
    if res.result_line:
        say(f"CA: {res.result_line}")
    elif res.verdict == "TIMEOUT" and res.code == -1:
        say(f"CA: timed out after {DEFAULT_TIMEOUT_SEC:g} s")
    else:
        say(f"CA: no result (exit {res.code})")
    return passed


def _say_ca_details(res) -> None:
    """Shows what ca_cli printed besides the RESULT line (FAIL cases, Lua errors, stderr), prefixed `CA| `."""
    enc = getattr(sys.stdout, "encoding", None) or "ascii"
    lines = [ln for ln in res.stdout.splitlines() if not ln.startswith("RESULT: ")] + res.stderr.splitlines()
    for ln in lines:
        if ln.strip():
            say("CA| " + ln.rstrip().encode(enc, "replace").decode(enc))


def _check_python(args) -> int:
    spec = _load_spec(args)
    nl = _read_netlist(args.netlist, args.top) if args.netlist else None
    if nl is not None:
        mismatch = match_netlist(spec, nl)
        if mismatch:
            say("error: the netlist's ports do not match the spec:")
            for m in mismatch:
                say("  " + m)
            return 1
    try:
        multilayer = is_multilayer_png(args.png)
        mode = png_mode(args.png)
    except (OSError, ValueError) as e:
        raise CliError(f"cannot read {args.png}: {e}")
    if multilayer:
        say(f"error: {args.png}: {MULTILAYER_MSG}")
        return 1
    if mode != "RGBA":
        say(f"error: {args.png}: {RGBA_MSG}")
        return 1
    # Without a reference netlist (functional=None) a loop through NAND gates in the PNG means state, which only
    # the game can judge.
    functional = not _has_state(nl) if nl is not None else None
    try:
        report = checker.check(Bitmap.from_png(args.png), spec, nl, args.vectors, args.seed, functional)
    except ValueError as e:  # a combinational design, a level without test cases and no --netlist
        raise CliError(str(e))
    say(checker.format_report(report))
    if not report.ok:
        return 1
    if not report.functional and not args.ca:
        say("UNVERIFIED: set CASYNTH_CA_CLI and rerun with --ca to judge this design in the game")
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    try:
        return build(args) if args.cmd == "build" else check_png(args)
    except CliError as e:
        say(f"error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

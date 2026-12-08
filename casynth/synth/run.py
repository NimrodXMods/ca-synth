"""Run yosys: Verilog -> JSON netlist of CA cells."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
DEFAULT_YOSYS = "R:/oss-cad-suite/bin/yosys.exe"


class SynthError(Exception):
    pass


def find_yosys() -> str | None:
    """Path of the yosys executable: $CASYNTH_YOSYS, else yosys on PATH, else None."""
    env = os.environ.get("CASYNTH_YOSYS")
    if env:
        return env if os.path.isfile(env) else None
    return shutil.which("yosys")


def _yosys_env(yosys: str) -> dict[str, str]:
    # The OSS CAD Suite's yosys.exe needs its bin and lib dirs on PATH (else it exits with a
    # missing-DLL status 0xC0000135) when started outside environment.bat.
    env = dict(os.environ)
    root = Path(yosys).resolve().parent.parent
    extra = [str(d) for d in (root / "bin", root / "lib") if d.is_dir()]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return env


def _ys_path(p: Path) -> str:
    return str(Path(p).resolve()).replace("\\", "/")


def synthesize(verilog: Path, out_json: Path, top: str = "top", nand_only: bool = False) -> None:
    yosys = find_yosys()
    if yosys is None:
        raise SynthError("yosys not found (set CASYNTH_YOSYS or put yosys on PATH)")
    genlib = _HERE / ("ca_nand.genlib" if nand_only else "ca_cells.genlib")
    script = (_HERE / "synth.ys.tmpl").read_text(encoding="utf-8").format(
        verilog=_ys_path(verilog), top=top, genlib=_ys_path(genlib), json=_ys_path(out_json))
    with tempfile.TemporaryDirectory() as tmp:
        ys = Path(tmp) / "synth.ys"
        ys.write_text(script, encoding="utf-8")
        try:
            proc = subprocess.run([yosys, "-s", _ys_path(ys)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=_yosys_env(yosys))
        except OSError as e:
            raise SynthError("cannot run yosys: %s" % e)
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-30:])
        raise SynthError("yosys failed (exit %d):\n%s" % (proc.returncode, tail))

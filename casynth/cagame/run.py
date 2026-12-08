"""Runner for `ca_cli [--hidden] [--quiet] [--root DIR] <script.lua> <design.png>`.

Exit codes of ca_cli: 0 PASS, 1 FAIL, 2 CIRCUIT_ERROR, 3 LUA_ERROR, 4 TIMEOUT, 5 ABORTED, 64 usage.
The last stdout line starting "RESULT: " carries the verdict.
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

RESULT_PREFIX = "RESULT: "
DEFAULT_TIMEOUT_SEC = 300.0


class CaCliError(Exception):
    """ca_cli could not be started (missing file, not executable, ...)."""


@dataclass(frozen=True)
class CaResult:
    code: int
    verdict: str
    result_line: str
    stdout: str
    stderr: str


def find_ca_cli() -> str | None:
    """The ca_cli executable named by env CASYNTH_CA_CLI, or None if unset or empty."""
    return os.environ.get("CASYNTH_CA_CLI") or None


def _infer_root(script: Path) -> Path | None:
    """Nearest ancestor directory of the script named default_mod (case-insensitive), else None."""
    for d in Path(script).absolute().parents:
        if d.name.lower() == "default_mod":
            return d
    return None


def run_ca_cli(png: Path, script: Path, cli: str | list[str], *, root: Path | None = None,
               timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> CaResult:
    argv = [cli] if isinstance(cli, str) else list(cli)
    argv += ["--hidden", "--quiet"]
    if root is None:
        root = _infer_root(script)
    if root is not None:
        argv += ["--root", str(root)]
    argv += [str(script), str(png)]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout_sec)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return CaResult(-1, "TIMEOUT", "", out, err)
    except OSError as e:
        raise CaCliError(str(e)) from e
    line = ""
    for ln in p.stdout.splitlines():
        if ln.startswith(RESULT_PREFIX):
            line = ln.rstrip()
    toks = line.split()
    verdict = toks[1] if len(toks) > 1 else "NO_RESULT"
    return CaResult(p.returncode, verdict, line, p.stdout, p.stderr)

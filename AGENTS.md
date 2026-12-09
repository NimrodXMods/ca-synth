# AGENTS.md

Shared notes for every agent harness (Claude Code, Cursor, opencode, Codex, ...).

**Notes policy:** everything not specific to one harness lives here: layout, commands, workflow, conventions,
environment facts. `CLAUDE.md` holds only Claude Code-specific notes and imports this file; non-Claude agents treat
`CLAUDE.md` as read-only and write here or in their own vendor file. Harness-agnostic skills/agents/prompts go in
`.agents/`; vendor-specific files go in the vendor's directory (`.claude/`, `.cursor/`, ...), which symlinks
(relative) into `.agents/` rather than copying.

## What this is

A Verilog → Circuit Artist (CA) flow. CA "hardware" is a PNG: black = no wire, any other color = wire. Simulation
behavior comes only from pixel adjacency (connect vs. cross) and a fixed NAND primitive.

**Source of truth for CA rules:** https://github.com/lets-all-be-stupid-forever/circuit-artist (clone at
`R:\gitrepos\circuit-artist`; since 2026-12-07 it is the user's fork working copy: `origin` =
https://github.com/NimrodXMods/circuit-artist, `upstream` = the original; the `ca_cli` runner is developed there on
a branch, to be offered upstream as a PR (the user, 2026-12-07). Treat its `main` as the rules reference; don't edit it
from ca-synth work). The distilled rules with source citations are in
`docs/research/ca-rules.md` — read it before touching anything that emits pixels.
Player-side references (the user's own CA guides, and the Workshop with larger designs as PNGs; the user, 2026-12-07):
https://steamcommunity.com/sharedfiles/filedetails/?id=3737821179,
https://steamcommunity.com/sharedfiles/filedetails/?id=3737071077,
https://steamcommunity.com/app/3139580/workshop/.

**Status: v2 flow works** (`casynth` package; the pre-redesign experiment `ca_place_route.py` was removed in v1).
All 10 v1 kernel levels pass in CA (the user, 2026-12-07); see `TODO.md` for level, commit and result. v2 (merged
into `main` 2026-12-08; `v1-flow` keeps the v1 snapshot) adds row placement and sequential cells: the 9 memory-chapter
levels (`latch_door` ... `npu1`) pass in the game via `ca_cli`; the user's own in-game check is pending (`TODO.md`). Background in `docs/research/`:
- `ca-rules.md` - wire/crossing/NAND/IO-pin/sim rules, and the bugs found in the old `ca_place_route.py`.
- `cell-library.md` - cell-type decision (NAND2 base + small macro library + sequential tiles).
- `pnr-algorithms.md` - placement/routing survey. Reference PnR code is shallow-cloned at `R:\gitrepos\pnr-refs\`.

The specs are `docs/superpowers/specs/2026-12-07-ca-synth-v1-design.md` and `2026-12-08-ca-synth-v2-design.md`
(row placement, sequential cells); the archived plans `docs/plans/2026-12-ca-synth-v1.md` and `2026-12-ca-synth-v2.md`.
Open work is in `TODO.md`; upstream tool bugs in `BUGS.md`.

## Pipeline

`python -m casynth build|check` (`casynth/__main__.py`, the only module importing several components). Stages:
`portspec` (level `.lua` / `--ports` -> ports + pin pixels) -> `synth` (yosys + ABC with `ca_cells.genlib`, or
`ca_nand.genlib` for `--nand-only`; flip-flops/latches via `dfflegalize` + `ca_seq_map.v`; reads `write_json`, then
`rsmatch` turns set/reset D latches into `CA_RSLATCH`) -> `cells` (tiles in `cells/*.tile`) -> `place` (rows of
cells, each in its own rectangle (`RowPlan`): logic-depth initial rows + simulated annealing with a row-balance term) ->
`route` (2-px lattice, A*, PathFinder with crossings, inputs-north/outputs-south bias; on failure widen grows the
row/cell gaps near the overused nodes, then a refine anneal) -> `render` (RGBA PNG) -> `checker` (extract + DRC +
vector evaluation; the evaluation is skipped for designs with state) -> `cagame` (`ca_cli` runs the PNG in the real
game: the judge for designs with state, optional otherwise (`--ca`); needs a desktop session). `common/` holds shared
types. Examples are in `examples/*.v` (the 10 v1 + 9 v2 levels, top module `top`);
`tests/fixtures/netlists/` has pre-synthesized JSON so tests don't need yosys.

## Commands

Requires Python 3.10+ and Pillow; yosys via OSS CAD Suite for synthesis.

```bat
set CASYNTH_YOSYS=R:/oss-cad-suite/bin/yosys.exe
python -m casynth build examples/halfadder.v --level ..\circuit-artist\assets\default_mod\levels\kernels\halfadder.lua -o out\halfadder.png [--netlist J] [--nand-only] [--seed N] [--max-retries N] [--ca] [--ca-root R] [--cells DIR] [-v]
python -m casynth check out\halfadder.png (--level L | --ports "a:in:1,b:in:1,s:out:1") [--netlist J] [--ca] [--ca-root R]
python -m unittest discover -s tests -t . -v
python tools/bench_routes.py run --label L [--levels a,b] [--jobs N] [--stalls]   (-> out/bench/L.json: sha256, exit, wall_s per level)
python tools/bench_routes.py compare A B   (same/DIFF per level, exit 1 on any DIFF; identical PNG hashes are the check for result-preserving router changes)
python -m casynth check out\halfadder.png --level L --ca [--ca-root <CA>/assets/default_mod]   (real game via ca_cli; needs CASYNTH_CA_CLI)
```

Env vars: `CASYNTH_CA_CLI` (path to the fork's `ca_cli` exe, e.g. `R:/gitrepos/circuit-artist-cli/build/ca_cli.exe`; enables `check --ca` and `tests/test_ca_e2e.py`, which run the real game simulator and need a desktop session; `run_ca_cli` passes `--root` automatically when the level script sits under a `default_mod` directory (e.g. the CA clone's kernels); scripts elsewhere that `Import "shared/..."` need `--ca-root <CA>/assets/default_mod`), `CASYNTH_YOSYS` (yosys exe; falls back to `yosys` on PATH), `CASYNTH_CA_REPO` (used by the tests to locate the CA clone, default `../circuit-artist`; the CLI itself takes `--level` paths).
Also `--top NAME` (default `top`) on both commands; `check` takes `--vectors N` (default 256, random vectors beyond 16 input bits) and `--seed N`; `build --cells DIR` loads the tiles from DIR instead of `cells/` (to compare tile variants).
`build` and `check` exit 0 on a passing final check; 1 on bad input/port mismatch/failed check, or a game verdict
other than PASS (FAIL, CIRCUIT_ERROR, LUA_ERROR, TIMEOUT, ABORTED, or no `RESULT:` line); 2 (`build`) if routing
didn't converge; 3 **unverified**: a design with state passed extraction and DRC but the game did not judge it
(`build`: `CASYNTH_CA_CLI` is not set; `check`: no `--ca`). For a design with state the final check is the game, so
`build` needs `--level`: with `--ports` alone it is refused once synthesis (or `--netlist`) shows state, before
placement; a `CASYNTH_CA_CLI` that names no existing file is refused at the same point. `build --ca` sends a
combinational design to the game too. `--ca-root` is independent of `--ca`: `build` also uses it when it judges a
design with state without `--ca`.
`CA: RESULT: ...` / `CA| ...` lines show the game's verdict and output.
`out/` is git-ignored.

**yosys from Python (`casynth/synth`):** `R:/oss-cad-suite/bin/yosys.exe` started directly (no
`environment.bat`) dies with exit 0xC0000135 (missing DLL) unless `R:/oss-cad-suite/bin` and `.../lib` are on
`PATH`; `casynth.synth.run` adds both to the subprocess env, so set only `CASYNTH_YOSYS` and run Python from a plain
shell. Its ABC (`&nf`, the default `abc -genlib` script) segfaults on a genlib that lacks constant gates or a buffer
gate, so `ca_cells.genlib` has `CA_TIE0`/`CA_TIE1` (`Y=CONST0/1`) and `ca_nand.genlib` also has `CA_BUF` at area 100
(never chosen). Outputs wired straight to inputs and constants appear as bare nets / `"0"`/`"1"` bits in the JSON (no
cell).

**Sequential cells (v2):** `CA_DFF` (rising edge), `CA_DLATCH` (transparent while E=1) and `CA_RSLATCH` (set-dominant;
S=R=1 released to 0,0 races) are fixed tiles copied from the first, single-layer row of the user's reference image
(the image is a 2-layer CA PNG; spec section 3). Synthesis: `dfflegalize` turns every yosys flip-flop into `$_DFF_P_`
(enables and synchronous resets become logic in front of D) and every latch into `$_DLATCH_P_`; negative-edge
flip-flops, async set/reset and initial values (`reg q = 0`) fail with a clear `SynthError` (use posedge and a
synchronous reset). yosys folds an inverted clock into a negative-edge flip-flop (`posedge ~(a | b)` becomes
`$_DFF_N_`): instantiate the gate (`CA_NOR2`) to keep the clock positive (`examples/combo_detector.v`). Every cell
in `casynth/synth/ca_cells_lib.v` can be instantiated by name (`CA_RSLATCH u(.S(s), .R(r), .Q(q));`) and passes
through synthesis untouched (technology primitives by name; the user, 2026-12-08); `rsmatch` only looks at latches
yosys mapped (cell names starting `$`), never at a user's instance. `rsmatch` (RS-latch recognition; the user,
2026-12-08) recognises a plain `always @*` set/reset latch only when S and R are direct signals (circuit inputs or
flip-flop/latch outputs); a computed S/R stays a `CA_DLATCH` with E = S|R, D = S, which races in the game:
instantiate `CA_RSLATCH` there. The logic-depth DFS treats sequential outputs like circuit inputs (depth 0), so
feedback through a flip-flop is not a loop. The checker cannot simulate state (extraction + DRC only,
`functional: not checked`); the game judges (option A; the user, 2026-12-08). `check` treats a design as having
state when `--netlist` has a sequential cell or, without `--netlist`, when the PNG has a loop through NAND gates (so
a true combinational loop is reported unverified too, not as a failure). Clocked levels change data in a CLK=0 row and raise CLK in the next row,
so logic in front of D has a whole row to settle; levels without a clock (`photo`, `combo_detector`) need a clock
derived from an input that does not race D (see those examples). Power-up: flip-flops and latches start X
(unknown), not 0, and CA reads an X output bit as 0 (`docs/research/ca-rules.md`, IO pins and loops). A test row
that expects 0 before any clock edge passes only because of that read: `npu1`'s first row (rst=1, clk=0, y=0)
is such a row, so it says nothing about the reset path.

**Row placement (v2):** cells sit in rows, each in its own rectangle (tile + gutter), row height = its tallest cell
(the user, 2026-12-08); initial rows by logic depth (left to right); the annealer swaps/moves/rotates cells with
HPWL + RUDY congestion + crossing proxy + a row-balance term, and no other area term (the user, 2026-12-08). The
annealer takes seconds; routing dominates: `npu1` (62 cells, 71 nets) builds in about 50 s (205 s before the router speed-up): a first
routing attempt that fails takes about 37 s, then one widening routes in about 9 s (2026-12-08). `RouteParams.patience`
(stop an attempt after N rounds without a new best) is opt-in (default `None`): no single value fits, since
`adder4bit` sits at score 2 for 40 rounds and then converges while `npu1`'s first attempt stalls for good (the user,
2026-12-08).

**CA fork worktree (`ca_cli`):** draft PR #21 upstream (https://github.com/lets-all-be-stupid-forever/circuit-artist/pull/21) tracks `feat/ca-cli`; commit any ca_cli change there and push to the fork so it lands in the PR; don't merge it into the fork's main (the user, 2026-12-08). `R:\gitrepos\circuit-artist-cli`, branch `feat/ca-cli` (pushed to the fork as `feat/ca-cli`; from the fork's
`origin/main`; the clone at `R:\gitrepos\circuit-artist` stays on `main` as the rules reference). Build (PowerShell;
works on the unmodified game too, ~4 min cold):
`cmd /c '"C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" >nul && cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCA_CLI_TESTS=ON && cmake --build build'` (`-DCA_CLI_TESTS=ON` is needed to build/register the tests);
tests: same prefix, then `ctest --test-dir build --output-on-failure` (`-L unit` = no-GL unit tests only, `-LE window` = skip visible-window cases).
`check --ca` trusts exit code **and** the `RESULT:` line (PASS needs both; anything else prints the CLI output as `CA| ...`). Outputs: `build\ca.exe`, `build\ca_cli.exe`.
Spec: `docs/superpowers/specs/2026-12-07-ca-cli-design.md`; plan: `docs/plans/2026-12-ca-cli.md`.

## Decisions

- Output PNGs must be RGBA (alpha 255): CA's desktop loader misreads RGB PNGs (BUGS.md).
- CA IO pins: both input and output pins sit at the upper left of the image, outputs below the inputs; the sim
  doesn't currently let you choose pin placement.
- Treat the `RIGHT` port side as not working; place every port on the left edge (x=0) until proven otherwise.
  (the user, 2026-12-07)
- Port direction is named from the Lua script's side: `AddPortOut` = Lua drives = **circuit input**;
  `AddPortIn` = Lua reads = **circuit output**. Left-edge pin y: first port starts at y=4, bit i at y+2i
  (bit 0 on top), next port starts at previous port's last pin + 8; ins and outs share one sequence in
  declaration order (`level_api.c:9-34`, see `docs/research/ca-rules.md`). Preferred routing: inputs fan in from the north (along the top),
  outputs leave to the south (along the bottom) — not east-in/west-out. (the user, 2026-12-07)
- Rebuild cap (the user, 2026-12-08): an agent rebuilding a design after failures stops after at most 10 rebuilds per
  design, counting game FAILs, routing failures and any other failed attempt. It then reports the last Verilog, the
  last PNG, the full output of the last `ca_cli` run, and one line per attempt. It stops early if a failure repeats
  unchanged after a fix that should have changed it, since that suggests a tool or game glitch.
- The game judges designs with state (option A; the user, 2026-12-08): the Python checker does extraction and DRC
  only for them, and `build`/`check` never report one as passing unless `ca_cli` ran it and said PASS; without the
  game they exit 3 (unverified).
- Sequential cells (the user, 2026-12-08): set/reset latches written as plain `always @*` are recognised as
  `CA_RSLATCH` (`rsmatch`); every CA cell can also be instantiated by name as a technology primitive and passes
  through synthesis untouched.
- Row placement (the user, 2026-12-08): cells sit in rows, each in its own rectangle, row height = its tallest cell;
  the annealer has no area term other than the row-balance term.

## Standing policies

- **Secrets:** never print or read a key/token/passphrase into context or paste one into a commit/log; check
  existence with `ls -l`/`wc -c` only. If one leaks into context, say so and rotate it. Commit secrets only
  encrypted (e.g. GnuPG symmetric `<name>.pgp` + a `keys.sh encrypt|decrypt` script, passphrase from env var;
  decrypted files git-ignored, mode 600).
- **Git pushes:** on "fetch first" rejection, rebase your unpushed commits (`git pull --rebase`) and push again;
  never force-push over others' commits.
- **Keep notes alive:** record new setup facts/quirks/workarounds here (or `CLAUDE.md` if Claude-only) before a
  session ends. Mark user decisions with who and when. Open work → `TODO.md`; upstream bugs → `BUGS.md` (what,
  where, evidence, status suspected/confirmed/fixed, workaround).
- **Plans:** finished plans go in `docs/plans/YYYY-MM-<topic>.md`. "Archiving the plan" = move the working plan file
  there (copy, then remove original), commit and push.
- **Dependencies/structure:** prefer the standard library with no install step; the only accepted dependency so far
  is Pillow (PNG I/O). Record why for any new one. Code shared by several components goes in `common/`; a component
  imports only itself and `common/`.

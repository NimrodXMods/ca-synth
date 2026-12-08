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

**Source of truth for CA rules:** https://github.com/lets-all-be-stupid-forever/circuit-artist (a read-only clone is
expected at `R:\gitrepos\circuit-artist`). The distilled rules with source citations are in
`docs/research/ca-rules.md` — read it before touching anything that emits pixels.
Player-side references (the user's own CA guides, and the Workshop with larger designs as PNGs; the user, 2026-12-07):
https://steamcommunity.com/sharedfiles/filedetails/?id=3737821179,
https://steamcommunity.com/sharedfiles/filedetails/?id=3737071077,
https://steamcommunity.com/app/3139580/workshop/.

**Status: broken, being redesigned.** Research for the redesign is in `docs/research/`:
- `ca-rules.md` — wire/crossing/NAND/IO-pin/sim rules, and the bugs found in `ca_place_route.py`.
- `cell-library.md` — cell-type decision (NAND2 base + small macro library + sequential tiles).
- `pnr-algorithms.md` — placement/routing survey and recommended approach. Reference PnR code is shallow-cloned
  at `R:\gitrepos\pnr-refs\` (nextpnr, qrouter, graywolf).

Open work is in `TODO.md`; upstream tool bugs in `BUGS.md`.

## Current pipeline (pre-redesign)

1. **Synthesis (yosys)** — `synth.ys`: reads `design.v` (top `top`, a half adder), `synth`,
   `abc -genlib NAND2.genlib`, then `techmap -map inv_to_nand.v` folds `inv` into `NAND2(a,a)`, flattens, writes
   `nand_netlist.{v,blif,json}`. Expected `stat`: 7 NAND2, 0 inverters. `not_to_nand.v` is an unused alternative
   techmap.
2. **Place & route** — `ca_place_route.py` (BLIF → PNG): `BlifParser` → `Placer` → `RouteEngine` (`MazeRouter` etc.)
   → `Canvas` stamping `GateStamp`s; `CaPlaceRoute` orchestrates.

`nand_netlist.*` and `tb_top.vvp` are generated artifacts.

## Commands

Requires OSS CAD Suite (on this machine: `R:\oss-cad-suite\environment.bat`) and Pillow.

```bat
call R:\oss-cad-suite\environment.bat
yosys synth.ys
python ca_place_route.py nand_netlist.blif -o circuit.png [--channel N] [-v]
```

`run.bat` `cd`s to a stale path — see `TODO.md`. No automated tests yet.

**yosys from Python (new flow, `casynth/synth`):** `R:/oss-cad-suite/bin/yosys.exe` started directly (no
`environment.bat`) dies with exit 0xC0000135 (missing DLL) unless `R:/oss-cad-suite/bin` and `.../lib` are on
`PATH`; `casynth.synth.run` adds both to the subprocess env, so set only `CASYNTH_YOSYS=R:/oss-cad-suite/bin/yosys.exe`
and run Python from a plain shell. Its ABC (`&nf`, the default `abc -genlib` script) segfaults on a genlib that lacks
constant gates or a buffer gate, so `ca_cells.genlib` has `CA_TIE0`/`CA_TIE1` (`Y=CONST0/1`) and `ca_nand.genlib`
also has `CA_BUF` at area 100 (never chosen). Outputs wired straight to inputs and constants appear as bare nets /
`"0"`/`"1"` bits in the JSON (no cell).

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

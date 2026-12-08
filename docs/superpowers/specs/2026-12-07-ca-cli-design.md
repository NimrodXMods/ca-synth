# Circuit Artist command-line runner (`ca_cli`) — design

**Status:** draft for the user's review (2026-12-07); builder check done.
**Where it's built:** the user's fork of Circuit Artist, https://github.com/NimrodXMods/circuit-artist (local clone
`R:\gitrepos\circuit-artist`, `origin` = fork, `upstream` = lets-all-be-stupid-forever/circuit-artist), on a feature
branch, offered upstream as a pull request. This document lives in ca-synth so the fork's PR carries only the CLI.

## 1. Why

ca-synth generates Circuit Artist (CA) PNGs. Today a design is accepted only when the user loads each PNG into the
game by hand. That doesn't scale to more and bigger designs, and v2's sequential (clocked) designs need CA's real
timing, which ca-synth's own Python checker (zero-delay) does not model. A command-line program that runs CA's real
simulator and level script on a PNG, prints the script's output and exits 0/non-0 turns manual acceptance into an
automated test, with the game itself as the judge.

Success: `ca_cli <script.lua> <design.png>` gives the same pass/fail verdict the game gives for that level and image,
without any manual step; ca-synth's tests can call it.

## 2. Goals, non-goals, anti-goals

Goals
- G1. Run any level script — a built-in level's own `.lua` file, or a user-written test script anywhere on disk —
  against a PNG, using the game's own image loader, compiler, simulator and Lua level API.
- G2. Exit code: 0 = level passed; non-zero = failed, with distinct codes per failure kind (§6.6).
- G3. Everything the script `print`s goes to stdout; the CLI ends with one machine-readable result line.
- G4. A window shows only the circuit with live wire states (the game's simulation view): no sidebar, menus, level
  panel or overlays. `--hidden` hides it; `--pause` keeps it open after the result until closed (window X or Esc).
- G5. Purely additive to CA (new files plus a CMake target), so the PR is easy to accept and cannot break the game.

Non-goals
- Truly headless (no window/GPU). The simulator creates GPU textures; splitting that out is a later upstream topic.
- Editing, the level-select UI, progress/achievements, Steam/Discord, sound.
- Multi-PNG batch runs in one process (v1: one run per process; ca-synth can loop).
- Running under Emscripten/WASM.

Anti-goals (would be a failure even if it "works")
- A verdict that differs from the game's for the same script + PNG (e.g. different sandbox, different import roots,
  different image decoding).
- Changing game behaviour for players (except an optional extra `print` in shared Lua, §6.5).
- Requiring a display-less environment hack for normal local use.

Platforms (Claude's call, 2026-12-07): Windows desktop is the target; it should also build and run on a Linux/macOS
desktop with a display, as the game does. Display-less containers (e.g. Claude Code on the web) are out of scope;
ca-synth tests that need `ca_cli` skip when it isn't configured (§6.9).

## 3. Constraints (from the CA source, 2026-12-07; citations relative to the CA repo)

- CA is GPLv3; the CLI is part of the fork. ca-synth only invokes the built executable as a subprocess.
- `ca_lib` (CMakeLists.txt ~:204) is a static library of everything except `src/main.c`; nothing in it needs a symbol
  from `main.c`. The game exe is a Windows GUI-subsystem program (`main.c:13`); the CLI must be a console program.
- `paths_init()` (`paths.c:33`) resolves the asset root from `$CA_ASSET_DIR` or `../assets` relative to the cwd and
  `exit(1)`s if missing. Data dir: `$CA_DATA_DIR` or `..` (created if absent).
- Required init for sim + rendering: `paths_init`, `InitWindow` (GL context), `init_common_globals` (loads
  `imgs/sprite4.png`, UI scale), `shaders_init`. Not needed: audio, i18n, game registry, fonts, widgets.
  `init_game_registry` must not be relied on; `is_circuit_neon_on()` dereferences it — pass `use_neon` explicitly.
- Image loading must mirror the game: `LoadImage` → `ImageFormat(R8G8B8A8)` (the game's desktop path omits this —
  BUGS.md in ca-synth; the CLI converts, see §6.2 decision) → `image_decode_layers` (multi-layer magic) →
  `ensure_size_multiple_of(…, 8)` for one layer → `clone_texture_from_image` per layer. Keep images/textures alive
  until `sim_destroy`.
- Levels: `LevelDef` (`game_registry.h:70-100`) needs non-NULL with `kernel` (script path), `folder` (root for
  `Import`/`LoadTexture`) and `is_campaign = false` (true would write progress, play sounds, need `ldef->group`).
  `lua_level_create` reads `ldef->kernel`. `Import(p)` tries `folder/p[.lua]` (escapes rejected), then
  `<assets>/lua_shared/p`. Built-in kernels do `Import "shared/comb_level.lua"`, which lives in
  `<assets>/default_mod/shared/`, so their `folder` must be `<assets>/default_mod`.
- Sandbox: `lua_load_kernel` always calls `init_level_lua(lvl, false)` — every level, campaign or custom, runs
  without `io`, `os`, `require`, `dofile`, `loadfile`, `debug`. Lua `print` is not overridden (goes to C stdout).
- Sim start (synchronous template: `sim_dry_run`, `sim.c:1803-1855`): `sim_init(SimParams{nl, img, layers, api,
  warmup_cycles})` → `sim_compile` (main thread; NULL cancel callback OK) → `sim_post_compile` (creates the pulse
  texture — needs the window) → check `sim_has_errors` → `wrap_sim` → step with `hsim_nxt`. `sim_post_compile`
  returns a non-ok `Status` with a Lua traceback in `err_msg` if `_Start`/`_Update` raise.
- Circuit errors: `sim.wg.global_error_flags` with `STATUS_DISCONNECTED=1`, `STATUS_CONFLICT=4`,
  `STATUS_TOOSLOW=8` (`wire_graph.h:7-12`); per-driver/socket flags `wg.drv_status[i]`, `wg.skt_status[i]`, pixel
  index `pg.drv[i]` / `pg.skt[i]` (x = idx % w, y = idx / w), as in `collect_bugged_pixels` (`sim.c:226-257`).
- Outcome signals: Lua `NotifyLevelComplete()` sets `sim.complete` (one-way); Lua `Pause()` only sets
  `sim->pause_requested`. `comb_level.lua:58-76`: pass = `NotifyLevelComplete(); Pause()`, fail = `Pause()` alone.
  There is no built-in timeout. `_Update` cadence: when the sim is idle (default) or every `SetUpdateInterval(n)`
  ticks.
- Rendering: `sim_render_v2(&sim, tw, th, cam, frame_steps, slack_steps, hide_mask, use_neon, bg)` returns a render
  texture; draw with `draw_rt_on_screen`; camera via `cam2d_find_zoom_to_fit` / `CAM2D_ZOOM_LUT` / `cam2d_center`.
  The game's background is `{41,31,13,255}`. raylib is built with `SUPPORT_CUSTOM_FRAME_CONTROL=1`: after
  `EndDrawing()` the program must call `SwapScreenBuffer()` and `PollInputEvents()` itself (`ui.c:231-296`).
- `src/player.c` / `player_sim.c` are stale drafts (not built, don't compile) — not a base.
- comb_level's failure details (`v_errors`: port, expected, output) are closure locals; C cannot read them.

## 4. Approaches considered

- **A. Separate CLI program next to the game (chosen by the user, 2026-12-07).** New `src/cli_main.c` + CMake target
  `ca_cli` linking `ca_lib`; repeats ~1 page of setup that `win_main.c` does. Additive, can't break the game; must
  track upstream changes to that setup.
- B. A `-cli` mode inside the game exe. Reuses setup but threads conditionals through 2,000+ lines of UI code; harder
  to accept upstream, fragile.
- C. Truly headless (graphics split out of the simulator). Real refactor; only needed for display-less CI. Later,
  if upstream wants it.

## 5. User decisions (the user, 2026-12-07)

- Build in the fork on a branch; PR upstream if the maintainer wants it, else keep it for ca-synth testing.
- Input is any Lua script path: a built-in level is referred to by its script's path; user-written tests for things
  that aren't game levels are supported.
- The window opens by default and shows only the circuit with live wire states (option (a)); `--hidden` to hide it;
  `--pause` to wait after the result until the window is closed (X or Esc).
- Test scripts use the game's existing level API (`NotifyLevelComplete` = pass, `Pause()` without it = fail) — no
  CLI-only Lua functions — so a test also loads in the game as a custom level.
- Approach A.
- Pass detection: PASS only when the script calls `NotifyLevelComplete()` (sim.complete). The game's custom
  levels built on `assets/lua_shared/_combinational_framework.lua` / `_submit_level.lua` (collatz, gcd, mof3) only
  set a private `done` flag and `Pause()`, so the CLI reports them as FAIL; they are **out of scope for now** and
  those helpers stay unchanged (option B, the user, 2026-12-07). User test scripts use `comb_level` (which calls
  `NotifyLevelComplete`) or call it themselves. Revisit later: adding the call to those two helpers (option A).

## 6. Design

### 6.1 Command line

```
ca_cli [options] <script.lua> <design.png>
  --assets DIR     CA asset root (default: $CA_ASSET_DIR, else <exe dir>/../assets, else ../assets from cwd)
  --root DIR       Import/LoadTexture root for the script (default: see 6.3)
  --hidden         don't show the window (still created; GL is required)
  --pause          after the result, keep the window open until closed (X or Esc)
  --timeout-ticks N   fail with TIMEOUT after N sim ticks without a verdict (default 10,000,000)
  --timeout-sec S     fail with TIMEOUT after S wall-clock seconds (default 60)
  -q, --quiet      suppress the engine's own progress printfs (Lua print output is never suppressed)
  -h, --help
```

Usage errors (bad args, missing files) → exit 64 with a message on stderr.

### 6.2 Startup and image

Console program. Set stdout unbuffered. Resolve the asset root (flag/env/default above) and set `CA_ASSET_DIR` for
`paths_init` so it never `exit(1)`s on a guessable path; call `paths_init`. Create the window (`InitWindow`, hidden
via `FLAG_WINDOW_HIDDEN` when `--hidden`), `init_common_globals`, `shaders_init`. Load the PNG exactly as §3 lists.

Decision (Claude's call): the CLI converts the image to R8G8B8A8 before decoding, as CA's web player does. A
3-channel PNG therefore passes in the CLI but shows as noise in the desktop game — so the CLI prints a warning line
(`WARNING: PNG is not 8-bit RGBA; the desktop game misreads it`) and still runs. Reason: the verdict is about the
circuit; the format problem is reported, not hidden. (ca-synth's own `check` already rejects non-RGBA.)

### 6.3 Level

Build a `LevelDef` with `kernel = <absolute script path>`, `is_campaign = false`, and `folder`:
1. `--root` if given;
2. else, if the script is inside `<assets>/default_mod/` → `<assets>/default_mod` (so built-in kernels' `Import
   "shared/comb_level.lua"` resolves exactly as in the game);
3. else the script's own directory (user tests; they can still `Import` anything in `<assets>/lua_shared/`).

Sandbox: whatever the game applies — today the same restricted environment for every script (no `io`/`os`/…).
(Correction to the conversation: the game does *not* give custom levels full Lua; `is_custom` is unused. Matching
the game keeps G1/anti-goal 1 — a test that runs in the CLI runs in the game.)

Create it with `lua_level_create(&api, &ldef)`; on failure print `status.err_msg` → exit 3.

### 6.4 Run

`sim_init` with the image layers and the level API, `sim_compile`, `sim_post_compile`.
- Non-ok status (Lua error in `_Start`/`_Update`) → print the traceback → exit 3.
- `sim_has_errors` → print one line per error kind present in `global_error_flags` and one line per affected
  driver/socket pixel (`DISCONNECTED at x,y`, `CONFLICT at x,y`, `TOOSLOW at x,y`, using the `collect_bugged_pixels`
  logic), render the error view if the window is shown → exit 2.

Then loop: per frame, call `hsim_nxt` repeatedly (uncapped) for a time budget (~8 ms) or until a verdict; after each
call check `sim.complete` (→ PASS) and `sim.pause_requested` (without complete → FAIL); check both timeouts. Then, if
the window is shown, draw one frame (§6.7), `SwapScreenBuffer`, `PollInputEvents`; if the user closes the window
before a verdict → exit 5 (`ABORTED`). A Lua error raised during stepping → print traceback → exit 3.

### 6.5 Output

- Lua `print` → stdout, unchanged and never suppressed.
- Engine printfs ("Loading …", "num_nands=", "parsing=…", "LOADED PRELOAD") → stdout by default; `--quiet`
  suppresses them. Builder decides how (e.g. redirect C stdout around engine calls while routing Lua `print` through
  a CLI-registered `print` that writes to the real stdout; or a small `log`-level switch). Lua `print` semantics
  (tab-separated `tostring` of all args, newline) must be preserved.
- Streams (Claude's call): stdout carries Lua `print` output, engine printfs (unless `--quiet`), the circuit-error
  detail lines and the result line. stderr carries usage errors, warnings (e.g. the non-RGBA PNG warning) and notes.
- The contract for callers is the **exit code** plus the result line: a line starting `RESULT: ` on stdout, always
  the last line the CLI writes there; the CLI first emits a newline if the previous stdout output didn't end with
  one, so the result line always starts at column 0. Callers parse the last line starting with `RESULT: `.
- Final line, always last, one of:
  `RESULT: PASS ticks=<n>` · `RESULT: FAIL ticks=<n>` · `RESULT: CIRCUIT_ERROR <kinds>` ·
  `RESULT: LUA_ERROR` · `RESULT: TIMEOUT ticks=<n> sec=<s>` · `RESULT: ABORTED`.
- Failure details for comb levels: add one `print` in `assets/default_mod/shared/comb_level.lua`'s failure branch
  (`FAIL case <i>: port <name> expected <e> got <o>`, using the level's own formatter). This is the only change to
  existing game files; it is invisible to players (stdout) and useful upstream. `easyAddTest` levels go through the
  same code path. User-written tests print whatever they like.

`ticks=<n>` and `--timeout-ticks` count `sim.state.cur_tick` (total sim ticks since start, warmup included)
(Claude's call: one simple counter; sequential-design assertions can be added later on top).

Warmup: read `api->warmup_cycles` at the same point the game does (after `lua_level_create`, before `sim_init`,
`win_main.c:972-985`), so the CLI matches the game whatever a script does in `_Start` (builder to confirm).

### 6.6 Exit codes

0 PASS · 1 FAIL (level paused without completing) · 2 CIRCUIT_ERROR · 3 LUA_ERROR (load, `_Start`, `_Update`) ·
4 TIMEOUT · 5 ABORTED (window closed before a verdict) · 64 usage error.

### 6.7 Window

Default visible, resizable, title `ca_cli — <script> — <png>`, initial size fit to the circuit (clamped to the
screen). Each frame: `sim_render_v2` with a zoom-to-fit camera, `hide_mask = 0`, `use_neon = false`, background
`{41,31,13,255}`, `frame_steps` = steps run this frame (0 after the verdict); draw with `draw_rt_on_screen`; free
the texture as the game does (`texdel`, `texcleanup`). No overlays, labels or Lua `_Draw`.

`--pause`: after the verdict is printed, keep drawing the final state until `WindowShouldClose()` or Esc; exit code
unchanged. With `--hidden`, `--pause` is ignored (with a note on stderr).

### 6.8 Build

CMake: inside `IF (NOT EMSCRIPTEN)`, `add_executable(ca_cli src/cli_main.c)`, `target_link_libraries(ca_cli
ca_lib)`, `target_include_directories(ca_cli PRIVATE ${ca_lib_includes} src)` (or the equivalent list), console
subsystem on Windows, Linux `BUILD_RPATH $ORIGIN` like `ca`. Output next to `ca` in the build dir. README section in
the fork: build, usage, exit codes.

### 6.9 ca-synth integration (separate, after the CLI works)

`CASYNTH_CA_CLI` = path to the built `ca_cli`. `casynth check --ca` (or a test helper) runs it with `--hidden` and
the level script; tests needing it skip when the variable is unset. The 10 v1 levels + `gates_extra` become an
automated real-game test.

## 7. Testing (in the fork)

- Golden runs: every PNG in `campaign_solutions/` whose level script calls `NotifyLevelComplete` (directly or via
  `comb_level`), against its level script → PASS (exit 0); 2-layer ones too (the CLI decodes layers like the game).
  Custom levels on the lua_shared frameworks are excluded (§5).
- Negative runs: a solution PNG with one wire pixel removed → FAIL or CIRCUIT_ERROR; a PNG with two drivers →
  CIRCUIT_ERROR (CONFLICT); a script with a Lua syntax error → LUA_ERROR; a script that never calls `Pause` →
  TIMEOUT (with a small `--timeout-ticks`).
- A user-style test script outside the assets tree using `Import "shared/comb_level.lua"`-equivalent shared code
  via `--root` or `lua_shared`.
- A small script (CMake test or shell/PowerShell) runs the golden set and checks exit codes. ca-synth's 10 v1 PNGs
  (all user-confirmed passes) are a second golden set once integrated.

## 8. Left to the builder

The exact file split inside the fork (one `cli_main.c` vs a small helper), the `--quiet` mechanism, frame time
budget, how timeouts are measured, window sizing details, the golden-run script's form, and any small, upstream-
friendly accessor needed in `ca_lib` (keep such changes minimal and additive).

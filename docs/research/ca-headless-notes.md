# Notes: what keeps ca_cli from running without a window

Written 2026-12-08 for the user's conversation with the CA dev about a headless mode (draft PR #21,
https://github.com/lets-all-be-stupid-forever/circuit-artist/pull/21, branch `feat/ca-cli` on the fork).

**Limitations of these notes.** This is a quick survey, not an audit. It was done by grepping for raylib/rlgl
graphics calls (`Texture`, `Shader`, `RenderTexture`, `rl*`, `GetTime`) and reading the functions on the path
`ca_cli` runs (start-up, image load, `sim_init`, `sim_compile`, `sim_post_compile`, `hsim_nxt`, the Lua level API).
Not every file the sim touches was opened, and nothing was tested without a window, so there may be more spots.
Line numbers are from the CA clone at `R:\gitrepos\circuit-artist`, `main` at `1c0e624`; they will drift.

## Summary

Roughly half a dozen places on the sim path create or use GPU objects, plus raylib's clock. None of them is part of
the simulation logic itself: the sim computes from CPU-side `Image`s and arrays. A headless mode looks like a bounded
job: guard those spots behind a flag and use a non-window clock. The design question for the dev is whether a flag is
acceptable or whether he would rather separate sim state from render state (items 2 and 4).

## The spots

1. **Start-up** (`ca_cli`'s `cli_run.c`, mirroring `win_main.c` / `sim_dry_run`): `InitWindow`, `shaders_init`,
   `init_common_globals` (`common.c:19`, loads `imgs/sprite4.png` and uploads it with `LoadTextureFromImage`).
   Skippable in headless mode.
2. **Circuit image load:** each decoded layer is copied to a GPU render texture with `clone_texture_from_image`
   (`img.c:771`) after `image_decode_layers` (`img.c:1450`); the sim keeps those handles (`sim->arg_layers`) and passes
   them to the renderer. The sim logic reads the CPU images (`sim->arg_img`). Headless: skip the GPU copy.
3. **Sim state:** `sim_init_state` creates the wire "pulse" animation texture (`create_pulse_texture`, `sim.c:260`,
   called at `sim.c:538`); it is unloaded at `sim.c:747` and `sim.c:1880` and updated at `sim.c:1782` (render path).
   Headless: guard these four calls.
4. **Renderer object inside compile:** `sim_compile` creates `sim->rv2` with `renderv2_create` (`sim.c:660`), and
   `dist_graph_init` (wire-delay computation) adds wire segments to it (`renderv2_addhseg` / `addvseg`,
   `dist_graph.c`). `renderv2_create` itself is CPU-only (`calloc`, stores the layer handles); its GPU buffers and
   shaders (`rlLoadVertexArray`, `get_shaders`, `renderv2.c` ~400-600) are made on first draw, which headless never
   reaches. So this can stay as is; it is a coupling, not a blocker.
5. **Clock:** `sim_compile` / `sim_post_compile` call raylib `GetTime()` (`sim.c:647`, `708`, `712`, `714`; also
   `1784` on the render path). raylib's timer depends on its window/platform layer being initialised, so headless
   needs a plain monotonic clock (or a stub) here.
6. **Lua level API:** `LoadTexture` and `DrawTexturePro` are registered for level scripts (`lua_level.c:358`, `378`,
   registered at `965`, `967`). A script that draws only in draw callbacks is fine (headless never calls them); one
   that loads a texture at load or `_Start` time needs a no-op stub or a clean error in headless mode.

## What ca_cli does today

It opens a real window (visible by default, hidden with `--hidden`) because of the spots above, draws only the
circuit, and needs a desktop session. That is enough for ca-synth's automated tests; a headless mode would also let
it run in CI or over SSH.

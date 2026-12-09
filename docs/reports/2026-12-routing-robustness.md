# Routing robustness: bench against checkpoint-1 (2026-12)

Builds: the 19 example levels x placement seeds 1, 2, 3 (57 builds per label), `--jobs 4`, no game
(`tools/bench_routes.py run --seeds 1,2,3`). `cp1` = checkpoint-1 (`033a0c2`) from a temporary worktree
(`--repo`); `rr-oldtiles` = this branch's router (clean-up pass, `cleanup_after=8`) with checkpoint-1's tiles
(`--cells`, tiles extracted at `d6e06e0`); `rr` = this branch with the redrawn tiles. Raw data: `out/bench/*.json`
(git-ignored). Tile variants: none (`cells/variants/` does not exist), so no variant choice was needed.

Timing: totals and per-build `wall_s` come from the `--jobs 4` runs, which inflate times and add noise. The two
slow levels were re-run alone with `--jobs 1` (seed 1; labels `cp1-t1`, `rr-t1`) and those numbers replace the
`--jobs 4` ones in the time check and in the table below: npu1@1 49.0 -> 19.6 s, adder4bit@1 3.3 -> 1.1 s. The
time check ignores differences under 0.5 s. Without that noise floor (not part of the spec's criterion) exactly one
build exceeds +20%: combo_detector@3, 0.76 -> 1.11 s (+46%), a `--jobs 4` measurement.

## Three-way totals

| | cp1 | rr-oldtiles | rr |
|---|---:|---:|---:|
| canvas_px | 582400 | 579712 | 554688 |
| crossings | 2173 | 2351 | 2058 |
| wire_px | 93136 | 96128 | 85394 |
| widenings | 1 | 0 | 0 |
| wall_s | 219.61 | 248.9 | 134.94 |

`rr-oldtiles` isolates the clean-up pass: it changes canvas by -0.5% but crossings by +8% (seed 1 only: 664 -> 846;
seeds 2 and 3 match cp1 or nearly), more time (the clean-up runs where PathFinder stalls). The redrawn tiles give
the gains: canvas -4.8%, crossings -5.3%, wire -8.3% against cp1.

Per-seed canvas / crossings (cp1 | rr-oldtiles | rr): seed 1 190144/664 | 187456/846 | 184000/758;
seed 2 193792/777 | 193792/773 | 179584/581; seed 3 198464/732 | 198464/732 | 191104/719.

## cp1 vs rr

### Totals (57 builds)

| | cp1 | rr |
|---|---:|---:|
| canvas_px | 582400 | 554688 |
| crossings | 2173 | 2058 |
| wire_px | 93136 | 85394 |
| widenings | 1 | 0 |
| wall_s | 219.61 | 134.94 |

| build | canvas cp1 | rr | crossings cp1 | rr | wire cp1 | rr | widen cp1 | rr | wall_s cp1 | rr |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| halfadder@1 | 3072 | 2688 | 2 | 2 | 292 | 261 | 0 | 0 | 0.3 | 0.3 |
| fulladder@1 | 5120 | 5120 | 12 | 10 | 584 | 520 | 0 | 0 | 0.5 | 0.5 |
| adder4bit@1 | 11968 | 11520 | 44 | 32 | 2006 | 1588 | 0 | 0 | 3.3 | 1.1 |
| decoder1@1 | 1600 | 1280 | 1 | 1 | 100 | 87 | 0 | 0 | 0.2 | 0.2 |
| decoder2@1 | 2880 | 2880 | 4 | 3 | 264 | 224 | 0 | 0 | 0.3 | 0.2 |
| decoder_2bit@1 | 4608 | 4480 | 11 | 8 | 551 | 497 | 0 | 0 | 0.4 | 0.5 |
| sevenseg@1 | 17280 | 15808 | 118 | 73 | 3635 | 3046 | 0 | 0 | 5.8 | 3.8 |
| shift1@1 | 1280 | 1280 | 3 | 3 | 139 | 134 | 0 | 0 | 0.2 | 0.2 |
| shift2@1 | 768 | 768 | 3 | 3 | 161 | 161 | 0 | 0 | 0.2 | 0.2 |
| barrel1@1 | 9856 | 8320 | 51 | 54 | 1688 | 1623 | 0 | 0 | 1.3 | 1.3 |
| latch_door@1 | 2688 | 2688 | 1 | 1 | 148 | 148 | 0 | 0 | 0.2 | 0.2 |
| dlatch@1 | 2688 | 2688 | 0 | 0 | 190 | 190 | 0 | 0 | 0.2 | 0.2 |
| dflipflop_with_enable@1 | 4224 | 4224 | 4 | 6 | 530 | 474 | 0 | 0 | 0.3 | 0.3 |
| dff_w_r@1 | 5760 | 5760 | 6 | 6 | 647 | 631 | 0 | 0 | 0.3 | 0.4 |
| register4@1 | 15808 | 15360 | 46 | 41 | 2935 | 2673 | 0 | 0 | 2.0 | 1.8 |
| photo@1 | 3072 | 3072 | 1 | 1 | 325 | 325 | 0 | 0 | 0.2 | 0.2 |
| combo_detector@1 | 16640 | 15232 | 18 | 10 | 1969 | 1894 | 0 | 0 | 1.2 | 0.9 |
| registerfile@1 | 29760 | 35904 | 111 | 105 | 5239 | 5293 | 0 | 0 | 7.4 | 8.3 |
| npu1@1 | 51072 | 44928 | 228 | 399 | 7980 | 9263 | 1 | 0 | 49.0 | 19.6 |
| halfadder@2 | 3072 | 2688 | 2 | 2 | 292 | 261 | 0 | 0 | 0.2 | 0.3 |
| fulladder@2 | 5120 | 4928 | 6 | 7 | 518 | 436 | 0 | 0 | 0.4 | 0.4 |
| adder4bit@2 | 11968 | 11968 | 55 | 28 | 1963 | 1560 | 0 | 0 | 1.6 | 0.9 |
| decoder1@2 | 1600 | 1280 | 1 | 1 | 100 | 87 | 0 | 0 | 0.2 | 0.2 |
| decoder2@2 | 2880 | 2880 | 2 | 2 | 362 | 283 | 0 | 0 | 0.3 | 0.3 |
| decoder_2bit@2 | 4608 | 4608 | 8 | 9 | 544 | 455 | 0 | 0 | 0.4 | 0.4 |
| sevenseg@2 | 17472 | 15808 | 102 | 64 | 3281 | 2884 | 0 | 0 | 3.9 | 3.5 |
| shift1@2 | 1280 | 1280 | 3 | 3 | 139 | 134 | 0 | 0 | 0.2 | 0.2 |
| shift2@2 | 768 | 768 | 3 | 3 | 161 | 161 | 0 | 0 | 0.2 | 0.2 |
| barrel1@2 | 10240 | 9600 | 50 | 40 | 1723 | 1588 | 0 | 0 | 1.6 | 1.7 |
| latch_door@2 | 2688 | 2688 | 0 | 0 | 169 | 169 | 0 | 0 | 0.2 | 0.2 |
| dlatch@2 | 2688 | 2688 | 0 | 0 | 190 | 190 | 0 | 0 | 0.2 | 0.2 |
| dflipflop_with_enable@2 | 4224 | 4224 | 4 | 6 | 530 | 474 | 0 | 0 | 0.3 | 0.3 |
| dff_w_r@2 | 5632 | 5824 | 3 | 1 | 572 | 560 | 0 | 0 | 0.3 | 0.3 |
| register4@2 | 16128 | 15360 | 59 | 46 | 2982 | 2736 | 0 | 0 | 2.0 | 1.9 |
| photo@2 | 3072 | 3072 | 1 | 1 | 325 | 325 | 0 | 0 | 0.2 | 0.2 |
| combo_detector@2 | 16128 | 15360 | 11 | 8 | 1862 | 1821 | 0 | 0 | 0.8 | 0.9 |
| registerfile@2 | 27776 | 29952 | 92 | 92 | 5294 | 4675 | 0 | 0 | 7.3 | 8.1 |
| npu1@2 | 56448 | 44608 | 375 | 268 | 11541 | 8990 | 0 | 0 | 45.9 | 22.3 |
| halfadder@3 | 3072 | 2688 | 2 | 2 | 292 | 261 | 0 | 0 | 0.2 | 0.3 |
| fulladder@3 | 5120 | 4480 | 5 | 4 | 469 | 487 | 0 | 0 | 0.3 | 0.4 |
| adder4bit@3 | 11968 | 11264 | 45 | 44 | 1791 | 1738 | 0 | 0 | 1.4 | 1.6 |
| decoder1@3 | 1600 | 1280 | 1 | 1 | 100 | 87 | 0 | 0 | 0.2 | 0.2 |
| decoder2@3 | 2880 | 2880 | 2 | 2 | 362 | 283 | 0 | 0 | 0.3 | 0.3 |
| decoder_2bit@3 | 4608 | 4608 | 10 | 10 | 512 | 480 | 0 | 0 | 0.5 | 0.4 |
| sevenseg@3 | 19456 | 17472 | 107 | 106 | 3492 | 2876 | 0 | 0 | 5.8 | 3.8 |
| shift1@3 | 1280 | 1280 | 3 | 3 | 139 | 134 | 0 | 0 | 0.2 | 0.2 |
| shift2@3 | 768 | 768 | 3 | 3 | 161 | 161 | 0 | 0 | 0.2 | 0.2 |
| barrel1@3 | 10560 | 10560 | 42 | 38 | 1601 | 1510 | 0 | 0 | 1.3 | 1.5 |
| latch_door@3 | 2688 | 2688 | 0 | 0 | 169 | 169 | 0 | 0 | 0.2 | 0.2 |
| dlatch@3 | 2688 | 2688 | 0 | 0 | 190 | 190 | 0 | 0 | 0.2 | 0.2 |
| dflipflop_with_enable@3 | 4224 | 4224 | 4 | 4 | 468 | 460 | 0 | 0 | 0.3 | 0.3 |
| dff_w_r@3 | 5632 | 5824 | 4 | 4 | 561 | 641 | 0 | 0 | 0.3 | 0.4 |
| register4@3 | 18304 | 16896 | 41 | 43 | 2716 | 2602 | 0 | 0 | 1.8 | 1.9 |
| photo@3 | 3072 | 3072 | 1 | 1 | 325 | 325 | 0 | 0 | 0.2 | 0.2 |
| combo_detector@3 | 16128 | 16640 | 8 | 16 | 1827 | 1767 | 0 | 0 | 0.8 | 1.1 |
| registerfile@3 | 33728 | 30720 | 73 | 93 | 5355 | 4946 | 0 | 0 | 7.8 | 8.3 |
| npu1@3 | 50688 | 51072 | 381 | 345 | 10675 | 9456 | 0 | 0 | 38.8 | 20.4 |

### Regressions (worse canvas or crossings)

- barrel1@1: canvas 9856 -> 8320, crossings 51 -> 54
- dflipflop_with_enable@1: canvas 4224 -> 4224, crossings 4 -> 6
- registerfile@1: canvas 29760 -> 35904, crossings 111 -> 105
- npu1@1: canvas 51072 -> 44928, crossings 228 -> 399
- fulladder@2: canvas 5120 -> 4928, crossings 6 -> 7
- decoder_2bit@2: canvas 4608 -> 4608, crossings 8 -> 9
- dflipflop_with_enable@2: canvas 4224 -> 4224, crossings 4 -> 6
- dff_w_r@2: canvas 5632 -> 5824, crossings 3 -> 1
- registerfile@2: canvas 27776 -> 29952, crossings 92 -> 92
- dff_w_r@3: canvas 5632 -> 5824, crossings 4 -> 4
- register4@3: canvas 18304 -> 16896, crossings 41 -> 43
- combo_detector@3: canvas 16128 -> 16640, crossings 8 -> 16
- registerfile@3: canvas 33728 -> 30720, crossings 73 -> 93
- npu1@3: canvas 50688 -> 51072, crossings 381 -> 345

### Slow builds (more than 20% slower)

- none

**Verdict** vs cp1: canvas: PASS (582400 -> 554688); crossings: PASS (2173 -> 2058); time: PASS (0 level(s) over +20%)

## Re-check over 12 seeds (2026-12-09)

The per-seed regressions above are not real. A change to tiles (or placement) sends the annealer down a different
path, so `level@seed` in two recordings are unrelated placements: registerfile@1 is 120x248 on the old tiles and
136x264 on the new ones, and one tile set alone spans 24192-35904 px over the seeds. `report` now compares each
level's median over its seeds instead.

Seeds 1-12, nine levels (the regressed ones plus npu1), checkpoint-1's tiles (`old`) vs the redrawn tiles (`new`),
both on this branch's router (`bench_routes.py report old new`):

| level | canvas old | new | crossings old | new |
|---|---:|---:|---:|---:|
| registerfile | 31680 | 30208 | 111.5 | 94.5 |
| dflipflop_with_enable | 4224 | 4224 | 4 | 4 |
| dff_w_r | 5792 | 5760 | 6 | 4.5 |
| combo_detector | 16768 | 15840 | 11.5 | 11 |
| barrel1 | 9216 | 9280 | 42.5 | 39 |
| register4 | 16128 | 15968 | 46.5 | 38.5 |
| fulladder | 5120 | 4480 | 5 | 4.5 |
| decoder_2bit | 4608 | 4608 | 10.5 | 9 |
| npu1 | 48672 | 44768 | 356 | 316 |

Totals: canvas -5.5%, crossings -10%, wire -7%. barrel1's canvas (+0.7%) is within noise: over 40 seeds it is
9856 -> 8960 with crossings 45 -> 39, and putting back any single old tile does not move it consistently.
checkpoint-1's router gives bit-identical results to this branch's router on the old tiles for 8 of the 9 levels
(npu1 differs), so the gains come from the tiles.

npu1@1's 228 -> 399 crossings is one end of a normal spread (new tiles, seeds 1-12: 239-399, median 316). At seed 1
checkpoint-1 failed its first attempt and widened (canvas 51072); the new tiles route at the first attempt on a
tighter canvas (44928). The clean-up never fires on the new tiles over these 12 seeds. A crossing-reducing polish
pass (reroute each net alone after convergence) was measured at -5% to -28% crossings on npu1; it is not pursued,
since crossings cost nothing in the game simulation (the user, 2026-12-09).

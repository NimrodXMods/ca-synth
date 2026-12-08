# BUGS

Suspected and confirmed bugs in upstream tools/services (Circuit Artist, yosys, ABC, ...).
Format: what happened · where (version/commit) · evidence · status (suspected/confirmed/fixed) · workaround.

- **CA misreads RGB (3-channel) PNGs in the desktop editor / level load (renders as noise).** Where: CA Steam beta
  v1.1, `src/paint.c:580` (`paint_load_image`) -> `image_decode_layers` -> `image_decode_layers_const`
  (`src/img.c:1317`), which reads `img.data` as 4-byte RGBA `Color` without converting; raylib `LoadImage` keeps a
  3-channel PNG as R8G8B8. Only the web player (`src/player.c:276`) converts with ImageFormat. Evidence: all 59 of CA's
  own solution PNGs are RGBA; our RGB halfadder.png loaded as noise (user, 2026-12-07). Status: confirmed (source; workaround confirmed in CA by the user, 2026-12-07).
  Workaround: always write RGBA with alpha 255 (done in `casynth/common/bitmap.py`).

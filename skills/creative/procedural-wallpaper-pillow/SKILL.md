---
name: procedural-wallpaper-pillow
description: Use when rendering procedural art in Pillow. No banding.
---

# Procedural wallpapers with pure Pillow (no numpy)

Proven on the nebula TV wallpapers (watch-together/theme/nebula/generate.py): 3 concepts, 4K+1080p, about 20-40 s per concept.

## Pipeline that avoids banding and mud
1. **Smooth light in float.** Compute sky, haze and glows per pixel in Python on a small grid (480x270), as `Image.frombytes('F', ...)` from `array('f')`. Upsample with repeated x2 BILINEAR resizes, which act like Chaikin smoothing: C1-smooth, with no ringing. BICUBIC and LANCZOS on F produce negative lobes.
2. **Crisp detail as 'L' coverage masks at 2x.** Draw with ImageDraw in design coordinates times a scale, then `resize(LANCZOS)` down. Colourise while compositing, so one mask serves one colour group.
3. **Composite in float** with `ImageMath.lambda_eval(lambda a: a['x'] + a['m']*k, x=..., m=...)`. Keep three accumulators: image, bloom source, and chromatic-aberration source.
4. **Bloom.** GaussianBlur/BoxBlur do NOT support 'F' or 'I'. Blur in float by downscaling with BILINEAR (antialiased triangle) and upsampling with the x2 bilinear chain. Sum 4-5 radii (about 5 to 220 px at 4K) at half resolution.
5. **Tone.** Use a soft shoulder: `min(x,knee) + max(x-knee,0)*d/(max(x-knee,0)+d)`. Add a small white spill from channels above about 232, so neon cores go white.
6. **Finish per output size.** Apply scanlines (period of at least 3 px at the final size; 6 px at 4K stays moire-free when halved), grain, and TPDF dither (two `randbytes` noise images), then quantise once. `F->L` convert TRUNCATES and clips, so add +0.5.

## Pitfalls
- `Image.effect_noise` is not seedable. For determinism use `random.Random(seed).randbytes(w*h)` (fast, C-level).
- A byte-for-byte pin on a written PNG binds the zlib that deflated it, not only the drawing libraries. Name the loaded library's version in the provenance record: `zlib.ZLIB_RUNTIME_VERSION`, never `zlib.ZLIB_VERSION`, which gives the headers Python was built against. A rolling distro's libz moves ahead of those headers (built against 1.3.2, loaded 1.4: Nebula Idle `task-6.6a-evidence/fix1/versions.out`).
- For a PNG Pillow writes, name the libz the process loads, not the wheel's zlib-ng label: `PIL.features.version('zlib')` (the runtime `zlibVersion()`) or `zlib.ZLIB_RUNTIME_VERSION`, never `features.version('zlib_ng')`, which is a string compiled into the wheel. Pillow 12.3 and 13.0 wheels here report zlib_ng 2.3.3 yet link the system `libz.so.1` (`ldd PIL/_imaging*.so`; no zlib in pillow.libs), and libz 1.4 re-deflates their IDAT byte for byte. To check, re-deflate with Pillow's PNG settings, `zlib.compressobj(9, zlib.DEFLATED, 15, 9, zlib.Z_FILTERED)` for a default save; Z_DEFAULT_STRATEGY matches nothing (Nebula Idle `task-6.6a-evidence/fix1-review-probes/pillow_zlib.out`, `pillow_zlib_2.out`, `pillow_linkage.out`).
- `getdata()` is deprecated in Pillow 13. Use `get_flattened_data()`.
- The CJK mono face lives in a TTC: `fc-match -f '%{file}|%{index}' 'Noto Sans Mono CJK JP'` returns index 5.
- Legible text in the art must be real words, spelled from a list given in the brief: random glyph strings read as fake to anyone who reads the script.
- Pillow draws a character the font lacks as an empty box (tofu) without raising. Before rendering, check every character against the font's own cmap (fontTools `TTFont(path).getBestCmap()`, or a small cmap-table parser) and exit on a miss. Text-mode UI mocks lean on box-drawing, block, braille and arrow glyphs: check each candidate font's coverage instead of assuming a popular monospace has them.
- Vertical CJK signs need vertical forms: the long-vowel mark ー runs vertically, and small kana (ッ, ャ, ィ) sit smaller toward the upper right of their cell. With libraqm (`PIL.features.check('raqm')`), lay them out with `direction='ttb'` and `features=['vert']`; without it, rotate or offset those glyphs yourself. Check every sign in a 1:1 crop.
- `ImageDraw.rectangle` raises if x1<x0 after scaling, so clamp it.
- Rank filters (MaxFilter) at 8K are too slow. Dilate with `GaussianBlur` then threshold with `point()`.
- Mirror-water seams look like hard bright lines. Use a Fresnel profile (high reflectance at grazing angles near the waterline, decaying fast) plus a thin mist gaussian, and keep the horizon above any must-stay-dark band. A horizon that stays straight and evenly bright across the frame still reads as a UI divider above the app row: vary its brightness along x and break it with foreground bases at different depths.
- A smooth-blob hole in a lattice looks muddy. Build holes from the union of removed cells, and get the rim as (dilated union minus union).

## Critique loop
- Use `--preview` (half resolution) for iterations, about 5 s each. Score zones numerically with a luma histogram per region (mean, p99, p999), for example a launcher band at 45-92% height and the clock corner.
- vision_analyze refuses more than 3 loads per file path. Copy or crop renders to new scratch names (`magick in.png -crop WxH+X+Y +repage out.png`) for later looks.
- Long final renders can exceed foreground timeouts. Redirect to a log, run in the background, and poll with process_manage wait.
- When delegating, budget about 25 minutes per concept (3-5 critique rounds); a tighter box overruns.

## Delivery
- Show the operator a contact sheet plus each full-size path at the size the device uses. Rank the concepts for their purpose (behind the app rows), name the single biggest weakness of each, put the recommended pick first, and offer a polish pass on the chosen one.
- When the art is a switchable theme, key each concept function from a theme list (`themes.json`) that also carries the theme's UI palette (launcher accents, notice colors) and a small preview. Adding a theme is then one function plus one entry, and the UI around the art matches it.

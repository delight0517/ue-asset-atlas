# Third-party notices

## TextureCraft browser workspace

- Project: TextureCraft, copyright ArtCraft Team and contributors.
- Source: https://github.com/storytold/texturecraft
- Pinned source revision: `ead9faea40bfc9497e8bcfa42eae28d1e8e21ae5`
- License: MIT or Apache License 2.0, at the user's option. The corresponding full license texts are included alongside the bundled application as `website/dist/texture-paint/LICENSE-MIT` and `LICENSE-APACHE`.
- Upstream asset/dependency attribution: see `website/dist/texture-paint/ATTRIBUTION.md` and `NOTICE`. They identify bundled third-party assets, fonts, icons, and their licenses.
- TextureCraft's ArtCraft name, wordmark, logos, and brand assets are not open source and are not included as Atlas branding.
- Atlas's embedding wrapper is separately authored for this integration and does not imply affiliation with Adobe or ArtCraft.

## Open Painter Blender extension

- Project: Open Painter, version 0.15.1; official site: https://openpainter.dev
- Official Windows x64 release: https://github.com/caspianmoon/open_painter/releases/download/v0.15.1/open_painter-0.15.1-windows-x64.zip
- License: GPL-3.0-or-later, as stated in the installed extension manifest.
- Atlas adapts four Open Painter source modules in the installed Blender 5.2 extension to expose Height, Bent Normal, and Opacity in the native bake-map enum, queue, UI, and provenance tracking. It also adapts `baking/maps/utility.py` so enabled diffusion extends valid utility-map RGB into UV padding up to the configured margin; UV coverage and Thickness hit alpha stay intact. This is a Blender-native edge-fill approximation, not an assertion of pixel-identical Painter diffusion. The source overlay is retained at `work/open-painter-fork/`; the GPL extension and license remain separately installed.
- Atlas supplies map generation through its separately authored adapter in `Integrations/Blender/substance_painter_mode.py`. The maps are labeled with their limitations in the UI; they are not claimed as exact Painter algorithms.
- Blender requirement: 5.2.0 or newer.

## Ravage Lite ID-map palette adaptation

- Project: Ravage Lite, version 2.4.1, by Faux Rogue.
- Source: https://thefauxrogue.com/ (free Lite release); the original ZIP and unmodified source are retained under `work/open-painter-acceptance-20261201/`.
- License: GNU GPL version 3. The Atlas material-slot ID bake adapts Ravage Lite's HSV color-spacing approach from `props/ravage_id_map.py`; the adapted portion is identified in `Integrations/Blender/substance_painter_mode.py` and remains GPL-3.0. The original archive's `LICENSE` file is preserved with the acquired source.
- Atlas implementation adds per-material-slot ID baking, a repeatable palette seed, and temporary mesh/material isolation with restoration. It does not copy Ravage's gated paid features or claim full Painter parity.
- Blender compatibility: the add-on was smoke-registered in an isolated Blender 5.2.5 profile; this does not verify the ID-bake workflow or GUI behavior.

## LKS_Baker bent-normal atlas method

- Project: LKS_Baker by Liam Smyth. Source: https://github.com/LiamSmyth/LKS_Baker
- Reviewed upstream revision: `4d55ac76053ed94a99201f36594f1157cfe5293f`; `blender_manifest.toml` declares `GPL-3.0-or-later`.
- The Atlas bent-normal UV-atlas hemisphere approximation adapts the upstream method's position/normal sampling approach. The adaptation is identified in `Integrations/Blender/substance_painter_mode.py` and remains GPL-3.0-or-later. License text is preserved at `work/open-painter-acceptance-20261201/LKS_Baker/LICENSE`.
- The feature bakes float Position and World Normal prerequisites, marches configurable UV-neighbor samples, and writes a tangent-space normal image. It is an approximation; it does not claim the upstream add-on's full map suite or exact Painter bake parity.

# Codex continuation — Atlas Substance Painter parity — 2026-12-02

- **Project/source:** Atlas Blender integration; canonical root `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`.
- **Checkpoint base commit:** `8a7b4f4` on local `main`; it includes feature commit `94c5e14` and handoff commit `d3911fc` (confirmed ancestor). `git pull --ff-only` returned already up to date.
- **BBS:** task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`; owner/session `codex / 01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; active lease and `pendingApply=null` confirmed before these edits. Exact scope is unchanged: `Integrations/Blender/substance_painter_mode.py`, `work/open-painter-fork`, `Tools/painter_parity`, `docs/TASK_2026-11-30_substance-painter-parity.md`, and `work/painter-parity-stencil-s-baseline-20261202.txt`. Installed add-on writes used BBS audited binary apply.
- **Canonical/install SHA-256:** `46c9fca37e80874e9baf7711cc7b2b008bfaabcf6ef233fefb84b3c6c0e76b21` for source plus Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable.
- **Latest acceptance:** Blender 5.2.5 full suite passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_6F_PAINTER_CAMERA_SNAP_OK`, existing maps/bakes, `CHECK_5E/5F/5G) map previews, 222 Asset Shelf previews, eight export presets (33 files), and Painter keymap/gesture checks.
- **Prior verified slices:** `885a8f1` Stencil chords; `4ac9852` Asset Shelf previews; `96b7bd8` export presets; `b91bbda` baked 2D maps; `77e8bdd` standard Substance Mode 3D maps; `a94f72c` stencil bypass; `8cfe7d0` brush gestures; `60a3b20` symmetry; `021061d` environment rotation; `d08941b` camera modifiers; `94c5e14` camera snap.
- **Preserved user state:** baseline `work/painter-parity-stencil-s-baseline-20261202.txt` (211 paths; inventory SHA-256 `9ed6829340d6daa7c6aa8188f985912f079b8e428f27e654737e97f5f2a56168`). Do not stage or alter unrelated `ue_asset_atlas.exe.WebView2/**` profile churn, `website/dist/texture-paint/`, or the baseline file.
- **UI boundary:** no verified isolated Blender GUI session is available; prior private-desktop start returned `ISOLATED_APP_PROFILE_REQUIRED`. No physical monitor input/capture was used. Current evidence is source, headless runtime, and installed hashes; interactive controls and appearance are not visually confirmed.
- **Recent incident:** a separate Blender 5.2.5 background native-paint attempt crashed in brush asset activation (`EXCEPTION_ACCESS_VIOLATION`); do not repeat that headless route. It does not show a defect in interactive painting.
- **Outstanding goal:** screenshot-by-screenshot parity audit; live stencil/camera drags; brush/layer/mask painting; bake interactions; save/export and Atlas handoff. Keep the full parity goal active.
- **Next:** audit remaining screenshot-visible controls, prioritize 3D/UV painting interactions and texture-map presentation, and verify GUI behavior only through a verified isolated session or user-returned screenshots. Commit each verified feature slice.

## Painter Ctrl-drag brush adjustment — 2026-12-02

- Implemented Adobe Painter Ctrl+RMB size/hardness and Ctrl+LMB flow/texture-rotation adjustments in the mounted Open Painter 3D and 2D editors. Escape restores initial brush values. Canonical plus Blender 5.0, 5.2, and 5.2.5 Portable add-on SHA-256: `38dc9d0d52b517df773932113edee7607a78000354dd1d05973ad9decd198ffd`.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including new `CHECK_6B_PAINTER_BRUSH_GESTURES_OK`. All existing map baking, texture previews, export presets and keymap cleanup checks passed.
- Live pointer-drag appearance/feel remains unverified; no new GUI session or physical desktop interaction was used. Remaining: complete the screenshot-by-screenshot visual audit and validate the gesture with an isolated or user-operated Blender UI.
- Reference: https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts


## Painter symmetry axis shortcut — 2026-12-02

- Added Painter L to toggle the last selected X/Y/Z symmetry axis. The top brush header buttons now select an axis while retaining the visible enabled state; X is the default axis.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_6C_PAINTER_SYMMETRY_TOGGLE_OK`. Canonical plus Blender 5.0/5.2/5.2.5 Portable add-on hash: `49c1101b7c09d128e994b06ee0cf62e53fc3ce5b3e12f5b9a3ae09a354b98719`.
- Live header rendering and keypress dispatch still need GUI confirmation. VDM status reports Blender private-desktop targets, but `ue_asset_atlas_desktop` start again returned `ISOLATED_APP_PROFILE_REQUIRED`; no physical desktop input or capture was used.
- Next: continue the screenshot-by-screenshot audit and implement remaining official Painter controls without duplicating completed slices.


## All Substance 2D map selector channels — 2026-12-02

- Added `CHECK_5H_ALL_2D_MAP_CHANNELS_OK` to the full acceptance verifier. It checks all 13 selector values against their expected test image: Base Color, Metallic, Roughness, Normal, baked Height/Bent Normal/AO/Opacity, Curvature, Position, Thickness, ID and Emissive. Temporary test data is removed afterward.
- Blender 5.2.5 full acceptance rerun passed `ALL_PARITY_CHECKS_PASSED`; actual bakes, PBR folder import, 222 Asset Shelf previews, eight export presets/33 outputs and existing Painter gesture/keymap checks passed too. Only the existing Blender 6.0 `Material.use_nodes` deprecation warning appeared.
- The Stencil S/Shift+S/Alt+S source and keymap acceptance already exist in `d3911fc`; this slice intentionally adds no duplicate stencil implementation. Live GUI painting/stencil drags, visual screenshot comparison and Atlas save/export handoff remain unverified. Goal stays active.


## Full 3D channel selector — 2026-12-02

- `CHECK_5I_ALL_3D_CHANNELS_OK 13 17` validates all 17 visible 3D modes and the expected image mapping/application for 13 material or mesh-map channels. The baked Height, Bent Normal and Opacity images are checked separately; `NORMAL_HEIGHT_MESH` keeps its combined-node check. Blender 5.2.5 full suite passed `ALL_PARITY_CHECKS_PASSED`.
- VDM reports Blender 5.2.5 as a private-desktop target, but its start call returned `Invalid request or params`; no GUI interaction occurred. Continue non-UI work and retry GUI only after resolving the request contract. Real visual parity, live painting/stencil interaction and Atlas save/export handoff remain open.

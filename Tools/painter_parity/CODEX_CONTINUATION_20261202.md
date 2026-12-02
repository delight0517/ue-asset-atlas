# Codex continuation — Atlas Substance Painter parity — 2026-12-02

- **Project/source:** Atlas Blender integration; canonical root `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`.
- **Current commit:** `d08941b` (`feat(painter): add camera modifier controls`). It adds Open Painter-scoped Alt+LMB orbit, Alt+MMB pan and Alt+RMB zoom bindings routed to Blender's native View3D operators. Prior verified controls are `021061d` (Shift+RMB environment rotation), `60a3b20` (L symmetry axis), and `8cfe7d0` (Ctrl-drag brush settings).
- **BBS:** task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`; owner/session `codex / 01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; active lease verified, `pendingApply=null`. Exact scope: `Integrations/Blender/substance_painter_mode.py`, `work/open-painter-fork`, `Tools/painter_parity`, `docs/TASK_2026-11-30_substance-painter-parity.md`, `work/painter-parity-stencil-s-baseline-20261202.txt`. Installed Blender 5.0/5.2/5.2.5 add-on copies require audited BBS writes.
- **Canonical/install SHA-256:** `6dc026a9f4c9e6ea1d9003ee7b91b2ad736ace5fc5e29aa9ce43e74ff567115e` across the source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable add-on copies.
- **Acceptance:** Blender 5.2.5 `Tools/painter_parity/verify_all_parity.py` passed `ALL_PARITY_CHECKS_PASSED`. It includes Open Painter bakes (Normal/AO/Height/Bent Normal/Opacity), 2D Height/Bent Normal selection (`CHECK_5E`), standard Substance Mode 3D Base Color composite plus baked Height/Bent Normal preview and Material-graph restoration (`CHECK_5F`), and combined Normal + Height + Mesh preview using Open Painter Normal/Height snapshots plus baked AO (`CHECK_5G`); the combined graph is also checked for Normal Map, Bump and AO Mix nodes. Material restoration is verified after the combined preview. The hold-N stencil bypass (`CHECK_6A`), Ctrl-drag brush adjustments (`CHECK_6B`), L symmetry axis (`CHECK_6C`), Shift+RMB environment rotation (`CHECK_6D`), and Alt+mouse camera bindings (`CHECK_6E`) are verified. 222 Asset Shelf previews, eight end-to-end export presets (33 files), layers, shortcuts and cleanup.
- **Earlier verified slices:** `885a8f1` Stencil mouse chords; `4ac9852` Asset Shelf previews; `96b7bd8` export presets; `b91bbda` baked 2D maps; `77e8bdd` standard Substance Mode 3D maps; `a94f72c` hold-N stencil bypass; `8cfe7d0` brush modifier drags; `60a3b20` symmetry; `021061d` environment rotation; `d08941b` Alt camera controls. Alt+Shift+LMB snap rotation and live UI behavior remain open. Source/install acceptance is not proof of full visual parity.
- **Preserved user state:** baseline `work/painter-parity-stencil-s-baseline-20261202.txt` (211 paths; inventory SHA-256 `9ed6829340d6daa7c6aa8188f985912f079b8e428f27e654737e97f5f2a56168`). Do not stage or alter unrelated `ue_asset_atlas.exe.WebView2/**` profile churn.
- **Outstanding goal:** full seven-screenshot visual audit; interactive stencil and camera snap controls; actual brush, layer, mask and 3D/UV painting; bake workflows; save/export and Atlas handoff. Keep the full parity goal active.
- **UI boundary:** VDM reports Blender targets with a private-desktop policy, but starting `ue_asset_atlas_desktop` failed with `ISOLATED_APP_PROFILE_REQUIRED`; no isolated session exists. Do not automate or capture the physical monitor. Existing screenshots are historical evidence only; do not claim fresh live UI acceptance.
- **Next:** continue the screenshot-by-screenshot audit, prioritize remaining Painter controls (including Alt+Shift+LMB snap rotation) and 3D/UV interaction gaps, and verify live gestures when a verified isolated Blender profile is available. Preserve one official app release and commit each verified implementation slice cleanly.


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

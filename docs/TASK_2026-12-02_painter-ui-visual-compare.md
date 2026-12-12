# Task card — Painter UI visual comparison loop

- Project: `ue-asset-atlas`; canonical root `C:\Users\delig\Desktop\app dev\ue-asset-atlas`; branch `main`; HEAD `dc95a41655c0dea41f311fb6ac5469efba09f302` (source work remains uncommitted).
- Objective: improve visual and functional parity with the supplied Substance Painter references through controlled native UI captures; do not report 99% or full equivalence without direct evidence.
- Owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`; active lease through `2026-12-02T10:52:49.455Z`; pendingApply null at 10:02Z.
- Reference: `G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174525.png`.
- Owned paths: `Integrations/Blender/substance_painter_mode.py`, `Tools/painter_parity/`, this card, `docs/TASK_2026-11-30_substance-painter-parity.md`, and `work/painter-ui-visual-review-20261202/`. Three exact Blender install targets were previously authorized and synced through BBS. Preserve unrelated dirty paths, especially WebView2 profile data, `website/dist/texture-paint/`, and `work/open-painter-fork/ui/native.py`; do not stage or commit.
- Source SHA-256 at this checkpoint: `19ca875d2c65fe2513246395c2e800a0dfed82825b744552ae2326c1dfa78084`. Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable copies previously matched this source. Current GUI verifier SHA-256: `2ba36754ca2e7a0e4949ab36dc9d569f1e5f09f64fde18daea5e0da53d3b3036`.
- Verified layout fixes: explicit EXEC_DEFAULT for Blender area split/close; avoid redundant shelf-property writes after an area closes; hide the duplicate 2D sidebar on entry and when the split layout is selected. These address real stalls and a repeated 2D dock.
- Latest isolated Blender 5.2.5 GUI run: Bake Visualization clear FINISHED; F2 yielded 1 3D/0 2D areas; F1 restored 1 3D/1 2D; F3 yielded 0 3D/1 2D; ended with `GUI_VERIFICATION_OK`. The 2D sidebar is hidden and both duplicate asset shelves are hidden. VDM session `3436cd0a-a457-4308-abbf-a582a9ffd92a` was stopped with private desktop removed and input desktop unchanged.
- Comparison evidence: earlier actual-mode captures and named-region reports remain under `work/painter-ui-visual-review-20261202/`. Six regions in the Painter-vs-Atlas comparison are explicitly unmatched, so their scores remain diagnostic only. Disposable isolated Blender 5.2.5 GUI capture `actual-atlas-mode-capture/vdm_registered_height_map.png` shows a registered, patterned Open Painter HEIGHT mesh map selected in the 2D header and visibly displayed in the 2D editor. Runtime status reported “Open Painter 2D Height map shown in 1 view(s).” VDM session `b1f99736-e94c-46a0-b854-7d50c9c4d5c6` was stopped with private desktop/profile removed and input desktop unchanged; this was a disposable scene, not the user's working .blend.
- QA method: `Tools/painter_parity/compare_painter_regions.py` creates named crops, overlays, differences and reports. It gates pixel/SSIM interpretation on explicit same-state confirmation and labels unmatched comparisons diagnostic-only. Current comparator SHA-256: `a1390c93a13a7e707fdae96dd8617304d606952df3bd32aa61cf3bab2a280803`. CLI verification passed: identical same-state image yielded `reviewable_match` and SSIM 1.0; the Painter/Atlas comparison yielded 6 `unconfirmed_state`, 0 reviewable regions. Evidence is in `work/painter-ui-visual-review-20261202/comparator-state-gate-check/`.
- New UI structure capture: `Tools/painter_parity/capture_blender_ui_state.py` emits editor types, pixel/normalized area rectangles, editor-specific settings, active image, and Substance/Open Painter map/channel fields as JSON. SHA-256 `84e5c5a865284dac2c5e97f3f6c0572921a72bccae3483d539611bf5a8cba39c`. Headless Blender 5.2.5 JSON-output check passed (`atlas-blender-ui-state/v1`, one window, factory-startup scene); this validates serialization only.
- Earlier isolated profile limitation was resolved: session `6b265fb4-f498-493a-bbe5-6696b1330c37` loaded canonical Open Painter code directly, entered its workspace, displayed a registered patterned Height map, and was stopped cleanly. Detailed evidence is in the checkpoint update below.
- 2D display diagnosis: Open Painter's `native_snapshot` replaces the image editor's current image with the selected channel composite; an empty disposable texture set produced a uniform gray composite. Registering a patterned Height map and selecting it displayed the pattern correctly. This explains the gray empty-map view and shows the 2D viewer can display the selected map; it does not verify a user's populated project or every map channel.
- Next: use the structure report alongside same-state screenshot crops; check remaining map channels with populated texture sets and evaluate right-dock controls and model framing. Preserve exact paths, sync only authorized targets, and checkpoint source/runtime/evidence separately.



## Checkpoint update — 2026-12-02 10:26 UTC

- The earlier interactive limitation below is superseded: the isolated Blender 5.2.5 profile successfully loaded the canonical Open Painter source directly and entered the `Substance Painter` workspace. Current source SHA-256: `19ca875d2c65fe2513246395c2e800a0dfed82825b744552ae2326c1dfa78084`.
- Persisted layout change removes inherited Timeline, closes the obsolete left Tool Properties split, and gives the left Asset Browser a full-height column. The isolated GUI capture is `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/vdm-source-layout-full-assets-no-timeline.png`; the Height map capture is `.../vdm-source-layout-height-map.png`. Both came from disposable Cube scenes. The latter visibly shows a patterned Height map in the 2D editor. The live Blender state was version 5.2.5 LTS, workspace `Substance Painter`, with NODE_EDITOR, PROPERTIES, VIEW_3D, FILE_BROWSER/ASSETS, and IMAGE_EDITOR areas.
- Structure capture tool SHA-256: `43a57aa90d218ec02cc8a5608022c0a81ee83837c159a6e5fa385ea520836805`; topology comparator SHA-256: `b3c3006be5620fba919c9d5c1e93f76fb224a70bec2710a25c64ab57040e7a29`; annotated reference SHA-256: `b55720bedd10227157316ff065be341f4eefdd356abbb447e0616b9cdb7f0b0d`.
- Comparator run against `atlas-ui-state-source-layout-height.json` found the Asset Browser, 3D viewport, 2D editor, and right Properties area. Their area-bound IoU values were 0.83607, 0.88054, 0.84087, and 0.17056. Timeline was absent. The right dock still contains a large Shader Node Editor above Material Properties, unlike Painter's Texture Set List/Layers/Paint-properties stack; the disposable texture set is `Atlas_UI_Height_Probe`, not reference `M_GasMask`. These are named structural measures only, not an overall similarity score.
- State capture SHA-256: `832b8b74acea23c4922d526757bea3036e7c9780420f8b035f82a652cd639df4`.
- VDM session `6b265fb4-f498-493a-bbe5-6696b1330c37` stopped successfully; receipt confirms target stopped, private desktop/profile removed, output lease released, and input desktop unchanged.
- Next acceptance: use populated user-approved scene/texture-set evidence to check right-dock controls and additional map channels; adjust scene framing and 2D/Asset Shelf presentation only after comparing same-state regions. Then rerun structure capture and the named-region screenshot gate. Do not present any aggregate percentage as 99% parity.




## Material asset to layer verification — 2026-12-02

- In isolated Blender 5.2.5 LTS / Substance Painter workspace, created one temporary texture set on the default Cube and chose catalog material `Fine Wood` (kind `FILL`). The Open Painter selection handler returned false on first selection and the layer count stayed 0. Selecting the same entry again returned apply=true; running the native asset Apply operator returned FINISHED and the active set's layer count became 1 with the layer named `Fine Wood`. The UI capture visibly shows that row in the Layers panel: `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/material-shelf-fine-wood-layer.png`.
- This verifies the Open Painter asset selection/apply path and its layer-stack result in the live Blender runtime. The test set/object were disposable and unsaved. The first-selection/second-selection handler was exercised through the extension's own `select_click` function plus the native Apply operator; literal mouse activation of a shelf thumbnail was not automated in this check.
- VDM session `3223d900-db87-4a14-a3d4-e4beaaeef9d4` stopped cleanly; private desktop/profile removed and input desktop unchanged.



## UV-island material layering verification — 2026-12-02

- Confirmed the installed Open Painter mask model already exposes `MESH > UV_ISLAND`: `island = -1` follows UV islands containing the currently selected faces, while a nonnegative index isolates one island. The mask is editable and attached to the active fill/material layer; no source edit was needed for this capability.
- Live test in isolated Blender 5.2.5 LTS used a disposable mesh with three quad faces: faces 0 and 1 share one continuous UV island; face 2 is a separate island. Added the catalog `Fine Wood` fill layer and an Open Painter `MESH` mask with `kind=UV_ISLAND`, `object=IslandProof`, `island=-1`; selected only face 0. Actual evaluated triangle coverage was face 0=1, face 1=1, face 2=0. Setting island index 1 changed coverage to face 0=0, face 1=0, face 2=1. Runtime assertion `coverage_ok=true`.
- UI capture: `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/uv-island-mask-proof.png`; mask-selected view: `.../uv-island-mask-details.png`. The selected mask appears under the `Fine Wood` layer. This establishes that selecting one face can target the full connected UV island and that another island can be isolated independently.
- Test mesh and layers were unsaved and disposable. VDM session `655f2d94-f5fb-4820-affc-71d53b82976e` stopped cleanly; target/profile removed and input desktop unchanged.
- Next UX improvement if desired: expose the existing UV Island mesh-mask selector more directly beside asset application, so artists can apply a material to a chosen UV island without searching through mask settings. Current behavior is available through Open Painter's layer mask controls.



## Painter tutorial placement — 2026-12-02

- Moved the eight-step Korean onboarding panel from the default Painter sidebar category to the existing Assistant category. The Painter tab now opens directly to Texture Set and Layers, reducing UI obstruction while keeping the guide available in Blender.
- Fresh isolated Blender 5.2.5 LTS GUI verification entered the Substance Painter workspace. The default Painter tab capture shows no tutorial panel; selecting Assistant displays the tutorial alongside the Assistant tools. The disposable scene was not saved; the VDM session was stopped with the private desktop removed and input desktop unchanged.
- Captures: `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/assistant-tab-painter-default-no-tutorial-20261202.png` and `.../assistant-tab-tutorial-20261202.png`.
- Canonical Open Painter source and Blender 5.2 Roaming / 5.2.5 Portable installed `ui/native.py` files match SHA-256 `a63f780e5557f40ab5734414a301b140899967a690637e1e8f356ce0aa7ad472`. Blender 5.0 was not changed.
- This improves the default working layout and keeps the tutorial accessible; it is not evidence of full Painter visual parity. The right dock and model framing differences recorded above remain open.


## Visual parity pass — 2026-12-03

- Removed `PHYSICS_PT_add` buttons from the top of the right dock (`_gate_physics_panels_for_painter`), reordered `_draw_painter_properties_atlas` to `TEXTURE SET LIST` → `LAYERS` → `PROPERTIES - INSPECTOR` → `PROPERTIES - BRUSH` → collapsible `LOW/HIGH BAKE & SP BRIDGE` → `초보자 가이드`, switched left `ASSETS` browser to a compact 3-column grid, removed floor/axis grid overlays from the main 3D painting viewport, and updated `verify_gui_ui.py` hero framing.
- Verified in Blender 5.2.5 LTS: `verify_gui_ui.py` (`GUI_VERIFICATION_OK`), `verify_all_parity.py` (`ALL_PARITY_CHECKS_PASSED`), `verify_roundtrip_and_lowhigh.py` (`ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`), and inspected `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/painter-default-flow-20261203/ui_painting_3d2d.png`.

## Unified Dock Mode Switcher & Bake Mode UI Capture — 2026-12-03

- Added `Paint | Bake | Export` mode switcher inside `_draw_painter_properties_atlas` (`work/open-painter-fork/ui/native.py`) backed by `scene["atlas_painter_active_task"]` in `OP_OT_show_task` (`work/open-painter-fork/ui/bake_view.py`).
- Inspected updated Blender 5.2.5 LTS captures:
  - `ui_painting_3d2d.png`: smooth `Fine Wood` material evaluated on `TestProp_low` in 3D and live `Fine Wood` BaseColor shown in 2D beside the `Paint` right dock.
  - `ui_bake_viz.png`: `Bake` mode active in right dock showing `Low / High Quick Prep`, `Bake Selected Maps`, `Output Settings`, and `High-Poly Parameters` alongside 3D cage/seam visualization.
- All three Blender 5.2.5 verification suites exited 0 (`GUI_VERIFICATION_OK`, `ALL_PARITY_CHECKS_PASSED`, `ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`).

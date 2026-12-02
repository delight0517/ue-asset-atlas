# Execution card — Atlas Painter-like mode

- Task: `bb-5cced84a-2e7c-49c5-a78c-b6075a65651c`; owner: Codex current thread.
- Project ID/type: `ue-asset-atlas`, Windows Unreal asset archive with Blender integration and a pywebview desktop shell.
- Canonical source for this Antigravity continuation: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`, baseline HEAD `619e663277f2fd2dd53b9760fba00a3fa16bfcb0`. Referenced Antigravity conversation: `e037ff65-5d20-4a8f-ac6a-c085336e8a68`.
- Baseline porcelain inventory: `work/substance-painter-mode-baseline.json`; full changed-path list captured before this task's product writes. The sole pre-existing product-source change adopted from Antigravity is `Integrations/Blender/substance_painter_mode.py` (SHA-256 `E01DA1A955C29BD57A885C3B35C385C525BB4BC34C61F07BDB098B27EE8E0CC7`). WebView2 profile files remain excluded and untouched by this task.
- Objective: deliver a Painter-like authoring mode in Atlas matching the supplied seven Painter screenshots and interactions feature by feature. Full parity remains open; don't claim 100% equivalence without detailed visual and operation evidence.
- Screenshot requirements observed: 3D and 2D/UV views; brush size/flow/opacity/spacing/angle/jitter/alignment/stencil controls; texture-set/material channels; layers/assets; bake settings (resolution, dilation, diffusion, high-poly, cage/ray distances, map list); live result and bake log.
- Antigravity handoff: its custom Blender add-on implements Ucupaint toggles, several smart-mask/bake controls and a six-pane workspace split. It is not full Painter functionality. UI verification remained incomplete after Blender workspace manipulation crashed; the final generated screenshot could not be decoded here. Installed add-on hash matches the source add-on hash. No Blender process was running during pickup.
- OSS base: official `https://github.com/storytold/texturecraft`, pinned source checkout HEAD `ead9faea40bfc9497e8bcfa42eae28d1e8e21ae5`, app version 0.6.1. Upstream describes a Painter-like 3D/2D workspace, brush/layer/mask/material/bake/export functions and browser/WASM frontend. Its README self-estimates about 93% workflow parity; that estimate is not proof of parity. Source is MIT OR Apache-2.0. Exact license texts, `NOTICE`, and `ATTRIBUTION.md` accompany the built app. Atlas does not include upstream brand logos.
- Build: Trunk 0.22.2 installed under task-local `work/texturecraft-build`; `wasm32-unknown-unknown` target installed. Release browser bundle built from the pinned checkout with Trunk's configured `wasm-release` profile and WebGL2 query fallback. WASM size is 23,104,396 bytes; SHA-256 `6ECD88EDF054B520F5AADBB31D971C4EF13122DA3BDD3AA3974E5F9673D0D0FA`. Atlas candidate output lives at `website/dist/texture-paint/`. Verified the page and WASM are served HTTP 200 from a task-owned local server and the WASM MIME is `application/wasm`. The duplicate build output under the source checkout was hash-compared then moved to the Recycle Bin; Cargo cache remains available for subsequent iteration.
- Atlas wrapper: `website/dist/modules/substance-painter-mode.js/css` adds a topbar launch button and full-window same-origin iframe. Escape hides the session; an explicit confirmed session end tears down the iframe. Hot replacement remains blocked while the painter session has loaded so module reload cannot discard unsaved memory state. `website/dev_server.py` now provides the correct WASM MIME type.
- First slice files reserved: `Integrations/Blender/substance_painter_mode.py`; task card and `work/substance-painter-mode-baseline.json`; `website/dist/modules.json`; `website/dist/modules/substance-painter-mode.js/css`; `website/dist/texture-paint/`; `website/dev_server.py`; `docs/THIRD_PARTY_NOTICES.md`; task-local `work/texturecraft-source/` and `work/texturecraft-build/`. Do not touch the separate OpenSource checkout or any pre-existing WebView2 profile paths.
- QA target: source/static checks plus task-owned local HTTP server only. The standalone route and WASM are served HTTP 200; a task-owned server confirmed the WASM MIME is application/wasm; wrapper JavaScript syntax was checked. Blender 5.0.1 `--background --factory-startup` imported and registered/unregistered the add-on successfully. Synthetic 512px bakes for all nine implemented maps (Normal, World Normal, ID, AO, Curvature, Position, Thickness, material-Bump Height and Principled Alpha Opacity) passed; selected-to-active high-poly+cage bake passed; active object, selection, mode, render engine and cage settings were restored. The embedded Atlas workspace was launched in the hidden Codex IAB on loopback port 4178; sample project loaded, a 3D dab appeared in its 2D UV view, and Undo removed it after a second Ctrl+Z input. No save/export, Blender handoff or physical-desktop input/capture occurred; the source sample remains unchanged.
- SpaceKeeper: its status succeeded; its scan hit `UnboundLocalError: cannot access local variable 'parts' where it is not associated with a value` in `core.py:197` via `core.py:355`. No SpaceKeeper cleanup was claimed. The verified duplicate build output was safely sent to the Recycle Bin.
- Blender slice update: removed the incorrect E-to-eraser binding (Painter E is rotate; Blender's native E is preserved); wrapped baking to restore active object, selection, mode and render/cage settings; added Blender padding mode, cage/rays, Position, material-Bump Height and Principled Alpha Opacity bakes. Height is material-input based, not Painter's high-poly geometric Height algorithm. Bent Normal and complete Painter bake parity remain open. Source hash `FD5826FF829149512DABAA36C0983E1EDBF746476EBA0516EE76992DA86D8B30`.
- Atlas runtime integration follow-up (2026-11-30): the running canonical Atlas server (PID 81032, loopback port 4178) served the Painter launcher module. A hidden Codex in-app browser provided the isolated AI surface; no physical-desktop input or capture was used.
- Root cause: `website/dist/app.js` only inserts a stylesheet when a matching `<link data-module-style>` is already present. The Painter stylesheet was registered in `modules.json` but had no predeclared link, so the dialog stayed in normal document flow at y=7107 and was offscreen.
- Fix: the reserved Painter module now creates its own tagged same-origin stylesheet link during initialization and waits for the stylesheet load before opening the dialog; on failure it reports a visible status. Module manifest cache key bumped to `substance-painter-mode-ead9fae-v2`. `substance-painter-mode.js` SHA-256 `73784A1F855BAA5471B928A81A0872DA3EF9B0F41AF1483BA5AA868B34091BD0`; `modules.json` SHA-256 `4FD24A4C8BA1DAD431BB3A751F99974B60D794086605000255A1EA09EDDE4A`.
- Isolated runtime verification after the fix: topbar button present; click opened same-origin `/texture-paint/index.html?webgl`; computed Painter overlay was fixed at (12,12), 1241×696 with z-index 10000; screenshot showed TextureCraft's Assets, 3D/2D view region, Texture Sets, Layers, Properties and painting toolbar. Sample load and paint are detailed below. The IAB used WebGL2 fallback.
- Sample-load and interaction follow-up (2026-11-30): `File > Open Sample Project` raised a browser file chooser. Playwright `setFiles` supplied task-local `assets/samples/Material Ball.tcraft` (2,271,303 bytes); after the pending selection finished, the iframe showed a Ball texture set, 3D ball and corresponding 2D texture. A drag painted a white dab visible in both 3D and UV; two Ctrl+Z inputs were needed before it visibly disappeared, so one-step Undo parity is not yet confirmed. Source sample was not saved or modified. `keymap.rs` and engine command specs define Y=enable quick mask, U=edit and I=invert. In UI, I produced a visible quick-mask-editing screen and U returned to the regular view; Y's effect and the complete Y/U/I state sequence were not conclusively verified. No export or Blender handoff was tested.
- Runtime warning: the loaded page reported `WebAssembly.instantiateStreaming` fallback because the active port 4178 server sent a non-`application/wasm` response. Current `RustApp/src/main.rs` source maps `.wasm` to `application/wasm`, but the live PID 81032 is the existing installed executable and has not loaded that source edit; it needs a separately scoped candidate/restart to confirm the fix.
- Earlier standalone candidate checks reportedly verified a sample stroke, Undo and quick-mask Y/U/I, but those results do not prove integrated Atlas behavior.
- Remaining: confirm one-step Undo and Y/U/I in the embedded runtime; verify save/export and Blender handoff; compare each feature and control against all seven supplied screenshots; rebuild/promote the native MIME fix only with exact build-path ownership; full parity remains open.
- Browser sample-open follow-up (2026-11-30): fixed the WASM `File > Open Sample Project` route in task-local TextureCraft source so it queues the bundled `Material Ball.tcraft` through the existing `Pick::Open`/`load` path (retains the unsaved-project prompt) instead of opening a file chooser. `cargo check -p texturecraft-ui-egui --target wasm32-unknown-unknown` passed; existing unrelated `framework.rs` unused-import warning remains. Trunk 0.22.2 release build passed to isolated `work/texturecraft-build/atlas-preview/texture-paint/` (WASM 25,375,699 bytes; SHA-256 `42C22DCE70BB64C26CD1E115B96DDE06118B441296B5229F7C80CE5E6ED3A736`). On port 4179 the candidate loaded the bundled Ball with its 3D and UV views without a file chooser; one brush drag appeared on both views and one Ctrl+Z removed it. Stencil tab and Material/single-channel/mesh-map view selector were visibly present. Candidate-only check; official `website/dist/texture-paint/` and the already running installed Atlas were not replaced or restarted. Full parity, save/export, Blender handoff, bake interaction and remaining shortcut checks stay open.
- Embedded runtime follow-up (2026-11-30): unsaved-prompt guard confirmed—after a temporary paint stroke, reopening the sample showed `Unsaved Changes` with Cancel / Don't save / Save. Cancel preserved the candidate session; session was later ended without saving. Source commands define Y as a quick-mask toggle, U as edit toggle, and I as invert. Candidate runtime sequence `Y → U → I → Y` enabled the empty mask (no visible change until editing), entered the red edit view, visibly inverted its overlay, then returned to ordinary painting. The shortcut settings panel and mask management actions are present. No files from this candidate project were saved.
- Bake-mode parity pass (2026-11-30): isolated Atlas candidate opened Material Ball, switched to Bake Mode, and showed Texture Sets, Mesh Map Bakers, Common Settings, Mesh Map Settings, Baking Log and bake visualization. `Bake (14)` completed 14 maps across two texture sets in 18.9 s; the log filled and the mesh-map preview visibly changed. Candidate session was ended without saving. This verifies the user screenshot's bake workflow at one sample and low 256 bake resolution; high-poly/custom-cage inputs and production-size fidelity remain unverified.
- OSS comparison note: official SubCraft README advertises MIT/Apache-2.0, native Windows/Linux app, `.spp` import, and a Painter shortcut preset; it does not offer the same WebAssembly embed path verified for TextureCraft. It was not downloaded or used. No code from SubCraft was read or copied.


## Antigravity handoff pickup and install parity 2026-12-01

- User requested continuation of Antigravity conversation `e037ff65-5d20-4a8f-ac6a-c085336e8a68`; read-only history identifies the work as the UE Asset Atlas Blender Substance Painter add-on.
- Canonical source was `Integrations/Blender/substance_painter_mode.py`, SHA-256 `FD5826FF829149512DABAA36C0983E1EDBF746476EBA0516EE76992DA86D8B30`. Before this update, the Blender 5.0 user add-on install had SHA-256 `E01DA1A955C29BD57A885C3B35C385C525BB4BC34C61F07BDB098B27EE8E0CC7`.
- BBS takeover on the predecessor task initially exceeded the MCP 30-second response window while it fingerprinted the task's large directory scopes. The call completed asynchronously; `bbs_authorize` then returned allowed for the predecessor task and the exact Blender source path. No lock-file removal or direct-write bypass was used. A duplicate queued task was paused to clear overlapping claims.
- Before replacing the installed add-on, the old bytes were preserved in `work/handoff-installed-substance_painter_mode_20261130.py`; its audited SHA-256 is exactly `E01DA1A955C29BD57A885C3B35C385C525BB4BC34C61F07BDB098B27EE8E0CC7`.
- BBS apply operation `7358d8da-c9ae-4a15-a239-4b335d933c01` installed the canonical source at `C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.0\scripts\addons\substance_painter_mode.py`. Source and installed hashes now both equal `FD5826FF829149512DABAA36C0983E1EDBF746476EBA0516EE76992DA86D8B30`.
- Blender 5.0.1 background verification passed: add-on `register()` and `unregister()` both completed using `--background --factory-startup`; no Blender GUI was opened. This verifies load/registration and install parity, not visual controls or full Painter behavior.
- Remaining scope is unchanged: validate Painter map import/export handoff, one-step Undo, Y/U/I sequence, save/export, Blender handoff and all seven reference screenshots. Full parity and live target-runtime visual verification remain open.


## Resume checkpoint — 2026-12-01

- Current thread formally took over task `bb-5cced84a-2e7c-49c5-a78c-b6075a65651c` via BBS after the user asked to pick up Antigravity conversation `e037ff65-5d20-4a8f-ac6a-c085336e8a68`. The add-on source and Blender 5.0 system add-on destination are reserved and authorized.
- Reopened all seven user reference screenshots. Confirmed they require the baking workspace and settings (output size, dilation/diffusion, high-poly and cage controls, map list/log), brush/stencil properties, assets/material thumbnails, layer/texture-set controls, 3D + UV views, grayscale mask, and material/single-channel/mesh-map view selector.
- Added persistent per-map bake logging to `Integrations/Blender/substance_painter_mode.py`: start, each completed output, completion, and failures; keeps the latest 40 entries and displays the latest six in the bake popup. Modal failure now removes its timer and ends progress reporting. This improves the screenshot-matched Baking Log but is not full Painter parity.
- BBS apply operation `79caa2ea-0872-45bd-8f5f-e33d83a86e72` updated the reserved source; operation `a92bb5de-1cdd-4b64-ab9c-aa4799478f08` synchronized the reserved Blender 5.0 add-on install. Source and installed SHA-256 both: `B786B9472B2C9D1F3B8AA645F35CD6109C77AF52BAFA037382B5118F7EB310FC`.
- Blender 5.0.1 background verification loaded the installed add-on from the intended Roaming path, registered it, created a UV-mapped cube and baked Normal at 512, observed log entries `Started`, `Done: NORMAL`, `Completed: 1 map(s)`, then unregistered successfully. The first test attempt loaded the prior add-on because its directory was appended after Blender's existing path; that attempt was discarded and the installed-path test was rerun with the correct path priority.
- Remaining: real GUI layout/controls against all screenshot interactions; validate the full bake map set including high-poly/custom cage and error behavior; brush/asset/mask/layer interaction parity; Painter shortcut sequence; save/export and Atlas handoff. Full 100% parity is not established. Open Painter remains Blender 5.2+ only, while this installation is Blender 5.0.1; do not install that incompatible release. Ucupaint/Principled Baker/export helper are present and may be used as separate add-ons, subject to their individual capabilities and licenses.

- Follow-up validation: an intentional Normal bake exception in the installed Blender 5.0.1 add-on produced a `FAILED: NORMAL` log entry and reset `is_baking` to false. Blender background reports operator ERROR by raising RuntimeError to Python, so the verification harness caught that expected exception; the add-on cleanup and log assertions passed.


## Channel preview parity follow-up — 2026-12-01

- Extended the reserved Atlas `auto_uv_texture_preview.py` add-on with channel choices for Height, Mask/Opacity, Mesh Map, AO, Curvature, Position, Thickness and ID alongside Auto/Base Color/Metallic/Roughness/Normal/Emissive. Height lookup traces the material's Bump Height input; other added channels resolve material image textures by map-name keywords. If a requested channel image is missing, the UV/Image Editor is cleared instead of retaining the previous channel.
- BBS source operations: `385f458f-1834-4d06-9ca9-f7384e0ad929`, `739f0075-2df3-44f4-8715-781688926836`, and `439dddc4-ff67-4d0f-a088-163f6b40798a`. BBS install operation: `da47e8ee-df19-4203-88b9-4167053411be`. Source and installed SHA-256 both `080A8D6A6EDF7A29DBE45AE85BA340C6C9A480237794725F52A1D52C6638CA24`.
- Blender 5.0.1 background verification on both task source and installed addon loaded the new enum entries and confirmed Height through Bump input, Mask by image name, AO and Mesh Map lookup, and missing Roughness returns no stale image. The first Mesh Map test exposed missing `_AO` keyword matches; added the keywords and reran successfully.
- Preserved the exact prior installed file in `work/rollback-auto_uv_texture_preview-20261201.py`; SHA-256 `126DF7CD2A5E5293E5C59AC0F50F019E5D4AFC7E88A0AC909C3BAEF5AE536D66`, verified equal to the previously installed preimage and clean Git HEAD.
- Scope limit: this selector changes the image shown in the UV/Image Editor. It does not yet isolate a selected channel in the 3D viewport or reproduce Painter's combined Normal+Height+Mesh visualization. Full shortcut, layer/mask painting, workspace GUI and total parity remain open.


## 3D channel preview follow-up — 2026-12-01

- Added a 3D viewport channel selector to the Substance Mode panel. Choices: Material, Base Color, Metallic, Roughness, Normal, Height, Mask, Mesh Map, AO, Curvature, Position, Thickness, ID and Emissive. Channel view inserts a tagged temporary Emission node between the material output and the selected channel source; Material mode, leaving Substance mode, or add-on unregister restores the original output connection and removes the temporary node. The UI also shows whether a matching input/map was found.
- BBS source apply operation `c5bc47a1-5a0c-4163-8985-80c956735cc0`; Blender 5.0 add-on install operation `6b1cb019-92ec-4cc5-b453-b18f128a8a67`. Source/install SHA-256 both `072A312784C701A3CCEDD7C21710A59DA75DF12356013FA57613077D744D5FB5`.
- Preserved the pre-3D-preview installed add-on at `work/rollback-substance_painter_mode-20261201-pre-3d-preview.py`, SHA-256 `B786B9472B2C9D1F3B8AA645F35CD6109C77AF52BAFA037382B5118F7EB310FC`.
- Blender 5.0.1 background integration check loaded the installed add-ons and switched through 13 channel modes; each generated one tagged preview node and returning to Material restored the original Principled-to-Output connection with no preview nodes left. A focused source check confirmed Roughness/Base Color values and that Height follows the Bump Height image. This verifies node-graph operations, not rendered GUI appearance.
- UI follow-up still needed: launch Blender 5.0.1, activate Substance Mode on a UV-mapped mesh, confirm the 3D View selector visibly changes to each channel, confirm Material restores the original appearance, and inspect UV Image channel selection. Capture the Blender window if any panel is missing or shows an error. CUA native app access is unavailable in this session, so no physical desktop control or live GUI capture was performed.
- Remaining scope: brush property/stencil interaction, layer and mask editing parity, workspace panel arrangement, Painter shortcut equivalence, 3D display fidelity per channel, save/export/handoff, screenshot-by-screenshot visual review. Full equivalence remains unverified.

## Painter shortcut and plugin comparison follow-up — 2026-12-01

- Confirmed the local plugin baseline: Ucupaint 3.0.2 is installed and remains the practical Blender 5.0.1 reference for layered materials and masks; Principled Baker and the texture export helper are installed as separate addons. Open Painter 0.15.1 is the closest broad open-source Painter-style candidate, but its official requirement is Blender 5.2+, so it is not compatible with this installed Blender 5.0.1. Do not merge third-party source into Atlas; compare behaviors and integrate through the separate addon boundary when useful. Sources: https://extensions.blender.org/add-ons/ucupaint/ ; https://openpainter.dev/download ; https://github.com/caspianmoon/open_painter.
- Added Painter-like shortcut handling to `substance_painter_mode.py`: [ and ] adjust texture brush size; X inverts brush color; C/Shift+C cycle material channels; B/Shift+B cycle mesh maps; M restores Material view; F9 returns an active mesh to Texture Paint. Every new operator polls `scene.substance_painter_mode`, so mappings are inactive outside Substance Mode. E retains Blender's native behavior. F8 and Ctrl+Shift+B continue to open the existing bake popup.
- Blender 5.0.1 background verification loaded the installed addon, confirmed the operator is unavailable with Substance Mode off, then exercised channel/map forward and reverse transitions, Material restore, brush size changes (100→90→99), RGB inversion and the registered shortcut keymap entries. Result: `SHORTCUT_VERIFY_OK keymaps=12`.
- Source and installed addon SHA-256 now match: `8558B6C4D9951FD235DBAAD18F491697B41A7D159379486D0943517E0BC27665`; `git diff --check` passes for the addon source.
- Interaction limits remain: brush-size adjustment uses 10% steps because Painter's exact increment curve is not reproduced; channels and mesh-map views are Blender preview approximations; no live GUI shortcut test or visual parity check has been performed. Full layer/mask editing, brush/stencil controls, export/save/handoff and all-seven-screenshot review remain outstanding.

- Painter numeric tool shortcuts added in the Blender adapter: 1 selects Draw/Mix, 2 selects Draw/Erase Alpha, 4 Fill, 5 Smear, and 6 Clone. These map to Blender 5.0.1's `image_brush_type` values and are only active in Substance Mode. Blender has no matching Painter Projection tool for shortcut 3 in the current adapter, so 3 is intentionally left unmapped. Existing `substance_painter_export.py` separately provides an Alt+L Ucupaint layer/mask popup plus Ctrl+Alt+Shift+E send-to-Painter and Ctrl+Alt+Shift+I live-pull handoff; those remain bridge features, not texture-authoring parity.
- Follow-up Blender 5.0.1 installed-addon verification exercised Paint, Erase, Fill, Smear and Clone brush settings as well as channel/map cycling, brush size and inversion. All 17 registered add-on keymap entries were removed by unregister; result `SHORTCUT_VERIFY_OK keymaps=17`. Source and install hashes match at `F7B21A3A30B4BEAFAD71CFCE1D8E4E931112BA51474F879305CD504156E088E6`.

## Brush and stencil controls follow-up — 2026-12-01

- Expanded the Substance Mode sidebar with live Blender texture-paint controls when the mode is active: brush size, opacity/strength, flow, spacing, jitter and unit, pressure toggles, brush alpha, texture alignment, angle, follow-stroke/rake, random rotation and angle, brush mask and mask alignment, stencil image/layer and inversion.
- The controls reference Blender 5.0.1's native brush and ImagePaint properties. Blender background invocation registered the installed addon and executed the panel draw method against a property-checking layout stub without missing-property errors: `PANEL_DRAW_API_OK`. This verifies the controls can be drawn against the installed RNA properties; it is not a rendered screenshot or physical UI inspection.
- Source/install SHA-256 now matches at `E85CB9124F40192AAAE1DE7E6ADE926FD334FF21E16814CF3A6D7EC820C53B33`. Preserved the exact prior installed addon as `work/rollback-substance_painter_mode-20261201-pre-brush-controls.py` (SHA-256 `F7B21A3A30B4BEAFAD71CFCE1D8E4E931112BA51474F879305CD504156E088E6`). `git diff --check` passes.
- Still unverified: visual layout against the supplied screenshot, stencil interaction while painting, stencil/alpha brush assets, layer-stack editing behavior and full per-feature parity.

## Ucupaint layer-stack integration follow-up — 2026-12-01

- Fixed the Blender addon’s Ucupaint setup: the prior implementation tried to call nonexistent `node.y_add_new_ypaint_layer`, and its detector missed the actual Ucupaint group node tree. It now detects `node.node_tree.yp.is_ypaint_node` and calls Ucupaint 3.0.2's installed `wm.y_new_layer` operator to create a Base Layer only when the editable stack is empty.
- Added an Atlas popup button that delegates its contents to Ucupaint's registered `VIEW3D_PT_YPaint_main_ui.draw`; this provides Ucupaint's actual editable layer/mask UI instead of the earlier bridge popup's texture-image fallback. The popup draw path executed with installed Ucupaint in Blender 5.0.1 background. No rendered popup screenshot or mouse interaction has been verified.
- Installed-addon check created exactly one Base Layer on first setup and still exactly one after a second call: `UCUPAINT_LAYER_STACK_OK layers=1 no_duplicate=1` (setup/second-call assertions). The Ucupaint panel draw path also completed: `DRAW_FINISHED`.
- Source/install SHA-256 now matches at `DC21332CA81F3A75E554AB8236B7ED8CABA996A843F5BB9AA3C7A6795143376F`. Preserved exact pre-change installed addon at `work/rollback-substance_painter_mode-20261201-pre-ucupaint-layer-stack.py`, SHA-256 `E85CB9124F40192AAAE1DE7E6ADE926FD334FF21E16814CF3A6D7EC820C53B33`.
- Remaining: verify the popup visually in Blender, test layer/mask add/edit/toggle operations with a real texture-paint session, and compare all seven screenshots; full parity remains unproven.

- Ucupaint operation check on the installed Blender 5.0.1 addon created a second editable image layer with an image mask, confirmed both layers in the native stack, and toggled the active layer off/on. Result: `LAYER_MASK_OPS_OK`; this verifies Ucupaint data/operator behavior in background, not painting into the mask in a rendered 3D/UV session.

## Mask paint-target synchronization — 2026-12-01

- Added `_sync_ucupaint_texture_paint_target` to the installed Atlas addon and call it immediately after entering Blender Texture Paint. It delegates to the installed Ucupaint `set_active_image_for_editor_and_painting` helper so its active layer or active image mask becomes Blender's ImagePaint canvas.
- Before this change, an Image mask could be active in Ucupaint while Blender's paint canvas remained unset after switching modes. Verification through the installed Atlas Substance Mode operator now enters Texture Paint with the generated Base Layer image assigned as the paint canvas (`SUBSTANCE_MASK_PAINT_TARGET_OK`).
- With Substance Mode active, creating a Ucupaint image layer with an image mask resulted in `mask.active_edit=True` and the paint canvas exactly equaled the Ucupaint mask source image (`IS_MASK_CANVAS True`). This confirms paint-target routing in Blender 5.0.1 background; actual mouse stroke and rendered 3D/UV appearance still need GUI verification.
- Source and installed addon SHA-256 now match: `70BAE9192FF8213A86CFBFC6D3D0EC871BA6F467D648F3918A24D75E3EDCA7AE8`. Preserved prior installed addon at `work/rollback-substance_painter_mode-20261201-pre-mask-canvas-sync.py`, SHA-256 `DC21332CA81F3A75E554AB8236B7ED8CABA996A843F5BB9AA3C7A6795143376F`.


## Active-mask inversion shortcut — 2026-12-01

- Added Painter-style `I` in the Blender Image Paint keymap, scoped to Substance Mode. It locates Ucupaint's active-edit mask and adds a dedicated `Atlas Painter Invert` modifier on first press; later presses toggle that modifier. It uses Ucupaint's shader-node INVERT modifier, leaving source image pixels untouched. Existing user-created invert modifiers are preserved.
- Blender 5.0.1 background verification used an actual mesh, Ucupaint Base image layer and Image mask. The shortcut added exactly one modifier, toggled it off and on, registered `I`, and became unavailable when Substance Mode was off: `ATLAS_PAINTER_I_MASK_INVERT_OK`.
- Source and installed addon hashes match: `8E05537D2E5DA627930173617C50C53238E9A1993BB566AD7732037C384CA6FE`. Exact pre-change source/install snapshot is preserved at `work/texturecraft-source/rollback-substance_painter_mode-20261201-pre-mask-invert.py`, SHA-256 `9792A56ED7A29B52F33BB55A1E2950DA14AC3533D550D42639526B634F61FD5C`. This file is in the reserved task-local TextureCraft source workspace and does not alter tracked upstream files.
- Remaining: visually confirm the active-mask `I` behavior while painting; verify Undo in Blender UI, inspect the I key conflict behavior with the full workspace, and continue the seven-screenshot feature comparison. Full equivalence remains unproven.


## Painter quick-mask Y/U/I shortcuts — 2026-12-01

- Added the Substance Mode-only `Y`, `U` and `I` shortcuts using Ucupaint's own layer-mask system. `Y` toggles the active Image mask; `U` toggles mask editing; `I` adds and toggles a dedicated non-destructive invert modifier. This is a Ucupaint layer mask standing in for Painter/TextureCraft's quick-mask state.
- Entering/exiting mask editing calls Ucupaint's installed image-target helper so Blender's paint canvas switches between the mask source image and the active paint-layer image. The helper resolves the active-edit image mask, or the most recent Image mask in the active layer after editing is turned off.
- Blender 5.0.1 background acceptance created an actual mesh, Ucupaint Base image layer and Image mask. It verified Y off/on, U edit off/on, mask/layer canvas assignment after each transition, I modifier on/off/on without duplicates, all three keymaps, poll-off outside Substance Mode, and keymap cleanup on unregister: `ATLAS_PAINTER_YUI_MASK_ACCEPTANCE_OK`.
- Source/install SHA-256 match: `49C60FCC224C3100BAD50679A493445C7743BA72C965C5174C5B7BC8002207FE`. The pre-Y/U source snapshot is `work/texturecraft-source/rollback-substance_painter_mode-20261201-pre-quickmask-yu.py`, SHA-256 `453A3842EFF0A7F79A2FC4807FDFD8AAB68F6D9F1898562F8934644B7F35AB4E`.
- Remaining: verify the visible Blender panel and an actual mouse stroke on the mask in 3D and UV views; compare all seven supplied screenshots. Ucupaint's stack mask is an approximation of Painter's separate quick-mask buffer, so visual/state parity still needs review.

## Persistent Painter-side texture sets and layers — 2026-12-01

- Added a persistent Substance Mode `Texture Set List` sidebar panel. It lists the active mesh's material slots, selects a slot as the current Painter-style texture set, initializes its Ucupaint base layer when available, synchronizes the paint target, and reports a usable image resolution discovered in the material's nested node trees.
- Added a persistent `Layers & Masks` panel that delegates its contents to Ucupaint's native editable layer-stack panel, so users no longer need to open the Atlas popup to see and edit the stack. The prior popup remains available.
- Blender 5.0.1 background acceptance verified add-on registration/unregistration, panel mode gating, image-size discovery (2048×1024), active material-slot switching, and no-image fallback: `ATLAS_PAINTER_PERSISTENT_STACK_ACCEPTANCE_OK`. Harness: `work/texturecraft-source/acceptance-persistent-stack-20261201.py`, SHA-256 `B883ED3E375B18AE8874305E0318455BD5CD3655FB484F585393FEA419DFF546`.
- Source and installed add-on SHA-256 both `FF34470A6FC30424309B0BF4D3E1318CB18F685D923CF995AB6CCDC2F72F6F37`. Exact pre-change source/install snapshot: `work/texturecraft-source/rollback-substance_painter_mode-20261201-pre-persistent-stack.py`, SHA-256 `7D01CE6AE3ED628986646D1A1F746231204C0B118963DC104045775806A4C1C8`.
- Limitation: the Texture Set List maps Blender material slots to Substance-style sets; this does not yet implement Painter's full texture-set management/UDIM behavior. Background verification proves registration and control logic, not a rendered Blender sidebar, direct paint stroke, or the seven-image visual comparison. Those remain open.

## Open-source Blender texturing candidates — 2026-12-01

- Ucupaint 3.0.2 is already installed and is the current Atlas layer/mask backend. Official listing: https://extensions.blender.org/add-ons/ucupaint/ .
- Texture Mixer is another GPL-3.0 Blender extension with a layer stack, paint/fill layers, masks, multi-channel painting, baking and export. Its official listing says Blender 4.5 LTS or newer, so Blender 5.0.1 meets its stated version; its author describes the add-on as alpha and documents stability/performance limitations. It is a comparison candidate, not enabled alongside Ucupaint.
- Open Painter is the broadest open-source candidate found (GPL-3.0-or-later; layers, masks, mesh-map baking, smart materials and export), but the current release requires Blender 5.2 or newer. Do not install it into this Blender 5.0.1 environment.
- Sources: https://extensions.blender.org/add-ons/texture-mixer/ ; https://github.com/caspianmoon/open_painter ; https://openpainter.dev/download .
- Selection: continue with the already installed Ucupaint stack for the current Blender version; evaluate another layer backend only if it closes a named screenshot gap without breaking existing Ucupaint project compatibility.


## Blender-native Painter route — 2026-12-01

- User clarified that the requested workflow must run inside the Blender application. The primary path is now a Blender-native Open Painter editor integration; TextureCraft remains an Atlas web fallback/reference, and Ucupaint remains the Blender 5.0 fallback rather than the primary Painter implementation.
- Current installed Blender is 5.0.1 at C:\\Program Files\\Blender Foundation\\Blender 5.0. Open Painter 0.15.1 requires Blender 5.2.0+ and runs as a native Blender editor. Its public API entry is `bpy.ops.open_painter.workspace()`, which switches the current editor area to Open Painter; editor id is `OpenPainterEditor`. This supports a one-click Blender “Substance Mode” launcher.
- Selected target: official Blender 5.2.5 LTS portable, installed side-by-side under user Local Programs to avoid elevation and preserve Blender 5.0.1. The Blender Foundation release page identifies 5.2.5 as LTS, supported until July 2028. Official Windows x64 ZIP URL: https://download.blender.org/release/Blender5.2/blender-5.2.5-windows-x64.zip; official SHA-256: `1fad54a676c3bb08fdcb5a2ae1eaaf02f8c492af02bd5ca292bcdbb28b6bb29a` (405,726,688 bytes).
- Selected extension: Open Painter 0.15.1 Windows x64, GPL-3.0-or-later, official release URL: https://github.com/caspianmoon/open_painter/releases/download/v0.15.1/open_painter-0.15.1-windows-x64.zip; GitHub release API SHA-256: `8559bb31a2faf986e229b2cbd53946279919baee9b8cf42bb868ee6050b72863` (125,526,305 bytes). It covers PBR layers/channels, masks/generators, smart materials, high-poly mesh-map baking, brush strokes, UDIM, save/export. Open Painter 0.15.1 release notes say macOS Apple Silicon workflow was tested on Blender 5.2.1; Windows package integrity was checked but Windows Blender/GPU workflow was not rerun by the publisher, so local Windows acceptance is required.
- BBS resource reservations added for the candidate directory, official package staging paths, and the Open Painter add-on folder under `C:\\Users\\delig\\AppData\\Local\\Programs\\Blender Foundation\\Blender 5.2.5`. No writes have yet been made to those targets. Earlier Program Files and roaming-profile paths were reserved during preflight but will remain unused.
- Pre-install storage preview: Atlas root is 5.58 GB of work plus 2.86 GB UnrealHost; C: has 284.7 GB free. These are read-only figures. Preserve existing user data and the installed 5.0.1 version; do not change physical desktop or launch Blender GUI. Candidate acceptance is through Blender background mode until an isolated Blender GUI destination is verified.
- Next checks: download only the two pinned official packages, verify exact sizes/SHA-256, extract/install the portable candidate and extension, confirm Blender 5.2.5 + Open Painter editor/operator register in background, run a small synthetic Blender material/layer/mask/bake/save/export acceptance, then wire Atlas’s Blender Substance Mode button to `bpy.ops.open_painter.workspace()` and install the add-on only into the tested 5.2.5 candidate. Keep exact GUI screenshot parity and physical brush feel unclaimed until a permitted isolated visual review is available.


- Package staging checkpoint: BBS binary apply accepts only workspace-relative supported binaries; it returned `BINARY_SOURCE_UNSUPPORTED` for the official Blender ZIP. The verified archive remains at `work/texturecraft-build/blender-5.2.5-windows-x64.zip` (hash unchanged). Use Blender's official portable ZIP extraction and add-on install mechanisms inside the already BBS-reserved, user-local candidate path; do not modify the installed Blender 5.0.1 or bypass UAC/security.

## Blender-native Open Painter installation and launcher — 2026-12-01

- Installed the official Blender 5.2.5 LTS portable ZIP side-by-side at `C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64`; the existing Blender 5.0.1 was preserved. Blender official archive SHA-256 verified as `1fad54a676c3bb08fdcb5a2ae1eaaf02f8c492af02bd5ca292bcdbb28b6bb29a` (405,726,688 bytes). A portable profile keeps this candidate's settings and extensions isolated.
- Installed Open Painter 0.15.1 from its official Windows x64 package into that portable profile via Blender's Extensions API. Package size 125,526,305 bytes and SHA-256 `8559bb31a2faf986e229b2cbd53946279919baee9b8cf42bb868ee6050b72863`; manifest identifies GPL-3.0-or-later, Blender 5.2.0 minimum, Windows x64. No Codex/network connection was enabled.
- Updated `Integrations/Blender/substance_painter_mode.py` with the correct candidate executable path and an Open Painter launch action. In Blender 5.2+, the action enables the installed extension and opens `bpy.ops.open_painter.workspace()` in the active area. From Blender 5.0.1, it launches the isolated 5.2.5 candidate, forwards the current saved `.blend`, enables Open Painter, then schedules the native editor mount after the window is ready. The existing Atlas/Ucupaint controls remain available as fallback.
- BBS source apply operation `8ad2cd4c-aab1-4099-9bc4-15226a6811c3`; source SHA-256 `321ac27ca6a1349420d25be3310349e872e351cbb9bcfc535546b78d49a680b3`.
- Local headless acceptance: Blender identifies itself as `5.2.5 LTS`; Open Painter package install returned `FINISHED`; a fresh portable-profile process exposes `bpy.ops.open_painter.workspace()`; the Atlas adapter registers its mode operator, launcher and panel while Open Painter is enabled. This verifies package loading and operator registration only.
- GUI review and actual painting, layer/mask operations, bake, save/export, GPU behavior, brush feel and seven-screenshot visual parity remain unverified because no isolated Blender UI target is available. Full parity is not claimed. The next acceptance step is a user-visible GUI session on the candidate Blender, followed by testing each supplied screenshot workflow and closing the remaining named gaps.
## Current Blender 5.0.1 entry point and dual-version verification — 2026-12-01

- Updated the installed Blender 5.0.1 user add-on at `C:\Users\delig\AppData\Roaming\Blender Foundat…715 tokens truncated…type `DISPLACEMENT`, and `bpy.ops.object.bake_image()` are present in both versions. Blender's official manual describes this path as baking height differences between multires levels into a grayscale displacement map.
- Next implementation adds an explicit Height Source selector: keep the current material Bump input path, and add Blender's native Multires displacement path when the selected low-resolution mesh has a Multires modifier. The new path must use temporary mesh/material copies, write the selected image, restore bake settings and selection/mode, and leave the user modifier and source material graph untouched.
- Targeted acceptance: use a disposable UV-mapped mesh with Multires, bake a 512px displacement map in isolated Blender 5.0.1 and 5.2.5 profiles, and verify image output plus restoration. This is one bake-map gap; it does not close screenshot GUI or whole Painter parity.

## Multires displacement Height bake implemented — 2026-12-01

- Added an explicit Height Source setting. Material Bump input remains available; the new Multires Displacement option uses Blender's native `bpy.ops.object.bake_image()` with BakeSettings type DISPLACEMENT and `use_multires`. It requires a Multires modifier with at least one higher detail level. Temporary mesh/material copies provide active image targets for every slot, and the source modifier, mesh, materials, selection/mode, and bake settings are restored.
- Source and three installed copies (Blender 5.0 user add-on, 5.2 roaming add-on, and the actual 5.2.5 portable add-on) were synchronized to SHA-256 c848c63c560eca48ad6a4a4af50096b7051a0f6f32e50edf149c48d8af73c82c. The pre-change installed state is preserved at work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-multires-height-20261201.py (SHA-256 b8a3598b3b6526259b3ef96a4b30c7379efdc78334370d9ce71462383930bb5c).
- Acceptance ran against the explicitly reported installed module paths on Blender 5.0.1 and Blender 5.2.5 LTS. Both passed ten checks: 512² finite grayscale displacement with a 0–1 range, original mesh/materials/modifier preserved, selection/active object and bake/render settings restored, and no temporary materials/mesh remained. A second run of the material-slot ID acceptance passed on the same current installations in both versions.
- No user Blender window or saved user project was touched. The current GUI's loaded add-on version remains separate from the installed file hash. GUI review, live painting, the seven-reference visual comparison and remaining screenshot workflows are still open.

## 3D preview of baked Height output — implementation plan

- The new Multires displacement bake creates a grayscale image, but the existing 3D channel selector only resolves the material's Bump Height input or a connected texture. It therefore cannot preview the generated _Bake_HEIGHT image when no Bump node uses it.
- Extend the temporary 3D Height preview path to use the active mesh's generated _Bake_HEIGHT image as a read-only emission preview fallback. Keep the image texture and emission nodes tagged so switching back to Material or unregistering removes them and restores the original surface link.
- Verify channel selection produces an emission preview on a disposable mesh and returning to Material restores the original material graph with no tagged nodes left. This is a 3D shader preview check, not a GUI visual parity claim.


## Baked Height preview source/install checkpoint — 2026-12-01

- Added a read-only 3D Height preview fallback that displays the generated `_Bake_HEIGHT` image through temporary tagged Image Texture and Emission nodes when no connected Bump texture exists. Switching back to Material removes preview nodes and restores the original shader link.
- Targeted background acceptance passed 7 checks on Blender 5.0.1 and Blender 5.2.5: generated bake image resolved, preview links correct without a Bump node, Material mode restores the graph, and no preview nodes leak. This is API/shader-state acceptance, not visual GUI proof.
- Preserved the prior installed `c848c63c560eca48ad6a4a4af50096b7051a0f6f32e50edf149c48d8af73c82c` add-on at `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-baked-height-preview-20261201.py` (same SHA-256).
- BBS binary apply operations `bca06263-7afa-486a-a077-20ec9fb8327a`, `134f76d3-d508-4e30-bcac-2107c6c4c909`, and `6a1c4c05-db50-47a3-a1f1-e2ecbd0479ab` synchronized Blender 5.0 Roaming, Blender 5.2 Roaming, and the Blender 5.2.5 portable profile. Readback confirms all three installed copies and canonical source match SHA-256 `9552977ee4dcd0743979e6e7734b042b38ab2fbea17284f33ac1d5e50ba08326`; rollback hash matches the exact preimage. No Blender process was running during installation.
- Next acceptance: run the mounted 5.2.5 Substance Painter workspace and verify baked Height appears in 3D and the 2D map picker; then continue remaining brush, mask, layer, bake, export, shortcut and screenshot-parity checks. Full parity and runtime-loaded GUI behavior remain open.


## REA static Painter probe — 2026-12-01

- Ran REA 6.4.0 through its pinned `npx` CLI because REA MCP tools are not exposed in this Codex session. `rea mcp doctor --json` reports a healthy 6.4.0 server and complete tool inventory.
- Resolved installed Adobe Substance 3D Painter executable version 12.2.0 at `C:\Program Files\Adobe\Adobe Substance 3D Painter\Adobe Substance 3D Painter.exe`. REA `inspect_pe_resources` completed on this PE32+ x64 artifact (174,546,912 bytes), SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5`; Evidence ID `ev_46306318eda09c45e16be8fe54074cde45f0a2ee4962f4511fed6b4b4a71ded6`.
- REA's higher-level `analyze` could not run: Ghidra is not configured, Hopper is unsupported on Windows, and no IDA MCP connection is configured. No analysis engine was installed, no Painter process was launched, and no UI was automated. The PE resource result establishes artifact identity/resource-directory metadata only; it does not enumerate Painter workflows or prove control behavior.
- Continue implementation from the user's seven Painter screenshots, verified Open Painter/Ravage Lite source, and official behavior documentation. Keep the REA provider limitation explicit; full Painter feature extraction and visual parity remain open.

## REA Painter evidence checkpoint — 2026-12-01

- Reused pinned REA 6.4.0 CLI through `npx`; this Codex session has no registered REA MCP tools. REA CLI doctor previously reported a healthy server/tool inventory; setup/config was not changed.
- REA `inspect_artifact` on the installed Painter 12.2.0 executable completed with Evidence ID `ev_8251dbe3137db9a101c270c8ab6f689b96741ccd0908a0ab46d3e483f54fb089`. It confirms the executable SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5` and PE format, but yielded no workflow semantics or child containers. Earlier `inspect_pe_resources` identity Evidence remains `ev_46306318eda09c45e16be8fe54074cde45f0a2ee4962f4511fed6b4b4a71ded6`.
- The recommended follow-up `inspect_managed_artifact` failed closed with `resource_constraint/memory`: the eagerly retained PE snapshot limit is 134,217,728 bytes; Painter.exe is 174,546,912 bytes. No partial analysis was used. Native `analyze` previously could not proceed because Ghidra/IDA providers are not configured; no engine was installed.
- REA capability report marks `capture_native_ui_scenario` unavailable on Windows (`unsupported_host`, macOS utilities required). Painter was not running during this check, and no app was launched or UI automated. Therefore no REA-derived feature behavior or visual acceptance is claimed.
- Installed Painter package includes local Python API documentation (documentation title/API version 0.3.5) and Python runtime files under `resources/python-doc` and `resources/pythonsdk`; these are a better supported source for public integration points than treating the executable's resources as workflow proof. The docs expose module pages for project, baking, export, display, resources, UI, events, layerstack and textureset. Use documented public APIs and observed reference screenshots for reconstruction; keep behavior evidence distinct from REA artifact identity.
- Next: map the public API's supported project/layer/texture-set/bake/export operations against Atlas and Open Painter, implement missing Blender-native equivalents, and pursue REA UI capture only if a supported Windows route becomes available. Full Painter parity remains open.

## Bent Normal map added to Blender Painter mode — 2026-12-01

- Added a selectable Bent Normal mesh map to the Atlas bake panel. Enabling it adds Position and World Normal prerequisites to the bake queue, stores those inputs in float-buffer images, and generates a tangent-space output using configurable hemisphere sample count, march steps, and world radius.
- Used the open-source LKS_Baker UV-atlas hemisphere method as a reference. Upstream revision reviewed: `4d55ac76053ed94a99201f36594f1157cfe5293f`; its extension manifest declares GPL-3.0-or-later. The Atlas implementation is attributed in source and `docs/THIRD_PARTY_NOTICES.md`; the GPL-3.0 license text is preserved at `work/open-painter-acceptance-20261201/LKS_Baker/LICENSE`.
- Source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 portable add-on copies were updated through BBS; all four readback SHA-256 hashes match `034588836c7f2f31679fa6fae5911b7348c81bb5559ab8a553686145dd6a227e`. BBS binary operations: `64fee194-232b-4d11-912f-65a0c53c9d5a`, `bb9dc10e-f708-429b-b912-9bcb204ce8ae`, `e2910599-040d-4fe8-b81d-f8b9feb53fe3`.
- Blender was not running during installation. No functional bake, syntax test, visual UI check, or runtime-loaded verification was performed. Installed hashes prove file synchronization only.
- Known limit: this is an approximate UV-neighbor hemisphere trace using baked Position and World Normal, not a full geometric high-poly ray intersection. UV adjacency, accuracy at seams, output orientation, memory/performance at 2K/4K, and scene/material/settings restoration still need acceptance.
- Next acceptance: launch an isolated Blender 5.2.5 profile, bake Bent Normal on a UV test mesh, inspect the tangent-space output and 2D view, check prerequisite map generation and state restoration, then assess visual quality and resolution performance. Full Painter parity remains open.
## REA-assisted feature map and shortcut correction — 2026-12-01

- REA 6.4.0 was run through its pinned CLI. `rea mcp doctor --json` reports the CLI server's expected 170 tools and 6 prompts healthy; that self-check does not register REA tools in the current Codex session. The active Codex tool inventory still lacks REA MCP.
- REA `inspect_artifact` on installed Painter 12.2.0 returned artifact-identity evidence only (PE SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5`, Evidence `ev_8251dbe3137db9a101c270c8ab6f689b96741ccd0908a0ab46d3e483f54fb089`). It does not expose Painter controls or code. `rea doctor --client codex --json` reports configuration drift plus missing Hopper/Ghidra/IDA providers; no client configuration or engine was changed. Do not treat REA as having extracted Painter feature behavior.
- Adobe's current official shortcut reference says X inverts grayscale only when painting on a mask and Y clears the temporary quick mask. The Atlas fallback previously inverted any brush color on X and mapped Y to enable/disable a persistent Ucupaint layer mask. Updated X to operate only when the currently painted canvas is the enabled, actively edited Ucupaint image mask; the legacy X operator delegates to the same guard. Removed the incorrect Y binding. Quick-mask clearing is still unimplemented.
- BBS apply operation `c959bef4-1c2a-4c3b-b1ad-8aa7b4d5d1` changed the canonical add-on to SHA-256 `5ed94fa7bd8d0102e7601364115d68ae62209fabe1e4571a825514ecf0308933`. BBS binary apply operations `664fb2eb-2494-4e39-8285-c86da663403e`, `692faf42-fd95-4f1f-bfc1-6f129ce1f7fa`, and `fd36c1ba-6cb2-47b7-bc65-70bd080a8fe6` synchronized Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable copies to the same hash.
- No tests or GUI interactions were run. The copies are installed on disk; the currently loaded Blender add-on version and live shortcut behavior are unverified. Next acceptance: open the Blender Painter mode and confirm X leaves material-color brushes unchanged, inverts only the active grayscale mask brush, and Y no longer changes a persistent layer mask. Then continue the remaining native Painter shortcut and screenshot workflow gaps.
## Open Painter numeric tool shortcuts — 2026-12-02

- Added native Open Painter shortcuts `1` Paint, `2` Eraser, `4` Fill, `5` Smear, and `6` Clone in both its 3D View and Image Editor keymaps. The existing Atlas fallback mappings remain in place outside Open Painter areas.
- The native operator updates Blender's active texture-paint brush through Open Painter's `brush_bridge.ensure_brush` when the brush is missing or linked. Paint, Fill, Smear, and Clone set the blend back to `MIX`; Eraser uses `ERASE_ALPHA`, so switching away from Eraser does not leave erase blending active.
- Fixed an existing registration failure left by removing the incorrect Y binding: the keymap cleanup list still referenced undefined `kmi_y`.
- Canonical source and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable add-on copies now match SHA-256 `4fba2ad5c1248515e6bc0041685a8e8b6d2ece0eb80738e87e005d54bc24916a`. Exact prior states are preserved in the `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-native-shortcuts-20261202.py`, `rollback-substance_painter_mode-pre-brush-normalization-20261202.py`, and `rollback-substance_painter_mode-pre-register-fix-20261202.py` files.
- Isolated Blender 5.0.1 and 5.2.5 LTS background runs both registered and unregistered the add-on, exercised all five actions against a Blender Texture Paint Brush datablock, verified each tool/blend result, and found all five shortcut entries in both keymaps. No project file was saved. The tests used a stub area predicate and direct operator execution; they do not prove physical key-event dispatch, live Open Painter UI behavior, or brush feel.
- Still open: native Open Painter equivalents for the Y/U/I mask controls (including quick-mask clear on `Y`), GUI acceptance, and screenshot-by-screenshot stencil/channel/layer/mask/export and bake comparisons. Full Painter equivalence is not established.

## Open Painter Projection shortcut — 2026-12-02

- Added `3` in Open Painter's 3D View keymap. It sets the native Open Painter vector brush to view-planar projection and invokes its modal material brush; Esc exits. The action is intentionally not bound in the 2D editor.
- The implementation is based on the installed Open Painter `properties/stroke.py` vector-brush `projection` enum and `ui/vector_brush.py` modal operator. This is a Blender/Open Painter planar vector-stroke route, not a claim of full Substance Painter projector/decal parity.
- Canonical source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 portable add-on files were applied through BBS with SHA-256 `83907f19b7d303ad30d093e7d53979e7f31674c4f90c286795972c31611fb1df`. A rollback copy was stored at `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-projection-3-20261202.py` (preimage SHA-256 `64c54a633fe5e23351576821e168cf7d08bf09096490646b5d055026c4d48518`).
- REA MCP is not connected in this session; `rea` is not installed as a command. `npx rea-agents@6.4.0` is available in the local package cache, but REA's advertised capability report does not provide Blender Python add-on source analysis. The add-on and Antigravity handoff were therefore inspected as source/records; no REA Evidence is claimed.
- No Blender GUI, modal keyboard dispatch, actual stroke, or visual parity acceptance was performed in this step. The installed scripts contain the new code, but a running Blender process's loaded add-on version was not verified. Full Painter parity and other screenshot-specific gaps remain open.

## Open Painter independent 3D/2D channel preview — 2026-12-02

- Added a `3D Map` selector to Open Painter's native 3D View header, backed by the existing `scene.substance_view_mode` enum. `Material` restores the original shader. Selecting Base Color, Metallic, Roughness, Normal, Height, AO, Mask/Opacity or Emissive requests the active Open Painter texture-set composite image and previews it through a temporary emission node on the active texture-set material.
- The existing `2D Map` selector remains bound to Open Painter's `project.display_channel`, so the 3D model channel and 2D image channel can be chosen independently. Height preview now uses Open Painter's evaluated `HEIGHT` channel image instead of relying on a Principled Bump node or a named texture.
- Canonical source and Blender 5.0 Roaming, 5.2 Roaming and 5.2.5 portable add-on copies were applied through BBS with SHA-256 `22251d00ad617b8fd14af4e4d6e8f53d67fffd687872913273d709a6795b6461`. Rollback copy: `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-open-painter-3d-channel-20261202.py` (preimage SHA-256 `83907f19b7d303ad30d093e7d53979e7f31674c4f90c286795972c31611fb1df`).
- Screenshot 2026-11-30 174540 visibly lists Material and single-channel Height in the 3D viewport selector; the new control addresses that gap. BBS applied the source and all three installed files. No Blender runtime reload, visual UI check, paint operation or screenshot acceptance was performed in this step, so functional and visual parity remain unverified.

## Apply Diffusion checkbox — 2026-12-02

- Added an `Apply Diffusion` control beside `Dilation Width`. When disabled, the add-on sets Blender's bake margin to 0 in its standard mesh-map, material-slot ID, and Multires Height bake paths; when enabled, the configured dilation width and selected margin algorithm are passed through.
- Source SHA-256: `27b0b45804a19384a1646214452bbea79600fff15f24d2ed5a97494518385252`. The Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 portable copies were installed through BBS and read back with the same SHA-256. Rollback copy: `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-apply-diffusion-20261202.py` (preimage SHA-256 `22251d00ad617b8fd14af4e4d6e8f53d67fffd687872913273d709a6795b6461`).
- Blender 5.2's API documents `margin` as a post-process filter, and separately exposes `cage_extrusion` and `max_ray_distance`; it does not expose Painter-style independent front and rear ray distances. The current `Max Ray` value therefore remains a Blender mapping and is not exact parity. References: https://docs.blender.org/manual/en/5.2/render/cycles/baking.html and https://docs.blender.org/api/5.2/bpy.types.BakeSettings.html.
- No test suite or Blender UI interaction was run for this change. A process query returned no Blender process, so the updated add-on's runtime-loaded state and visible control behavior remain unverified. Full feature parity remains open.

- Scope clarification: when the Bake command is invoked from an Open Painter-owned editor area, `PAINT_OT_substance_bake_window` routes to Open Painter's native BAKE task. The new checkbox is currently in Atlas's fallback popup path outside those editor areas; it has not been integrated into Open Painter's native BAKE task and therefore is not yet visible in the default native bake UI.

## Apply Diffusion in the native Open Painter Bake tab — 2026-12-02

- Added an Atlas Diffusion panel to Open Painter's native `Bake` sidebar tab. Its width and checkbox synchronize with the active texture set's `bake.margin`; disabling stores the configured width and sets the native bake margin to 0, while re-enabling restores the width. The same checkbox continues to control Atlas fallback bake operators.
- Canonical source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 portable copies were applied and read back at SHA-256 `214797bf3498f6a7ad20ca677c8a2b5f36e9f92f2120ce93e0d1b5a122335acc`. Rollback source: `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-native-apply-diffusion-20261202.py` (preimage SHA-256 `27b0b45804a19384a1646214452bbea79600fff15f24d2ed5a97494518385252`).
- Integration reads the installed Open Painter 0.15.1 `active_set(context).bake.margin` property and its native Bake-view poll; Open Painter files were inspected but not modified. Source/install hashes confirm disk state only. No Blender runtime/UI check was run, so panel visibility and callback behavior still require acceptance in Blender. Full parity remains open.


## Open Painter Height / Bent Normal / Opacity adapter — 2026-12-02

- Confirmed installed Open Painter 0.15.1 declares GPL-3.0-or-later. Kept a task-local source overlay under `work/open-painter-fork/` and updated `docs/THIRD_PARTY_NOTICES.md` to disclose the modification and license.
- Added Height, Bent Normal, and Opacity entries to the native baked-map enum, bake queue, Bake UI and provenance fields. Atlas registers an in-process provider callback and delegates map generation to the existing Atlas bake functions; Blender 5.0, 5.2, and 5.2.5 portable adapter copies were synchronized.
- Height supports the active material's Bump Height input or Multires displacement. Bent Normal is an Atlas UV-neighbor visibility approximation using freshly baked target Position and World Normal images, not a true ray-sampled high-poly bent-normal bake. Opacity reads the active Principled BSDF Alpha input. UI descriptions state these limits.
- The bridge currently requires exactly one assigned mesh and at most one high-poly source per Open Painter texture set. Existing Open Painter maps are unaffected.
- Atlas adapter source and all three installed copies: SHA-256 `e07b6d465262a18214f3c65ef2e0e5948f590efefa5b99216f6983854d424295`.
- Open Painter source overlay matches the installed 5.2 extension for `properties/bake.py` (`696a7ed18ec4585567004265fa7f606f97a392b4e562db9d5bc604e58477b2f2`), `baking/bake_manager.py` (`329b1f0af21cca72662e5954bd9390d6b6a61760b9589e7ff7c071c9af82fcc4`), `ui/bake_view.py` (`e55a0b15ac19ac5d8e043884ea5ad2ec85814063077c22d36ac63c20cd273013`), and `geometry/provenance.py` (`d0c4242b23e6db3d8465c2c1491473d985824213b2cfb6c46d33a47a5a03923d`).
- This verifies source/install byte alignment only. No Blender process was running, so the new modules are not runtime-loaded; no tests or UI interaction were run. REA MCP is unavailable in this session. The VDM allowlist still has no isolated Atlas Blender target, so screenshot/GUI acceptance is pending.
- Next acceptance: start Blender 5.2.5, open a disposable UV mesh with one material and one Open Painter texture set, verify Height/Bent Normal/Opacity checkboxes and bake outputs, confirm 2D map cycling and 3D material remain intact, then return a screenshot. Continue the screenshot-by-screenshot shortcut, brush, layer, masks, assets, export and bake-control audit; full Painter parity remains incomplete.


## REA request and installed Painter evidence — 2026-12-02

- The REA MCP server is not present in this Codex tool session. Following the REA connection guide, used the requested CLI package ephemerally with `npx rea-agents@6.4.0`; no Codex configuration or unrelated analysis engine was installed or changed.
- `rea doctor --client codex --json` reports the Codex registration missing/config drift, and Hopper/Ghidra unavailable. Thus native code decompilation and REA-connected live UI analysis are unavailable here.
- Read-only `inspect-pe-resources` on the installed Painter executable completed after setting its input limit to the observed 174,546,912-byte file size. Evidence ID: `ev_93ab1bd715f8fa2c9a6f14b072b23339305c139ddb50ba6496830f41d8ea7b95`; SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5`. This identifies the installed PE/resource structure; it does not expose or establish Painter's full feature behavior.
- The linked YouTube page did not fetch through the available browser search, and search results did not identify that video. No video behavior was inferred from unrelated results.
- Continue implementation from the licensed Open Painter source and supplied screenshots. Reconnect/register REA and provide an isolated target only if native runtime evidence is still needed; do not treat the PE resource inventory as parity evidence.



## Open Painter baked-map 3D preview — 2026-12-02

- The Open Painter-aware 3D channel selector now prefers the active texture set's registered baked-map image for Height, AO, Curvature, Position, Thickness and ID, and supports Bent Normal and Opacity map preview entries. Missing Bent Normal/Opacity outputs report that the map must be baked first.
- Canonical adapter and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable add-on copies match SHA-256 `d4aac478afb559a2daed1507552dd4edc38d95bc54147e350f9b9219c242a386`. BBS operation IDs: `fc550c9f-d46b-4517-b587-1006313fa179`, `48c0cdff-eb84-437f-9edb-8593821d1b81`, `17a7f540-5f6e-460e-819a-f71c6cfba1aa`, `72a285db-31e6-4562-8bca-18f2a0438747`.
- This is source/install evidence only; no tests or Blender UI interaction were run. Current VDM allowlist does not include `ue_asset_atlas_desktop`, so there is no verified isolated Blender UI target in this session. Full screenshot and runtime acceptance remain open.



## Open Painter 2D baked mesh-map selector — 2026-12-02

- Added a separate `Mesh Map` selector to the Open Painter Image Editor header beside the existing `2D Map` PBR channel picker. It lists baked maps registered on the active texture set and displays the selected image directly in mounted 2D Image Editors. Returning to `PBR Channel`, or changing the PBR channel, refreshes the native Open Painter composite. This lets artists inspect generated Height/Bent Normal/Opacity and standard mesh maps in 2D without replacing the PBR channel selector.
- Canonical adapter and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable copies match SHA-256 `4a03f2a1d51f4c506d49cc785afeb92a8bfefdc600e11805d1a6c21fe3a5dc6c`. BBS operation IDs: `672f70c6-2bbf-4e49-8768-05a71b634a12`, `d2c52dde-58ac-4806-abb3-0590a4a4e685`, `10631425-6365-4c19-82fd-a57182d384f1`, `112145e6-7d1d-4d38-951f-be1ccf53baad`.
- Source/install hashes are verified; no Blender runtime or GUI acceptance was performed. The VDM allowlist still has no Atlas Blender target. Full screenshot and behavioral parity remain open.



## Relative-to-Bounding-Box bake distances — 2026-12-02

- Added the Open Painter Bake Projection toggle `Relative to Bounding Box` with separate ratio controls. In relative mode, the UI shows `Ray Distance Ratio` and, when separate cage distance is enabled, `Cage Extrusion Ratio`; absolute meter fields remain in absolute mode. Ratios multiply the largest world-space dimension of the assigned low-poly set.
- Cycles bake calculations and Atlas Height/Bent Normal/Opacity projection use the same ratio semantics. Separate cage distance uses its own ratio; when disabled, cage extrusion follows the ray-distance ratio. The bounds are recomputed from the active target set.
- Source and both installed Open Painter copies (Blender 5.2 Roaming and Blender 5.2.5 portable) match: `properties/bake.py` SHA-256 `7ee6f95d327fe6f229e10dd9b6304c99c6f7a0b2982e854a9e93c63d57891411`; `ui/bake_view.py` `0d8d8e408f9706af4034c9f0f1eedac57a33216a087e0829fd64e414174bd6d8`; `baking/cycles_baker.py` `a0dfc4838abb2f309fce9517680ef74cf40fb70cc5d750db7d031398a25f552d`.
- Atlas adapter source and Blender 5.0 / 5.2 / 5.2.5 copies match SHA-256 `75c4856d0f7b3ec2db1d6bf3b1e6644e37b5e683d98a613ce39e8493b3043461`.
- Source/install hashes were checked. No tests or Blender UI interaction were run, so the controls are not yet GUI/runtime accepted. Painter's separate front/rear limits, screenshot parity and full feature parity remain open.



## REA investigation access — 2026-12-02

- The local Adobe Substance 3D Painter install is version 12.2.0. No REA MCP tools are connected in this Codex session, so the pinned REA 6.4.0 CLI was used for read-only availability checks.
- `rea doctor --client codex` reports missing Codex registration and no configured Ghidra, IDA, or Hopper provider. `rea setup --client codex --dry-run` proposes adding one MCP registration to `C:\\Users\\delig\\.codex\\config.toml` with a backup at `config.toml.rea.backup`; it was not applied. No config change or application restart occurred.
- The default 64 MiB resource limit was exceeded by Painter's 174,546,912-byte executable. Retrying with the supported 200,000,000-byte limit succeeded: REA Evidence `ev_93ab1bd715f8fa2c9a6f14b072b23339305c139ddb50ba6496830f41d8ea7b95`, SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5`, PE32+ x64, 30 resource directories. This is resource inventory only, not feature or runtime evidence; Ghidra/IDA/Hopper analysis remains unavailable.

## Painter-style bake dilation and diffusion — 2026-12-02

- Added the screenshot-matched `Dilation Width` and `Apply Diffusion` controls to Open Painter's bake settings. Cycles-backed maps retain the configured margin width; the toggle switches Blender's margin algorithm between `EXTEND` and `ADJACENT_FACES`. Atlas Height/Bent Normal/Opacity bakes receive the same width and mode temporarily, with the Atlas settings restored afterward.
- Added provenance tracking so enabling diffusion or changing its width marks affected maps stale.
- Open Painter source and Blender 5.2 Roaming / 5.2.5 portable copies match: `properties/bake.py` `234831c9d82a8cd9080033d92e630fee9005234a315251175050c2b32b45b5c3`; `ui/bake_view.py` `85fa1801eac4de615e856794c1115f39e8a9d164ac69b9807a1c274cc42ba042`; `baking/cycles_baker.py` `74266a24f5d46bc138e490c13a1418c6ebed4724753d84519369e1ff4cee9082`; `baking/bake_manager.py` `4165a24c4e8ca573a74155345b7c4e7e5e9545fb59680643d8b142a2a2884e6b`; `geometry/provenance.py` `b53d62a57d3bda46dd2cd4a130dbae8dbe5c6a4ff5ce4b892f27ca988205259d`.
- Exact pre-install versions are preserved in `work/open-painter-acceptance-20261201/rollback-pre-diffusion-*`. Source/install hashes were compared. At the time of this initial change, utility raster maps (such as Position, IDs, and Thickness) still lacked margin handling; the follow-up implementation is recorded in the `Open Painter utility-map diffusion` section below.
- No tests or Blender UI/runtime acceptance were run. Adobe documents diffusion as applying to generated-map edges; Blender documents `ADJACENT_FACES` as propagating pixels across UV seams and `EXTEND` as outward border extension. The mapping is a Blender-native approximation, not proof of identical Painter output. See https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/baking/mesh-map-settings and https://docs.blender.org/api/5.2/bpy.types.BakeSettings.html.


## Open Painter utility-map diffusion — 2026-12-02

- Adapted the GPL Open Painter `baking/maps/utility.py` path to apply the configured margin when Apply Diffusion is enabled. It propagates valid map RGB into pixels outside assigned UV coverage only; alpha stays unchanged. Thickness uses successful opposing-surface hits as seeds but keeps in-UV no-hit pixels invalid and unchanged.
- Canonical overlay and installed Blender 5.2 Roaming / Blender 5.2.5 portable files match SHA-256 `2542b67aa3420ee42e3dda666841633483598e433259041db92a4eeb90b28dd5`. Original source preserved at `work/open-painter-acceptance-20261201/rollback-pre-diffusion-utility.py` with SHA-256 `6b356dc7d15a7d61349dfa38879982962b6af150ae87bb0122473e493d217471`.
- This edge-fill path is a Blender approximation; no Blender bake, UI, or runtime-loaded check was performed. The add-on still needs user-visible acceptance. REA tool wiring and full Painter screenshot parity remain open.


## Painter Ctrl+Shift+B bake shortcut — 2026-12-02

- Added Adobe Substance Painter's `Ctrl+Shift+B` binding in Open Painter's native 3D View and Image Editor keymaps. It routes to the same Open Painter Bake task as `F8`; brush size remains mapped to `[` and `]`, and native Projection remains on `3` in 3D View.
- Canonical source and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable add-on copies match SHA-256 `1f8671aa8b474957ce3129a06f306f331579145c77b841fed53dbd983ce0a1ce`. Exact prior source preserved at `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-ctrl-shift-bake-20261202.py` (SHA-256 `75c4856d0f7b3ec2db1d6bf3b1e6644e37b5e683d98a613ce39e8493b3043461`).
- Adobe's shortcut list names `Ctrl+Shift+B` as the Baking settings shortcut: https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts. The installed keymap files are aligned; live key-event dispatch and visible Bake task switching remain unverified because no isolated Atlas Blender UI session is available.


## Open Painter mask-only X shortcut — 2026-12-02

- Added `X` to Open Painter's 3D View and Image Editor keymaps. It inverts the grayscale brush value only when the active paint session, texture set, layer, painted mask ID and mask image all match. Pressing X outside an actively painted mask leaves material/channel brush color unchanged.
- Canonical source and Blender 5.0 Roaming, Blender 5.2 Roaming and Blender 5.2.5 portable copies match SHA-256 `6585d0c80db5f63231833f4a863207786d8abd0db75e8fbf3cecbc1c9a4caa55`. Exact prior source preserved at `work/open-painter-acceptance-20261201/rollback-substance_painter_mode-pre-open-painter-mask-x-20261202.py` (SHA-256 `1f8671aa8b474957ce3129a06f306f331579145c77b841fed53dbd983ce0a1ce`).
- Adobe documents X as inverting grayscale when the painting tool is on a mask: https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts. Source/install alignment is confirmed; live key dispatch and brush-color behavior remain unverified in Blender. Native Open Painter Y/U/I quick-mask parity remains open.



## Substance Mode map selector visibility — 2026-12-02

- The 3D Map dropdown was already available in the Substance Mode sidebar and in Open Painter views. It is now also shown in the 3D View header whenever Substance Painter Mode is enabled, so Base Color, Normal, Height, AO and other channel previews are reachable directly from the viewport.
- The existing Image Editor header exposes Open Painter's 2D channel selector and baked Mesh Map selector; Atlas's UV channel selector covers material-image maps including Height. This change improves discoverability and does not change preview behavior or material restoration.
- Source and Blender 5.0 Roaming, 5.2 Roaming and 5.2.5 portable copies match SHA-256 `E84C7A2C72DD8787A621450C690BFD314F8408D48930F142D0BC3C6FE589282D`; Python compilation passes. Runtime-loaded UI interaction has not been verified because there is no isolated Atlas Blender UI target, and full Painter parity is not claimed.




## Blender 5.2.5 registration fix — 2026-12-02

- Headless Blender 5.2.5 registration exposed a dynamic EnumProperty error: its callback-backed 2D Mesh Map list cannot specify the string default "CHANNEL". Removed that explicit default; the callback returns CHANNEL first, preserving the intended PBR Channel default.
- Blender 5.2.5 `--background --factory-startup` registered and unregistered the add-on successfully. A header callback check showed `3D Map` only when `scene.substance_painter_mode` is true and kept it hidden when false. Source plus Blender 5.0 Roaming, 5.2 Roaming and 5.2.5 portable copies match SHA-256 `D9FB0EC5962C4261B422C66F6D9F6574AD29C02B9F44471B9A0E7F233B905516`. This verifies registration and gating, not visible UI rendering or paint behavior.




## Painter focus shortcut — 2026-12-02

- Added Open Painter `F` focus behavior in both mounted editors: the 3D view frames the current Blender selection, and the 2D Image Editor frames its active image. It warns and cancels when the target view has no mesh selection or image. Adobe documents F as centering the current mesh; selected-object framing is the Blender-native approximation.
- Adobe shortcut reference: https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts.
- Quick Mask remains a separate gap: official docs define Y to clear the temporary mask, U to toggle its edition, and I to invert it while editing. Open Painter 0.15.1 has no native quick-mask state, so reusing a permanent layer mask would be unsafe and inaccurate.


- Blender 5.2.5 `--background --factory-startup` registered the installed add-on and confirmed both `3D View` and `Image` keymaps bind F to `FOCUS_VIEW`. Source and three installed copies match SHA-256 `C3B46C8B5EA5A3DC4EA3F25115350D3C824C483B7E75CD023D9CB69ED6A96CBE`. The operator’s visible framing result remains unverified without an isolated Atlas UI session.



## REA follow-up — 2026-12-02

- Ran REA CLI 6.4.0 against the installed Painter executable. Evidence `ev_8251dbe3137db9a101c270c8ab6f689b96741ccd0908a0ab46d3e483f54fb089` identifies one materialized PE file (174,546,912 bytes, SHA-256 `59fb0ac7612ffc5292284f399cd2cdf2004f73963d5add02d4cc9867bdf8d7a5`), with no child container entries. This inventories the executable only; no Painter feature behavior was observed.
- REA's `analyze` could not start because no native provider is available: Ghidra is unconfigured, Hopper is unsupported on Windows, and IDA is not registered. The managed-artifact probe also stopped at REA's 134,217,728-byte PE snapshot limit. These are bounded tool limitations, not evidence that Painter lacks features.
- No REA MCP registration, config edit, provider installation, or Painter runtime interaction was performed. Continue from Open Painter/Ucupaint and official shortcut/API references; use REA native tracing only when the required provider and supported isolated runtime path exist.
- Current source still has the Substance Mode 3D map selector plus Open Painter 2D channel/Mesh Map selectors, and mask-only X / F keymap behavior. Source/install alignment is recorded in the preceding sections. Runtime-visible map switching, mask strokes, and screenshot parity remain open.


## Substance composite viewport channel — 2026-12-02

- Added the screenshot's `Normal+Height+Mesh` entry to the 3D preview selector and channel-cycle shortcut. The temporary preview preserves the original Principled material inputs, applies Open Painter's Normal and Height snapshots when available, routes Normal through a tangent Normal Map and Height through a Bump node, and multiplies a baked AO map into Base Color. Without Open Painter snapshots it uses the material's existing Normal, Height/Bump and AO inputs. Switching back to Material restores the original output and removes all preview nodes.
- Canonical source and Blender 5.0 Roaming, Blender 5.2 Roaming and Blender 5.2.5 portable copies match SHA-256 `c375be6819f4b1bb784ff66b831b130239bff2744e36a4b8babac7b2f2e11a14`.
- Python AST parsing passed. Blender 5.2.5 `--background --factory-startup` registered the installed add-on, created a synthetic Normal/Height/AO material, applied the combined preview, and restored the original material graph successfully. The first check correctly exposed stale installed copies; all three were synchronized with BBS and the acceptance check then passed.
- Live UI appearance, Open Painter viewport evaluation and brush interaction remain unverified. Height is a material Bump approximation and AO is applied as a Base Color multiply when a baked map exists; this is not full Painter parity or geometric displacement.

## Quick Mask input and lifecycle parity — 2026-12-02

- Implemented the temporary Quick Mask flow described by Adobe: Y creates/clears the temporary mask, U enters/exits mask editing, and I toggles inversion while editing. It tracks the previous active Ucupaint mask/edit state and restores it when clearing the temporary mask.
- Fixed the shortcut registrations so Y/U/I occur once in each relevant editor keymap: 3D View and Image Editor. Removed them from the generic Image Paint keymap to avoid conflicting duplicate dispatch. Blender 5.2.5 background registration confirmed those exact mappings and confirmed unregister removes them; Python AST parsing passed.
- The earlier synthetic Ucupaint acceptance flow confirmed create, enter/exit, invert, clear, and preservation/restoration of an existing permanent mask. Ucupaint emitted a `path_resolve` warning during direct mask setup, although the assertions completed; record this as a remaining integration caveat.
- Source and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable installs have matching SHA-256 `217cdc517067d8a0b86315bc8294d538be82ddca7c02b3e03ab7f99f8550e3f2`.
- Live visible UI/brush-feel verification remains open. The existing Normal+Height+Mesh preview still treats Height as a Bump approximation. This work is a parity improvement, not proof of 100% Substance Painter equivalence.


## Blender material 2D map picker — 2026-12-02

- Added a 2D Map selector to the ordinary Blender Image Editor while Substance Painter Mode is active. It includes Active Paint Image, Base Color, Metallic, Roughness, Normal, Height, AO, Curvature, Position, Thickness, ID, Opacity and Emissive. Existing Open Painter channel and mesh-map controls remain unchanged.
- The picker resolves images from linked material channels, including nested node-group outputs, and switches the current workspace's Image Editor to the selected image. This supports inspecting maps connected to Blender materials; disconnected values correctly report that no image is available.
- Source and Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 portable copies match SHA-256 `37ed752e03f0b69673eaf38763b52bb3eba559fd3f948aeba40716b3663e3b16`.
- This change has not been loaded into a Blender UI or interaction-verified. The picker is an image-view selector; it does not recreate Substance Painter's per-layer texture-set channel stack for arbitrary Blender node graphs. Current GUI appearance and painting behavior remain open.


## Open Painter auto-mount on Substance Mode entry — 2026-12-02

- On Blender 5.2+, entering Atlas Substance Painter Mode now checks whether Open Painter's workspace operator is available and, when present, schedules the native 3D/2D dual-view mount in the dedicated workspace. This removes the extra launcher click after turning the mode on. When the extension is unavailable, the Blender-native tools remain active and the status text explains the fallback.
- Blender 5.0 keeps its explicit separate Blender 5.2.5 launcher path; no unsaved project is launched automatically.
- Source and all three installed add-on copies match SHA-256 `82afcb8bc56e59b7491937f4a0ad73dc162946b293a633f853af02951026f61f`.
- The timer-driven transition has not been exercised in a visible Blender UI. Workspace switching, dual-view mounting and the resulting loaded runtime still require interactive acceptance.


## Refresh 2D map after texture-set switch — 2026-12-02

- When the Blender-native texture-set/material-slot selector changes the active material, the selected 2D map now resolves again from that material and updates the Image Editor. Active Paint Image mode continues to use Ucupaint's current target synchronization.
- Source and the three installed versions now match SHA-256 `bd0f6f6b5ad996c7d619dee6d661d557c208010bcad1ad8af0ca235eeb040305`.
- The refresh is source-applied and installed; material-slot switching and the displayed result have not been verified in a running Blender UI.


## Antigravity Continuation: Open Painter View Layouts, Bake Visualization, Brush/Stencil Parity, Bent Normal Fix & GUI Acceptance — 2026-12-02

- **View layouts & shortcuts (`Integrations/Blender/substance_painter_mode.py`)**:
  - Added `PAINT_OT_open_painter_view_layout` (`SPLIT_3D_2D`, `ONLY_3D`, `ONLY_2D`), rebound `F1` (`3D|2D` split view), `F2` (`3D Only`), `F3` (`2D Only`) with post-close `editor.scan(window)` tracking, and prepended compact `3D|2D`, `3D`, `2D` header buttons beside `3D Map` / `2D Map`.
  - Added `7` (`TOOL_EYEDROPPER`) calling `bpy.ops.paint.sample_color("INVOKE_DEFAULT")`.
  - Upgraded `PAINT_OT_quick_mask_shortcut` (`Y`/`U`/`I`) to support Open Painter native layer masks (`__ATLAS_QUICK_MASK`: `Y` create/clear, `U` toggle edit, `I` invert while editing) while preserving the Ucupaint fallback.
  - Fixed a high-poly Bent Normal prerequisite bug in `_atlas_open_painter_map_baker` / `_bake_bent_normal_map` where `POSITION` and `WS_NORMAL` were being baked with `high_poly_obj` set, causing Cycles `EMIT` to read the high-poly material instead of the target's temporary emit shader and fail with `Bent Normal could not find valid baked surface pixels`.
- **Bake settings, Baking Visualization & Baking Log (`work/open-painter-fork/`)**:
  - Added `max_frontal_distance`, `max_rear_distance`, `average_normals`, `ignore_backface`, custom suffixes (`low_poly_suffix`, `high_poly_suffix`, `ignore_backface_suffix`), `bake_log_tab`, and Baking Visualization properties (`viz_selected_only`, `viz_show_hp`, `viz_show_lp`, `viz_show_uv_seams`, `viz_cage_surface*`, `viz_cage_wireframe*`) in `properties/bake.py`.
  - Updated `baking/pairing.py` to honor custom low/high suffixes and `baking/cycles_baker.py` (`effective_projection_distances`) to apply `max_frontal_distance` / `max_rear_distance`.
  - Added Output Settings / High-Poly Parameters `Restore defaults` (`open_painter.bake_restore_defaults`), `OP_PT_bake_visualization` (translucent `DISPLACE`-expanded `__OP_BakeViz_Cage_*` preview + UV seams + HP/LP toggles + `open_painter.bake_viz_clear`), and tabbed `Baking Log` (`PROCESS` / `HIGH_POLY` / `MATCHING`) in `ui/bake_view.py`.
- **Brush, Alpha, Stencil & Grayscale panel (`work/open-painter-fork/painting/brush_bridge.py`)**:
  - Reorganized `brush_bridge.draw` into Painter-aligned `BRUSH`, `ALPHA`, `STENCIL` (`extension` tiling mode, `No Resource Selected` placeholder, `Fit Stencil` / `Reset Stencil`), and `GRAYSCALE` (uniform `paint_value` slider, inline Invert `X`, `Black (0)` / `White (1)` buttons), guarding Blender 5.2 RNA attributes with `hasattr`.
- **Synchronized SHA-256 hashes (source == all installed Blender 5.0 / 5.2 / 5.2.5 Portable copies)**:
  - `Integrations/Blender/substance_painter_mode.py`: `9d94fe1138466e47f7a9004d42a155f3497835836d606233fcf29a96f1be7426`
  - `work/open-painter-fork/properties/bake.py`: `c43a7bd9aac17f7d605f90ed9247b35e3a86820e9f826448845550b67a9ca003`
  - `work/open-painter-fork/baking/pairing.py`: `02b50142e7193d628bf5ad15bc3e6e19718771ed2e022cc85b4b535d36c6a45a`
  - `work/open-painter-fork/baking/cycles_baker.py`: `83c29dd978022ee4f37f6be6c6d993b4852f23927c5bf42a708771d78aef6d16`
  - `work/open-painter-fork/ui/bake_view.py`: `b29cba7afb4e729a75334035cb502497d2248b7bbe3a3ca723e35962d5c0d1c0`
  - `work/open-painter-fork/painting/brush_bridge.py`: `e443dc4e0f044ab0222dd0f73ef6184ab1fb2c9bd84ac941d189cbaf1a9bcba5`
- **Acceptance & GUI verification (Blender 5.2.5 LTS)**:
  - Headless (`work/open-painter-acceptance-20261202/verify_all_parity.py`): `ALL_PARITY_CHECKS_PASSED` — registration, Fill/Paint layers with blend/opacity, native Open Painter Quick Mask (`Y -> U -> I -> Y`), `brush_bridge.draw` RNA check (`props=18`), custom `_LP`/`_HP` suffix matching, `Restore defaults`, `effective_projection_distances`, translucent cage overlay + cleanup, 512px bakes (`AO`, `BENT_NORMAL`, `HEIGHT`, `NORMAL`, `OPACITY`), and addon keymaps + clean unregister.
  - Real GUI (`work/open-painter-acceptance-20261202/verify_gui_ui.py`): `GUI_VERIFICATION_OK` — verified `F1` (`SPLIT_3D_2D`), `F2` (`ONLY_3D`), `F3` (`ONLY_2D`), `Bake` sidebar tab, translucent cage overlay, and captured/visually inspected `ui_painting_3d2d.png` and `ui_bake_viz.png`.
  - Known remaining platform boundaries vs standalone Adobe Substance 3D Painter: proprietary `.sbsar` material library thumbnails, Cycles-backed Bent Normal UV-neighbor approximation (not native C++ high-poly ray-traced Bent Normal), and Blender Cycles unified `max_ray_distance` vs independent front/rear ray clipping.


## Antigravity Continuation 2: True 3D BVH Ray-Traced Bakers, Frontal+Rear Distances, Stencil `S` Shortcuts & PBR Importer — 2026-12-02

- **True 3D BVH High-Poly Geometric Bakers (`Integrations/Blender/substance_painter_mode.py`)**:
  - Replaced UV-neighbor Bent Normal approximation with true 3D hemisphere ray-tracing via `mathutils.bvhtree.BVHTree.FromBMesh` (`_build_world_bvh`, `atlas_bent_method = "3D_BVH_RAYTRACE"`), emitting tangent-space bent normal maps with edge dilation (`_dilate_rgba`) and Open Painter `__OP_Bake_` image naming compatibility.
  - Added `_bake_highpoly_height_map` (`atlas_height_method = "3D_BVH_HIGH_POLY"`) using dual-sided 3D BVH raycasts over `[-rear, +frontal]` and wired `"HIGH_POLY"` into `SubstanceBakeSettings.height_source`, `_bake_single_mesh_map_impl`, and `_atlas_open_painter_map_baker` (also added `HIGH_POLY` option to `work/open-painter-fork/properties/bake.py` `atlas_height_source`).
- **Independent Frontal/Rear Projection Span & UI Labels (`work/open-painter-fork/`)**:
  - Updated `effective_projection_distances` in `work/open-painter-fork/baking/cycles_baker.py` so non-default `max_frontal_distance`/`max_rear_distance` calculates `(frontal * scale, (frontal + rear) * scale)`.
  - Updated `MAPS` and `draw_maps` descriptions in `work/open-painter-fork/ui/bake_view.py` for Height and Bent Normal.
- **Substance Painter UI Polish, PBR Folder Importer & Stencil Transform Shortcuts**:
  - Changed `painter_brush` in `work/open-painter-fork/ui/inspector.py` to `default_closed=False` and label `"Properties · Paint"`.
  - Enabled `show_region_asset_shelf = True` and `shelf.preview_size = 72` in `work/open-painter-fork/ui/native.py` (`focus_area`) and added `"paint.import_pbr_material_folder"` to `OP_MT_native_assets`.
  - Added `PAINT_OT_import_pbr_material_folder` (auto-matching BaseColor/Metallic/Roughness/Normal/Height/AO/Opacity textures into Open Painter PBR layers or Principled BSDF materials), `_draw_open_painter_brush_bar` on `VIEW3D_HT_tool_header` and `IMAGE_HT_tool_header` (hiding redundant `Size`/`Opacity` when Blender's `PAINT_TEXTURE`/`PAINT` header already shows them), and `S` / `Shift+S` / `Alt+S` Stencil transform keymaps (`STENCIL_PAN`, `STENCIL_ROTATE`, `STENCIL_SCALE` -> `bpy.ops.brush.stencil_control`).
- **Synchronized SHA-256 hashes (`python Tools/painter_parity/sync_and_verify_hashes.py`)**:
  - `Integrations/Blender/substance_painter_mode.py`: `b5883e3e59936aa4cc9fec0adc559479d8a0641755f7cb16d9d1dbd905335f12`
  - `work/open-painter-fork/properties/bake.py`: `d3c733b689392c00fa666add7a8b224ceefa27b03b4239233bf34235ad64bffc`
  - `work/open-painter-fork/baking/pairing.py`: `02b50142e7193d628bf5ad15bc3e6e19718771ed2e022cc85b4b535d36c6a45a`
  - `work/open-painter-fork/baking/cycles_baker.py`: `3c620b1fe7f3162652c1990b9d77221bcabe2b59a5c2bca1b809106135d77bbb`
  - `work/open-painter-fork/baking/bake_manager.py`: `4165a24c4e8ca573a74155345b7c4e7e5e9545fb59680643d8b142a2a2884e6b`
  - `work/open-painter-fork/baking/maps/utility.py`: `2542b67aa3420ee42e3dda666841633483598e433259041db92a4eeb90b28dd5`
  - `work/open-painter-fork/geometry/provenance.py`: `b53d62a57d3bda46dd2cd4a130dbae8dbe5c6a4ff5ce4b892f27ca988205259d`
  - `work/open-painter-fork/ui/bake_view.py`: `9418b745632179c7e86906ca1388da9cec886bf55243ac036192f7d6ccbec996`
  - `work/open-painter-fork/ui/native.py`: `d86d393af2cb1cfbe805c526b26d6b924f9009dcd7e067fedcbe0950d4d4c99b`
  - `work/open-painter-fork/ui/inspector.py`: `f2a579dbe64768a1ee91ab4cd952a6f1f2481083a523858b7a594cdbd5ff80b5`
  - `work/open-painter-fork/painting/brush_bridge.py`: `e443dc4e0f044ab0222dd0f73ef6184ab1fb2c9bd84ac941d189cbaf1a9bcba5`
- **Acceptance & GUI verification (Blender 5.2.5 LTS after latest edit)**:
  - Headless (`Tools/painter_parity/verify_all_parity.py`): `ALL_PARITY_CHECKS_PASSED` (`CHECK_1_REGISTER_OK`, `CHECK_2_LAYERS_OK`, `CHECK_3B_BRUSH_BRIDGE_OK props=18`, `CHECK_3_QUICK_MASK_OK`, `CHECK_4_BAKE_VIZ_AND_SETTINGS_OK`, `CHECK_5_ACTUAL_BAKE_OK maps= ['AO', 'BENT_NORMAL', 'HEIGHT', 'NORMAL', 'OPACITY'] methods= 3D_BVH_RAYTRACE 3D_BVH_HIGH_POLY`, `CHECK_5B_PBR_IMPORTER_OK`, `CHECK_6_KEYMAPS_AND_UNREGISTER_OK`).
  - GUI (`Tools/painter_parity/verify_gui_ui.py`): `GUI_VERIFICATION_OK` (`GUI_F1_SPLIT_RESULT: {'FINISHED'}`, `GUI_3D2D_AREAS: True True`, `GUI_BAKE_ACTIVE_CAT: Bake`, `GUI_F2_ONLY3D_RESULT: {'FINISHED'} areas_3d: 1 areas_2d: 0`, `GUI_F3_ONLY2D_RESULT: {'FINISHED'} areas_3d: 0 areas_2d: 1`), visually verified `work/open-painter-acceptance-latest/ui_painting_3d2d.png` and `ui_bake_viz.png`.


## Continuation Slice — Stencil Transforms, Asset Previews, Export Presets (2026-12-02)

- **Stencil S transforms** — Commit `885a8f1` corrects the Open Painter scoped mouse bindings to `S+LMB` rotate, `Shift+S+LMB` snap rotate, `S+MMB` translate, and `S+RMB` scale. Blender 5.2.5 headless keymap acceptance passed; source and Blender 5.0 / 5.2 / 5.2.5 Portable add-on copies match SHA-256 `f1befcfb9574ff027b3fa4f47975310819de98d947fee9c0923170f393df4d02`. Interactive drag behavior still needs user-visible confirmation.
- **Native Asset Shelf previews** — Commit `4ac9852` adds a read-only verifier. The installed linked shelf library reports current and contains 222 assets, all with previews at least 48×48; 60 material preview images are 256×256. Existing GUI captures show shelf thumbnails. No shelf rebuild was performed.
- **Export presets** — Commit `96b7bd8` verifies all eight Blender, Unreal, Unity, Custom, Godot, glTF, URP, and HDRP preset paths end-to-end: 33 expected PNG/TIFF outputs, naming/path agreement, bit-depth headers, and 512×512 reload. Disposable outputs were removed; user export folders were untouched.
- **GUI boundary** — Existing Blender 5.2.5 GUI captures are at `work/open-painter-acceptance-latest/ui_painting_3d2d.png` and `ui_bake_viz.png`. Current VDM status shows no active isolated session and the private display driver is missing; new isolated GUI verification could not be started. Do not claim fresh interactive stencil-drag verification.


## Substance Mode baked 2D map picker — 2026-12-02

- Commit `b91bbda` fixes ordinary Blender Image Editor map selection so the 2D Map dropdown resolves the active Open Painter texture set's registered bake first, then falls back to material nodes. Covered Height, AO, Curvature, Position, Thickness, ID, Bent Normal and Opacity. Added Bent Normal to the selector.
- Extended the Blender 5.2.5 headless acceptance suite to select the freshly baked Height and Bent Normal maps in Substance Mode, verify the selected image is reported, and verify ordinary Image Editors display the selected Height image when present.
- Blender 5.2.5 acceptance: `ALL_PARITY_CHECKS_PASSED`; focused output: `CHECK_5E_BAKED_2D_MAP_SELECTION_OK TestProp_low_Bake_HEIGHT TestProp_low_Bake_BENT_NORMAL`. Existing bake, layer, shortcut, asset-preview and eight export-preset checks also passed.
- Canonical and installed Blender 5.0, 5.2 and 5.2.5 Portable add-on SHA-256: `5f4624382f9f56ffcda7533a312e2c7940fc67e99e69b070b99e9eac1b23df02`.
- Live GUI appearance and drag interaction remain unverified: VDM reports the isolated Blender backend available, but both task-start requests were rejected as invalid params and no isolated session was created. No physical desktop input or capture was used. Full Painter parity remains open.

## Substance Mode 3D previews from the active Open Painter texture set — 2026-12-02

- The standard Blender 3D viewport in Substance Painter Mode now resolves the active Open Painter texture set even when the area is not an Open Painter-owned editor. 3D Base Color uses the evaluated layer composite; baked Height, Bent Normal and other registered mesh maps use their exact baked images.
- The baked-map preview status now includes the selected image name. Switching back to Material removes temporary preview nodes and restores the original surface link.
- Blender 5.2.5 `verify_all_parity.py` passed, including new checks that the ordinary Substance Mode 3D selector displays the active Base Color composite and actual baked Height/Bent Normal images, then restores the material graph: `CHECK_5F_SUBSTANCE_3D_BAKED_MAP_SELECTION_OK`.
- Canonical and installed Blender 5.0, 5.2 and 5.2.5 Portable source hash: `dde0c2b57bfa6d63d25f16b0ccc6e5bc2a0287b3193ee6ae869e4f6b22417deb`.
- This is headless runtime evidence. Interactive menu appearance, map switching with a real user session, and the full seven-screenshot review remain unverified. Full Painter parity remains open.

## Stencil bypass with hold-N — 2026-12-02

- Added the Adobe Painter behavior where holding **N** temporarily ignores the current stencil, scoped to Open Painter-owned 3D View and Image Editor areas. The modal shortcut removes the brush's stencil texture during the hold, restores it on key release/cancel or add-on unregister, and preserves a different stencil assigned by the user during the hold.
- Blender 5.2.5 runtime acceptance checks `CHECK_6A_STENCIL_BYPASS_RESTORE_OK`: temporary disable, release restoration, and protection against overwriting a replacement stencil. Keymap presence and unregister cleanup are checked in both editor contexts.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including actual 512px bakes, combined Normal + Height + Mesh preview, all eight export presets, and the new stencil bypass checks.
- Canonical add-on and Blender 5.0, 5.2, and 5.2.5 Portable installs all match SHA-256 `39629267f6a53da293c19c61a851dcd150f6614364a27daadb56e890020d9c95`.
- Adobe reference: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts) lists N as “Ignore stencil mask”. Live key-hold painting and screen appearance remain unverified because VDM refused to create the isolated app profile (`ISOLATED_APP_PROFILE_REQUIRED`); no physical desktop input was used.


## Painter Ctrl-drag brush parameter gestures — 2026-12-02

- Added Substance Painter's **Ctrl+right-drag** size/hardness control and **Ctrl+left-drag** flow/rotation control in Open Painter-owned 3D View and Image Editor areas. Horizontal movement scales size (doubling per 240 px) or adjusts flow; vertical movement adjusts hardness or brush texture rotation. Escape restores the values captured when the gesture began.
- The shortcuts are registered only in the two mounted Open Painter editors and are removed during add-on unregister. Blender 5.2.5 checks the exact bindings in both editors and verifies size, hardness, flow, angle wrapping, and restoration: `CHECK_6B_PAINTER_BRUSH_GESTURES_OK`.
- Full `Tools/painter_parity/verify_all_parity.py` acceptance passed `ALL_PARITY_CHECKS_PASSED`, including the existing bake, map preview, 222 Asset Shelf previews, and eight export presets (33 outputs).
- Canonical add-on and Blender 5.0 Roaming / 5.2 Roaming / 5.2.5 Portable copies match SHA-256 `38dc9d0d52b517df773932113edee7607a78000354dd1d05973ad9decd198ffd`.
- Adobe reference: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts). Headless interaction logic and keymap registration are verified; live pointer-drag feel and visible values still need GUI confirmation. Full Painter parity remains open.


## Painter symmetry shortcut and axis selection — 2026-12-02

- Added Painter-style **L** to toggle the currently selected symmetry axis. The X/Y/Z controls in the Open Painter brush header now remember which axis was last selected, and the same L shortcut is registered in both Open Painter 3D and 2D views. X is the default selected axis.
- Blender 5.2.5 headless acceptance verifies axis selection, the L toggle state, and keymap registration in both editors: `CHECK_6C_PAINTER_SYMMETRY_TOGGLE_OK`. The full parity suite passed `ALL_PARITY_CHECKS_PASSED`.
- Canonical add-on and Blender 5.0 Roaming / 5.2 Roaming / 5.2.5 Portable copies match SHA-256 `49c1101b7c09d128e994b06ee0cf62e53fc3ce5b3e12f5b9a3ae09a354b98719`.
- Adobe documents L as enabling symmetry along the chosen axis: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts). Visible toolbar and live keyboard behavior still need GUI confirmation; full Painter parity remains open.


## Painter environment rotation gesture — 2026-12-02

- Added Substance Painter's **Shift+right-drag** environment rotation in Open Painter 3D views. Horizontal motion rotates Blender's viewport studio environment; Escape restores the drag's starting rotation. The binding is limited to registered Open Painter 3D areas.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_6D_PAINTER_ENVIRONMENT_ROTATION_OK`. The verifier checks keymap scoping, degree-to-radian conversion, wrapping and restore-to-start behavior.
- Canonical add-on and Blender 5.0 Roaming / 5.2 Roaming / 5.2.5 Portable copies match SHA-256 `d03918f0fd89f340979dfeac2d2412d516bf9edfbab6da9a5360b49f526df9d8`.
- Adobe reference: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts). Headless behavior and keymap scope are verified; live drag feel and viewport lighting response still need GUI confirmation. Full parity remains open.


## Painter viewport camera gestures — 2026-12-02

- Added Open Painter 3D-view-only camera bindings: **Alt+left-drag** orbit, **Alt+middle-drag** pan, and **Alt+right-drag** zoom. The wrapper delegates to Blender's native View3D rotate/move/zoom operators, and its poll keeps these bindings out of ordinary Blender viewports.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_6E_PAINTER_CAMERA_BINDINGS_OK`. The check confirms the exact three shortcuts, their 3D-only scope, and the native operator availability; it does not synthesize mouse movement.
- Canonical add-on and Blender 5.0 Roaming / 5.2 Roaming / 5.2.5 Portable copies match SHA-256 `6dc026a9f4c9e6ea1d9003ee7b91b2ad736ace5fc5e29aa9ce43e74ff567115e`.
- Adobe reference: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts). Live orbit/pan/zoom feel remains unverified without an isolated Painter-mode GUI session. Alt+Shift+left snap rotation is still an outstanding interaction.

## Painter Alt+Shift+LMB snapped camera orbit — 2026-12-02

- Added an Open Painter 3D-view-only **Alt+Shift+left-drag** camera gesture. Motion is quantized to 90-degree yaw/pitch steps; Escape restores the starting view, while releasing the mouse keeps the snapped view.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_6F_PAINTER_CAMERA_SNAP_OK`. The check verifies the 90-degree yaw/pitch math, zero-motion restoration, keymap registration, 3D-only scoping, and cleanup.
- Canonical add-on and Blender 5.0 Roaming / 5.2 Roaming / 5.2.5 Portable copies match SHA-256 `46c9fca37e80874e9baf7711cc7b2b008bfaabcf6ef233fefb84b3c6c0e76b21`. Source and verifier committed as `94c5e14`.
- Live pointer-drag behavior and visible camera response remain unverified because an isolated Painter-mode GUI session is unavailable; no physical desktop input or capture was used. Full visual parity remains open.
- Reference: [Substance 3D Painter shortcuts](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/settings/shortcuts).

## Headless native paint-stroke verification attempt — 2026-12-02

- **Symptom/evidence:** An isolated Blender 5.2.5 background process crashed with `EXCEPTION_ACCESS_VIOLATION (0xc0000005)` in `WM_toolsystem_activate_brush_and_tool` / `brush_asset_activate_exec` while trying to activate Blender's native Texture Paint brush for a synthetic stroke. The process ended; no Blender process remains.
- **Scope:** This was an exploratory headless acceptance attempt, separate from the passing Painter parity suite. It does not demonstrate a defect in interactive painting or the installed Open Painter integration.
- **Correction:** Stop this background operator route; do not repeat the same brush activation attempt in headless mode. Continue source-side work and verify a single paint stroke only in a confirmed isolated GUI session or with a user-operated screenshot/observation.


## All Substance 2D map selector channels — 2026-12-02

- Expanded `Tools/painter_parity/verify_all_parity.py` with `CHECK_5H_ALL_2D_MAP_CHANNELS_OK`: all 13 selector choices now resolve and report the expected real test image. The check covers Base Color, Metallic, Roughness, Normal, baked Height/Bent Normal/AO/Opacity, Curvature, Position, Thickness, ID and Emissive, then removes its temporary material/images.
- Blender 5.2.5 full acceptance was rerun after the change and passed `ALL_PARITY_CHECKS_PASSED`, including actual Normal/AO/Height/Bent Normal/Opacity bakes, PBR folder import, 222 Asset Shelf previews, eight export presets/33 outputs, Stencil bypass, and camera/brush gesture checks. Blender emitted only the existing `Material.use_nodes` deprecation warning for Blender 6.0.
- The Stencil `S`, `Shift+S`, and `Alt+S` transform bindings and 3D BVH Bent Normal/High-Poly Height are already present in ancestor commit `d3911fc`; no duplicate implementation was added. Headless keymap acceptance does not prove interactive drag feel.
- Full screenshot-by-screenshot visual parity, real GUI painting, live stencil transforms, and Atlas save/export handoff remain open. Full parity is not claimed.


## Full Substance 3D channel selector — 2026-12-02

- Extended `Tools/painter_parity/verify_all_parity.py` with `CHECK_5I_ALL_3D_CHANNELS_OK`. It checks the selector exposes all 17 entries, resolves the expected image for 13 channel/map previews (including Mask, Mesh Map and Emissive), confirms each applies to at least one target material, and restores Material mode afterward. Existing checks now also verify the baked Opacity image in the 3D selector.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_5I_ALL_3D_CHANNELS_OK 13 17`, all 13 2D channels, actual map bakes, 222 Asset Shelf previews, eight export presets/33 outputs, and Painter shortcut/gesture acceptance.
- Isolated VDM status showed Blender 5.2.5 as a private-desktop target, but `vdm_task_start` returned `Invalid request or params`; no Blender GUI was opened or interacted with. Real visual parity, live paint/stencil gestures and Atlas save/export handoff remain unverified; do not claim 100% parity.


## Installed mesh-map parity slice — 2026-12-02

- Commit `b891841` maps Substance 2D/3D ID previews to Open Painter `ID`, `MATERIAL_ID`, or `OBJECT_ID` bakes and verifies the selected image is actually used by the preview graph.
- Blender 5.0 Roaming, Blender 5.2 Roaming, and Blender 5.2.5 Portable add-on files were updated through audited BBS binary apply. All three installed hashes match canonical source SHA-256 `3eb5fe00f14a54d56b4140f91a5def92b951c731ab661168a2dca8b0eaef927b`.
- Post-install Blender 5.2.5 acceptance passed `ALL_PARITY_CHECKS_PASSED`: 11 actual utility/curvature mesh maps, 13/13 2D channels, 13/17 3D modes, eight actual baked-map previews, 222 Asset Shelf previews, eight export presets/33 outputs, and the shortcut/gesture checks.
- The seven source references are in Drive folder `섭페 스샷` (folder ID `1EoyV3T8ggtE1Ee7C0D3jntsk3PjBIdUs`) and are present in the local `G:\\My Drive\\섭페 스샷\\` mount. Full visual comparison and live paint/stencil interaction remain unverified.
- VDM status and log calls timed out; the operator pipe is unavailable. No physical desktop input was used. Next acceptance is isolated Blender GUI review plus save/export handoff to Atlas; full Painter equivalence remains open.


## Continuation Card — Painter stencil snap rotation (2026-12-02)

- Project ID/type: `ue-asset-atlas`, Blender integration and Painter-like authoring mode.
- Canonical source: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`; baseline HEAD `de1c4c0`.
- BBS owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`, task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`; live authorization was checked for the add-on and this task note.
- Pre-edit worktree inventory: 203 porcelain entries; sorted path-list SHA-256 `FD0486C2264C29AE0BEF5A4E29A90F16542BA19DBAD3360E2715C837CB1E5BE4`. Existing WebView2 profile changes, `website/dist/texture-paint/`, and the existing stencil baseline under `work/` are outside this slice and remain untouched.
- Exact write scope: `Integrations/Blender/substance_painter_mode.py` and this task note. Blender add-on/Open Painter source, `Tools/painter_parity`, export folders, and user projects are read-only for this slice.
- Objective: match Painter's `Shift+S+LMB` stencil snap rotation. Existing `S+LMB`, `S+MMB`, and `S+RMB` transforms are already implemented; do not duplicate them.
- Evidence: the seven supplied screenshots show the stencil controls. Adobe's official shortcut and Projection references specify Shift+S+LMB snapping in 90-degree increments. Blender's current `paint_ops.cc` stencil modal only computes continuous rotation; it does not read Shift. Implement the snap behavior in the Atlas add-on while preserving Blender's native unsnapped rotation route.
- QA target: current canonical Blender add-on source and the installed Blender 5.0/5.2/5.2.5 add-on profiles. VDM's read calls currently report the operator pipe unavailable, so live pointer interaction and GUI appearance cannot be claimed until isolated UI is available.




## Verified Slice — Stencil snap rotation — 2026-12-02

- Source `Integrations/Blender/substance_painter_mode.py` SHA-256: `29b47a3ca6aea1f35b1ec1c9a8156201426591bbe5dcfb94ea2270711888bffa`. The existing Shift+S+LMB binding now snaps stencil rotation to quarter-turns while Shift is held, allows free rotation when released, and restores the initial angle on cancel.
- Targeted Blender 5.2.5 headless modal harness passed `STENCIL_SNAP_MODAL_OK` for snapped rotation, free rotation, and restoration. Existing full `Tools/painter_parity/verify_all_parity.py` passed `ALL_PARITY_CHECKS_PASSED`, including actual maps, 13 2D/3D selectors, PBR folder import, 222 shelf previews, eight export presets/33 outputs, and gesture/keymap checks.
- The add-on file was installed by audited BBS binary apply to Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable. All three post-install hashes match source `29b47a3ca6aea1f35b1ec1c9a8156201426591bbe5dcfb94ea2270711888bffa`; all three target preimages were `3eb5fe00f14a54d56b4140f91a5def92b951c731ab661168a2dca8b0eaef927b` and BBS retained rollback backups. After installation, Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, and a targeted harness imported the installed add-on and passed `INSTALLED_STENCIL_SNAP_MODAL_OK` for quarter-turn snap, free rotation, and restore. Isolated GUI/real pointer-drag acceptance remains unavailable because VDM's operator pipe is unavailable; no physical desktop input was used. Do not claim full interactive parity.
- Next: verify the three drag outcomes in an isolated Blender GUI, then continue screenshot-by-screenshot review and Atlas save/export handoff. Keep the goal active.




## Painter brush pressure controls — 2026-12-02

- Added visible minimum size and minimum stroke opacity controls backed by the low endpoint of Blender's native pressure response curves. Added flow-pressure, pressure-jitter, size/spacing space, jitter-space, and alpha hardness controls; newly localized Painter brushes initialize size/strength response floors to 5% when unset. The opacity floor is a Blender strength-curve mapping, not an exact separate Painter minimum-flow model.
- Audited BBS install synchronized source and Blender 5.0 Roaming, 5.2 Roaming, 5.2.5 Portable add-on files to SHA-256 `96a92cf776f3867945a717ebf201eac61610f9557a7f9a5ba912a2127267e47b`; 5.2 and 5.2.5 Open Painter bridges to `b6f69ad6abe870575faba4f7b160d98c4bc8d70f7fee49335912974f3eb6e5f0`.
- Focused Blender 5.0.1 and 5.2.5 LTS checks passed curve read/write and clean unregister. Blender 5.2.5 also drew the bridge into a layout stub and confirmed all seven newly exposed controls. Source syntax parsed successfully.
- The full headless acceptance was not rerun because its native brush-asset activation path has a recorded Blender background crash. These focused checks avoid that path. GUI/pressure-stylus feel and exact parity remain unverified; whole Painter parity remains open.



## Painter asset-dock layout correction — 2026-12-02

- Changed the Open Painter focus handler to hide Blender's duplicate bottom Asset Shelf while Atlas Substance Painter mode is active. The dedicated workspace already places a File Browser in Assets mode on the left; standalone Open Painter still opens its native shelf with the 72 px preview configuration.
- Updated both Open Painter 0.15.1 installs (Blender 5.2 Roaming and Blender 5.2.5 Portable) through audited BBS binary apply. Source and installed SHA-256: `6c436f2680e6ab872dc425cdd2af6f6bdf044e311e707571788d6f4f07eb4ea8`.
- Blender 5.2.5 headless acceptance passed `ALL_PARITY_CHECKS_PASSED`; the new `CHECK_5C_CONTEXT_ASSET_SHELF_LAYOUT_OK` verifies Atlas and standalone shelf choices. All existing bake, map preview, export preset, and keymap checks passed.
- A first post-install run found the source copy had been truncated during a large text read. Restored from the preimage backup whose SHA-256 was verified against `d86d393af2cb1cfbe805c526b26d6b924f9009dcd7e067fedcbe0950d4d4c99b`, reapplied the bounded patch, resynced both installs, and reran the complete suite successfully.
- No isolated GUI session is currently available (VDM reports the private display driver missing). Installed source is verified; loaded-runtime appearance, real pointer interaction, and screenshot parity remain open.

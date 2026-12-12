Warning: truncated output (original token count: 29694)
Total output lines: 646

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
- BBS resource reservations added for the candidate directory, official package staging paths, and the Open Painter add-on folder under `C:\\Users\\delig\\AppData\\Local\\Programs\\Blender Foundation\\Blender 5.2.5`. No writes have yet been made to those targets. Earlier Program Files and roaming-profile paths were reserved during preflight bu…11694 tokens truncated… removes the extra launcher click after turning the mode on. When the extension is unavailable, the Blender-native tools remain active and the status text explains the fallback.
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


## Painter mode automatic UV integration — 2026-12-02

- Added an `Auto Unwrap UVs` action to Atlas's Substance Painter mode `Seam & Painter` sidebar. It dispatches to the enabled Zeeks Auto UV Unwrap extension; when unavailable, it falls back to Blender Smart UV Project and labels the active provider.
- The wrapper moves safely through Object Mode and restores the user's previous active object, selection, and mode. The add-on UI button is only shown while Substance Painter mode is active.
- Installed canonical source to Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable with audited BBS binary applies; all targets match source SHA-256 `f297f2c4342df7f16951bf769b458d4126c6a10552c41e1d51c43952f9f164e4`.
- Targeted Blender 5.0.1 and 5.2.5 checks passed both Zeeks and built-in fallback routes; each restored Edit Mode, active object, and selection. Fresh installed-module checks passed the Zeeks route on both versions and created `UVMap` plus `UVMap_Lightmap`.
- Blender 5.2.5 full Painter acceptance passed `ALL_PARITY_CHECKS_PASSED` across bakes, maps, asset previews, export presets and shortcut checks. This does not establish 100% Painter parity or visual quality for every arbitrary mesh.

## Painter Asset Browser preview visibility — 2026-12-02

- Isolated Blender 5.2.5 showed the Asset Browser category/tool region occupied the full 260 px column, leaving its asset grid only 2 px wide. The Asset Browser property show_region_toolbar=False and show_region_tool_props=False restores the 260 px main grid and visible asset previews.
- Added _show_substance_asset_previews(screen) to the canonical Painter workspace builder. It runs for completed and rebuilt layouts, after the Asset Browser is created, and on entry to an existing Painter workspace. Canonical source plus Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable copies now match SHA-256 6205d66034a8196c59f71c91cc13bd36260a6b949c7681af6dd2e62936595755.
- Fresh isolated Blender 5.2.5 LTS acceptance: after entering Painter mode the Asset Browser reports area width 260, WINDOW region width 260, TOOLS region width 1, and both visibility properties false. The captured grid shows Comb, Grow/Shrink, Pinch, and Puff. The runtime also executed paint.substance_auto_uv_unwrap through Zeeks successfully, retaining the active object, selection, and Texture Paint mode.
- Capture: work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/asset-grid-auto-open-after-mode-entry-20261202.png. The private desktop/profile was removed after the check; no user project was saved.
- Remaining gap: the N-panel overlays part of the 3D viewport in the default workspace; the disposable empty texture set does not show a material preview. Full reference UI parity and actual Photoshop GUI save are not established.


## Integrated Painter Assets and Layers dock — 2026-12-03

- In Atlas Substance Painter mode, the existing Properties dock now contains Texture Set, one-click Assets, Layers, and Inspector. The duplicate 3D sidebar and Blender brush shelf are suppressed while the registered Painter dock is available. If that dock is unavailable, the existing sidebar/shelf fallback remains.
- Canonical Open Painter `ui/native.py` and Blender 5.2 Roaming / 5.2.5 Portable installs match SHA-256 `5fdd191552356359b73a25080f69acb8d316a53ce70900d3f1a0c1ea6e890147`. Atlas add-on source and Blender 5.0.1 / 5.2 / 5.2.5 Portable installs match `fd188a0738eae66b359f2fe1c08a5fa22e5eec1ad62c22e90b3277d2ce4e7f17`.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including the one-click Fine Wood layer operation, map channels, bakes, 222 previews, and 8 export presets/33 files. Blender 5.0.1 fallback check passed `BLENDER_5_0_PAINTER_FALLBACK_DOCK_OK`.
- Rendered layout and literal on-screen thumbnail click remain unverified. VDM's isolated session lost its Blender bridge during scheduled workspace rebuild and was stopped cleanly; the seven-reference comparison is still open. Do not claim full visual or interaction parity yet.



## Integrated Painter dock verification follow-up — 2026-12-03

- Updated `Tools/painter_parity/verify_gui_ui.py` (SHA-256 `d1563b836effafd6136e382bd25836545f11b7cf2a9c52f4f8f8abf8c86cf350`) so GUI acceptance targets the integrated right Properties dock, confirms duplicate 3D/2D asset shelves are hidden, applies a material in one activation, and checks the resulting layer thumbnail icon. Python syntax passes; the GUI acceptance was not completed.
- Attempted isolated Blender 5.2.5 VDM session `b5e0c78e-2b93-4733-ba8e-ac10175ca6cc`. Substance mode returned FINISHED, but the isolated profile logged that `open_painter` and `ucupaint` modules were unavailable; the Blender bridge then returned `LAB_BRIDGE_IO_FAILED` and screenshot capture failed. VDM stop receipt confirmed target stopped, private desktop/profile removed, and `input_desktop_unchanged=true`.
- Next: repair/verify the isolated extension profile, then capture the integrated dock and literally click a visible material tile to prove one click produces one layer and its preview. Compare same-state named regions against the supplied Painter reference before claiming visual parity.



## Isolated UI transition follow-up — 2026-12-03

- Correction to the earlier VDM note: the first probe attempted Open Painter operators before explicitly enabling the extension. A later isolated Blender session successfully enabled `bl_ext.user_default.open_painter` and `substance_painter_mode`; `bpy.ops.open_painter.texture_set` was available. The GUI verifier also explicitly enables both modules.
- The verifier entered Substance mode with `FINISHED`, but its timer log stopped immediately after `GUI_ATLAS_ENTER_RESULT`; it never reached its next workspace/layout assertion. The Blender window still answered `ping_window` before the task became interrupted. Both VDM `app_native` and `printwindow` captures returned `capture_content_invalid`. The private session was stopped and cleaned.
- Current diagnosis: investigate the post-entry workspace rebuild/timer and VDM capture interaction. Do not treat the earlier missing-module messages as proof that the extension itself is unavailable. Next useful check is a smaller isolated transition trace that records each workspace/split step to a file before attempting any screenshot.



## GUI transition trace follow-up — 2026-12-03

- Re-ran the GUI verifier after moving the mode-entry operator outside the temporary VIEW_3D context override. The private Blender 5.2.5 log now confirms `GUI_TEMP_OVERRIDE_RELEASED_BEFORE_MODE` and `GUI_ATLAS_ENTER_RESULT: {'FINISHED'}`, but again stops before the next timer step. VDM `ping_window` was responsive; `inspect_controls` returned no controls and visual capture remained invalid. The isolated target was stopped cleanly with private desktop/profile removed and host input unchanged.
- This rules out the verifier holding the temporary area override as the sole cause. The remaining failure is in the post-entry timer/workspace transition or the VDM capture bridge. No visible dock or literal asset click is claimed.
- Next: use a small isolated trace around `_setup_substance_workspace` / `_build_substance_6pane_layout` that logs each step to a file without relying on screenshot capture; continue independent texture workflow work while visual capture is unavailable.


## Unified Painter dock visibility correction — 2026-12-03

- User clarification: a feature merely being present is not parity; the operation and visible workflow need to match Substance Painter.
- Fixed Open Painter native view switching so Atlas mode hides the duplicate 3D sidebar and generic Asset Shelf when the unified Painter Properties dock is present. Standalone Open Painter retains its own sidebar and material shelf. The Bake task switch now follows the same dock rule.
- Canonical Open Painter source hashes: `ui/native.py` `3866f53001d62c1eaffa8c92fd4d26e522ac06f0ec0221797517b69ca4d4798a`; `ui/bake_view.py` `bf522e7cc3c7098b346e0f67ab536719530b10276e0ea083bdc852b2602b3482`. Blender 5.2 Roaming and 5.2.5 Portable installed files match these hashes; BBS retained before-images for all four installed files.
- Focused Blender 5.2.5 check `OPEN_PAINTER_NATIVE_VIEW_PARITY_OK` passed for Atlas dock and standalone visibility behavior. Full installed Blender 5.2.5 acceptance passed `ALL_PARITY_CHECKS_PASSED`. The focused check is `Tools/painter_parity/verify_native_view_parity.py` and evaluates the candidate methods against both Atlas and standalone states.
- Visual GUI verification remains open. The isolated GUI verifier and a direct synchronous layout/capture attempt ended with `LAB_BRIDGE_IO_FAILED` or `capture_content_invalid` during/after workspace transition; those sessions were stopped with private desktops removed and host input unchanged. No final screenshot was produced, so visual equivalence is unverified.
- Next: obtain a working isolated GUI capture after workspace transitions, inspect the live unified dock and material layer thumbnails, then assess remaining UI and interaction differences against the supplied Painter references. Full Painter parity remains open.

## Painter workspace transition race fix and live verification — 2026-12-03

- Root cause: mode entry originally scheduled native workspace reconstruction, Open Painter 3D/2D mounting, and duplicate Asset Shelf hiding concurrently. Each stage worked in isolation; overlap could disconnect the VDM bridge during the screen rebuild.
- Changed `Integrations/Blender/substance_painter_mode.py` so Open Painter's timer completes the 3D/2D/dock layout before mounting the editors and hiding the shelf. Native fallback runs the shelf callback only after layout completion. Workspace setup no longer starts a competing rebuild timer.
- Canonical source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable add-on copies match SHA-256 `a27abfa6f94448c620c394d309c17b2bb4b47d2187f9d9a28501f5491befdf3f`. Source syntax passed; Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`.
- Fresh isolated Blender 5.2.5 loaded the new hash. Mode entry stayed in the same Blender window, switched to `Substance Painter`, and showed one 3D view, one 2D view, and one Painter Properties dock. The bridge stayed responsive. Exit returned to `Layout` with mode false. The isolated session was stopped cleanly.
- In a disposable scene, one Texture Set was assigned to Cube. Fine Wood's native asset operator returned `FINISHED`, created exactly one Fill layer, and produced preview icon 1188; the cube rendered with the material. Literal asset-tile click remains unverified because dispatched VDM clicks did not prove a layer-count change.
- Trace/card: `work/painter-ui-visual-review-20261202/workspace-transition-trace-20261203.md`. Full visual parity, populated 2D map appearance, and literal asset-click behavior remain open.

## Integrated Painter beginner guide — 2026-12-03
- Added a collapsed `초보자 가이드` section at the top of the same Painter Properties dock, so the learning steps are reachable without switching to a separate sidebar tab or page. Existing Texture Set, Layers, and Inspector remain in the same dock.
- Updated the material lesson to match the integrated Asset Shelf + Apply workflow; it explains layer names and thumbnails. Added a stencil lesson for S+LMB rotate, Shift snap, S+MMB move, S+RMB resize, and N bypass. Expanded the navigation bound to all nine lessons.
- Corrected PSD guidance: the bridge round-trips an 8-bit flattened composite, not editable Photoshop layers; Photoshop Wins updates Blender when enabled.
- Source `work/open-painter-fork/ui/native.py` and Blender 5.2 Roaming / 5.2.5 Portable installs match SHA-256 `dc3541a1f5b2bb144ba1538cc9d8376f4df4ef4c511c7f3f6e8b003e0fd3dfaa`. Focused native-view verifier passed `OPEN_PAINTER_NATIVE_VIEW_PARITY_OK`; full Blender 5.2.5 suite passed `ALL_PARITY_CHECKS_PASSED`.
- Fresh VDM private-desktop Blender 5.2.5 entered the same-window Substance Painter workspace. Screenshot showed the collapsed guide in the integrated Painter Properties dock above Texture Set and Layers, with 3D and 2D editors and the asset shelf. The guide header click itself was not verified because the VDM click route again produced no UI state change; panel expansion remains unverified. Session cleanup removed the private desktop/profile and kept host input unchanged.
- Full 100% visual and interaction parity remains open.


## Painter material drag-to-layer — 2026-12-03

- Enabled custom Blender Asset Shelf dragging for Open Painter materials. Dropping a Fill/smart material on the 3D/2D Painter canvas or integrated Painter Properties dock calls the existing apply path once, creating the editable layer and its thumbnail. Escape, right-click cancel, unsupported asset types, and dropping back on the shelf do not create a layer. Click-to-apply remains unchanged.
- Atlas mode now keeps the Open Painter material Asset Shelf visible in the same Blender workspace so it can act as the drag source. The 3D and 2D shelves both define click and custom drag operators.
- Candidate drag operator was registered in Blender 5.2.5. Modal behavior check passed: no apply on drag start, one apply on valid release, no apply on cancel or shelf release. This was a mocked event-target check; literal pointer drag in the visible UI is not yet verified.
- Installed source and canonical source match on Blender 5.2 Roaming and 5.2.5 Portable: Open Painter `ui/native.py` SHA-256 `aaa9bbb971af931a93cadc97c300fa5d458ed013f563cffe4a0ab9e6d3fd9792`; Atlas add-on `substance_painter_mode.py` SHA-256 `22dfb4ed688f14ca9ac0333bd9299009725afea8dfdce6303aecaf6312220d62`. Blender was not running during the installs; the installed modules were loaded in the subsequent 5.2.5 headless acceptance run.
- The first full acceptance attempt exposed an existing add-on unregister bug (`import bpy.utils.previews` created a local `bpy` binding); corrected it to use the already imported `bpy` module. Rerun passed `ALL_PARITY_CHECKS_PASSED`.
- VDM status still reports the private display driver missing and its control pipe unavailable, so a literal GUI drag and visible layer-thumbnail result remain to be confirmed in an isolated session. Blender 5.0 fallback does not yet have this custom Asset Shelf drag behavior. Full Painter parity remains open.


## Painter brush dock and foreground/background swap — 2026-12-03

- The integrated right-side Painter Properties dock now opens an expanded Brush section above Texture Set/Layers/Inspector in Substance Painter mode. It shows the foreground and background color chips with Blender's native swap button, then brush size, flow, opacity, spacing and the remaining brush/alpha/stencil controls.
- Open Painter's brush bridge respects unified paint colors. The center swap button calls Blender's native `paint.brush_colors_flip`; the mode-scoped X shortcut now calls the same operation, so default black/white colors swap and arbitrary foreground/background colors exchange without destructive RGB inversion.
- Blender 5.2.5 loaded the installed modules in a private isolated session. The actual Painter workspace screenshot showed the expanded Brush dock with black FG, swap button, white BG, Size, Flow and Stroke opacity visible. The mode entry returned FINISHED and the Properties dock class poll passed.
- The installed mode shortcut returned FINISHED in Texture Paint; direct before/after values confirmed the foreground and background colors exchanged exactly (`X_SWAP_PASS True`). Blender 5.2.5 source AST parsing passed for all three edited Python files; API introspection confirmed `brush_colors_flip` and unified `secondary_color`.
- Canonical and installed Open Painter `ui/native.py` match SHA-256 `a529ca7d58fbb09cb313214966afebed357aa522c9bff164a1af785cb6b6eef5`; `painting/brush_bridge.py` match `917fa254d03357e885913804a18cc7a804a96bad9e1d2991a20cf9e524f9b223` in Blender 5.2 Roaming and 5.2.5 Portable. Atlas `substance_painter_mode.py` source and Blender 5.0/5.2/5.2.5 installs match `aa77e8fdad13586fcfdcc62988984b6f6a7b554fae1a8c637c133992ded5ea04`.
- The isolated profile has no Ucupaint module, so Ucupaint mask painting and its layer workflow were not part of this visual check. Full arbitrary-scene Painter parity remains open. Existing Blender windows need a reload/restart to import the updated installed Python modules.


## Selected-face Open Painter layer masks — 2026-12-03

- Added an Atlas Painter panel action that snapshots the current Edit Mode face selection into a native Open Painter `MESH / REGION` mask on the active layer. The mask stores the selected face indices and mesh topology fingerprint, so it remains an editable layer mask in the Open Painter stack rather than a separate material-node UV image.
- Blender 5.2.5 headless acceptance selected one cube face and confirmed a `Selected Faces` REGION mask referencing the correct mesh and exact face index: `ATLAS_SELECTED_FACE_REGION_MASK_OK 1 REGION`. The canonical add-on and Blender 5.0 / 5.2 / 5.2.5 installed copies were synchronized and hash-matched at `b9fa36cc846698ea6cfc83f10f24a6f4a9bd14125fd01cb541fb8b47361beaa1`.
- This is a frozen face-selection mask. Topology edits that change face indices require selecting the faces again. Open Painter is required for this layer-stack route; the pre-existing Rust UV mask and Blender 5.0 fallback remain available. The new panel control has not yet had a dedicated visual GUI screenshot review.

## Painter-style texture layer stack and repeated material application — 2026-12-03

- In Painter mode, every material application adds a new editable Fill layer and keeps the prior layer. The full Blender 5.2.5 acceptance now applies Fine Wood twice and confirms two distinct Fill layer IDs, both kept in the stack until the test removes its disposable fixtures.
- Refined the Layers dock with a compact Painter-style toolbar for Paint, Fill, Group, Mask and Effect actions; enlarged per-layer material previews and list rows; increased the visible stack from four to six rows. Existing thumbnail caching remains tied to each stable layer ID.
- Canonical Open Painter source and Blender 5.2 Roaming / 5.2.5 Portable native.py copies match SHA-256 `a51c23bbb3656255af5465249b386ac4098cbc739be940d92b2185309a37a828`.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_5C_REPEATED_MATERIAL_ADDS_NEW_FILL_LAYERS_OK 2`, unselected-mesh drag/drop, and all existing bake/export checks.
- This verifies layer behavior and the UI implementation loads. A new side-by-side GUI screenshot comparison against Painter has not been completed, so visual parity is still open.


## Painter material drag hover preview — 2026-12-03

- Dragging a material over a mesh in Object Mode now shows a temporary PBR preview using the asset's representative base color, roughness and metallic values. Moving off the mesh, pressing Esc/right-click, or cancelling restores the original material slot and shared mesh; the preview creates no Painter layer or lasting datablock.
- Releasing over a mesh restores the temporary material first, then applies the actual material as the topmost layer regardless of current layer selection. Dragging over the Painter properties dock or 2D canvas retains the existing apply path.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including `CHECK_5C_HOVER_PREVIEW_ENTER_LEAVE_CANCEL_RESTORE_OK` and repeated-material layer creation.
- This is a quick PBR swatch preview. Smart-material internal texture and mask detail is not reproduced in the hover swatch. The modal enter/leave lifecycle was simulated headlessly; literal mouse drag and visual appearance remain unverified in an isolated GUI session.
## Painter drag preview uses bundled PBR detail maps — 2026-12-03

- Material dragging over a mesh now builds a temporary Principled preview from the selected asset's representative values plus Open Painter's bundled generated detail images. Smart recipes and portable smart materials use their recipe layer sources; curated Fill/Smart patterns resolve to matching bundled sources.
- Available generated details drive base-color variation, a roughness range, and stacked Bump/Height detail. The preview uses the object's active UV layer when present and Generated coordinates otherwise.
- Preview-only images are tracked and removed after leaving the mesh, cancelling, or completing the drop; the original material slot and shared mesh restoration path is retained.
- Canonical `work/open-painter-fork/ui/native.py`, Blender 5.2 Roaming, and Blender 5.2.5 Portable copies match SHA-256 `da93fb9ccfe582d36ebe8545b6395822bb0eeb7b0b2b114757a8be82885b712e`.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`. Targeted checks passed `DRAG_PREVIEW_PBR_MAPS_AND_TEMP_CLEANUP_OK` for Fine Wood and `SMART_RECIPE_MULTI_MAP_PREVIEW_OK 2 2` for Old Brass.
- These checks verify the generated node graph and cleanup in headless Blender. Literal cursor movement/rendered GUI appearance remains unverified; the preview also does not yet reproduce every layered mask and per-channel operation in a complex smart material.
## Painter smart-material hover preview uses recipe layers and masks — 2026-12-03

- The temporary mesh preview now layers the smart-material recipe's actual authored colors, roughness, metallic values, channel selection, opacity, detail maps, and mask coverage instead of using one representative swatch.
- Generated mask images are used directly. Recipes without a mask image use a fast viewport approximation: Noise for procedural masks, Ambient Occlusion for cavity dirt, Geometry Pointiness in Cycles for edge wear, and Generated coordinates where no UV layer exists.
- Temporary image/material cleanup and restoration remain intact. Canonical and Blender 5.2 / 5.2.5 installed `ui/native.py` files match SHA-256 `d602d28b6eacaa58c09655a4a06816c6a5c5aa723f5f760b5c700cf1bf251fa9`.
- `verify_all_parity.py` added `CHECK_5C_SMART_RECIPE_LAYERS_MASKS_AND_CLEANUP_OK`. Blender 5.2.5 passed the full suite `ALL_PARITY_CHECKS_PASSED`; Clean Brushed Steel loaded its brushed-detail and abrasion-mask maps, Worn Brushed Steel built Noise/AO masks, and Old Brass built multiple recipe layers.
- This verifies the Blender node graph and temporary-data cleanup headlessly. Mask generators that depend on baked maps and the exact layered shader output still need parity work; the live drag appearance has not been visually verified in an isolated GUI.


## Baked-map hover preview, UV-island mask, GUI crash/layout fixes & remote WebView2 scrub — 2026-12-03

- **Remote `ue_asset_atlas.exe.WebView2` scrub (approved by user)**: Purged `ue_asset_atlas.exe.WebView2` history (`History`, `Login Data`, `Cookies`) from all public refs (`main` `5722903a88861a78709489be16ac1a8c3bb80d56`, `v1.0.0` `32a2087ead8a85a370cf8321d1958c2107366d8d`, `codex/painter-open-source-progress-20261203` `801124ee18870025fa4c9bc25c80bc0f5c7a86fb`, `gh-pages` `87e630f9b66f3f28dbdf64382371eb87c4a69203`) in an isolated temp clone while leaving local `ue_asset_atlas.exe.WebView2/` untouched and deleting temp repos afterward.
- **Baked-map-aware smart-material hover preview (`work/open-painter-fork/ui/native.py`)**: Added `_find_baked_mesh_map_image` and `baked_node_for` inside `_native_asset_drop_preview_material` so hover previews sample existing baked `AO`, `CURVATURE`/`EDGE_WEAR`, `THICKNESS`, and `WS_NORMAL` textures when available, preserving baked datablocks on preview cleanup (`CHECK_5D_BAKED_MAP_HOVER_PREVIEW_OK`).
- **1-click Selected UV Island native mask (`Integrations/Blender/substance_painter_mode.py`)**: Added `PAINT_OT_open_painter_mask_from_uv_islands` (`paint.open_painter_mask_from_uv_islands`) and placed its `"UV Island"` action button alongside `"Selected Faces"` in the Painter UI (`CHECK_5E_SELECTED_UV_ISLAND_MASK_OK`).
- **Blender 5.2.5 GUI stability & layout fixes (`substance_painter_mode.py`, `work/open-painter-fork/ui/bake_view.py`, `work/open-painter-fork/ui/native.py`, `Tools/painter_parity/verify_gui_ui.py`)**:
  - Wrapped timer-context `show_region_ui`, `show_region_toolbar`, and `show_region_asset_shelf` updates inside `bpy.context.temp_override(window=..., screen=..., area=...)` across `substance_painter_mode.py` and `native.py` (`focus_area`) to eliminate `WM_window_get_active_workspace` null-window `EXCEPTION_ACCESS_VIOLATION` crashes.
  - Preserved the registered 3D viewport's material asset shelf during F1 `SPLIT_3D_2D` transitions (`_hide_substance_asset_shelves`) and guarded `OP_OT_show_task.execute` (`bake_view.py`) against redundant `show_region_ui = False` writes that reopened the duplicate 3D sidebar when the shared Properties dock is active.
  - Updated `_main_3d_area(screen)` and `material_applied` guard in `verify_gui_ui.py` for multi-3D asset-pane splits.
- **Synced SHA-256 & Verification**:
  - `work/open-painter-fork/ui/native.py`: `82c865aa95c255e42ddbded7e395391309eb2002834d0ae6590baf7c137bbcf9`
  - `work/open-painter-fork/ui/bake_view.py`: `7a0ac0e88bdc800841a8083ddc3077ff4358c1b638dac020cc3e512f43f86010`
  - `Integrations/Blender/substance_painter_mode.py`: `99517e47568b8bb22ef9573d91d12b1bd717fcda66c8275b85481ad005848b28`
  - Headless Blender 5.2.5 parity suite (`Tools/painter_parity/verify_all_parity.py`): exited 0 with `ALL_PARITY_CHECKS_PASSED` (including `CHECK_5D_BAKED_MAP_HOVER_PREVIEW_OK` and `CHECK_5E_SELECTED_UV_ISLAND_MASK_OK`).
  - Native Blender 5.2.5 GUI suite (`Tools/painter_parity/verify_gui_ui.py`): exited 0 cleanly with `GUI_VERIFICATION_OK` and `GUI_SAFE_QUIT`; visually inspected `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/painter-default-flow-20261203/ui_painting_3d2d.png`.

## Lossless Blender <-> Substance 3D Painter Round-Trip & 1-Click Low/High Baking Studio — 2026-12-03

- **Substance Painter Live Link plugin (`Integrations/SubstancePainter/blender_live_link.py`, synced to `Documents/Adobe/Adobe Substance 3D Painter/python/plugins/blender_live_link.py`)**:
  - Added lossless `open_or_reload` project settings (`OpenGL`/`DirectX`, `UVTile` when UDIM detected, texture resolution, and Open Painter baked mesh map import via `resource.import_project_resource`).
  - Added `sp_roundtrip_manifest.json` emission on `export_to_blender` and File > Export to Blender (Lossless Round-Trip), exporting all Texture Sets with full PBR channels (`BaseColor`, `Metallic`, `Roughness`, `Normal`, `Height`, `AO`, `Opacity`, `Emissive`), baked mesh maps under `mesh_maps/`, `layerstack` summaries, and `.spp` project link (`sp_project.file_path()`).
- **Blender Bridge (`Integrations/Blender/substance_painter_export.py`)**:
  - `EXPORT_OT_substance_painter` exports active mesh(es), auto-discovers and exports companion `_high` FBX, writes Open Painter `baked_maps`, detects UDIM layouts, and writes `atlas_roundtrip_manifest.json` (with `launch_painter` & `export_dir_override` flags).
  - `IMPORT_OT_substance_painter_textures`, `IMPORT_OT_substance_painter_live_pull`, and `_apply_roundtrip_manifest_to_object` reconstruct multi-material Texture Sets without slot collisions, wire full Principled BSDF (including AO Multiply, DirectX -> OpenGL Green-channel flip, Normal + Bump Height chain, Opacity -> Alpha, Emissive), UDIM `TILED` images, and sync baked maps + Fill layers + `sp_project_path` into Open Painter.
- **1-Click Low-Poly / High-Poly & Easy Baking Studio (`Integrations/Blender/substance_painter_mode.py`)**:
  - Added `PAINT_OT_atlas_make_highpoly_from_low` (`Low -> High`, Bevel + Subsurf in `Atlas_HighPoly`), `PAINT_OT_atlas_make_lowpoly_from_high` (`High -> Low + Auto UV` via Decimate/Triangulate/Smart UV in `Atlas_LowPoly`), `PAINT_OT_atlas_auto_pair_and_cage` (bounds-scaled cage & ray distance + `MATCHED` pairing), `PAINT_OT_atlas_easy_bake_all` (`GAME_READY` 6 maps / `FULL` 12 maps via `bake_manager.bake_selected`), and panel `VIEW3D_PT_substance_low_high_bake`.
- **Synced SHA-256 & Verification**:
  - `substance_painter_mode.py`: `74e9b0ac189ec33069ae5f1dfe75a66a2f55a438ad24217cfe97cf38e8070496`
  - `substance_painter_export.py`: `0d326bb8b5940c5c5bba2060917a4ee7ff5c761dae7cdaa02620a67b1a64814b`
  - `blender_live_link.py`: `1c6be2c3a74b01f219b69359e36f4033fc9c16160eaa857597028675346f7360`
  - `Tools/painter_parity/verify_roundtrip_and_lowhigh.py`: exited 0 (`CHECK_LH_MAKE_HIGH_FROM_LOW_OK`, `CHECK_LH_MAKE_LOW_FROM_HIGH_OK`, `CHECK_LH_AUTO_PAIR_AND_BAKE_OK`, `CHECK_SP_EXPORT_LOSSLESS_PACKAGE_OK`, `CHECK_SP_IMPORT_LOSSLESS_ROUNDTRIP_OK`, `ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_all_parity.py`: exited 0 (`ALL_PARITY_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`).
  - Note: Direct headless import of `.spp` files uses the live Substance Painter plugin socket or companion `sp_roundtrip_manifest.json`/exported maps because Adobe `.spp` is a proprietary binary container; live Painter-GUI socket execution remains unexercised in headless CI and requires running inside an open Adobe Substance 3D Painter session.

## Visual Parity Pass: Substance Painter Right Dock, 3-Column Assets & Studio Viewport — 2026-12-03

- **Right Dock Hierarchy (`work/open-painter-fork/ui/native.py`, `Integrations/Blender/substance_painter_mode.py`)**:
  - Added `_gate_physics_panels_for_painter()` / `_restore_physics_panels_for_painter()` to hide Blender's `PHYSICS_PT_add` buttons while `scene.substance_painter_mode` is active.
  - Reordered `_draw_painter_properties_atlas` to match Substance Painter top-to-bottom: `TEXTURE SET LIST` → `LAYERS` → `PROPERTIES - INSPECTOR` → `PROPERTIES - BRUSH` → collapsible `LOW/HIGH BAKE & SP BRIDGE` → collapsible `초보자 가이드`.
- **3-Column `ASSETS` Shelf & Studio 3D Viewport (`Integrations/Blender/substance_painter_mode.py`, `Tools/painter_parity/verify_gui_ui.py`)**:
  - Updated `VIEW3D_PT_substance_asset_browser` to a compact 3-column grid (`ASSETS`, `scale=3.2`, direct single-button tile activation).
  - Stripped left-pane gizmos/toolbars and styled the main 3D painting viewport as a clean floor-free studio viewport (`show_floor=False`, `show_axis_x=False`, `show_axis_y=False`, `show_cursor=False`, `use_scene_lights=False`, `use_scene_world=False`, `studiolight_intensity=1.15`).
  - Adjusted hero framing in `verify_gui_ui.py` (`view_distance` factor `1.15`, floor `3.8`).
  - Fixed `_painter_properties_dock_available` -> `_substance_properties_dock_available` calls inside `substance_painter_mode.py` so timer updates emit zero `NameError`s.
- **Synced SHA-256 & Verification**:
  - `work/open-painter-fork/ui/native.py`: `04541dbb1df332d2da89e14cea52248a628842d16db2931a4a58b05cf5e5d66d`
  - `Integrations/Blender/substance_painter_mode.py`: `3e98e81cbe251bf2908f876e643036f4563aec2c14f2b21bc12be0005716fe6c`
  - `verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`); `ui_painting_3d2d.png` inspected visually (no Physics buttons, `TEXTURE SET LIST` → `LAYERS` → `PROPERTIES - INSPECTOR`, 3-col `ASSETS` grid, clean floor-free studio 3D viewport).
  - `verify_all_parity.py`: exited 0 (`ALL_PARITY_CHECKS_PASSED`).
  - `verify_roundtrip_and_lowhigh.py`: exited 0 (`ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`).

## Unified Right-Dock Paint / Bake / Export Modes & Settled 3D/2D Previews — 2026-12-03

- **Mode State & Dock Switcher (`work/open-painter-fork/ui/bake_view.py`, `work/open-painter-fork/ui/native.py`)**:
  - Updated `OP_OT_show_task.execute` to persist `scene["atlas_painter_active_task"]` (`PAINTER` / `BAKE` / `EXPORT`) and redraw `PROPERTIES` dock editors cleanly.
  - Added a top `Paint | Bake | Export` mode switcher bar to `_draw_painter_properties_atlas`.
  - When `BAKE` is active, the right dock renders `Low / High Quick Prep` alongside `bake_view.draw_compact(layout, context, ts)` (`Bake Selected Maps`, `Setup`, `Output Settings`, `High-Poly Parameters`, `Baking Visualization`, `Maps`, `Baking Log & Results`).
  - When `EXPORT` is active, the right dock renders `export_view.draw_view(..., compact=True)` plus `Substance 3D Painter Round-Trip` actions.
- **Settled Live 3D/2D & Bake Mode GUI Verification (`Tools/painter_parity/verify_gui_ui.py`)**:
  - Enabled smooth shading on `TestProp_low`, waited for `Fine Wood` GPU shader evaluation before capturing `ui_painting_3d2d.png`, switched `open_painter.show_task(task="BAKE")` before capturing `ui_bake_viz.png`, and restored `PAINTER` after clearing bake visualization.
- **Synced SHA-256 & Verification**:
  - `work/open-painter-fork/ui/bake_view.py`: `9491e627558c5c2594c76a586d94b8c9dcae99cb4dfee5a1eab3d99ff44babbc`
  - `work/open-painter-fork/ui/native.py`: `6176ff839963fad707d816e03f28244fcdf70df5b01b92826a70c7f0230b9c81`
  - `verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`); visually inspected both `ui_painting_3d2d.png` (smooth `Fine Wood` Suzanne in 3D + live BaseColor wood texture in 2D + `Paint` dock) and `ui_bake_viz.png` (`Bake` dock active with `Output Settings`, `High-Poly Parameters`, cage visualization in 3D).
  - `verify_all_parity.py`: exited 0 (`ALL_PARITY_CHECKS_PASSED`).
  - `verify_roundtrip_and_lowhigh.py`: exited 0 (`ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`).

## Top 10 Most-Used Substance 3D Painter Features (Open-Source Powered) — 2026-12-03

- **Operators & Helpers Added (`Integrations/Blender/substance_painter_mode.py`)**:
  - **#2 Black/White Mask & Color Selection**: Added `PAINT_OT_atlas_quick_mask_add` (`paint.atlas_quick_mask_add`, `BLACK`/`WHITE` Open Painter `PAINT` masks) and `PAINT_OT_open_painter_mask_from_color_id` (`paint.open_painter_mask_from_color_id`, `MATERIAL_ID` generator mask bound to `id_color` & tolerance-mapped `contrast`), complementing `paint.open_painter_mask_from_faces` (Polygon Fill) and `paint.open_painter_mask_from_uv_islands` (UV Island Fill).
  - **#3 Smart Masks & Generators**: Upgraded `PAINT_OT_apply_smart_mask` (`paint.apply_smart_mask`) to add native Open Painter `GENERATOR` masks (`EDGE_WEAR`, `DIRT`, `DUST`, `RUST`) when Open Painter Texture Set + layer are active, with legacy shader-node fallback.
  - **#4 Smart Materials (Save & Load `.openpaintmaterial`)**: Added `PAINT_OT_atlas_create_smart_material` (`paint.atlas_create_smart_material`) and `PAINT_OT_atlas_load_smart_material` (`paint.atlas_load_smart_material`) wrapping Open Painter's `smart_materials.serializer.save` and `smart_materials.loader.apply`.
  - **#6 Tri-Planar Projection**: Added `PAINT_OT_atlas_toggle_triplanar` (`paint.atlas_toggle_triplanar`, `TOGGLE`/`TRIPLANAR`/`UV`) propagating `fill_projection` & `triplanar_hardness` across active Fill layer channels (or active mask).
  - **#7 Anchor Points**: Added `PAINT_OT_atlas_add_anchor_point` (`paint.atlas_add_anchor_point`, `MASK`/`CHANNEL`) wrapping `open_painter.anchor` cleanly in UI and headless contexts.
  - **#8 Non-Destructive Filters & Adjustments**: Added `PAINT_OT_atlas_add_filter_effect` (`paint.atlas_add_filter_effect`, `LEVELS`/`BLUR`/`HSL`/`SHARPEN`/`SLOPE_BLUR`, `on_mask` bool) wrapping `open_painter.choose_filter`.
  - **#9 Projected 3D Decal Tool**: Added `PAINT_OT_atlas_add_decal_layer` (`paint.atlas_add_decal_layer`) wrapping `open_painter.decal` (`action="ADD"`).
  - **#10 Engine-Packed PBR Export Presets**: Added `PAINT_OT_atlas_quick_export_preset` (`paint.atlas_quick_export_preset`, `UNREAL`, `UNITY_URP`, `GLTF`, `BLENDER`) disabling `follow_target` override and running `open_painter.export.exporter.export` cleanly alongside the 12-map Baker and Lossless SP Round-Trip Bridge.
  - Shared Open Painter context/sync helpers: `_atlas_open_painter_active`, `_atlas_sync_open_painter`.
- **Right Dock Integration (`work/open-painter-fork/ui/native.py`)**:
  - Added collapsible `OPEN_PAINTER_TOP10_TOOLS` (`TOP 10 PAINTER TOOLS`) panel in `_draw_painter_properties_atlas` right below `PROPERTIES - BRUSH`, providing 1-click access to Masks (Black, White, Color ID), Smart Masks (Edge Wear, Dirt, Top Dust), Tri-Planar, Anchor Point, Decal, Filters (Slope Blur, Levels, HSL), Smart Material Save/Load, and UE5 ORM Export.
- **E2E Verification (`Tools/painter_parity/verify_top10_sp_features.py`)**:
  - Synced SHA-256 (`sync_and_verify_hashes.py`):
    - `Integrations/Blender/substance_painter_mode.py`: `bc95a4da3648468dda1e35e3abcb646a3962f3986ec974639abd4748e87072d0`
    - `work/open-painter-fork/ui/native.py`: `5415da127329e3c0fd9513b210f54949c7116b261aef832107374d49bab0b238`
    - `Tools/painter_parity/verify_top10_sp_features.py`: `f26c6fc296526fe2e9f6814c9a4ad715684e03c1c2c7a9a7d77021f3575a8467`
  - `Tools/painter_parity/verify_top10_sp_features.py`: exited 0 (`CHECK_TOP10_01_PBR_LAYER_STACK_OK` .. `CHECK_TOP10_10_EXPORT_PRESETS_AND_SP_ROUNDTRIP_OK`, `ALL_TOP10_SP_FEATURES_VERIFIED`).
  - `Tools/painter_parity/verify_all_parity.py`: exited 0 (`ALL_PARITY_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_roundtrip_and_lowhigh.py`: exited 0 (`ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`).

## Live Interactive GUI Walkthrough & Real-Bug Fixes — 2026-12-03

- **Interactive Walkthrough Script (`Tools/painter_parity/verify_top10_gui_interactive.py`)**:
  - Launched real Blender 5.2.5 LTS GUI (`--factory-startup --python-exit-code 1`), switched to `Substance Painter` workspace + F1 `3D | 2D` split, operated all Top 10 features live on `HeroProp_low` (Suzanne), verified composite `BASE_COLOR` pixel deltas and exported PNG pixel variance, and visually inspected all 5 captured screenshots under `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/top10-live-check-20261203/`.
- **2 Live GUI Bugs Caught & Fixed During Interactive Verification**:
  1. **GUI Bake Margin Clobber (`Integrations/Blender/substance_painter_mode.py`)**: During Open Painter's `bake_selected` inside an active GUI 3D area, `_atlas_extra_bake`'s `finally:` restore of `substance_bake_settings.dilation` triggered `_update_substance_bake_dilation` and overwrote `ts.bake.margin` from `16` to `4`, causing `Bake inputs changed; discarded stale map` on `HEIGHT`. Fixed by guarding `_open_painter_bake_settings` against active bake stack frames (`_atlas_extra_bake`, `bake_steps`, `bake_selected`) and wrapping `PAINT_OT_atlas_easy_bake_all.execute` with `_atlas_bake_in_progress`.
  2. **Right-Dock `poll()` Disabled After Decal Selection (`Integrations/Blender/substance_painter_mode.py`)**: Creating/selecting a Decal Empty (`obj.type == "EMPTY"`) greyed out all Top 10 dock operators (`obj.type == "MESH"` check). Added `_atlas_has_active_painter_target(context)` across all 9 new Top 10 operators and `PAINT_OT_apply_smart_mask`, plus switched `OPEN_PAINTER_TOP10_TOOLS` (`work/open-painter-fork/ui/native.py`) to `default_closed=False` for immediate visibility.
- **Synced SHA-256 & Verification**:
  - `Integrations/Blender/substance_painter_mode.py`: `8a484cc62ee1df5767a42aab3cd8c77343c3db1390d84af61c202439bca76d4d`
  - `work/open-painter-fork/ui/native.py`: `b26af1348f3b28a4d2fcac4cbe16b956715601d73b5cd413426f3f14054ed5ac`
  - `Tools/painter_parity/verify_top10_gui_interactive.py`: `8ffa4d3311ed1a40131b884940d28f968dca3a834bd533c79c2c67fe460b3620`
  - `verify_top10_gui_interactive.py`: exited 0 (`GUI_TOP10_INTERACTIVE_OK`; `STEP_1` mean `[0.16, 0.239, 0.341]`, `STEP_2` `diff_12=0.0056` `std_2=0.0826`, `STEP_3` `diff_23=0.318` `mean3=[0.844, 0.009, 0.383]`, `STEP_4` `diff_34=0.0168`, `STEP_5` UE5 3 PNGs non-blank & `std5=0.3465`).
  - `verify_top10_sp_features.py`: exited 0 (`ALL_TOP10_SP_FEATURES_VERIFIED`).
  - `verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`).

## Substance Painter Navigation & Keymap Parity (Clean ON/OFF Mode Toggle) — 2026-12-03

- Later slice: see "Painter auto-detect, version picker and fixed export folder — 2026-12-12" at the end of this file.
- **Dynamic ON/OFF Keymap Synchronization (`Integrations/Blender/substance_painter_mode.py`)**:
  - Added `_substance_mode_keymaps = []`, `_sync_substance_keymaps(enabled: bool)`, and `_update_substance_painter_mode(self, context)` attached to `bpy.types.Scene.substance_painter_mode`.
  - When `substance_painter_mode` is `False` (or toggled OFF), every SP navigation/shortcut `kmi` has `kmi.active = False` and SP operator `poll()` methods (`camera_control`, `open_painter_2d_nav`, `camera_snap`, `environment_rotate`, `symmetry_axis`, `brush_adjust`, `stencil_bypass`, `open_painter_shortcut`) return `False`, cleanly restoring 100% Blender native behavior. Only `Ctrl+Alt+Shift+P` (`paint.launch_open_painter_52`) stays active so the user can enter/exit SP mode anytime.
  - When `substance_painter_mode` is `True`, all SP keymaps activate immediately.
- **Added Missing SP Controls & Shortcuts**:
  - `PAINT_OT_open_painter_2d_nav` (`paint.open_painter_2d_nav`): `Alt+MMB` (`view_pan`) and `Alt+RMB` (`view_zoom`) inside 2D UV view (`Image` keymap).
  - `F5` (`VIEW_PERSP`), `F6` (`VIEW_ORTHO`), `F10` (`VIEW_RENDERED` toggle between `RENDERED` and `MATERIAL`), `P` (Eyedropper alongside `7`), and `Tab` (`TOGGLE_FULLSCREEN_UI` via `screen.screen_full_area(use_hide_panels=True)`).
- **Synced SHA-256 & Verification**:
  - `Integrations/Blender/substance_painter_mode.py`: `da04b64923dcb2b446fdf990de737a3ead98d6376e3f7d027227393dc8875394`
  - `Tools/painter_parity/verify_sp_keymaps_and_toggle.py`: `3735e7841c8a3cd39c51ff2c01619281a04f11c7c99c68db2615b31910943ed0` — exited 0 (`CHECK_KM_01_OFF_RESTORES_BLENDER_NATIVE_OK`, `CHECK_KM_02_ON_FULL_SP_CONTROLS_ACTIVE_OK`, `CHECK_KM_03_TOGGLE_OFF_DEACTIVATES_ALL_SP_KEYMAPS_OK`, `ALL_SP_KEYMAP_TOGGLE_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_all_parity.py`: exited 0 (`ALL_PARITY_CHECKS_PASSED`).
  - `Tools/painter_parity/verify_top10_sp_features.py`: exited 0 (`ALL_TOP10_SP_FEATURES_VERIFIED`).
  - `Tools/painter_parity/verify_gui_ui.py`: exited 0 (`GUI_VERIFICATION_OK`, `GUI_SAFE_QUIT`).

## Painter auto-detect, version picker and fixed export folder — 2026-12-12

- Painter is found through Steam libraries, the Windows installed-apps registry and `Program Files\Adobe`; a stale saved path is ignored. Two or more installs open a version picker (Blender dialog; one button per version in the Unreal panel).
- Export folder defaults to `%USERPROFILE%\Documents\AtlasPainterBridge`, is editable in both Blender panels, and is shared with the Painter plugin through `%USERPROFILE%\.atlas_painter_bridge.json`. Re-export overwrites the same files.
- `Tools/painter_parity/verify_painter_detect.py` (Blender 5.2.5 headless) passed; with `--launch`, Steam Painter 12.2.1 started and its log shows the exported `Cube.fbx` loaded.
- Not verified: Unreal C++ compile (C: is 71% used, above the build threshold), the Blender dialog/panels in a GUI, and the Painter -> Blender round trip (live link port was not listening).
- Installed Blender/Painter copies are not updated by this session: the BBS hook rejected shell copies outside the workspace, so the user runs the copy command.

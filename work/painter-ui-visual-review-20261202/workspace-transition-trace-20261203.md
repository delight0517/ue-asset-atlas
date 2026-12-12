# Painter workspace transition trace — 2026-12-03

## Project card
- Project: `ue-asset-atlas`, Blender Substance Painter integration.
- Canonical source: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`, HEAD `dc95a41655c0dea41f311fb6ac5469efba09f302`.
- Source under diagnosis: `Integrations/Blender/substance_painter_mode.py`.
- Objective: keep Painter mode inside the current Blender window, verify its 3D/2D layout and reversible return, and preserve the original workspace and unsaved scene.
- Owned task: BBS `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`, session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`. Source, `Tools/painter_parity/`, `work/open-painter-fork/`, and `work/painter-ui-visual-review-20261202/` are reserved. No other project or physical desktop is in scope.
- QA target: fresh VDM-isolated Blender 5.2.5 only. The default scene is disposable and unsaved. VDM isolation proof showed `input_desktop_unchanged=true` and the Blender window absent from the input desktop.
- Acceptance: record each mode/workspace/timer stage; keep Blender responsive; verify one 3D view, one 2D view, one Painter dock, and exit back to Layout.

## Diagnosis and change
- Original mode entry scheduled the workspace layout rebuild, Open Painter dual-view mount, and Asset Shelf hiding at the same time. In an isolated run, mode entry returned `FINISHED` and Blender remained responsive, but after the three layout timers overlapped the VDM bridge disappeared and capture failed.
- Isolated probes showed Blender switches workspace after the operator returns. Running the layout builder, Open Painter mount, and shelf hiding sequentially preserved the bridge and produced the intended panes.
- Updated the add-on so Open Painter's single timer completes layout construction before mounting 3D/2D views, then hides the duplicate shelf. The native fallback uses a completion callback; workspace setup no longer starts a competing rebuild timer.
- Canonical source and Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable installs match SHA-256 `a27abfa6f94448c620c394d309c17b2bb4b47d2187f9d9a28501f5491befdf3f`. All installs used audited BBS binary apply.
- Blender 5.2.5 full acceptance passed `ALL_PARITY_CHECKS_PASSED`, including bakes, layer operations, 222 asset previews, 8 export presets/33 files, and brush/keymap checks. Source AST parsing passed.

## Isolated live verification
- Fresh Blender 5.2.5 PID 82100 loaded the new hash. Mode entry returned `FINISHED`; after the deferred switch, the same window reported workspace `Substance Painter`, mode `PAINT_TEXTURE`, and `substance_painter_mode=true`. The bridge stayed connected and responsive.
- A live 1600×900 capture showed the 3D view, 2D map editor, Painter Properties dock, texture-set panel, and asset previews in the same Blender window. Runtime area inventory was exactly one `VIEW_3D`, one `IMAGE_EDITOR`, and one `PROPERTIES` area; screen marker `atlas_open_painter_dual_view=true`.
- Exit returned `FINISHED`; after Blender's deferred workspace switch, state was `Layout` and mode false. The isolated session was stopped with private desktop/profile removed and host input unchanged.
- Separate disposable scene: added one Texture Set assigned to Cube. The Fine Wood native asset operator returned `FINISHED`, adding exactly one `FILL` layer. Its preview icon ID was 1188 and the expected Base Color, Roughness, and Normal images were present; screenshot showed the cube visibly textured. No scene was saved.
- VDM click actions were dispatched toward the visible asset tile, but no layer-count change followed; the UI input path did not prove literal click activation. The operator-backed one-click action is verified, while literal mouse-click parity remains unverified.
- Remaining: verify one physical UI tile click creates exactly one visible material layer and thumbnail; populate the 2D map and compare the same-state UI with Substance Painter's reference. Full parity remains open.


## Next isolated UI verification card — 2026-12-02
- Project/source: Atlas Blender Substance Painter parity, canonical root `C:\\Users\\delig\\Desktop\\app dev\\ue-asset-atlas`, branch `main`, baseline `dc95a41655c0dea41f311fb6ac5469efba09f302`.
- Objective: verify same-workspace Painter interactions against reference; specifically a literal material asset tile activation creates one layer with a visible thumbnail and updates the map preview.
- Owned scope: original BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd` paths only. Preserve unrelated WebView2 profile dirt and any source outside that exact reservation.
- QA target: fresh VDM private-desktop session for Blender 5.2.5; no physical desktop interaction. Prior isolated run ended cleanly; VDM reports manager ready and private desktop target available. Exact process/session identity will be checked before input.
- Dependencies: Open Painter and Ucupaint add-ons in isolated user profile; disposable scene only. No paid service, account operation, or real project save.
- Acceptance: enter same-window Painter workspace; verify texture set and tile visible; literal tile activation changes layer count by exactly one; new layer label and thumbnail visible; 2D selected map displays content; exit/cleanup private session. If input mapping or screenshot fails, report as unverified and keep source unchanged.


## 2026-12-02 same-window material panel check
- Revalidated the existing BBS task under its original owner/session; current reservation remains active, exact scope unchanged, pendingApply absent. A refresh using `op=resume` was correctly rejected because the task is already active; heartbeat extended the existing lease without takeover.
- Isolated Blender 5.2.5 session PID 87392 (`d3b29749-bad3-4bad-82c4-6a68bc6dc299`) ran in VDM private desktop; proof reported `input_desktop_unchanged=true` and `target_absent_from_input_desktop=true`. It was stopped with target/profile/desktop removed and `input_desktop_unchanged=true`.
- The same Blender window entered the `Substance Painter` workspace and showed 3D, 2D, Texture Set and Assets in the integrated dock. One Texture Set on a disposable Suzanne had a 512px texture size.
- Direct Painter asset operator test applied Fine Wood: exactly one new Fill layer (2 total), layer preview IDs were available (1203 and 1210), and 512x512 AO/BaseColor/Emission/Height/Metallic/Normal/Opacity/Roughness maps had data. Screenshot showed the wood material on the mesh and the corresponding 2D Base Color image. The selected material row displayed in the dock was still compact/truncated at this width.
- Literal tile click is still not proven. Three private-desktop mouse clicks, including the correctly transformed apparent tile center, reported dispatched but caused no observable UI/state change; F1/F2 input likewise did not change the reported area layout. Treat this as an input-route/UI acceptance limitation, not a confirmed product regression. No code or installed Blender copy changed in this check.
- Next: fix or independently validate VDM click coordinate/focus semantics; then repeat literal tile click and capture the Layers panel with the new thumbnail visible. Continue same-state comparison to the Painter reference. Full parity remains open.


## Asset Shelf and visible Layers layout direction — 2026-12-02
- The verified screenshot showed the Assets grid taking vertical space above Layers in the single Properties column, leaving the layer rows and thumbnails below the visible fold. Direct asset apply and generated preview IDs are confirmed, but this layout does not expose both browsing and the layer stack together in the default view.
- Next source slice: in Atlas Painter mode use the Open Painter 3D Asset Shelf as the material/brush browser and one-click application surface; keep the integrated Properties dock focused on Texture Set, Layers (with thumbnails), and Inspector. Hide only the duplicate 2D shelf. In standalone Open Painter retain its existing Assets panel behavior.
- Exact owned files: `work/open-painter-fork/ui/native.py` and `Integrations/Blender/substance_painter_mode.py` within the existing BBS reservation. QA only in a fresh disposable Blender 5.2.5 VDM private desktop; verify F1/F2/F3 layout, visible 3D shelf, single Properties layer stack, tile/apply operator effects via state, and clean exit. No user scene saves or live desktop input.


## Asset Shelf plus visible layer-stack slice — 2026-12-02
- Updated Open Painter Atlas-mode Properties layout to show Texture Set, Layers and Inspector while omitting the duplicate Properties Assets grid. The 3D Asset Shelf is now the single rich-preview asset browser when the integrated dock exists; the 2D duplicate shelf stays hidden. Without that dock the existing Painter sidebar remains the fallback.
- Updated the Atlas integration shelf callback and acceptance expectations. Open Painter `ui/native.py` canonical and Blender 5.2 Roaming + 5.2.5 Portable copies match SHA-256 `41e15b373f2f386730c62decb12c0592b2b054b1d263611713507dd933066fa0`. Atlas add-on canonical and Blender 5.0 Roaming + 5.2 Roaming + 5.2.5 Portable copies match `b3dc96847d83510f850714a8b8cec191c31e55b143d809a526b59388ce710b77`; installed via audited BBS binary applies.
- Focused native-view parity verifier passed `OPEN_PAINTER_NATIVE_VIEW_PARITY_OK`. Full Blender 5.2.5 installed acceptance passed `ALL_PARITY_CHECKS_PASSED`, including maps, bakes, layers, 222 asset previews and 8 export presets/33 files.
- Fresh isolated Blender 5.2.5 PID 69600 loaded the new native UI hash and mode entry completed in the same window. Runtime area state: 3D Asset Shelf visible, 2D shelf hidden; screenshot showed material previews at bottom, Texture Set and Layers dock at right, Fine Wood thumbnail in the stack, and 512x512 Base Color wood in the 2D editor. Fine Wood operator action added one Fill layer, generated thumbnail IDs 1154/1159, and populated eight PBR maps. Session ended cleanly with target/profile/private desktop removed and input desktop unchanged.
- Literal mouse tile click remains unverified: VDM input again reported performed but the Blender layer count did not change. This does not prove the product click handler fails; it leaves the pointer path unaccepted. Overall Painter visual/interaction parity remains incomplete.
- Next: independently resolve private-desktop click coordinate/focus behavior and repeat one-click shelf activation while checking exactly one new layer, visible thumbnail, and matching 2D output. Continue same-state named-region comparison with Painter. No user scene was saved.


## VDM coordinate correction before literal tile click — 2026-12-02
- Read-only inspection of the isolated VDM input worker explains the prior no-op clicks: `click` defaults to `coord_space='window'` (outer window origin), but the attempted points were converted from the Blender client screenshot, omitting the title-bar offset. The capture reports 1600x900 while the isolated GHOST window bounds are DPI-scaled; the client content must use `coord_space='client'` and convert by the client/render scale. Prior `performed=true` receipts only showed dispatch, not that the asset tile was hit.
- Blender 5.2 Asset Shelf official API notes `bl_activate_operator` runs when an asset is activated; Blender's Asset Shelf is designed for click activation. Open Painter registers this operator and the single-click Fill layer workflow. The next test uses one explicit `coord_space='client'` click at the observed asset tile and verifies layer count/thumbnail/map afterward.
- Source evidence: VDM `core/lab_input_worker.py` `_to_screen_point` and `click` branches; Blender 5.2 AssetShelf API (`https://docs.blender.org/api/5.2/bpy.types.AssetShelf.html`) and Blender Developer Asset Shelf docs (`https://developer.blender.org/docs/features/asset_system/user_interface/asset_shelf/`).


## 2026-12-02 Asset Shelf activation ID correction
- Found both Open Painter AssetShelf classes pointed `bl_activate_operator` at the internal Python class name `OPEN_PAINTER_OT_native_asset`; Blender's documented API expects the operator ID `open_painter.native_asset`. Updated both 3D and 2D shelves and added a source-AST regression assertion.
- Source `work/open-painter-fork/ui/native.py` SHA-256: `f890fad74e9e3d8d45bf079499f41d3c932e12f16278ffe3f954c89a88e36bb7`. BBS-audited installs at Blender 5.2 Roaming and Blender 5.2.5 Portable match this hash. Fresh isolated Blender 5.2.5 loaded the corrected activation ID.
- Focused Blender 5.2.5 parity verifier passed `OPEN_PAINTER_NATIVE_VIEW_PARITY_OK`. In a disposable scene, the Fine Wood asset operator returned `FINISHED` and increased the active texture set from one to two layers, adding a Fine Wood Fill layer with its asset key; the same-window Painter workspace and shelf were visible. No scene was saved.
- Literal shelf clicks and a header Apply click still did not change the layer count through this VDM input route, even after correcting window/client coordinates. Treat the mouse-path result as unaccepted automation evidence, not proof the normal user click handler fails. The explicit operator application is verified; direct GUI click parity remains open.
- Both isolated Blender sessions were stopped cleanly; private desktop/profile were removed and host input remained unchanged.

## 2026-12-03 in-app guide integration
- Moved the nine-step Korean beginner guide into a collapsed panel at the top of the integrated Painter Properties dock. Updated its material steps for the current Asset Shelf/Apply surface, added S+mouse stencil controls, and clarified that PSD sync returns a flattened composite rather than editable Photoshop layers.
- Canonical and Blender 5.2 Roaming + 5.2.5 Portable Open Painter module hash: `dc3541a1f5b2bb144ba1538cc9d8376f4df4ef4c511c7f3f6e8b003e0fd3dfaa`.
- Focused verifier passed `OPEN_PAINTER_NATIVE_VIEW_PARITY_OK`; full 5.2.5 acceptance passed `ALL_PARITY_CHECKS_PASSED`.
- Isolated Blender 5.2.5 screenshot showed the guide heading in the same right-hand Painter dock above Texture Set and Layers; the 3D and 2D editors and material shelf remained in the same Blender window. Actual expansion via the VDM mouse path was not verified, so guide-body interaction remains open. The session was stopped and the private desktop/profile removed; host input stayed unchanged.

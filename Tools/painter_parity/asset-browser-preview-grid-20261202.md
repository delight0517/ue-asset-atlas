# Execution card — Painter Asset Browser preview visibility — 2026-12-02

- Project: `ue-asset-atlas`; canonical root `C:\Users\delig\Desktop\app dev\ue-asset-atlas`; branch `main`; baseline HEAD `dc95a41655c0dea41f311fb6ac5469efba09f302`.
- Owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`.
- Focus: the mounted Painter workspace's Asset Browser was consuming its full 260 px column with the category/tool region; the grid had only 2 px of usable width. In an isolated Blender 5.2.5 session, setting File Browser ASSETS `show_region_toolbar=False` and `show_region_tool_props=False` restored the grid and visible asset previews.
- Exact owned paths for this slice: `Integrations/Blender/substance_painter_mode.py`, this card, and the three already-authorized installed add-on copies for Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable. Preserve every other dirty path.
- Source preimage SHA-256: `f297f2c4342df7f16951bf769b458d4126c6a10552c41e1d51c43952f9f164e4`.
- Intended change: apply those Asset Browser visibility settings whenever the Substance Painter workspace is entered or rebuilt, including an already-complete saved layout.
- Acceptance: verify in isolated Blender 5.2.5 that after entering Painter mode the File Browser main WINDOW region has usable width and material/asset preview thumbnails are visible; existing 3D/2D panes and installed source hash remain correct. Do not use the physical desktop. Full screenshot parity remains open.
- Existing captured state: `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/painter-mode-current-state-20261202.png`; texture-set state `.../painter-mode-current-state-with-texture-set-20261202.png`.

## Verified result — 2026-12-02

- Added _show_substance_asset_previews(screen) to the canonical Painter-mode source. It hides redundant File Browser category/tool regions only for Asset Browser panes, restoring the asset grid. It runs on completed layouts, after creating the Asset Browser, at the end of layout rebuilding, and when re-entering an existing Painter workspace.
- Audited BBS binary applies synchronized Blender 5.0 Roaming, 5.2 Roaming, and 5.2.5 Portable to canonical SHA-256 6205d66034a8196c59f71c91cc13bd36260a6b949c7681af6dd2e62936595755.
- Fresh isolated Blender 5.2.5 LTS session 1ceb8111-21a8-4ae8-a3a3-05e310873bbf: entered Painter mode; queried Asset Browser geometry and found area width 260, main WINDOW region width 260, TOOLS region width 1, show_region_toolbar=False, and show_region_tool_props=False. Visible asset thumbnails include Comb, Grow/Shrink, Pinch, and Puff.
- In that same installed runtime, paint.substance_auto_uv_unwrap returned FINISHED through Zeeks; the active Cube, selection, and TEXTURE_PAINT mode were preserved and UVMap_Lightmap was created alongside UVMap.
- Screenshot: work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/asset-grid-auto-open-after-mode-entry-20261202.png. VDM stop receipt confirms private desktop/profile removed, target stopped, and input desktop unchanged. No user project was saved.
- Remaining visual differences include the open right-side Painter panel reducing the 3D canvas width and the empty test texture set; full reference parity and Photoshop GUI save remain open.

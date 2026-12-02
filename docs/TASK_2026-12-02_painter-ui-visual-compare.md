# Task card — Painter UI visual comparison loop

- Project: `ue-asset-atlas`, Blender Painter-like mode. Canonical root: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`.
- Objective: compare the seven Painter reference screenshots with controlled Atlas/Blender captures; make layout and control differences visible by region so each iteration can target the largest mismatch.
- Owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`.
- References: read-only images in `G:\My Drive\섭페 스샷\`. Current candidate: existing `work/open-painter-acceptance-latest/ui_painting_3d2d.png`. Generated report: `work/painter-ui-visual-review-20261202/painting-workspace-reference-174443/`.
- Owned source paths: `Tools/painter_parity/compare_painter_ui.py`, `Tools/painter_parity/compare_painter_regions.py`, `Tools/painter_parity/README_visual_comparison.md`, this card. No reference image or prior capture was modified.
- Acceptance: create overlay, heatmap, mismatch mask, grid, machine-readable report, and region metrics; exclude letterbox padding from scores.
- Current candidate 2500×1411 compared against two references. The most comparable dual-view reference (174525, 3823×2038) scores 38.47% pixels within threshold 24/255 after aspect-preserving fit; the single-view workspace reference (174443, 3817×2079) scores 48.60%. These captures differ in UI state, resolution, and visible content, so both numbers are diagnostic only, not parity scores. The dual-view comparison flags grid row 3, columns 3–4; the overlay shows pane proportions, duplicated side panels, and asset shelf placement as the next layout issues.
- Dependency: Pillow (already available in the current Python). No cloud upload or paid service. Playwright screenshot assertions are useful for browser pages but not a native Blender UI driver; the local Pillow tool works with ordinary screenshots.
- Next: produce a same-state Blender capture on a verified isolated route; if unavailable, do not automate the user's physical desktop. Compare reference crops against matching panels, fix the largest repeated differences, and rerun.
- Limit: no screenshot score proves semantic or functional equivalence. A 99% target requires controlled, matching captures and human/AI review of overlays; it is not promised by one pixel metric.




## Named-region comparison slice — 2026-12-02

- Added `compare_painter_regions.py`: independently normalized named crops, per-region overlays and difference maps, pixel agreement, Gaussian-window SSIM approximation, priority order, and explicit visual-review checks in an AI-readable brief. Uses Pillow and NumPy locally; screenshots are not uploaded.
- Added `work/painter-ui-visual-review-20261202/dual-view-regions-174525.json` and its generated report under `work/painter-ui-visual-review-20261202/dual-view-named-regions/` for 3D view, 2D texture, Asset Shelf, and texture-set/layer dock.
- The existing captures are different states (candidate: Suzanne and duplicated Blender panels; reference: painted character and Substance layout), so all four regions are explicitly marked not same-state. Diagnostic agreements at threshold 24 are 14.58% for 3D, 41.09% for 2D, 43.75% for Asset Shelf, and 61.16% for the right dock. These are not parity scores. The brief's checklists surface the concrete layout concerns for the next source pass.
- Verification: the report generated four region overlays and heatmaps plus JSON, CSV, and Markdown brief. Initial SSIM output exposed a precision defect; the Gaussian calculation was corrected and an identical-image check returned 0.9999999999997. The report now flags crop geometry that makes pixel metrics uninterpretable; the Asset Shelf crop has aspect similarity 0.03, so its pixel agreement is not meaningful. High-priority regions sort before low-priority ones.
- Next: capture Blender in the same project/content/layout state through a verified isolated route. If that remains unavailable, continue source-side layout comparison only; do not infer GUI behavior from unmatched screenshots.



## Verified Atlas Asset Browser layout slice — 2026-12-02

- The candidate comparison showed Blender's native horizontal Asset Shelf repeated under both painter views, while the Painter reference keeps an Asset Browser in a tall left dock. Open Painter's focus handler had unconditionally re-enabled the native shelf in every editor.
- Updated the task-local Open Painter source so Atlas Substance Painter mode hides those duplicate bottom shelves and uses the existing left File Browser in Assets mode. Standalone Open Painter keeps its native shelves, names, and 72 px previews.
- Installed source SHA-256 `6c436f2680e6ab872dc425cdd2af6f6bdf044e311e707571788d6f4f07eb4ea8` matches Blender 5.2 Roaming and Blender 5.2.5 Portable. No Blender process was running during installation, so these are installed files, not a currently loaded runtime.
- Blender 5.2.5 full headless acceptance passed `ALL_PARITY_CHECKS_PASSED`, including the new `CHECK_5C_CONTEXT_ASSET_SHELF_LAYOUT_OK`, 222 available asset previews, all existing bake/channel/shortcut checks, and eight export presets/33 outputs.
- During the first acceptance attempt, a truncated source write was detected by Blender's syntax error. The complete preimage was restored from the BBS rollback backup (verified SHA-256 `d86d393af2cb1cfbe805c526b26d6b924f9009dcd7e067fedcbe0950d4d4c99b`), the patch was reapplied to the full source, and both installed files were resynced and hash-checked before rerunning acceptance successfully.
- Isolated GUI status still has no active session and reports the private display driver missing. The visual effect of the layout change and interactive painting remain unverified; do not claim 99% parity.

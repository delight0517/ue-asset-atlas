# Task card — Painter UI visual comparison loop

- Project: `ue-asset-atlas`, Blender Painter-like mode. Canonical root: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`.
- Objective: compare the seven Painter reference screenshots with controlled Atlas/Blender captures; make layout and control differences visible by region so each iteration can target the largest mismatch.
- Owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`.
- References: read-only images in `G:\My Drive\섭페 스샷\`. Current candidate: existing `work/open-painter-acceptance-latest/ui_painting_3d2d.png`. Generated report: `work/painter-ui-visual-review-20261202/painting-workspace-reference-174443/`.
- Owned source paths: `Tools/painter_parity/compare_painter_ui.py`, `Tools/painter_parity/README_visual_comparison.md`, this card. No reference image or prior capture was modified.
- Acceptance: create overlay, heatmap, mismatch mask, grid, machine-readable report, and region metrics; exclude letterbox padding from scores.
- Current result: reference 3817×2079 vs candidate 2500×1411; 48.60% pixels within threshold 24/255 after aspect-preserving fit. The captures depict different UI states/layouts, so this is diagnostic only, not a parity score. Highest mismatch regions are grid row 3, columns 4–5; the overlay shows the central workspace split and repeated panels as the clearest next layout issue.
- Dependency: Pillow (already available in the current Python). No cloud upload or paid service. Playwright screenshot assertions are useful for browser pages but not a native Blender UI driver; the local Pillow tool works with ordinary screenshots.
- Next: produce a same-state Blender capture on a verified isolated route; if unavailable, do not automate the user's physical desktop. Compare reference crops against matching panels, fix the largest repeated differences, and rerun.
- Limit: no screenshot score proves semantic or functional equivalence. A 99% target requires controlled, matching captures and human/AI review of overlays; it is not promised by one pixel metric.

# Painter UI screenshot comparison

The comparator is for native Blender/Substance Painter captures; Playwright visual assertions are browser-oriented and do not drive Blender's native UI. This local tool uses Pillow and does not upload screenshots.

## Compare one reference and one Blender capture

```powershell
python Tools/painter_parity/compare_painter_ui.py `
  --reference "G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174443.png" `
  --candidate "work\open-painter-acceptance-latest\ui_painting_3d2d.png" `
  --out "work\painter-ui-visual-review-20261202\painting-workspace-reference-174443"
```

Outputs: a 50% overlay, a red difference heatmap, a mismatch mask, an 8×5 grid overlay, a JSON/CSV region report, and a short Markdown summary. Use the grid to map large differences back to screen regions. Change `--columns` and `--rows` for finer or broader regions. The default `contain` fit preserves aspect ratio and excludes letterbox areas from scores; use `--fit stretch` only when you intentionally want both screenshots scaled to the same frame.

## Capture discipline

For a useful comparison, use the same Blender version, display scale, window size, selected object, texture set, camera, visible panels, and active Painter tool as the reference. Compare detailed crops (brush controls, channel picker, bake settings) against the matching reference crop instead of scoring unrelated UI states together.

Pixel agreement is a diagnostic, not an equivalence claim. It is sensitive to viewport content, antialiasing, text rendering, scaling, and UI state. Use the overlay/heatmap and region scores to decide what to fix; then capture again. The intended path is repeated evidence-based refinement, not treating one score as proof of 99% parity.

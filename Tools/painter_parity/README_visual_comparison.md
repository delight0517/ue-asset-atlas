# Painter UI screenshot comparison

The comparator is for native Blender/Substance Painter captures; Playwright visual assertions are browser-oriented and do not drive Blender's native UI. This local tool uses Pillow and does not upload screenshots.

## Compare one reference and one Blender capture

    python Tools/painter_parity/compare_painter_ui.py --reference "G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174443.png" --candidate "work\open-painter-acceptance-latest\ui_painting_3d2d.png" --out "work\painter-ui-visual-review-20261202\painting-workspace-reference-174443"

Outputs: a 50% overlay, a red difference heatmap, a mismatch mask, an 8×5 grid overlay, a JSON/CSV region report, and a short Markdown summary. Use the grid to map large differences back to screen regions. Change --columns and --rows for finer or broader regions. The default contain fit preserves aspect ratio and excludes letterbox areas from scores; use --fit stretch only when you intentionally want both screenshots scaled to the same frame.

## Compare named UI regions for AI review

Use compare_painter_regions.py after defining normalized crop boxes for matching components. This avoids scoring the unrelated whole desktop as if it were one UI and makes the output actionable for a vision reviewer.

    {
      "regions": [
        {
          "id": "texture_set_panel",
          "label": "Texture set and channel controls",
          "reference": [0.78, 0.08, 0.99, 0.72],
          "candidate": [0.78, 0.08, 0.99, 0.72],
          "priority": 5,
          "same_state": false,
          "checks": [
            "The texture-set list is in the right dock",
            "The selected channel and map preview are visible",
            "The layer stack is below the texture-set list"
          ]
        }
      ]
    }

Each screenshot gets its own normalized box [left, top, right, bottom] from 0 to 1. Set the reference and candidate boxes independently when the panel is in a different place or size. same_state is an explicit human assessment; leave it false until object, tool, panels, and selection match. checks tells the vision reviewer what to inspect rather than asking for a vague similarity judgment. Priority is 1 (lowest) to 5 (highest).

    python Tools/painter_parity/compare_painter_regions.py --reference "G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174525.png" --candidate "work\open-painter-acceptance-latest\ui_painting_3d2d.png" --regions "work\painter-ui-visual-review-20261202\regions.json" --out "work\painter-ui-visual-review-20261202\named-regions"

The output includes per-region crops, overlays, difference maps, CSV/JSON metrics, and analysis_brief.md, which lists mismatches in priority order beside the visual checks. It uses Pillow and NumPy locally. The included SSIM value is a Gaussian-window approximation and is supporting evidence only.

## Capture discipline

For a useful comparison, use the same Blender version, display scale, window size, selected object, texture set, camera, visible panels, and active Painter tool as the reference. Compare detailed crops (brush controls, channel picker, bake settings) against the matching reference crop instead of scoring unrelated UI states together.

Pixel agreement and SSIM are diagnostics, not equivalence claims. The named-region report also checks crop shape and valid overlap; when geometry differs substantially, it flags pixel scores as uninterpretable and directs review to the crop geometry and overlay. Metrics remain sensitive to viewport content, antialiasing, text rendering, scaling, and UI state. Review the overlay, heatmap, and named checklist; then fix the most important concrete mismatch and capture again. A high score does not prove that controls behave the same or that the correct map is active. The 99% goal must be judged with controlled captures plus functional acceptance; no single metric certifies it.

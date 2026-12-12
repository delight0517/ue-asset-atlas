# Painter UI named-region review

- Reference: G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174525.png (3823x2038)
- Blender/Atlas: work\painter-ui-visual-review-20261202\actual-atlas-mode-capture\ui_painting_3d2d.png (1782x1078)
- Regions: 6; same-state regions explicitly marked: 0
- Read each score alongside its overlay and review checklist. Scores are not a parity percentage.
- Only regions explicitly confirmed as the same UI state are eligible for pixel/SSIM review; unconfirmed regions are diagnostic only.
- Reviewable same-state regions: 0/6.

## 3D model viewport (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.87; normalized area similarity: 0.91
- Diagnostic pixel agreement: 21.05%; diagnostic SSIM: 0.6169; mean error: 47.72/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0.139, 0.034, 0.5, 0.936]; candidate crop: [0.165, 0.033, 0.507, 0.9]
- Visual checks: The complete character is centered and unobstructed; Viewport shows the same selected model and material state; Painter controls do not cover the model
- Evidence: viewport_3d_overlay.png, viewport_3d_difference.png

## 2D texture canvas (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.81; normalized area similarity: 0.85
- Diagnostic pixel agreement: 35.96%; diagnostic SSIM: 0.6455; mean error: 67.41/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0.5, 0.034, 0.858, 0.936]; candidate crop: [0.507, 0.033, 0.822, 0.9]
- Visual checks: Texture/UV image fills the central 2D pane; The displayed map matches the selected channel; The 2D pane is not mostly covered by an embedded panel
- Evidence: texture_2d_overlay.png, texture_2d_difference.png

## Texture set, layers and paint properties dock (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.82; normalized area similarity: 0.88
- Diagnostic pixel agreement: 45.64%; diagnostic SSIM: 0.6261; mean error: 33.09/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0.858, 0.015, 1, 0.975]; candidate crop: [0.822, 0.033, 1, 0.9]
- Visual checks: Texture Set List is at the top; Layer stack is below the texture set; Paint properties are visible below or in a matching tab; One unified right dock replaces unrelated node editor panes
- Evidence: right_dock_overlay.png, right_dock_difference.png

## Left asset browser and brush controls (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.86; normalized area similarity: 0.93
- Diagnostic pixel agreement: 57.62%; diagnostic SSIM: 0.4864; mean error: 42.52/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0, 0.015, 0.139, 0.975]; candidate crop: [0, 0.033, 0.165, 0.9]
- Visual checks: One tall Assets panel occupies the left edge; Asset thumbnails and category tree are visible; Brush settings appear above the asset library
- Evidence: assets_browser_overlay.png, assets_browser_difference.png

## Bottom timeline footprint (priority 4)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.32; normalized area similarity: 0.55
- Diagnostic pixel agreement: 76.16%; diagnostic SSIM: 0.4047; mean error: 23.86/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0, 0.965, 1, 1]; candidate crop: [0, 0.9, 0.822, 0.978]
- Visual checks: Reference has no full-width animation timeline; Blender timeline is replaced, minimized or repurposed for Painter controls
- Evidence: bottom_timeline_overlay.png, bottom_timeline_difference.png

## Top brush and map controls (priority 3)
- State matched: not confirmed
- Pixel metrics interpretable: no; same state unconfirmed; aspect similarity: 0.83; normalized area similarity: 0.89
- Diagnostic pixel agreement: 63.58%; diagnostic SSIM: 0.4701; mean error: 28.53/255
- Metric note: State/content was not confirmed as matched; pixel and SSIM values are diagnostic only.
- Reference crop: [0.139, 0, 0.858, 0.034]; candidate crop: [0.165, 0, 0.822, 0.033]
- Visual checks: Brush size, flow and stroke opacity are across the top; 3D/2D map selectors are visible in the corresponding pane headers
- Evidence: top_brush_bar_overlay.png, top_brush_bar_difference.png

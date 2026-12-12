# Painter UI named-region review

- Reference: G:\My Drive\섭페 스샷\스크린샷 2026-11-30 174525.png (3823x2038)
- Blender/Atlas: work\open-painter-acceptance-latest\ui_painting_3d2d.png (2500x1411)
- Regions: 4; same-state regions explicitly marked: 0
- Read each score alongside its overlay and the review checklist. Scores are not a parity percentage.

## 3D viewport (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: yes; aspect similarity: 0.75; normalized area similarity: 0.71
- Pixel agreement: 14.58%; local SSIM approximation: 0.6305; mean error: 47.85/255
- Metric note: State/content still requires human review.
- Reference crop: [0.14, 0.04, 0.5, 0.97]; candidate crop: [0.41, 0.06, 0.68, 0.94]
- Visual checks: 3D canvas occupies the center-left workspace; Only one 3D view is visible in this layout; Subject framing and background resemble the reference
- Evidence: viewport_3d_overlay.png, viewport_3d_difference.png

## 2D texture view (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: yes; aspect similarity: 0.75; normalized area similarity: 0.71
- Pixel agreement: 41.09%; local SSIM approximation: 0.5033; mean error: 45.32/255
- Metric note: State/content still requires human review.
- Reference crop: [0.5, 0.04, 0.86, 0.97]; candidate crop: [0.0, 0.06, 0.27, 0.94]
- Visual checks: 2D texture canvas is adjacent to the 3D view; Canvas uses the selected material texture and useful zoom
- Evidence: viewport_2d_overlay.png, viewport_2d_difference.png

## Asset shelf (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: no; crop geometry differs; aspect similarity: 0.03; normalized area similarity: 0.85
- Pixel agreement: 43.75%; local SSIM approximation: 0.1171; mean error: 53.20/255
- Metric note: Crop shapes differ substantially; use the crop geometry and overlay, not pixel scores.
- Reference crop: [0.0, 0.02, 0.14, 0.98]; candidate crop: [0.0, 0.8, 0.82, 0.94]
- Visual checks: Reference shelf is a tall left dock; candidate shelf is a horizontal bottom strip; Asset thumbnails remain readable at comparable scale
- Evidence: asset_shelf_overlay.png, asset_shelf_difference.png

## Texture set and layers dock (priority 5)
- State matched: not confirmed
- Pixel metrics interpretable: yes; aspect similarity: 0.96; normalized area similarity: 0.95
- Pixel agreement: 61.16%; local SSIM approximation: 0.5371; mean error: 41.30/255
- Metric note: State/content still requires human review.
- Reference crop: [0.86, 0.02, 0.99, 0.76]; candidate crop: [0.68, 0.08, 0.82, 0.8]
- Visual checks: Texture set list and layer stack share the right-side dock; No unrelated default Properties editor displaces the Painter panels
- Evidence: texture_set_and_layers_overlay.png, texture_set_and_layers_difference.png

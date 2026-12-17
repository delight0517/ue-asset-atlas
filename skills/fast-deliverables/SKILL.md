---
name: fast-deliverables
description: Use for PSD/PDF/image deliverable work (graduation portfolios, page decks) to avoid slow full re-renders and image-token bloat. Tools - fast_render_psd, fast_contact_sheet, fast_images_to_pdf, fast_run_python (game-engine-mcp).
---
# Top 3 time/token sinks (from the Vanity PSD session) and the rule for each
1. **Full re-render loops** (17x assemble, ~21 build/render cycles, 60-130 s each): render only changed pages; `fast_render_psd` caches by file signature. Edit all known issues first, render once, verify once.
2. **Context bloat from viewing images** (48 image reads, ~27M cached tokens): never read pages one by one. Build one `fast_contact_sheet` (thumb_w 320) and view that; open a single full page only when zooming on a defect.
3. **Trial-and-error scripts + shell quoting errors** (36 scratch files, cmd pipe failures) and re-asking scope: restate scope up front (ALL files, ALL pages), then use `fast_run_python` instead of inline shell one-liners.
Final PDF: `fast_images_to_pdf`.

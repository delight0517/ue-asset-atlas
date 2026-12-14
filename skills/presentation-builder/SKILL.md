---
name: presentation-builder
description: Build 100% native editable 3D presentations and per-object Substance Painter (.spp) portfolio decks (PPTX + validated PDF) in Open-Source Light Studio format (Reveal.js White / Tailwind Slate) via Atlas AI Hub and game-engine-mcp.
---

# Atlas 3D Presentation Builder (Open-Source Light Studio PPTX + Validated PDF)

Use this skill whenever generating, editing, or automating 3D environment/asset portfolios or slide decks (`.pptx` and `.pdf`) in UE Asset Atlas.

## 1. Mandatory Visual Standard (Open-Source Light Studio Format)
All 3D presentation PPTX decks (`generate_pptx_from_json` and `generate_spp_portfolio_pptx`) **MUST** use the clean open-source **Reveal.js White / Tailwind Slate** light studio palette:
- **Slide Background**: `#FFFFFF`
- **Card / Header Surface**: `#F8FAFC` (Media well alt: `#F1F5F9`)
- **Card Hairline Border**: `#E2E8F0`
- **Primary Ink Text**: `#0F172A` (Secondary/Caption: `#475569`, Footer: `#64748B`)
- **Primary Accent**: `#2563EB` (Soft highlight: `#EFF6FF`)
- **FORBIDDEN**: Never use AI-style dark + amber/gold/neon defaults (`#12161C`, `#1B222B`, `#D4884E`, `#91DFCF`).

## 2. Per-Object `.spp` 16:9 Portfolio Breakdown Layout (`--action spp-portfolio`)
Each `.spp` asset slide (`13.333" × 7.5"`, 100% native editable `python-pptx`) uses this fixed two-column layout:
- **Left Column** (3D Render, In-App Painter & Topology):
  - Top (Large Hero): `01_beauty_shot.png` (Studio PBR Render)
  - Bottom-Left: `05_painter_inapp.png` (Real Substance 3D Painter in-app window captured automatically via `127.0.0.1:29876` Live Link + DPI-aware Win32 `PrintWindow` — never ask the user to capture manually)
  - Bottom-Right: `02_wireframe_shot.png` (Quad Wireframe Topology)
- **Right Column** (2D UV Unwrap & Multi-PBR Texture Maps):
  - Top-Right Left: `03_uv_layout.png` (2D 0–1 UV Layout)
  - Top-Right Right: Native editable **Asset & Layer Spec** card (Mesh objects, Verts/Faces/Tris, Texture Sets, Painter Layers)
  - Bottom-Right: **PBR Texture Maps** grid from `textures/` (`BaseColor`, `Normal`, `Roughness`, `Metallic`, `AO`, `Height`, `Emissive`, `Opacity`, automatically grouped across single or multi-Texture Sets)
- **Speaker Notes**: Structured provenance summary per slide (`.spp` path, polycounts, objects, texture sets, layers, texture filenames) for `python -m markitdown`.

## 3. Strict Provenance Rules for 4-Page Scene Decks (`presentation_validator.py`)
1. **Page 2 (Wireframe & UV Unwrap)** MUST show real **2D UV Layout sheets** (`03_uv_layout.png` + `spp_metadata.json` / `spp_uv_manifest.json`) grouped by `.spp` file (`source_kind: "spp_2d_uv"`). Never substitute `wireframe_top.png` or Blender 3D wireframes/UV-checkers.
2. **Page 4 (Final Scene & Lighting)** MUST show real **Unreal Engine 5 in-engine lit screenshots** (`ue5_capture_manifest.json` + `ue5_lit_1..4.png`, `lit_source: "unreal_engine_5"`, captured via GUI `UnrealEditor.exe`, never `UnrealEditor-Cmd.exe` or Blender EEVEE).
3. **Automated Validation Gate (`presentation_validator.py`)**: `blend2pdf`, `build_pdf.py`, and `presentation_hub.py` fail loudly on any substitution.

## 4. Primary CLI & Tool Entry Points
- **Per-Object Substance Painter Portfolio PPTX (with optional auto in-app capture)**:
  ```powershell
  python "C:\Users\delig\Desktop\app dev\ue-asset-atlas\Tools\presentation_hub.py" --action spp-portfolio --shots-dir "C:\Users\delig\Desktop\Portfolio_Shots" --spp-dir "C:\Users\delig\Desktop" --out "C:\Users\delig\Documents\Codex\Substance_Painter_Portfolio\Substance_Painter_Portfolio.pptx" --capture-inapp
  ```
- **4-Page Scene Presentation PPTX from `presentation.json`**:
  ```powershell
  python "C:\Users\delig\Desktop\app dev\ue-asset-atlas\Tools\presentation_hub.py" --action pptx-only --json "C:\...\presentation.json" --out "C:\...\output\Deck.pptx"
  ```
- **`game-engine-mcp` Tools**: `presentation_status()`, `presentation_build(preset="spp_portfolio", ...)` or `presentation_build(preset="library_escape", ...)`.
- **Visual & Native-Text Verification**:
  - Render via LibreOffice (`soffice --headless --convert-to pdf`) + PyMuPDF PNGs and inspect every slide image.
  - Extract editable text via `python -m markitdown deck.pptx`.

## 5. Guardrails
- Keep `.pptx` files **100% native and editable**: never rasterize PDFs or entire slides into flat images inside PowerPoint; always use native text boxes, vector cards/borders, aspect-fit embedded images, and speaker notes.
- Always run `python -m unittest discover -s "C:\Users\delig\Desktop\app dev\ue-asset-atlas\Tools" -p "test_presentation_hub.py" -v` after modifying `presentation_hub.py`.

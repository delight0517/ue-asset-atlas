# Blender Painter integration

UE Asset Atlas includes a Blender add-on that brings a Painter-style texturing workflow into Blender. The implementation builds on the open-source Open Painter extension and keeps the editing workspace inside Blender.

## Included workflow

- A combined 3D viewport and 2D UV texture view, with one-view and split-view layouts.
- Texture-set layers, paint and fill layers, masks, brush controls, channel viewing, and material browsing.
- Dragging a material from the 3D Asset Shelf onto a mesh under the pointer in Object Mode. The target does not need to be selected; Atlas resolves the visible mesh at the drop point and creates or reuses its texture set before adding a Fill layer.
- Bake controls and previews for supported maps, plus Blender-native baking and export tools.
- Optional Photoshop round-trip through the Atlas PSD Texture Bridge add-on. It monitors a flattened PSD and updates the linked Blender image after an external save; the conflict setting controls what happens when Blender also has unsaved image edits.

## Install

1. Use Blender 5.2 or newer and install Open Painter 0.15.1 from its upstream release.
2. Install `Integrations/Blender/substance_painter_mode.py` as a Blender add-on and enable it.
3. To use PSD round-trip, install and enable `Integrations/Blender/atlas_psd_texture_bridge.py` separately.
4. The files in `work/open-painter-fork/` are a source overlay for the upstream extension. Apply the matching files to the installed extension package after backing it up. Keep all Open Painter-derived files under GPL-3.0-or-later.

The Atlas add-on and the Open Painter extension are separate components. Open Painter is not bundled as a complete extension here. The optional `auto_uv_texture_preview.py` add-on helps inspect texture channels and UV selection; it does not replace UV unwrapping.

## Verification

With Open Painter and the Atlas add-on enabled, run Blender in background mode with `Tools/painter_parity/verify_all_parity.py`. The suite checks layer operations, supported bake maps, export presets, material previews, and unselected-mesh material drop targeting. The PSD bridge has a separate round-trip verifier at `Tools/painter_parity/verify_atlas_psd_bridge.py`.

The current Blender 5.2.5 headless suite passed `ALL_PARITY_CHECKS_PASSED`. This verifies the target-resolution and layer-creation code path; it does not replace an interactive pointer-drag check. The integration does not claim 100% Substance Painter parity. Exact GUI gestures, some Adobe-only asset features, and cross-version behavior remain version-dependent.

## Licensing

The repository's root MIT license applies to Atlas-authored files except where a file or component says otherwise. Open Painter-derived code and Atlas integration portions adapted from GPL software are GPL-3.0-or-later; see `Integrations/Blender/licenses/GPL-3.0-or-later.txt` and `docs/BLENDER_PAINTER_THIRD_PARTY_NOTICES.md`.
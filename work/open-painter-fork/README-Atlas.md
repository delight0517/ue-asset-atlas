# Open Painter source overlay for UE Asset Atlas

This directory contains the Atlas-authored patch overlay for Open Painter 0.15.1, an extension for Blender 5.2 and newer. Open Painter is distributed under GPL-3.0-or-later; the complete license text is included as `LICENSE`.

The files here are adapted from the upstream project: <https://github.com/caspianmoon/open_painter>. Keep this overlay under GPL-3.0-or-later. It contains only the modules changed by Atlas; install the upstream extension first, then copy the matching overlay files into that extension package while preserving the remaining upstream files.

Atlas adds or adjusts Blender-native bake maps, texture-set management, asset previews, viewport controls, and Painter-style layer tools. See [`docs/BLENDER_PAINTER_MODE.md`](../../docs/BLENDER_PAINTER_MODE.md) for setup and verified limits.
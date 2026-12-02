# Atlas Open Painter adapter source

This task-local source overlay targets the user's installed Open Painter 0.15.1 extension (GPL-3.0-or-later). Upstream project: https://github.com/caspianmoon/open_painter (the package manifest and installed source are the authoritative license evidence for this working copy).

Atlas adds Height, Bent Normal, and Opacity to Open Painter's bake-map enum and queue. The actual map generation is provided by Atlas's existing Blender add-on callback so upstream mesh-map logic remains intact.

Map limits are explicit in the UI:
- Height reads the active material's Bump Height input or the assigned target's Multires displacement; it is not Painter's projected high-poly geometric Height algorithm.
- Bent Normal is an Atlas UV-neighbor visibility approximation built from target Position and World Normal maps, not Painter's ray-sampled bent-normal bake.
- Opacity reads the active Principled BSDF Alpha input.
- The adapter currently requires one assigned low-poly mesh and at most one selected high-poly source in each Open Painter texture set.

This overlay contains only changed upstream modules. The complete GPL source and license files remain in the installed Open Painter package. Atlas-specific code remains in Integrations/Blender/substance_painter_mode.py.

# Blender navigation profiles

UE Asset Atlas bundles an optional Blender add-on at `Tools/Blender/ue_asset_navigation_profiles`. It uses Blender's public add-on and keymap APIs and is licensed under MIT. The two profiles start disabled and can be enabled independently from the add-on preferences.

## Install

Run from the UE Asset Atlas repository:

```powershell
.\Tools\Blender\install_blender_profiles.ps1 -BlenderVersion 5.0
```

In Blender, open **Edit > Preferences > Add-ons**, enable **UE Asset Atlas Navigation Profiles**, then open its preferences and enable the profiles you want. Restarting Blender is not required after enabling the add-on. The add-on preferences are saved by Blender when preferences are saved.

## Gestures

| Blender mode | Gesture | Action |
| --- | --- | --- |
| Texture Paint, 3D View | Alt + left-drag | Orbit |
| Texture Paint, 3D View | Alt + middle-drag | Pan |
| Texture Paint, 3D View | Alt + right-drag | Zoom |
| Sculpt, 3D View | Alt + right-drag | Pan |

Texture Paint controls follow Adobe Substance 3D Painter's published viewport gestures. Sculpt panning follows Maxon's ZBrush Right-Click Navigation gesture. Each mapping is gated by Blender mode; Sculpt's mapping does not take effect in Texture Paint, and vice versa. Turning either preference off removes only this add-on's keymaps. Disabling the add-on removes all of its keymaps.

For a Wacom tablet, leave the pen tip mapped to left-click for painting. Map a pen side button or ExpressKey to right-click and use Alt while dragging for ZBrush panning. Painter's three navigation gestures require Alt plus left, middle, or right mouse input; use the Wacom buttons/ExpressKeys or a keyboard modifier to provide those inputs. This add-on does not change Wacom driver settings, tablet pressure, or the behavior of other applications.

## Scope

These profiles cover navigation gestures in Blender's 3D View. They do not replace Blender's paint/sculpt tools, reproduce Painter's layer/material workflow, modify brush size/strength shortcuts, or alter navigation in Blender's 2D Image Editor. Camera pivot, zoom feel, and other app-specific behavior can still differ, so this is input gesture compatibility rather than a complete application clone.

## References

- [Adobe Substance 3D Painter — Viewport navigation](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/viewport/viewport)
- [Maxon ZBrush — Navigation](https://help.maxon.net/zbr/en-us/Content/html/user-guide/customizing-zbrush/navigation/navigation.html)
- [Blender 5.0 Add-on Tutorial](https://docs.blender.org/manual/en/5.0/advanced/scripting/addon_tutorial.html)


## UvSquares source included with UE Asset Atlas

The exact `p2or/UvSquares` `blender-28` branch snapshot is stored at `Tools/Blender/vendor/UvSquares_blender-28` (commit `e31ae8e14cb84da66ee2b8b1d4fc5ac6ca899b1a`). This is a legacy Blender 2.80 branch; it has been downloaded for review and is not installed or enabled in Blender 5.0. The upstream README documents Alt+E for grid/align, Alt+V for rip, and Shift+Alt+V for join.

The source is kept unmodified under its upstream license. There is a license mismatch in the branch snapshot: source headers say GPL-3.0-or-later, while its included `LICENSE` file is GPL version 2. Treat redistribution/licensing as unresolved before publishing or modifying the upstream source. See `Tools/Blender/vendor/UvSquares_blender-28/SOURCE.md` for provenance.

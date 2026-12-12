# Atlas Auto UV: texture-guided unwrap

## What it does

Atlas Auto UV is a small Blender add-on with no external Python dependencies. It uses Blender's built-in UV operators, keeps the mesh's previous UV maps, loads the color texture selected by the user, and can connect that image to a copied version of the active material. Atlas sets the supplied image in Blender's built-in UV Editing workspace and in the active Image Editor, if one is open. It does not switch or rearrange the user's current workspace.

Unwrap calculations account for non-uniform object scale using a temporary mesh copy. The original object transform and vertex coordinates are restored unchanged. The UV layout stays in the 0–1 image tile. Image width/height and the requested pixel margin are accounted for during packing. Existing edge seams are respected by Angle Based/Conformal unwrap modes. With Auto, Atlas uses Angle Based when the mesh has edge seams and Smart UV Project otherwise.

## Install and open

The add-on source is `Integrations/Blender/atlas_auto_uv.py`. It is installed for Blender 5.3 at the user's legacy add-on directory as `atlas_auto_uv.py`. Enable **Atlas Auto UV (Texture Guided)** in Blender Preferences if it is not already enabled, then open a 3D Viewport and choose the **Atlas** sidebar tab (press `N` if hidden).

The Atlas Game Engine MCP bridge also exposes `blender_auto_uv_from_image`. With the Blender bridge running, an agent can select the object/image/options and ask Atlas to run the same operation directly.

## Use in Blender

1. Select one mesh and switch to Object Mode.
2. In **Atlas > Atlas Auto UV**, choose the supplied base-color image.
3. Keep **Auto** for a general pass. It chooses Smart UV when there are no seams and uses authored seams when they exist.
4. Set the island margin in pixels. The default is 8 px.
5. Click **Unwrap for This Texture**.
6. Inspect the new `AtlasUV` map in UV Editing. The old UV map remains available. The active material is copied before the image is connected, so the original material datablock remains recoverable.

You can choose Smart, Angle Based, or Conformal directly. Smart UV is a robust starting point for many props and hard-surface meshes. For characters and other organic meshes, manually placed seams followed by Angle Based unwrap often produce cleaner, more editable islands than a fully automatic cut.

## Atlas MCP request

After selecting the Blender object and confirming the image path is readable on the Blender computer, call:

```text
blender_auto_uv_from_image(
  object_name="Hero_Body",
  image_path="C:/Project/Textures/hero_basecolor.png",
  method="AUTO",
  angle_limit_degrees=66,
  margin_pixels=8,
  assign_material=true
)
```

The result reports the object, new UV-map name, chosen method, source image size, margin, and material. Missing images, unsupported methods, invalid margins, and non-mesh targets fail before claiming success.

## Safety and quality boundaries

- The operation adds a new UV map and preserves prior UV layers. It does not delete mesh geometry or paint new texture pixels.
- When material assignment is enabled, Atlas copies the active material before replacing its Base Color image connection. Only that active material slot receives the supplied image.
- The built-in UV Editing workspace receives the supplied image as its UV background without switching or rearranging the user's active workspace.
- Smart UV Project automatically cuts at face-angle boundaries. It cannot infer where an artist wants hidden seams, face-specific texture placement, or a manually authored atlas. Review the result before export.
- The UV is aspect-corrected and packed to the 0–1 tile. Texture semantics (for example, placing a logo precisely on a chest) still need a designed atlas or manual UV edits.
- No paid add-on or third-party Python package is required; Blender's own operators supply the unwrap and island packing.

## Verification

`python Tools/game_engine_mcp/test_auto_uv.py -v` exercises the MCP input validation and runs the add-on inside Blender 5.3 with a generated non-square texture and cube. It checks UV-map preservation, aspect-aware packing bounds, material-image connection, fail-closed missing-image behavior, and the bridge command path.

A test pass confirms the synthetic Blender workflow. It does not prove a user's particular mesh has ideal art-directed seams; inspect the UV Editor and material preview before publishing.

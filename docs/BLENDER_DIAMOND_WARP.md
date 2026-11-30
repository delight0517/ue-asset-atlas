# Blender Diamond Warp

## What it does
In Edit Mode, applies one uniform affine transform to all selected vertices. Selection may be made with vertex, edge, or face select. All connected selected geometry moves together, so the surface remains connected.

- **X Compression** scales local X around the median of the selection.
- **X Skew from Y** offsets X according to each vertex's Y position.
- **Y Skew from X** offsets Y according to each vertex's X position.
- Z is unchanged.

The default compression and skew create a diamond-like skewed silhouette from suitable planar selections. The result depends on the original geometry and viewing angle; this is a mesh deformation, not a non-destructive modifier.

## Use
1. Install the add-on with `Tools/Blender/install_diamond_face_transform.ps1` or install the folder `Tools/Blender/diamond_face_transform`.
2. In Blender Preferences, enable **UE Asset Atlas Diamond Warp**.
3. In the 3D View, enter Edit Mode and select the vertices/edges/faces to transform.
4. Open the **Asset Atlas** sidebar tab and choose **Diamond Warp Selected Geometry**.
5. Press F9 to adjust X Compression, X Skew from Y, and Y Skew from X. Undo restores the prior mesh.

Blender also has a native Shear transform for interactive screen-oriented skewing. This add-on provides a repeatable numeric global transform with an X-compression control.

bl_info = {
    "name": "Clean Stray & Collinear Vertices",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Ctrl+Alt+Shift+D",
    "description": "One-click dissolve for useless collinear vertices on edges and loose/isolated vertices",
    "category": "Mesh",
}

import math
import bpy
import bmesh
from bpy.props import BoolProperty, FloatProperty

addon_keymaps = []


def _is_collinear_two_edge_vert(v, cos_threshold: float, preserve_seams: bool) -> bool:
    if len(v.link_edges) != 2:
        return False
    e0, e1 = v.link_edges[0], v.link_edges[1]
    if preserve_seams and (e0.seam != e1.seam or e0.smooth != e1.smooth):
        return False

    o0 = e0.other_vert(v)
    o1 = e1.other_vert(v)
    d0 = o0.co - v.co
    d1 = o1.co - v.co
    if d0.length_squared < 1e-12 or d1.length_squared < 1e-12:
        return True

    d0.normalize()
    d1.normalize()
    # Straight line means vectors point in opposite directions: dot(d0, d1) ~ -1.0
    return d0.dot(d1) <= -cos_threshold


class MESH_OT_dissolve_stray_vertices(bpy.types.Operator):
    """Dissolve all useless collinear vertices along edges and remove loose/isolated vertices"""

    bl_idname = "mesh.dissolve_stray_vertices"
    bl_label = "Clean Stray Vertices"
    bl_options = {"REGISTER", "UNDO"}

    angle_deg: FloatProperty(
        name="Max Angle (deg)",
        default=5.0,
        min=0.1,
        max=45.0,
        description="Maximum bend angle from a straight edge to dissolve a 2-edge vertex",
    )
    remove_loose: BoolProperty(
        name="Remove Loose / Hanging Verts",
        default=True,
        description="Also remove isolated 0-edge or 1-edge wire vertices",
    )
    preserve_seams: BoolProperty(
        name="Preserve Seam Transitions",
        default=True,
        description="Keep vertices where UV seam or smooth/sharp state changes",
    )
    selected_only: BoolProperty(
        name="Selected Only (Edit Mode)",
        default=False,
        description="Only clean currently selected vertices when in Edit Mode",
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        was_edit = obj.mode == "EDIT"
        cos_thresh = math.cos(math.radians(self.angle_deg))

        if was_edit:
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)

        bm.verts.ensure_lookup_table()
        candidates = [v for v in bm.verts if (not self.selected_only or not was_edit or v.select)]

        to_dissolve = []
        to_delete_loose = []

        for v in candidates:
            edge_cnt = len(v.link_edges)
            if edge_cnt == 0 or (edge_cnt == 1 and len(v.link_faces) == 0):
                if self.remove_loose:
                    to_delete_loose.append(v)
            elif _is_collinear_two_edge_vert(v, cos_thresh, self.preserve_seams):
                to_dissolve.append(v)

        dissolved_cnt = len(to_dissolve)
        loose_cnt = len(to_delete_loose)

        if to_dissolve:
            bmesh.ops.dissolve_verts(bm, verts=to_dissolve, use_face_split=False, use_boundary_tear=False)
        if to_delete_loose:
            # Filter still-valid verts after dissolve
            valid_loose = [v for v in to_delete_loose if v.is_valid]
            if valid_loose:
                bmesh.ops.delete(bm, geom=valid_loose, context="VERTS")

        if was_edit:
            bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        else:
            bm.to_mesh(obj.data)
            bm.free()
            obj.data.update()

        self.report({"INFO"}, f"Cleaned {dissolved_cnt} inline + {loose_cnt} loose vertices.")
        return {"FINISHED"}


class VIEW3D_PT_clean_stray_vertices(bpy.types.Panel):
    bl_label = "Clean Stray Vertices"
    bl_idname = "VIEW3D_PT_clean_stray_vertices"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    def draw(self, context):
        layout = self.layout
        row = layout.row()
        row.scale_y = 1.3
        row.operator("mesh.dissolve_stray_vertices", text="Clean Stray Vertices", icon="BRUSH_DATA")


classes = (MESH_OT_dissolve_stray_vertices, VIEW3D_PT_clean_stray_vertices)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi = km.keymap_items.new(
            MESH_OT_dissolve_stray_vertices.bl_idname,
            type="D",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

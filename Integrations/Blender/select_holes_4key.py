bl_info = {
    "name": "Select Holes (4 Key · 3ds Max Border)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D View Edit Mode (Press 4) & Select > Select Holes (4 Key)",
    "description": "Press 4 in Edit Mode to switch to Edge mode and select all open mesh holes / border edges (3ds Max style)",
    "category": "Mesh",
}

import bpy
import bmesh

_addon_keymaps = []


class MESH_OT_select_holes_4key(bpy.types.Operator):
    bl_idname = "mesh.select_holes_4key"
    bl_label = "Select Holes / Open Borders (4)"
    bl_description = "Edit Mode에서 열린 구멍(Hole / Boundary Edge)을 모두 선택합니다 (3ds Max Border 스타일)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        bpy.ops.mesh.select_mode(type="EDGE")

        for f in bm.faces:
            f.select_set(False)
        for v in bm.verts:
            v.select_set(False)

        hole_edges = []
        for e in bm.edges:
            is_hole = (not e.hide) and e.is_boundary
            e.select_set(is_hole)
            if is_hole:
                hole_edges.append(e)

        bm.select_mode = {"EDGE"}
        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)

        if not hole_edges:
            self.report({"INFO"}, "열린 구멍(Hole / Boundary Edge)이 없습니다.")
        else:
            self.report({"INFO"}, f"열린 구멍 경계 엣지 {len(hole_edges)}개를 선택했습니다. (F키로 구멍 메우기 가능)")
        return {"FINISHED"}


def _draw_select_menu(self, context):
    self.layout.separator()
    self.layout.operator(MESH_OT_select_holes_4key.bl_idname, text="Select Holes / Borders (4)", icon="MESH_CIRCLE")


def register():
    bpy.utils.register_class(MESH_OT_select_holes_4key)
    bpy.types.VIEW3D_MT_select_edit_mesh.append(_draw_select_menu)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi = km.keymap_items.new(MESH_OT_select_holes_4key.bl_idname, type="FOUR", value="PRESS")
        _addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in _addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _addon_keymaps.clear()

    bpy.types.VIEW3D_MT_select_edit_mesh.remove(_draw_select_menu)
    bpy.utils.unregister_class(MESH_OT_select_holes_4key)


if __name__ == "__main__":
    register()

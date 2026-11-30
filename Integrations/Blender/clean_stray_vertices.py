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


class MESH_OT_ngons_to_quads_tris(bpy.types.Operator):
    """Convert selected N-gons (5+ sided faces) into clean Quads & Triangles without touching unselected faces"""

    bl_idname = "mesh.ngons_to_quads_tris"
    bl_label = "N-gons -> Quads / Tris"
    bl_options = {"REGISTER", "UNDO"}

    prefer_quads: BoolProperty(
        name="Prefer Quads (4-sided)",
        default=True,
        description="Merge adjacent triangles into 4-sided quads where geometry allows",
    )
    max_angle_deg: FloatProperty(
        name="Quad Angle Limit (deg)",
        default=40.0,
        min=1.0,
        max=180.0,
        description="Maximum face/shape angle deviation when merging triangles into quads",
    )

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.edit_object is not None

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()

        sel_ngons = [f for f in bm.faces if f.select and len(f.verts) >= 5]
        if not sel_ngons:
            self.report({"INFO"}, "No 5+ sided N-gons found in current face selection.")
            return {"FINISHED"}

        ngon_count = len(sel_ngons)
        res_tri = bmesh.ops.triangulate(
            bm,
            faces=sel_ngons,
            quad_method="BEAUTY",
            ngon_method="BEAUTY",
        )
        new_tris = [f for f in res_tri.get("faces", []) if f.is_valid]
        for f in new_tris:
            f.select_set(True)

        if self.prefer_quads and len(new_tris) >= 2:
            rad = math.radians(self.max_angle_deg)
            bmesh.ops.join_triangles(
                bm,
                faces=new_tris,
                cmp_seam=True,
                cmp_sharp=True,
                cmp_uvs=True,
                cmp_vcols=False,
                cmp_materials=True,
                angle_face_threshold=rad,
                angle_shape_threshold=rad,
            )

        bm.select_flush(True)
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        remaining_ngons = sum(1 for f in bm.faces if f.is_valid and f.select and len(f.verts) >= 5)
        self.report(
            {"INFO"},
            f"Converted {ngon_count} selected N-gon(s) to Quads/Tris (remaining N-gons in selection: {remaining_ngons}).",
        )
        return {"FINISHED"}


class MESH_OT_ordered_merge_target(bpy.types.Operator):
    """Merge selected vertices in selection order (At First / At Last / At Center)"""

    bl_idname = "mesh.ordered_merge_target"
    bl_label = "Ordered Merge"
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(
        name="Merge Mode",
        items=[
            ("FIRST", "At First", "Merge selected vertices at the first selected vertex"),
            ("LAST", "At Last", "Merge selected vertices at the last selected vertex"),
            ("CENTER", "At Center", "Merge selected vertices at their center"),
        ],
        default="LAST",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()

        sel_verts = [v for v in bm.verts if v.select]
        if len(sel_verts) < 2:
            self.report({"WARNING"}, "합칠 점을 2개 이상 순서대로 선택하세요.")
            return {"CANCELLED"}

        hist_verts = [e for e in bm.select_history if isinstance(e, bmesh.types.BMVert) and e.select and e.is_valid]

        if self.mode == "FIRST":
            anchor = hist_verts[0] if hist_verts else sel_verts[0]
            target_co = anchor.co.copy()
        elif self.mode == "LAST":
            anchor = hist_verts[-1] if hist_verts else sel_verts[-1]
            target_co = anchor.co.copy()
        else:
            target_co = sum((v.co for v in sel_verts), sel_verts[0].co * 0.0) / float(len(sel_verts))

        bmesh.ops.pointmerge(bm, verts=sel_verts, merge_co=target_co)
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        self.report({"INFO"}, f"{len(sel_verts)}개 점을 Merge ({self.mode}) 했습니다.")
        return {"FINISHED"}


class VIEW3D_MT_ordered_merge_menu(bpy.types.Menu):
    bl_label = "Merge (순서 선택 지원)"
    bl_idname = "VIEW3D_MT_ordered_merge_menu"

    def draw(self, context):
        layout = self.layout
        op1 = layout.operator("mesh.ordered_merge_target", text="At First (첫 번째 점으로)", icon="BACK")
        op1.mode = "FIRST"
        op2 = layout.operator("mesh.ordered_merge_target", text="At Last (마지막 점으로)", icon="FORWARD")
        op2.mode = "LAST"
        layout.separator()
        layout.operator("mesh.merge", text="At Center").type = "CENTER"
        layout.operator("mesh.merge", text="At Cursor").type = "CURSOR"
        layout.operator("mesh.merge", text="Collapse").type = "COLLAPSE"
        layout.separator()
        layout.operator("mesh.remove_doubles", text="By Distance")


class OBJECT_OT_set_ground_zero_pivot(bpy.types.Operator):
    """Set 3D Cursor to (Selection XY center, Z=0) and switch Transform Pivot to 3D Cursor so scaling stays anchored to the floor (Z=0)"""

    bl_idname = "object.set_ground_zero_pivot"
    bl_label = "바닥 Z=0 피벗 고정"
    bl_description = "Transform Pivot을 3D 커서(선택 XY 중심, Z=0)로 고정해 크기를 키워도 바닥(Z=0)에 붙어서 커지게 합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from mathutils import Vector

        objs = [o for o in context.selected_objects if o.type == "MESH"]
        if not objs and context.active_object is not None:
            objs = [context.active_object]

        if objs:
            cx = sum(o.matrix_world.translation.x for o in objs) / len(objs)
            cy = sum(o.matrix_world.translation.y for o in objs) / len(objs)
        else:
            cx, cy = 0.0, 0.0

        context.scene.cursor.location = Vector((cx, cy, 0.0))
        context.scene.tool_settings.transform_pivot_point = "CURSOR"
        self.report({"INFO"}, f"피벗을 바닥 Z=0 ({cx:.2f}, {cy:.2f}, 0.00)에 고정했습니다. 이제 S키로 크기를 키우면 바닥에 붙어 커집니다.")
        return {"FINISHED"}


class OBJECT_OT_origin_to_bottom_ground(bpy.types.Operator):
    """Move each selected object's origin to its bottom (min Z), snap bottom to Z=0, and set Pivot to Individual Origins"""

    bl_idname = "object.origin_to_bottom_ground"
    bl_label = "각 오브젝트 바닥=Origin & Z=0"
    bl_description = "각 오브젝트의 기준점을 바닥으로 내리고 Z=0에 붙인 뒤 Individual Origins로 설정해 여러 오브젝트가 각자 바닥에 붙어 커지게 합니다"
    bl_options = {"REGISTER", "UNDO"}

    snap_to_z0: BoolProperty(name="Snap Bottom to Z=0", default=True)

    @classmethod
    def poll(cls, context):
        return any(o.type == "MESH" for o in context.selected_objects)

    def execute(self, context):
        from mathutils import Vector

        objs = [o for o in context.selected_objects if o.type == "MESH"]
        if not objs:
            return {"CANCELLED"}

        prev_active = context.view_layer.objects.active
        prev_mode = prev_active.mode if prev_active else "OBJECT"
        if prev_active and prev_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        for obj in objs:
            mw = obj.matrix_world
            world_zs = [(mw @ Vector(corner)).z for corner in obj.bound_box]
            min_z = min(world_zs)
            # Shift mesh vertices so local min Z == 0, then move object world Z to min_z (or 0)
            dz_local = 0.0
            local_min_z = min(v.co.z for v in obj.data.vertices) if obj.data.vertices else 0.0
            if abs(local_min_z) > 1e-6:
                for v in obj.data.vertices:
                    v.co.z -= local_min_z
                obj.data.update()
                obj.location.z = 0.0 if self.snap_to_z0 else min_z
            elif self.snap_to_z0:
                obj.location.z -= min_z

        context.scene.tool_settings.transform_pivot_point = "INDIVIDUAL_ORIGINS"
        if prev_active:
            context.view_layer.objects.active = prev_active
        self.report({"INFO"}, f"{len(objs)}개 오브젝트의 바닥 기준점을 Z=0에 고정하고 Individual Origins로 설정했습니다.")
        return {"FINISHED"}


class VIEW3D_PT_clean_stray_vertices(bpy.types.Panel):
    bl_label = "Clean Mesh & N-gons"
    bl_idname = "VIEW3D_PT_clean_stray_vertices"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        r1 = col.row()
        r1.scale_y = 1.25
        r1.operator("mesh.dissolve_stray_vertices", text="Clean Stray Vertices", icon="BRUSH_DATA")
        r2 = col.row()
        r2.scale_y = 1.25
        r2.operator("mesh.ngons_to_quads_tris", text="N-gons -> Quads/Tris", icon="MOD_TRIANGULATE")
        col.separator()
        r3 = col.row(align=True)
        op_f = r3.operator("mesh.ordered_merge_target", text="Merge First")
        op_f.mode = "FIRST"
        op_l = r3.operator("mesh.ordered_merge_target", text="Merge Last")
        op_l.mode = "LAST"
        col.separator()
        col.label(text="Transform Ground Z=0:", icon="ORIENTATION_GLOBAL")
        col.operator("object.set_ground_zero_pivot", text="바닥 Z=0 피벗 고정 (Cursor)", icon="PIVOT_CURSOR")
        col.operator("object.origin_to_bottom_ground", text="각 오브젝트 바닥=Origin & Z=0", icon="PIVOT_INDIVIDUAL")


def _draw_ground_pivot_header(self, context):
    row = self.layout.row(align=True)
    is_cur = getattr(context.scene.tool_settings, "transform_pivot_point", "") == "CURSOR" and abs(context.scene.cursor.location.z) < 1e-4
    row.operator("object.set_ground_zero_pivot", text="Z=0", icon="PIVOT_CURSOR", depress=is_cur)


classes = (
    MESH_OT_dissolve_stray_vertices,
    MESH_OT_ngons_to_quads_tris,
    MESH_OT_ordered_merge_target,
    VIEW3D_MT_ordered_merge_menu,
    OBJECT_OT_set_ground_zero_pivot,
    OBJECT_OT_origin_to_bottom_ground,
    VIEW3D_PT_clean_stray_vertices,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_HT_header.append(_draw_ground_pivot_header)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi_d = km.keymap_items.new(
            MESH_OT_dissolve_stray_vertices.bl_idname,
            type="D",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi_q = km.keymap_items.new(
            MESH_OT_ngons_to_quads_tris.bl_idname,
            type="Q",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi_m = km.keymap_items.new(
            "wm.call_menu",
            type="M",
            value="PRESS",
        )
        kmi_m.properties.name = VIEW3D_MT_ordered_merge_menu.bl_idname
        addon_keymaps.extend([(km, kmi_d), (km, kmi_q), (km, kmi_m)])


def unregister():
    bpy.types.VIEW3D_HT_header.remove(_draw_ground_pivot_header)
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

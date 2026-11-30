bl_info = {
    "name": "Plane Sweep Select",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Ctrl+Alt+Shift+P",
    "description": "Spawn a plane from a selected face and select everything it sweeps through as you move it",
    "category": "Mesh",
}

import bpy
import bmesh
from bpy.props import BoolProperty, FloatProperty
from mathutils import Vector

_draw_handle = None
_hud_handle = None
_sweep_state = None
_cached_shader = None
addon_keymaps = []


def _get_view3d_area(context):
    area = getattr(context, "area", None)
    if area is None or area.type != "VIEW_3D":
        screen = getattr(context, "screen", None)
        if screen:
            area = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
    return area


def _orthonormal_basis(normal: Vector) -> tuple[Vector, Vector]:
    up = Vector((0.0, 0.0, 1.0)) if abs(normal.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    t1 = normal.cross(up).normalized()
    t2 = normal.cross(t1).normalized()
    return t1, t2


def _draw_sweep_plane():
    global _cached_shader
    if bpy.app.background or _sweep_state is None:
        return
    try:
        obj = _sweep_state["obj"]
        if obj is None or obj.name not in bpy.data.objects:
            return

        import gpu
        from gpu_extras.batch import batch_for_shader

        if _cached_shader is None:
            _cached_shader = gpu.shader.from_builtin("UNIFORM_COLOR")

        origin = _sweep_state["origin"]
        normal = _sweep_state["normal"]
        t1 = _sweep_state["t1"]
        t2 = _sweep_state["t2"]
        offset = _sweep_state["offset"]
        radius = _sweep_state["radius"]
        mw = obj.matrix_world

        center = origin + normal * offset
        p0 = mw @ (center - t1 * radius - t2 * radius)
        p1 = mw @ (center + t1 * radius - t2 * radius)
        p2 = mw @ (center + t1 * radius + t2 * radius)
        p3 = mw @ (center - t1 * radius + t2 * radius)

        n0 = mw @ center
        n1 = mw @ (center + normal * (radius * 0.45))

        gpu.state.blend_set("ALPHA")
        _cached_shader.bind()
        try:
            # Translucent fill quad
            _cached_shader.uniform_float("color", (0.18, 0.85, 0.95, 0.22))
            batch_fill = batch_for_shader(_cached_shader, "TRIS", {"pos": [p0, p1, p2, p0, p2, p3]})
            batch_fill.draw(_cached_shader)

            # Bright border + normal arrow
            gpu.state.line_width_set(3.0)
            _cached_shader.uniform_float("color", (0.25, 0.95, 1.0, 0.95))
            batch_edge = batch_for_shader(_cached_shader, "LINES", {"pos": [p0, p1, p1, p2, p2, p3, p3, p0]})
            batch_edge.draw(_cached_shader)

            _cached_shader.uniform_float("color", (1.0, 0.65, 0.2, 1.0))
            batch_nrm = batch_for_shader(_cached_shader, "LINES", {"pos": [n0, n1]})
            batch_nrm.draw(_cached_shader)
        finally:
            gpu.state.line_width_set(1.0)
            gpu.state.blend_set("NONE")
    except Exception:
        pass


def _draw_sweep_hud():
    if bpy.app.background or _sweep_state is None:
        return
    try:
        import blf
        font_id = 0
        blf.position(font_id, 24, 36, 0)
        blf.size(font_id, 15)
        blf.color(font_id, 0.25, 0.95, 1.0, 1.0)
        blf.draw(
            font_id,
            f"Plane Sweep Select  |  Offset: {_sweep_state['offset']:+.3f}  |  LMB/Enter: Confirm  |  Esc/RMB: Cancel",
        )
    except Exception:
        pass


def _apply_sweep_selection(bm, origin: Vector, normal: Vector, d_min: float, d_max: float, tol: float, orig_face_sel: set[int]):
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.verts.ensure_lookup_table()

    lo = d_min - tol
    hi = d_max + tol

    for f in bm.faces:
        if f.index in orig_face_sel:
            f.select_set(True)
            continue
        fc = f.calc_center_median()
        d = (fc - origin).dot(normal)
        in_band = lo <= d <= hi
        if not in_band:
            for v in f.verts:
                dv = (v.co - origin).dot(normal)
                if lo <= dv <= hi:
                    in_band = True
                    break
        f.select_set(in_band)
    bm.select_flush(True)


class MESH_OT_plane_sweep_select(bpy.types.Operator):
    """Spawn a plane from the selected face and select everything it passes through"""

    bl_idname = "mesh.plane_sweep_select"
    bl_label = "Plane Sweep Select"
    bl_options = {"REGISTER", "UNDO"}

    offset: FloatProperty(name="Sweep Offset", default=0.0, step=5)
    tolerance: FloatProperty(name="Band Tolerance", default=0.01, min=0.0, max=1.0)
    keep_original: BoolProperty(name="Keep Initial Selection", default=True)

    _origin = None
    _normal = None
    _t1 = None
    _t2 = None
    _radius = 1.0
    _d_min = 0.0
    _d_max = 0.0
    _orig_face_sel = None
    _start_y = 0
    _view_area = None

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.edit_object is not None

    def _safe_redraw(self, context):
        area = self._view_area or _get_view3d_area(context)
        if area:
            area.tag_redraw()

    def _cleanup(self, context):
        global _draw_handle, _hud_handle, _sweep_state
        _sweep_state = None
        if _draw_handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
            except Exception:
                pass
            _draw_handle = None
        if _hud_handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, "WINDOW")
            except Exception:
                pass
            _hud_handle = None
        area = self._view_area or _get_view3d_area(context)
        if area:
            try:
                area.header_text_set(None)
                area.tag_redraw()
            except Exception:
                pass

    def invoke(self, context, event):
        global _draw_handle, _hud_handle, _sweep_state
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        sel_faces = [f for f in bm.faces if f.select]
        if not sel_faces:
            self.report({"WARNING"}, "Select at least one face in Edit Mode first.")
            return {"CANCELLED"}

        self._origin = sum((f.calc_center_median() for f in sel_faces), Vector((0.0, 0.0, 0.0))) / len(sel_faces)
        nrm = sum((f.normal for f in sel_faces), Vector((0.0, 0.0, 0.0)))
        if nrm.length < 1e-6:
            nrm = Vector((0.0, 0.0, 1.0))
        self._normal = nrm.normalized()
        self._t1, self._t2 = _orthonormal_basis(self._normal)

        # Size preview plane cleanly relative to object bounding box
        bb = [Vector(c) for c in obj.bound_box]
        diag = max((bb[6] - bb[0]).length, 0.5)
        self._radius = diag * 0.55

        self._orig_face_sel = {f.index for f in sel_faces} if self.keep_original else set()
        self.offset = 0.0
        self._d_min = 0.0
        self._d_max = 0.0
        self._start_y = event.mouse_y
        self._view_area = _get_view3d_area(context)

        _sweep_state = {
            "obj": obj,
            "origin": self._origin,
            "normal": self._normal,
            "t1": self._t1,
            "t2": self._t2,
            "radius": self._radius,
            "offset": self.offset,
        }

        if not bpy.app.background:
            if _draw_handle is None:
                _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_sweep_plane, (), "WINDOW", "POST_VIEW")
            if _hud_handle is None:
                _hud_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_sweep_hud, (), "WINDOW", "POST_PIXEL")

        if self._view_area:
            self._view_area.header_text_set(
                "Plane Sweep Select: Move Mouse / Wheel to sweep plane | R: Reset range | LMB/Enter: Confirm | Esc: Cancel"
            )
            self._view_area.tag_redraw()

        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        try:
            return self._modal_inner(context, event)
        except Exception as exc:
            self._cleanup(context)
            self.report({"ERROR"}, f"Plane Sweep recovered: {exc}")
            return {"CANCELLED"}

    def _modal_inner(self, context, event):
        obj = context.edit_object
        if obj is None:
            self._cleanup(context)
            return {"CANCELLED"}

        if event.type in {"MOUSEMOVE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            if event.type == "MOUSEMOVE":
                scale = (0.002 if event.shift else 0.01) * max(self._radius, 0.5)
                self.offset = (event.mouse_y - self._start_y) * scale
            elif event.type == "WHEELUPMOUSE":
                self.offset += 0.05 * max(self._radius, 0.5)
            else:
                self.offset -= 0.05 * max(self._radius, 0.5)

            self._d_min = min(self._d_min, self.offset)
            self._d_max = max(self._d_max, self.offset)
            _sweep_state["offset"] = self.offset

            bm = bmesh.from_edit_mesh(obj.data)
            _apply_sweep_selection(bm, self._origin, self._normal, self._d_min, self._d_max, self.tolerance, self._orig_face_sel)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            self._safe_redraw(context)
            return {"RUNNING_MODAL"}

        if event.type == "R" and event.value == "PRESS":
            self._d_min = self.offset
            self._d_max = self.offset
            bm = bmesh.from_edit_mesh(obj.data)
            _apply_sweep_selection(bm, self._origin, self._normal, self._d_min, self._d_max, self.tolerance, set())
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            self._safe_redraw(context)
            return {"RUNNING_MODAL"}

        if event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            self._cleanup(context)
            return {"FINISHED"}

        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            bm = bmesh.from_edit_mesh(obj.data)
            for f in bm.faces:
                f.select_set(f.index in self._orig_face_sel)
            bm.select_flush(True)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            self._cleanup(context)
            return {"CANCELLED"}

        return {"RUNNING_MODAL"}

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        sel_faces = [f for f in bm.faces if f.select]
        if not sel_faces and self._origin is None:
            self.report({"WARNING"}, "Select at least one face in Edit Mode first.")
            return {"CANCELLED"}

        if self._origin is None:
            self._origin = sum((f.calc_center_median() for f in sel_faces), Vector((0.0, 0.0, 0.0))) / len(sel_faces)
            nrm = sum((f.normal for f in sel_faces), Vector((0.0, 0.0, 0.0)))
            self._normal = nrm.normalized() if nrm.length > 1e-6 else Vector((0.0, 0.0, 1.0))
            self._orig_face_sel = {f.index for f in sel_faces} if self.keep_original else set()
            self._d_min = min(0.0, self.offset)
            self._d_max = max(0.0, self.offset)

        _apply_sweep_selection(
            bm,
            self._origin,
            self._normal,
            self._d_min,
            self._d_max,
            self.tolerance,
            self._orig_face_sel or set(),
        )
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return {"FINISHED"}


class VIEW3D_PT_plane_sweep_select(bpy.types.Panel):
    bl_label = "Plane Sweep Select"
    bl_idname = "VIEW3D_PT_plane_sweep_select"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def draw(self, context):
        layout = self.layout
        row = layout.row()
        row.scale_y = 1.3
        row.operator("mesh.plane_sweep_select", text="Plane Sweep Select", icon="ORIENTATION_NORMAL")


classes = (MESH_OT_plane_sweep_select, VIEW3D_PT_plane_sweep_select)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi = km.keymap_items.new(
            MESH_OT_plane_sweep_select.bl_idname,
            type="P",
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

bl_info = {
    "name": "UE Asset Atlas Diamond Warp (Ctrl+T Box)",
    "author": "UE Asset Atlas",
    "version": (2, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Ctrl+Alt+Shift+T",
    "description": "Photoshop Ctrl+T / Bevel-style top & bottom edge skew/taper along X, Y, Z, or View plane",
    "category": "Mesh",
}

import bpy
import bmesh
from bpy.props import EnumProperty, FloatProperty
from mathutils import Vector

_draw_handle = None
_modal_box_state = None
_cached_shader = None
addon_keymaps = []


def _get_basis_axes(context, obj, basis: str) -> tuple[Vector, Vector, Vector]:
    """Return orthonormal (u, v, w) axes in object local space."""
    if basis == "X":
        return Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((1.0, 0.0, 0.0))
    if basis == "Y":
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, 1.0, 0.0))
    if basis == "Z":
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0))

    # VIEW basis: project View3D right/up into object local space
    rv3d = getattr(context, "region_data", None)
    if rv3d is not None:
        inv_rot = obj.matrix_world.to_3x3().inverted_safe()
        view_inv = rv3d.view_matrix.inverted().to_3x3()
        u = (inv_rot @ (view_inv @ Vector((1.0, 0.0, 0.0)))).normalized()
        v = (inv_rot @ (view_inv @ Vector((0.0, 1.0, 0.0)))).normalized()
        w = u.cross(v).normalized()
        v = w.cross(u).normalized()
        return u, v, w

    return Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, 1.0, 0.0))


def _apply_box_warp(
    verts,
    orig_coords: list[Vector],
    u_axis: Vector,
    v_axis: Vector,
    w_axis: Vector,
    top_scale: float,
    top_skew: float,
    bottom_scale: float,
    bottom_skew: float,
):
    us = [p.dot(u_axis) for p in orig_coords]
    vs = [p.dot(v_axis) for p in orig_coords]
    ws = [p.dot(w_axis) for p in orig_coords]

    u_min, u_max = min(us), max(us)
    v_min, v_max = min(vs), max(vs)
    u_center = 0.5 * (u_min + u_max)
    half_u = max(0.5 * (u_max - u_min), 1e-5)
    span_v = max(v_max - v_min, 1e-5)

    for vert, u, v, w in zip(verts, us, vs, ws):
        t = (v - v_min) / span_v
        scale_t = bottom_scale * (1.0 - t) + top_scale * t
        skew_t = bottom_skew * (1.0 - t) + top_skew * t
        u_new = u_center + scale_t * (u - u_center) + skew_t * half_u
        vert.co = u_axis * u_new + v_axis * v + w_axis * w

    return (u_min, u_max, v_min, v_max, 0.5 * (min(ws) + max(ws)))


def _draw_modal_box():
    global _cached_shader
    if bpy.app.background or _modal_box_state is None:
        return

    import gpu
    from gpu_extras.batch import batch_for_shader

    if _cached_shader is None:
        _cached_shader = gpu.shader.from_builtin("UNIFORM_COLOR")

    obj = _modal_box_state["obj"]
    u_axis = _modal_box_state["u_axis"]
    v_axis = _modal_box_state["v_axis"]
    w_axis = _modal_box_state["w_axis"]
    u_min, u_max, v_min, v_max, w_mid = _modal_box_state["bounds"]
    top_scale = _modal_box_state["top_scale"]
    top_skew = _modal_box_state["top_skew"]
    bottom_scale = _modal_box_state["bottom_scale"]
    bottom_skew = _modal_box_state["bottom_skew"]
    handle = _modal_box_state["handle"]

    u_center = 0.5 * (u_min + u_max)
    half_u = max(0.5 * (u_max - u_min), 1e-5)
    mw = obj.matrix_world

    def to_world(u_val, v_val):
        return mw @ (u_axis * u_val + v_axis * v_val + w_axis * w_mid)

    tl = to_world(u_center - half_u * top_scale + top_skew * half_u, v_max)
    tr = to_world(u_center + half_u * top_scale + top_skew * half_u, v_max)
    bl = to_world(u_center - half_u * bottom_scale + bottom_skew * half_u, v_min)
    br = to_world(u_center + half_u * bottom_scale + bottom_skew * half_u, v_min)

    gpu.state.blend_set("ALPHA")
    _cached_shader.bind()

    try:
        # Side edges
        gpu.state.line_width_set(2.0)
        _cached_shader.uniform_float("color", (0.2, 0.85, 0.9, 0.85))
        batch_sides = batch_for_shader(_cached_shader, "LINES", {"pos": [tl, bl, tr, br]})
        batch_sides.draw(_cached_shader)

        # Top edge (bright orange when active)
        gpu.state.line_width_set(4.0 if handle == "TOP" else 2.0)
        _cached_shader.uniform_float(
            "color", (1.0, 0.55, 0.15, 1.0) if handle == "TOP" else (0.2, 0.85, 0.9, 0.85)
        )
        batch_top = batch_for_shader(_cached_shader, "LINES", {"pos": [tl, tr]})
        batch_top.draw(_cached_shader)

        # Bottom edge (bright orange when active)
        gpu.state.line_width_set(4.0 if handle == "BOTTOM" else 2.0)
        _cached_shader.uniform_float(
            "color", (1.0, 0.55, 0.15, 1.0) if handle == "BOTTOM" else (0.2, 0.85, 0.9, 0.85)
        )
        batch_bot = batch_for_shader(_cached_shader, "LINES", {"pos": [bl, br]})
        batch_bot.draw(_cached_shader)
    finally:
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set("NONE")


class MESH_OT_atlas_diamond_warp(bpy.types.Operator):
    """Photoshop Ctrl+T / Bevel-style edge skew & taper along X, Y, Z, or View"""

    bl_idname = "mesh.atlas_diamond_warp"
    bl_label = "Ctrl+T Box Warp (Diamond)"
    bl_options = {"REGISTER", "UNDO"}

    basis: EnumProperty(
        name="Reference Plane",
        items=[
            ("VIEW", "View (Screen)", "Deform relative to current 3D Viewport camera"),
            ("X", "X Face (YZ)", "Deform looking at the X face (Y=width, Z=height)"),
            ("Y", "Y Face (XZ)", "Deform looking at the Y face (X=width, Z=height)"),
            ("Z", "Z Face (XY)", "Deform looking from top Z face (X=width, Y=height)"),
        ],
        default="VIEW",
    )
    top_scale: FloatProperty(name="Top Width", default=1.0, min=-2.0, max=4.0, step=2)
    top_skew: FloatProperty(name="Top Skew", default=0.35, min=-4.0, max=4.0, step=2)
    bottom_scale: FloatProperty(name="Bottom Width", default=1.0, min=-2.0, max=4.0, step=2)
    bottom_skew: FloatProperty(name="Bottom Skew", default=0.0, min=-4.0, max=4.0, step=2)

    _orig_coords = None
    _verts = None
    _start_mouse = (0, 0)
    _active_handle = "TOP"

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.edit_object is not None

    def _refresh_mesh(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        verts = [v for v in bm.verts if v.select]
        if not verts or self._orig_coords is None or len(verts) != len(self._orig_coords):
            return
        u_axis, v_axis, w_axis = _get_basis_axes(context, obj, self.basis)
        bounds = _apply_box_warp(
            verts,
            self._orig_coords,
            u_axis,
            v_axis,
            w_axis,
            self.top_scale,
            self.top_skew,
            self.bottom_scale,
            self.bottom_skew,
        )
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)
        global _modal_box_state
        _modal_box_state = {
            "obj": obj,
            "u_axis": u_axis,
            "v_axis": v_axis,
            "w_axis": w_axis,
            "bounds": bounds,
            "top_scale": self.top_scale,
            "top_skew": self.top_skew,
            "bottom_scale": self.bottom_scale,
            "bottom_skew": self.bottom_skew,
            "handle": self._active_handle,
        }

    def _update_header(self, context):
        if context.area:
            context.area.header_text_set(
                f"[{self.basis}] Handle:{self._active_handle} | "
                f"Top(W:{self.top_scale:.2f} S:{self.top_skew:.2f}) "
                f"Bot(W:{self.bottom_scale:.2f} S:{self.bottom_skew:.2f}) | "
                "X/Y/Z/V:Plane  B:Top/Bot  Wheel:Width  LMB:OK  RMB:Cancel"
            )

    def invoke(self, context, event):
        global _draw_handle, _modal_box_state
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        verts = [v for v in bm.verts if v.select]
        if not verts:
            self.report({"WARNING"}, "Select vertices, edges, or faces in Edit Mode first.")
            return {"CANCELLED"}

        self._orig_coords = [v.co.copy() for v in verts]
        self._start_mouse = (event.mouse_x, event.mouse_y)
        self._active_handle = "TOP"
        self.top_scale = 1.0
        self.top_skew = 0.0
        self.bottom_scale = 1.0
        self.bottom_skew = 0.0

        self._refresh_mesh(context)
        self._update_header(context)

        if not bpy.app.background and _draw_handle is None:
            _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_modal_box, (), "WINDOW", "POST_VIEW")

        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _cleanup_modal(self, context):
        global _draw_handle, _modal_box_state
        _modal_box_state = None
        if _draw_handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
            _draw_handle = None
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {"X", "Y", "Z", "V"} and event.value == "PRESS":
            self.basis = "VIEW" if event.type == "V" else event.type
            self._refresh_mesh(context)
            self._update_header(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "B" and event.value == "PRESS":
            self._active_handle = "BOTTOM" if self._active_handle == "TOP" else "TOP"
            self._start_mouse = (event.mouse_x, event.mouse_y)
            self._refresh_mesh(context)
            self._update_header(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            delta = 0.06 if event.type == "WHEELUPMOUSE" else -0.06
            if self._active_handle == "TOP":
                self.top_scale = max(-2.0, min(4.0, self.top_scale + delta))
            else:
                self.bottom_scale = max(-2.0, min(4.0, self.bottom_scale + delta))
            self._refresh_mesh(context)
            self._update_header(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "MOUSEMOVE":
            dx = (event.mouse_x - self._start_mouse[0]) * (0.002 if event.shift else 0.006)
            dy = (event.mouse_y - self._start_mouse[1]) * (0.002 if event.shift else 0.006)
            if self._active_handle == "TOP":
                self.top_skew = max(-4.0, min(4.0, dx))
                self.top_scale = max(-2.0, min(4.0, 1.0 + dy))
            else:
                self.bottom_skew = max(-4.0, min(4.0, dx))
                self.bottom_scale = max(-2.0, min(4.0, 1.0 + dy))
            self._refresh_mesh(context)
            self._update_header(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            self._cleanup_modal(context)
            return {"FINISHED"}

        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            # Restore original vertex positions
            obj = context.edit_object
            bm = bmesh.from_edit_mesh(obj.data)
            verts = [v for v in bm.verts if v.select]
            if self._orig_coords and len(verts) == len(self._orig_coords):
                for vert, co in zip(verts, self._orig_coords):
                    vert.co = co
                bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)
            self._cleanup_modal(context)
            return {"CANCELLED"}

        return {"RUNNING_MODAL"}

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        verts = [v for v in bm.verts if v.select]
        if not verts:
            self.report({"WARNING"}, "Select vertices, edges, or faces in Edit Mode first.")
            return {"CANCELLED"}

        coords = self._orig_coords if (self._orig_coords and len(self._orig_coords) == len(verts)) else [v.co.copy() for v in verts]
        u_axis, v_axis, w_axis = _get_basis_axes(context, obj, self.basis)
        _apply_box_warp(
            verts,
            coords,
            u_axis,
            v_axis,
            w_axis,
            self.top_scale,
            self.top_skew,
            self.bottom_scale,
            self.bottom_skew,
        )
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)
        return {"FINISHED"}


class VIEW3D_PT_atlas_diamond_warp(bpy.types.Panel):
    bl_label = "Ctrl+T Box Warp"
    bl_idname = "VIEW3D_PT_atlas_diamond_warp"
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
        row.operator("mesh.atlas_diamond_warp", text="Ctrl+T Box Warp", icon="MOD_SIMPLEDEFORM")

        col = layout.column(align=True)
        for label, basis in (("View", "VIEW"), ("X Face", "X"), ("Y Face", "Y"), ("Z Face", "Z")):
            op = col.operator("mesh.atlas_diamond_warp", text=f"Warp ({label})")
            op.basis = basis


classes = (MESH_OT_atlas_diamond_warp, VIEW3D_PT_atlas_diamond_warp)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi = km.keymap_items.new(
            MESH_OT_atlas_diamond_warp.bl_idname,
            type="T",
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

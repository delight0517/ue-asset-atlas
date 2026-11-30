bl_info = {
    "name": "UE Asset Atlas Diamond Warp (Ctrl+T Cage)",
    "author": "UE Asset Atlas",
    "version": (3, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Ctrl+Alt+Shift+T",
    "description": "Photoshop Ctrl+T 4-edge/corner cage in Edit Mode with click-drag and G/S/R + axis/numeric control",
    "category": "Mesh",
}

import math
import bpy
import bmesh
from bpy.props import EnumProperty, FloatProperty
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
)
from mathutils import Vector
from mathutils.geometry import intersect_line_plane

_draw_handle = None
_cage_state = None
_cached_shader = None
addon_keymaps = []

HANDLE_MAP = {
    "TOP": ("TL", "TR"),
    "BOTTOM": ("BL", "BR"),
    "LEFT": ("BL", "TL"),
    "RIGHT": ("BR", "TR"),
    "TL": ("TL",),
    "TR": ("TR",),
    "BL": ("BL",),
    "BR": ("BR",),
}


def _get_view3d_context(context):
    """Always resolve the 3D Viewport's WINDOW region and RegionView3D even when invoked from UI N-panel."""
    area = getattr(context, "area", None)
    if area is None or area.type != "VIEW_3D":
        screen = getattr(context, "screen", None)
        if screen:
            area = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
    if area is None:
        return None, None, None
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    rv3d = area.spaces.active.region_3d if area.spaces.active else None
    return area, region, rv3d


def _get_basis_axes(context, obj, basis: str) -> tuple[Vector, Vector, Vector]:
    if basis == "X":
        return Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((1.0, 0.0, 0.0))
    if basis == "Y":
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, 1.0, 0.0))
    if basis == "Z":
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0))

    _area, _region, rv3d = _get_view3d_context(context)
    if rv3d is not None:
        inv_rot = obj.matrix_world.to_3x3().inverted_safe()
        view_inv = rv3d.view_matrix.inverted().to_3x3()
        u = (inv_rot @ (view_inv @ Vector((1.0, 0.0, 0.0)))).normalized()
        v = (inv_rot @ (view_inv @ Vector((0.0, 1.0, 0.0)))).normalized()
        w = u.cross(v).normalized()
        v = w.cross(u).normalized()
        return u, v, w

    return Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, 1.0, 0.0))


def _apply_cage_to_mesh(
    bm,
    vert_indices: list[int],
    uv_params: list[tuple[float, float, float]],
    corners: dict[str, tuple[float, float]],
    u_axis: Vector,
    v_axis: Vector,
    w_axis: Vector,
):
    bm.verts.ensure_lookup_table()
    bl = corners["BL"]
    br = corners["BR"]
    tr = corners["TR"]
    tl = corners["TL"]
    num_verts = len(bm.verts)
    for v_idx, (s, t, w) in zip(vert_indices, uv_params):
        if v_idx >= num_verts:
            continue
        vert = bm.verts[v_idx]
        u_new = (
            bl[0] * (1.0 - s) * (1.0 - t)
            + br[0] * s * (1.0 - t)
            + tr[0] * s * t
            + tl[0] * (1.0 - s) * t
        )
        v_new = (
            bl[1] * (1.0 - s) * (1.0 - t)
            + br[1] * s * (1.0 - t)
            + tr[1] * s * t
            + tl[1] * (1.0 - s) * t
        )
        vert.co = u_axis * u_new + v_axis * v_new + w_axis * w


def _dist_point_to_segment_2d(p: Vector, a: Vector, b: Vector) -> float:
    ab = b - a
    len_sq = ab.length_squared
    if len_sq < 1e-8:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / len_sq))
    proj = a + ab * t
    return (p - proj).length


def _draw_cage_overlay():
    global _cached_shader
    if bpy.app.background or _cage_state is None:
        return

    try:
        obj = _cage_state["obj"]
        if obj is None or obj.name not in bpy.data.objects:
            return

        import gpu
        from gpu_extras.batch import batch_for_shader

        if _cached_shader is None:
            _cached_shader = gpu.shader.from_builtin("UNIFORM_COLOR")

        u_axis = _cage_state["u_axis"]
        v_axis = _cage_state["v_axis"]
        w_axis = _cage_state["w_axis"]
        w_mid = _cage_state["w_mid"]
        corners = _cage_state["corners"]
        active = _cage_state["active_handle"]
        mw = obj.matrix_world

        def world_pt(name: str) -> Vector:
            u_v, v_v = corners[name]
            return mw @ (u_axis * u_v + v_axis * v_v + w_axis * w_mid)

        pts = {k: world_pt(k) for k in ("BL", "BR", "TR", "TL")}
        edges = (
            ("TOP", pts["TL"], pts["TR"]),
            ("BOTTOM", pts["BL"], pts["BR"]),
            ("LEFT", pts["BL"], pts["TL"]),
            ("RIGHT", pts["BR"], pts["TR"]),
        )

        gpu.state.blend_set("ALPHA")
        _cached_shader.bind()
        try:
            for edge_name, p0, p1 in edges:
                is_act = active == edge_name
                gpu.state.line_width_set(4.0 if is_act else 2.0)
                _cached_shader.uniform_float("color", (1.0, 0.55, 0.15, 1.0) if is_act else (0.2, 0.85, 0.9, 0.9))
                batch = batch_for_shader(_cached_shader, "LINES", {"pos": [p0, p1]})
                batch.draw(_cached_shader)

            gpu.state.point_size_set(10.0)
            for cname, pt in pts.items():
                is_act = active == cname or cname in HANDLE_MAP.get(active, ())
                _cached_shader.uniform_float("color", (1.0, 0.85, 0.2, 1.0) if is_act else (0.2, 0.95, 1.0, 1.0))
                batch = batch_for_shader(_cached_shader, "POINTS", {"pos": [pt]})
                batch.draw(_cached_shader)
        finally:
            gpu.state.point_size_set(1.0)
            gpu.state.line_width_set(1.0)
            gpu.state.blend_set("NONE")

        # Draw crisp on-screen exit hint in 2D? Keep 3D clean; 2D HUD handled by _draw_hud_overlay
    except Exception:
        pass


_hud_handle = None
_active_op_ref = None


def _draw_hud_overlay():
    if bpy.app.background or _cage_state is None:
        return
    try:
        import blf
        font_id = 0
        blf.position(font_id, 24, 36, 0)
        blf.size(font_id, 15)
        blf.color(font_id, 1.0, 0.72, 0.25, 1.0)
        blf.draw(font_id, "Ctrl+T Cage ON  |  Enter: Apply  |  Esc / Right-Click: Exit to Normal Mode")
    except Exception:
        pass


class MESH_OT_atlas_diamond_warp(bpy.types.Operator):
    """Photoshop Ctrl+T 4-edge/corner cage with click-drag and G/S/R control"""

    bl_idname = "mesh.atlas_diamond_warp"
    bl_label = "Ctrl+T Cage Warp"
    bl_options = {"REGISTER", "UNDO"}

    basis: EnumProperty(
        name="Reference Plane",
        items=[
            ("VIEW", "View (Screen)", "Deform relative to current 3D Viewport camera"),
            ("X", "X Face (YZ)", "Deform looking at X face"),
            ("Y", "Y Face (XZ)", "Deform looking at Y face"),
            ("Z", "Z Face (XY)", "Deform looking from top Z face"),
        ],
        default="VIEW",
    )
    top_scale: FloatProperty(name="Top Width", default=1.0, min=-2.0, max=4.0)
    top_skew: FloatProperty(name="Top Skew", default=0.0, min=-4.0, max=4.0)
    bottom_scale: FloatProperty(name="Bottom Width", default=1.0, min=-2.0, max=4.0)
    bottom_skew: FloatProperty(name="Bottom Skew", default=0.0, min=-4.0, max=4.0)

    _vert_indices = None
    _orig_coords = None
    _uv_params = None
    _u_axis = None
    _v_axis = None
    _w_axis = None
    _w_mid = 0.0
    _init_corners = None
    _corners = None
    _snapshot_corners = None
    _cage_history = None
    _active_handle = "TOP"
    _sub_mode = "IDLE"
    _axis_lock = None
    _num_buf = ""
    _start_mouse_2d = Vector((0.0, 0.0))
    _start_mouse_uv = (0.0, 0.0)
    _view_area = None

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and context.edit_object is not None

    def _safe_redraw(self, context):
        area = self._view_area or getattr(context, "area", None)
        if area:
            area.tag_redraw()

    def _init_basis_from_orig(self, context):
        obj = context.edit_object
        u_ax, v_ax, w_ax = _get_basis_axes(context, obj, self.basis)
        self._u_axis, self._v_axis, self._w_axis = u_ax, v_ax, w_ax

        us = [p.dot(u_ax) for p in self._orig_coords]
        vs = [p.dot(v_ax) for p in self._orig_coords]
        ws = [p.dot(w_ax) for p in self._orig_coords]
        u_min, u_max = min(us), max(us)
        v_min, v_max = min(vs), max(vs)
        span_u = max(u_max - u_min, 1e-5)
        span_v = max(v_max - v_min, 1e-5)
        self._w_mid = 0.5 * (min(ws) + max(ws))
        self._uv_params = [((u - u_min) / span_u, (v - v_min) / span_v, w) for u, v, w in zip(us, vs, ws)]
        self._init_corners = {
            "BL": (u_min, v_min),
            "BR": (u_max, v_min),
            "TR": (u_max, v_max),
            "TL": (u_min, v_max),
        }
        self._corners = dict(self._init_corners)

    def _sync_mesh_and_overlay(self, context, final_update: bool = False):
        obj = context.edit_object
        if obj is None:
            return
        bm = bmesh.from_edit_mesh(obj.data)
        _apply_cage_to_mesh(
            bm,
            self._vert_indices,
            self._uv_params,
            self._corners,
            self._u_axis,
            self._v_axis,
            self._w_axis,
        )
        bmesh.update_edit_mesh(obj.data, loop_triangles=final_update, destructive=False)
        global _cage_state
        _cage_state = {
            "obj": obj,
            "u_axis": self._u_axis,
            "v_axis": self._v_axis,
            "w_axis": self._w_axis,
            "w_mid": self._w_mid,
            "corners": self._corners,
            "active_handle": self._active_handle,
        }

    def _mouse_to_window_2d(self, context, event) -> Vector:
        area, region, _rv3d = _get_view3d_context(context)
        if region:
            return Vector((float(event.mouse_x - region.x), float(event.mouse_y - region.y)))
        return Vector((float(event.mouse_region_x), float(event.mouse_region_y)))

    def _mouse_to_uv(self, context, mouse_xy: Vector) -> tuple[float, float]:
        _area, region, rv3d = _get_view3d_context(context)
        obj = context.edit_object
        if region is None or rv3d is None or obj is None:
            return (0.0, 0.0)
        mw = obj.matrix_world
        ray_orig = region_2d_to_origin_3d(region, rv3d, mouse_xy)
        ray_dir = region_2d_to_vector_3d(region, rv3d, mouse_xy)
        plane_pt = mw @ (self._w_axis * self._w_mid)
        plane_nrm = (mw.to_3x3() @ self._w_axis).normalized()
        # Prevent grazing-angle explosion (giraffe spike) when camera looks edge-on
        if abs(ray_dir.dot(plane_nrm)) < 0.08:
            return self._start_mouse_uv
        hit = intersect_line_plane(ray_orig, ray_orig + ray_dir, plane_pt, plane_nrm)
        if hit is None:
            return self._start_mouse_uv
        pt_local = mw.inverted_safe() @ hit
        return (pt_local.dot(self._u_axis), pt_local.dot(self._v_axis))

    def _pick_handle(self, context, mouse_xy: Vector) -> str | None:
        _area, region, rv3d = _get_view3d_context(context)
        obj = context.edit_object
        if region is None or rv3d is None or obj is None:
            return None
        mw = obj.matrix_world

        pts_2d = {}
        for k, (uv_u, uv_v) in self._corners.items():
            w_pt = mw @ (self._u_axis * uv_u + self._v_axis * uv_v + self._w_axis * self._w_mid)
            p2 = location_3d_to_region_2d(region, rv3d, w_pt)
            if p2 is not None:
                pts_2d[k] = p2

        for k, p2 in pts_2d.items():
            if (mouse_xy - p2).length <= 16.0:
                return k

        edge_pairs = (("TOP", "TL", "TR"), ("BOTTOM", "BL", "BR"), ("LEFT", "BL", "TL"), ("RIGHT", "BR", "TR"))
        best_edge = None
        best_d = 16.0
        for ename, c0, c1 in edge_pairs:
            if c0 in pts_2d and c1 in pts_2d:
                d = _dist_point_to_segment_2d(mouse_xy, pts_2d[c0], pts_2d[c1])
                if d < best_d:
                    best_d = d
                    best_edge = ename
        return best_edge

    def _update_header(self, context):
        area = self._view_area or getattr(context, "area", None)
        if area:
            lock_txt = f" Lock:{self._axis_lock}" if self._axis_lock else ""
            num_txt = f" Val:{self._num_buf}" if self._num_buf else ""
            area.header_text_set(
                f"[{self.basis}] Handle:{self._active_handle} Mode:{self._sub_mode}{lock_txt}{num_txt} | "
                "Click/Drag Edge or Corner | G/S/R (+X/Y/Z/Num) | V/X/Y/Z:Plane | Enter:Confirm | Esc:Cancel"
            )

    def _apply_submode_delta(self, context, mouse_xy: Vector):
        keys = HANDLE_MAP[self._active_handle]
        base = self._snapshot_corners
        new_c = dict(base)

        pu = sum(base[k][0] for k in keys) / len(keys)
        pv = sum(base[k][1] for k in keys) / len(keys)

        # Map X / Y / Z lock onto (u, v) plane cleanly
        lock_u = self._axis_lock in {None, "X"}
        lock_v = self._axis_lock in {None, "Y", "Z"}
        if self._axis_lock == "X":
            lock_v = False
        elif self._axis_lock in {"Y", "Z"}:
            lock_u = False

        if self._sub_mode in {"DRAG", "G"}:
            if self._num_buf:
                try:
                    val = float(self._num_buf)
                except ValueError:
                    val = 0.0
                du = val if lock_u and not lock_v else (val if lock_u and lock_v else 0.0)
                dv = val if lock_v and not lock_u else 0.0
            else:
                cur_u, cur_v = self._mouse_to_uv(context, mouse_xy)
                du = (cur_u - self._start_mouse_uv[0]) if lock_u else 0.0
                dv = (cur_v - self._start_mouse_uv[1]) if lock_v else 0.0
            for k in keys:
                new_c[k] = (base[k][0] + du, base[k][1] + dv)

        elif self._sub_mode == "S":
            if self._num_buf:
                try:
                    scale = float(self._num_buf)
                except ValueError:
                    scale = 1.0
            else:
                d_px = (mouse_xy.x - self._start_mouse_2d.x) + (mouse_xy.y - self._start_mouse_2d.y)
                scale = max(-2.0, 1.0 + d_px * 0.006)
            sx = scale if lock_u else 1.0
            sy = scale if lock_v else 1.0
            for k in keys:
                new_c[k] = (pu + (base[k][0] - pu) * sx, pv + (base[k][1] - pv) * sy)

        elif self._sub_mode == "R":
            if self._num_buf:
                try:
                    ang = math.radians(float(self._num_buf))
                except ValueError:
                    ang = 0.0
            else:
                ang = (mouse_xy.x - self._start_mouse_2d.x) * 0.01
            ca, sa = math.cos(ang), math.sin(ang)
            for k in keys:
                dx = base[k][0] - pu
                dy = base[k][1] - pv
                new_c[k] = (pu + dx * ca - dy * sa, pv + dx * sa + dy * ca)

        self._corners = new_c
        self._sync_mesh_and_overlay(context, final_update=False)

    def invoke(self, context, event):
        global _draw_handle
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        verts = [v for v in bm.verts if v.select]
        if not verts:
            self.report({"WARNING"}, "Select vertices, edges, or faces in Edit Mode first.")
            return {"CANCELLED"}

        self._view_area, _r, _rv = _get_view3d_context(context)
        self._vert_indices = [v.index for v in verts]
        self._orig_coords = [v.co.copy() for v in verts]
        self._init_basis_from_orig(context)
        self._cage_history = []
        self._active_handle = "TOP"
        self._sub_mode = "IDLE"
        self._axis_lock = None
        self._num_buf = ""
        self._sync_mesh_and_overlay(context, final_update=False)
        self._update_header(context)

        if not bpy.app.background:
            if _draw_handle is None:
                _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_cage_overlay, (), "WINDOW", "POST_VIEW")
            global _hud_handle, _active_op_ref
            _active_op_ref = self
            if _hud_handle is None:
                _hud_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_hud_overlay, (), "WINDOW", "POST_PIXEL")

        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _cleanup_modal(self, context):
        global _draw_handle, _hud_handle, _cage_state, _active_op_ref
        _cage_state = None
        _active_op_ref = None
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
        area = self._view_area or getattr(context, "area", None)
        if area:
            try:
                area.header_text_set(None)
                area.tag_redraw()
            except Exception:
                pass

    def _restore_original_mesh(self, context):
        obj = context.edit_object
        if obj is None or not self._vert_indices or not self._orig_coords:
            return
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        num_verts = len(bm.verts)
        for v_idx, co in zip(self._vert_indices, self._orig_coords):
            if v_idx < num_verts:
                bm.verts[v_idx].co = co
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)

    def modal(self, context, event):
        try:
            return self._modal_inner(context, event)
        except Exception as exc:
            self._restore_original_mesh(context)
            self._cleanup_modal(context)
            self.report({"ERROR"}, f"Cage Warp recovered from error: {exc}")
            return {"CANCELLED"}

    def _modal_inner(self, context, event):
        if _cage_state is None:
            self._cleanup_modal(context)
            return {"FINISHED"}

        mouse_xy = self._mouse_to_window_2d(context, event)

        if self._sub_mode != "IDLE":
            if event.type == "MOUSEMOVE" and not self._num_buf:
                self._apply_submode_delta(context, mouse_xy)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            if event.type in {"X", "Y", "Z"} and event.value == "PRESS" and self._sub_mode in {"G", "S"}:
                self._axis_lock = None if self._axis_lock == event.type else event.type
                self._apply_submode_delta(context, mouse_xy)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            if event.value == "PRESS" and event.unicode and event.unicode in "0123456789.-":
                self._num_buf += event.unicode
                self._apply_submode_delta(context, mouse_xy)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            if event.type == "BACK_SPACE" and event.value == "PRESS":
                self._num_buf = self._num_buf[:-1]
                self._apply_submode_delta(context, mouse_xy)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            if (
                (self._sub_mode == "DRAG" and event.type == "LEFTMOUSE" and event.value == "RELEASE")
                or (self._sub_mode != "DRAG" and event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "PRESS")
            ):
                if self._cage_history is not None and self._snapshot_corners is not None:
                    self._cage_history.append(dict(self._snapshot_corners))
                self._sub_mode = "IDLE"
                self._axis_lock = None
                self._num_buf = ""
                self._sync_mesh_and_overlay(context, final_update=True)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
                self._corners = dict(self._snapshot_corners)
                self._sub_mode = "IDLE"
                self._axis_lock = None
                self._num_buf = ""
                self._sync_mesh_and_overlay(context, final_update=False)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}

            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            hit = self._pick_handle(context, mouse_xy)
            if hit:
                self._active_handle = hit
                self._snapshot_corners = dict(self._corners)
                self._start_mouse_2d = mouse_xy
                self._start_mouse_uv = self._mouse_to_uv(context, mouse_xy)
                self._sub_mode = "DRAG"
                self._axis_lock = None
                self._num_buf = ""
                self._sync_mesh_and_overlay(context, final_update=False)
                self._update_header(context)
                self._safe_redraw(context)
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type in {"G", "S", "R"} and event.value == "PRESS":
            self._snapshot_corners = dict(self._corners)
            self._start_mouse_2d = mouse_xy
            self._start_mouse_uv = self._mouse_to_uv(context, mouse_xy)
            self._sub_mode = event.type
            self._axis_lock = None
            self._num_buf = ""
            self._update_header(context)
            self._safe_redraw(context)
            return {"RUNNING_MODAL"}

        if event.type in {"ONE", "TWO", "THREE", "FOUR"} and event.value == "PRESS":
            self._active_handle = {"ONE": "TOP", "TWO": "BOTTOM", "THREE": "LEFT", "FOUR": "RIGHT"}[event.type]
            self._sync_mesh_and_overlay(context, final_update=False)
            self._update_header(context)
            self._safe_redraw(context)
            return {"RUNNING_MODAL"}

        if event.type == "Z" and event.ctrl and event.value == "PRESS":
            if self._cage_history:
                self._corners = self._cage_history.pop()
                self._sync_mesh_and_overlay(context, final_update=True)
                self._update_header(context)
                self._safe_redraw(context)
                self.report({"INFO"}, f"Cage Undo ({len(self._cage_history)} step(s) left)")
            return {"RUNNING_MODAL"}

        if event.type in {"X", "Y", "Z", "V"} and event.value == "PRESS":
            self.basis = "VIEW" if event.type == "V" else event.type
            self._init_basis_from_orig(context)
            self._sync_mesh_and_overlay(context, final_update=False)
            self._update_header(context)
            self._safe_redraw(context)
            return {"RUNNING_MODAL"}

        if event.type in {"RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            self._sync_mesh_and_overlay(context, final_update=True)
            self._cleanup_modal(context)
            return {"FINISHED"}

        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            self._restore_original_mesh(context)
            self._cleanup_modal(context)
            return {"CANCELLED"}

        return {"PASS_THROUGH"}

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        verts = [v for v in bm.verts if v.select]
        if not verts:
            self.report({"WARNING"}, "Select vertices, edges, or faces in Edit Mode first.")
            return {"CANCELLED"}

        if self._corners and self._uv_params and self._vert_indices and len(verts) == len(self._vert_indices):
            self._sync_mesh_and_overlay(context, final_update=True)
            return {"FINISHED"}

        self._vert_indices = [v.index for v in verts]
        self._orig_coords = [v.co.copy() for v in verts]
        self._init_basis_from_orig(context)
        u_min, v_min = self._init_corners["BL"]
        u_max, v_max = self._init_corners["TR"]
        u_c = 0.5 * (u_min + u_max)
        half_u = 0.5 * (u_max - u_min)
        self._corners = {
            "BL": (u_c - half_u * self.bottom_scale + self.bottom_skew * half_u, v_min),
            "BR": (u_c + half_u * self.bottom_scale + self.bottom_skew * half_u, v_min),
            "TR": (u_c + half_u * self.top_scale + self.top_skew * half_u, v_max),
            "TL": (u_c - half_u * self.top_scale + self.top_skew * half_u, v_max),
        }
        self._sync_mesh_and_overlay(context, final_update=True)
        return {"FINISHED"}


class MESH_OT_atlas_cage_stop(bpy.types.Operator):
    """Turn off Ctrl+T Cage mode and return to normal Edit Mode"""

    bl_idname = "mesh.atlas_cage_stop"
    bl_label = "Exit Cage (Normal Mode)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        global _draw_handle, _hud_handle, _cage_state, _active_op_ref
        _cage_state = None
        _active_op_ref = None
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
        for area in context.screen.areas if context.screen else []:
            if area.type == "VIEW_3D":
                area.header_text_set(None)
                area.tag_redraw()
        self.report({"INFO"}, "Exited Ctrl+T Cage -> Normal Edit Mode.")
        return {"FINISHED"}


class VIEW3D_PT_atlas_diamond_warp(bpy.types.Panel):
    bl_label = "Ctrl+T Cage Warp"
    bl_idname = "VIEW3D_PT_atlas_diamond_warp"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def draw(self, context):
        layout = self.layout
        if _cage_state is not None:
            box = layout.box()
            box.label(text="Cage Mode Active", icon="MOD_SIMPLEDEFORM")
            r_exit = box.row()
            r_exit.scale_y = 1.4
            r_exit.operator("mesh.atlas_cage_stop", text="Exit Cage (Normal)", icon="CANCEL")
            box.label(text="Enter: Apply | Esc: Cancel")
            return

        row = layout.row()
        row.scale_y = 1.3
        row.operator("mesh.atlas_diamond_warp", text="Ctrl+T Cage Warp", icon="MOD_SIMPLEDEFORM")

        col = layout.column(align=True)
        for label, basis in (("View", "VIEW"), ("X Face", "X"), ("Y Face", "Y"), ("Z Face", "Z")):
            op = col.operator("mesh.atlas_diamond_warp", text=f"Cage ({label})")
            op.basis = basis


classes = (MESH_OT_atlas_diamond_warp, MESH_OT_atlas_cage_stop, VIEW3D_PT_atlas_diamond_warp)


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

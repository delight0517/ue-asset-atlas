bl_info = {
    "name": "Continuous Mesh Stitch & Clean Split",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Edit Mode > Mesh / Ctrl+Alt+J",
    "description": "Stitch touching/intersecting faces into one continuous mesh, preserve normals, and split 5+ gons cleanly into quads/beauty triangles",
    "category": "Mesh",
}

import math
import bpy
import bmesh
from mathutils import Vector
from bpy.props import BoolProperty, FloatProperty

_addon_keymaps = []


def _snapshot_face_normals(bm):
    """Capture (centroid, normal) for every valid face before topological edits."""
    refs = []
    for f in bm.faces:
        if f.is_valid and f.calc_area() > 1e-10 and f.normal.length_squared > 1e-10:
            refs.append((f.calc_center_median().copy(), f.normal.copy()))
    return refs


def _restore_face_normals(bm, refs):
    """Flip any face whose normal reversed relative to the closest original face."""
    if not refs:
        return 0
    flipped = 0
    for f in bm.faces:
        if not f.is_valid or f.normal.length_squared < 1e-10:
            continue
        c = f.calc_center_median()
        n = f.normal
        # Find nearest original face centroid (preferring nearly coplanar orientation)
        best_ref = min(
            refs,
            key=lambda item: (item[0] - c).length_squared
            + (0.0 if abs(item[1].dot(n)) > 0.7 else 1.0),
        )
        if n.dot(best_ref[1]) < -1e-4:
            f.normal_flip()
            flipped += 1
    return flipped


def _split_t_junction_edges(bm, dist_tol: float) -> int:
    """Split edges where another vertex touches the interior of the edge (T-junction)."""
    tol_sq = dist_tol * dist_tol
    splits = 0
    for _pass in range(3):
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        did_split = False
        # Snapshot edge list for this pass
        edges = [e for e in bm.edges if e.is_valid]
        for e in edges:
            if not e.is_valid:
                continue
            v0, v1 = e.verts[0], e.verts[1]
            p0, p1 = v0.co, v1.co
            seg = p1 - p0
            seg_len_sq = seg.length_squared
            if seg_len_sq < 1e-12:
                continue
            bmin_x = min(p0.x, p1.x) - dist_tol
            bmax_x = max(p0.x, p1.x) + dist_tol
            bmin_y = min(p0.y, p1.y) - dist_tol
            bmax_y = max(p0.y, p1.y) + dist_tol
            bmin_z = min(p0.z, p1.z) - dist_tol
            bmax_z = max(p0.z, p1.z) + dist_tol
            for v in bm.verts:
                if not v.is_valid or v == v0 or v == v1:
                    continue
                co = v.co
                if not (
                    bmin_x <= co.x <= bmax_x
                    and bmin_y <= co.y <= bmax_y
                    and bmin_z <= co.z <= bmax_z
                ):
                    continue
                t = (co - p0).dot(seg) / seg_len_sq
                if t <= 0.001 or t >= 0.999:
                    continue
                proj = p0 + seg * t
                if (co - proj).length_squared <= tol_sq:
                    bmesh.utils.edge_split(e, v0, t)
                    splits += 1
                    did_split = True
                    break
        if not did_split:
            break
    return splits


def _face_2d_basis(face):
    """Return (origin, u_axis, v_axis) for projecting a face into 2D."""
    n = face.normal.normalized() if face.normal.length_squared > 1e-10 else Vector((0, 0, 1))
    ref = Vector((0, 0, 1)) if abs(n.z) < 0.9 else Vector((1, 0, 0))
    u = ref.cross(n).normalized()
    v = n.cross(u).normalized()
    origin = face.verts[0].co
    return origin, u, v


def _proj_2d(pt, origin, u, v):
    d = pt - origin
    return (d.dot(u), d.dot(v))


def _point_in_poly_2d(px, py, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _segments_cross_2d(a, b, c, d):
    def _ccw(p1, p2, p3):
        return (p3[1] - p1[1]) * (p2[0] - p1[0]) > (p2[1] - p1[1]) * (p3[0] - p1[0])

    return _ccw(a, c, d) != _ccw(b, c, d) and _ccw(a, b, c) != _ccw(a, b, d)


def _split_ngons_axis_aligned(bm, angle_tol_deg: float = 2.5) -> int:
    """Split 5+ gons along clean horizontal/vertical/edge-aligned chords before triangulation."""
    cos_tol = math.cos(math.radians(angle_tol_deg))
    splits = 0
    for _pass in range(16):
        ngons = [f for f in bm.faces if f.is_valid and len(f.verts) >= 5]
        if not ngons:
            break
        did_split = False
        for face in ngons:
            if not face.is_valid or len(face.verts) < 5 or face.normal.length_squared < 1e-10:
                continue
            origin, u_ax, v_ax = _face_2d_basis(face)
            verts = [lp.vert for lp in face.loops]
            pts = [_proj_2d(v.co, origin, u_ax, v_ax) for v in verts]
            nv = len(verts)

            # Collect candidate aligned directions: world X/Y/Z projected + existing face edges
            edge_dirs = []
            for i in range(nv):
                p0, p1 = pts[i], pts[(i + 1) % nv]
                dx, dy = p1[0] - p0[0], p1[1] - p0[1]
                ln = math.hypot(dx, dy)
                if ln > 1e-6:
                    edge_dirs.append((dx / ln, dy / ln))
            for w_ax in (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))):
                du, dv = w_ax.dot(u_ax), w_ax.dot(v_ax)
                ln = math.hypot(du, dv)
                if ln > 0.2:
                    edge_dirs.append((du / ln, dv / ln))

            best_pair = None
            best_len_sq = float("inf")
            for i in range(nv):
                for j in range(i + 2, nv):
                    if i == 0 and j == nv - 1:
                        continue
                    pa, pb = pts[i], pts[j]
                    dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                    ln_sq = dx * dx + dy * dy
                    if ln_sq < 1e-10 or ln_sq >= best_len_sq:
                        continue
                    ln = math.sqrt(ln_sq)
                    ux, uy = dx / ln, dy / ln
                    if not any(abs(ux * ex + uy * ey) >= cos_tol for ex, ey in edge_dirs):
                        continue
                    mx, my = 0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1])
                    if not _point_in_poly_2d(mx, my, pts):
                        continue
                    # Reject if chord crosses any non-incident boundary edge
                    crosses = False
                    for k in range(nv):
                        k2 = (k + 1) % nv
                        if k in (i, j) or k2 in (i, j):
                            continue
                        if _segments_cross_2d(pa, pb, pts[k], pts[k2]):
                            crosses = True
                            break
                    if not crosses:
                        best_pair = (verts[i], verts[j])
                        best_len_sq = ln_sq

            if best_pair is not None:
                try:
                    bmesh.utils.face_split(face, best_pair[0], best_pair[1])
                    splits += 1
                    did_split = True
                except Exception:
                    pass
        if not did_split:
            break
    return splits


class MESH_OT_continuous_stitch_and_split(bpy.types.Operator):
    """Intersect & weld touching faces into one continuous mesh, preserve normals, and split 5+ gons cleanly."""

    bl_idname = "mesh.continuous_stitch_and_split"
    bl_label = "Continuous Stitch & Clean Split"
    bl_description = (
        "닿아 있거나 교차하는 면들을 하나의 연속된 메시로 잇고, "
        "면 뒤집힘 없이 5각형 이상을 수평/수직 사각형 또는 예쁜 삼각형으로 분할합니다"
    )
    bl_options = {"REGISTER", "UNDO"}

    weld_distance: FloatProperty(
        name="Weld Distance",
        default=0.0005,
        min=1e-6,
        max=0.1,
        precision=5,
        description="Distance threshold for welding touching vertices and T-junctions",
    )
    preserve_normals: BoolProperty(
        name="Preserve Normals",
        default=True,
        description="Prevent faces from flipping relative to their pre-stitch orientation",
    )
    split_ngons: BoolProperty(
        name="No 5+ Gons (Quad / Beauty Tri)",
        default=True,
        description="Split all 5+ gons into clean axis-aligned quads and beauty triangles",
    )
    selected_only: BoolProperty(
        name="Selected vs Unselected",
        default=False,
        description="In Edit Mode with partial selection, intersect selected faces against unselected faces",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        start_mode = obj.mode

        # If in Object Mode with multiple selected meshes, join them first
        if start_mode == "OBJECT":
            mesh_objs = [o for o in context.selected_objects if o.type == "MESH"]
            if len(mesh_objs) > 1:
                bpy.ops.object.join()
                obj = context.active_object

        if obj.mode != "EDIT":
            bpy.ops.object.mode_set(mode="EDIT")

        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        normal_refs = _snapshot_face_normals(bm) if self.preserve_normals else []

        has_partial_sel = any(f.select for f in bm.faces) and not all(f.select for f in bm.faces)
        bmesh.update_edit_mesh(obj.data)

        # 1. Intersect touching/crossing faces
        try:
            if self.selected_only and has_partial_sel:
                bpy.ops.mesh.intersect(mode="SELECT_UNSELECT", separate_mode="NONE", solver="EXACT")
            else:
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.mesh.intersect(mode="SELECT", separate_mode="NONE", solver="EXACT")
        except Exception:
            pass

        # 2. Split T-junctions & weld touching vertices into one continuous mesh
        bm = bmesh.from_edit_mesh(obj.data)
        t_splits = _split_t_junction_edges(bm, self.weld_distance)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=self.weld_distance)

        if self.preserve_normals:
            _restore_face_normals(bm, normal_refs)

        # 3. Cleanly split 5+ gons: axis-aligned quads first, then BEAUTY triangles
        axis_splits = 0
        tri_splits = 0
        if self.split_ngons:
            axis_splits = _split_ngons_axis_aligned(bm)
            remaining_ngons = [f for f in bm.faces if f.is_valid and len(f.verts) >= 5]
            if remaining_ngons:
                res_tri = bmesh.ops.triangulate(
                    bm,
                    faces=remaining_ngons,
                    quad_method="BEAUTY",
                    ngon_method="BEAUTY",
                )
                tri_splits = len(res_tri.get("faces", []))
            if self.preserve_normals:
                _restore_face_normals(bm, normal_refs)

        bm.normal_update()
        ngons_left = sum(1 for f in bm.faces if f.is_valid and len(f.verts) >= 5)
        bmesh.update_edit_mesh(obj.data)

        self.report(
            {"INFO"},
            f"Continuous Stitch 완료 (T-split: {t_splits}, Quad-split: {axis_splits}, "
            f"Beauty-tri: {tri_splits}, 남은 5+각: {ngons_left})",
        )
        return {"FINISHED"}


class VIEW3D_PT_continuous_mesh_stitch(bpy.types.Panel):
    bl_label = "Continuous Mesh Stitch"
    bl_idname = "VIEW3D_PT_continuous_mesh_stitch"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="닿은 면 이어붙이기 · 5+각 분할", icon="MOD_BOOLEAN")
        op = box.operator(
            MESH_OT_continuous_stitch_and_split.bl_idname,
            text="Continuous Stitch & Split (Ctrl+Alt+J)",
            icon="AUTOMERGE_ON",
        )
        op.preserve_normals = True
        op.split_ngons = True


def _draw_mesh_menu_stitch(self, context):
    self.layout.separator()
    self.layout.operator(
        MESH_OT_continuous_stitch_and_split.bl_idname,
        text="Continuous Stitch & Clean Split",
        icon="AUTOMERGE_ON",
    )


_CLASSES = (
    MESH_OT_continuous_stitch_and_split,
    VIEW3D_PT_continuous_mesh_stitch,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_edit_mesh.append(_draw_mesh_menu_stitch)
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="Mesh", space_type="EMPTY")
        kmi = km.keymap_items.new(
            MESH_OT_continuous_stitch_and_split.bl_idname,
            type="J",
            value="PRESS",
            ctrl=True,
            alt=True,
        )
        _addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in _addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _addon_keymaps.clear()
    bpy.types.VIEW3D_MT_edit_mesh.remove(_draw_mesh_menu_stitch)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

"""Face filling for Substance Painter Mode: paint boundary lines, bucket fill,
selected-face fill and black/white swapping for mask work.

A paint boundary is a boolean edge attribute of its own. It is marked like Mark
Sharp, but it changes neither shading nor UVs; only the bucket fill reads it.
"""

import math

import bmesh
import bpy
from mathutils import Color

BOUNDARY_ATTRIBUTE = "atlas_paint_boundary"

_hooks = {}
_draw_handle = None
_line_cache = {}
_wire_handles = []
_wire_cache = {}

POLYGON_LINE_COLOR = (0.95, 0.22, 0.18, 0.9)
_revision = 0


# ---------------------------------------------------------------- boundary lines

def mark_boundary(obj, action):
    """MARK / CLEAR the selected edges, or CLEAR_ALL. Edit Mode. Returns the edge count."""
    global _revision
    bm = bmesh.from_edit_mesh(obj.data)
    layer = bm.edges.layers.bool.get(BOUNDARY_ATTRIBUTE)
    if layer is None:
        if action != "MARK":
            return 0
        layer = bm.edges.layers.bool.new(BOUNDARY_ATTRIBUTE)
    count = 0
    for edge in bm.edges:
        if action == "CLEAR_ALL":
            if edge[layer]:
                edge[layer] = False
                count += 1
        elif edge.select:
            edge[layer] = action == "MARK"
            count += 1
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    _revision += 1
    return count


def flood_faces(bm, start_face, uv_layer=None):
    """Faces reachable from start_face without crossing a paint boundary.

    With uv_layer the flood also stops where the two faces are split in UV space.
    """
    boundary = bm.edges.layers.bool.get(BOUNDARY_ATTRIBUTE)
    found = {start_face}
    queue = [start_face]
    while queue:
        face = queue.pop()
        for edge in face.edges:
            if boundary is not None and edge[boundary]:
                continue
            for other in edge.link_faces:
                if other in found or other.hide:
                    continue
                if uv_layer is not None and not _uv_joined(face, other, edge, uv_layer):
                    continue
                found.add(other)
                queue.append(other)
    return found


def _uv_joined(face_a, face_b, edge, uv_layer):
    for vert in edge.verts:
        uv_a = next(loop[uv_layer].uv for loop in face_a.loops if loop.vert == vert)
        uv_b = next(loop[uv_layer].uv for loop in face_b.loops if loop.vert == vert)
        if (uv_a - uv_b).length_squared > 1e-9:
            return False
    return True


# ---------------------------------------------------------------- rasterizing

def face_triangles(mesh, face_indices):
    uv_layer = mesh.uv_layers.active
    if uv_layer is None:
        return []
    uvs = uv_layer.uv
    triangles = []
    for index in face_indices:
        loops = mesh.polygons[index].loop_indices
        first = tuple(uvs[loops[0]].vector)
        for i in range(1, len(loops) - 1):
            triangles.append((first, tuple(uvs[loops[i]].vector), tuple(uvs[loops[i + 1]].vector)))
    return triangles


def neighbor_triangles(mesh, face_indices):
    """UV triangles of the unfilled faces touching the filled ones (never bled into)."""
    filled = set(face_indices)
    verts = {v for index in filled for v in mesh.polygons[index].vertices}
    return face_triangles(mesh, [
        polygon.index for polygon in mesh.polygons
        if polygon.index not in filled and not verts.isdisjoint(polygon.vertices)
    ])


def _coverage(triangles, width, height):
    import numpy as np

    mask = np.zeros((height, width), dtype=bool)
    for (u0, v0), (u1, v1), (u2, v2) in triangles:
        x0, y0 = u0 * width, v0 * height
        x1, y1 = u1 * width, v1 * height
        x2, y2 = u2 * width, v2 * height
        area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
        if abs(area) < 1e-6:
            continue
        xmin = max(0, int(math.floor(min(x0, x1, x2))))
        xmax = min(width - 1, int(math.ceil(max(x0, x1, x2))))
        ymin = max(0, int(math.floor(min(y0, y1, y2))))
        ymax = min(height - 1, int(math.ceil(max(y0, y1, y2))))
        if xmax < xmin or ymax < ymin:
            continue
        gx = np.arange(xmin, xmax + 1, dtype=np.float32) + 0.5
        gy = (np.arange(ymin, ymax + 1, dtype=np.float32) + 0.5)[:, None]
        sign = 1.0 if area > 0.0 else -1.0
        inside = (
            (sign * ((x1 - x0) * (gy - y0) - (y1 - y0) * (gx - x0)) >= -1e-4)
            & (sign * ((x2 - x1) * (gy - y1) - (y2 - y1) * (gx - x1)) >= -1e-4)
            & (sign * ((x0 - x2) * (gy - y2) - (y0 - y2) * (gx - x2)) >= -1e-4)
        )
        mask[ymin:ymax + 1, xmin:xmax + 1] |= inside
    return mask


def rasterize(image, triangles, rgb, bleed_px=2, protect=()):
    """Paint rgb into the triangles, padding by bleed_px except over `protect`."""
    import numpy as np

    if image is None or not triangles:
        return 0
    width, height = int(image.size[0]), int(image.size[1])
    if width <= 0 or height <= 0:
        return 0
    core = _coverage(triangles, width, height)
    if not core.any():
        return 0
    mask = core
    for _ in range(max(0, int(bleed_px))):
        grown = mask.copy()
        grown[1:, :] |= mask[:-1, :]
        grown[:-1, :] |= mask[1:, :]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        mask = grown
    if protect:
        mask = core | (mask & ~_coverage(protect, width, height))
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape((height, width, 4))
    pixels[mask, :3] = [min(1.0, max(0.0, float(channel))) for channel in rgb]
    pixels[mask, 3] = 1.0
    image.pixels.foreach_set(pixels.ravel())
    return int(np.count_nonzero(mask))


# ---------------------------------------------------------------- colors

def _is_mask_target(scene, image, target_kind):
    if target_kind == "UCUPAINT":
        return True
    if target_kind == "OPEN_PAINTER":
        return bool(getattr(getattr(scene, "open_painter", None), "paint_mask", False))
    if image is None:
        return False
    return image.colorspace_settings.name == "Non-Color" or "mask" in image.name.lower()


def _color_owners(tool_settings):
    paint = getattr(tool_settings, "image_paint", None)
    brush = getattr(paint, "brush", None)
    unified = (getattr(paint, "unified_paint_settings", None)
               or getattr(tool_settings, "unified_paint_settings", None))
    return brush, unified


def paint_rgb(context, image, target_kind):
    """The color to write: a gray value on masks, the brush color elsewhere."""
    scene = context.scene
    value = float(scene.atlas_polygon_fill_value)
    if _is_mask_target(scene, image, target_kind):
        if target_kind == "OPEN_PAINTER":
            value = float(getattr(scene.open_painter, "paint_value", value))
        return (value, value, value)
    brush, unified = _color_owners(scene.tool_settings)
    owner = unified if unified is not None and unified.use_unified_color else brush
    if owner is None:
        return (value, value, value)
    color = Color(owner.color[:3])
    # Blender 5 stores brush colors scene-linear, older versions already in sRGB.
    linear = owner.bl_rna.properties["color"].subtype == "COLOR"
    wants_linear = image.is_float or image.colorspace_settings.name != "sRGB"
    if linear and not wants_linear:
        color = color.from_scene_linear_to_srgb()
    elif not linear and wants_linear:
        color = color.from_srgb_to_scene_linear()
    return tuple(color)


def invert_mask_color(context):
    """X while painting a mask: swap white and black for brush and fill together.

    Returns the new value, or None when the paint target is not a mask.
    """
    scene = context.scene
    image, target_kind, _ = _hooks["resolve_target"](context)
    if not _is_mask_target(scene, image, target_kind):
        return None
    current = float(scene.atlas_polygon_fill_value)
    if target_kind == "OPEN_PAINTER":
        current = float(getattr(scene.open_painter, "paint_value", current))
    value = 0.0 if current >= 0.5 else 1.0
    scene.atlas_polygon_fill_value = value
    if target_kind == "OPEN_PAINTER":
        scene.open_painter.paint_value = value
    for owner in _color_owners(scene.tool_settings):
        if owner is not None:
            owner.color = (value, value, value)
            owner.secondary_color = (1.0 - value,) * 3
    return value


# ---------------------------------------------------------------- operators

class MESH_OT_atlas_paint_boundary(bpy.types.Operator):
    """칠하기 경계선: 버킷 채우기가 이 선을 넘지 않습니다 (seam, sharp와 별개)"""

    bl_idname = "mesh.atlas_paint_boundary"
    bl_label = "Paint Boundary"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.EnumProperty(items=[
        ("MARK", "Mark", ""), ("CLEAR", "Clear", ""), ("CLEAR_ALL", "Clear All", "")])

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        count = mark_boundary(context.active_object, self.action)
        if not count:
            self.report({"WARNING"}, "에지를 먼저 선택하세요.")
            return {"CANCELLED"}
        verb = "지정" if self.action == "MARK" else "해제"
        self.report({"INFO"}, f"칠하기 경계선 {count}개 {verb}")
        if context.area:
            context.area.tag_redraw()
        return {"FINISHED"}


class PAINT_OT_atlas_fill_faces(bpy.types.Operator):
    """선택한 면만 현재 색(마스크면 흰색/검정)으로 채웁니다"""

    bl_idname = "paint.atlas_fill_faces"
    bl_label = "Fill Selected Faces"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(getattr(context.scene, "substance_painter_mode", False)
                    and obj is not None and obj.type == "MESH")

    def execute(self, context):
        obj = context.active_object
        if obj.mode == "EDIT":
            obj.update_from_editmode()
        mesh = obj.data
        faces = [p.index for p in mesh.polygons if p.select and not p.hide]
        if not faces:
            self.report({"WARNING"}, "칠할 면을 먼저 선택하세요.")
            return {"CANCELLED"}
        if mesh.uv_layers.active is None:
            self.report({"WARNING"}, "UV가 없습니다. 먼저 Unwrap 하세요.")
            return {"CANCELLED"}
        image, target_kind, texture_set = _hooks["resolve_target"](context)
        if image is None:
            self.report({"WARNING"}, "칠할 마스크/페인트 이미지가 없습니다.")
            return {"CANCELLED"}
        filled = rasterize(
            image, face_triangles(mesh, faces), paint_rgb(context, image, target_kind),
            bleed_px=context.scene.atlas_polygon_fill_bleed,
            protect=neighbor_triangles(mesh, faces))
        if not filled:
            self.report({"WARNING"}, "선택한 면의 UV 면적이 없습니다.")
            return {"CANCELLED"}
        _hooks["commit"](context, image, target_kind, texture_set)
        self.report({"INFO"}, f"선택한 면 {len(faces)}개를 '{image.name}'에 채웠습니다.")
        return {"FINISHED"}


# ---------------------------------------------------------------- UI

def draw_panel(layout, context):
    box = layout.box()
    box.label(text="면 채우기 · 칠하기 경계선", icon="FACESEL")
    box.operator(PAINT_OT_atlas_fill_faces.bl_idname, text="선택 면 채우기 (Alt+BS)", icon="BRUSH_DATA")
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return
    if obj.mode == "TEXTURE_PAINT":
        box.prop(obj.data, "use_paint_mask", text="면 선택 모드", toggle=True, icon="UV_FACESEL")
    if obj.mode == "EDIT":
        row = box.row(align=True)
        for action, text in (("MARK", "경계선 지정"), ("CLEAR", "해제"), ("CLEAR_ALL", "모두 해제")):
            row.operator(MESH_OT_atlas_paint_boundary.bl_idname, text=text).action = action
    else:
        box.label(text="경계선: Edit Mode에서 에지 선택 후 Ctrl+E")


def _draw_edge_menu(self, context):
    layout = self.layout
    layout.separator()
    for action, text in (("MARK", "Mark Paint Boundary (칠하기 경계선)"),
                         ("CLEAR", "Clear Paint Boundary")):
        layout.operator(MESH_OT_atlas_paint_boundary.bl_idname, text=text).action = action


def boundary_lines(obj):
    """Object-space end points of every boundary edge, two per edge."""
    mesh = obj.data
    if obj.mode == "EDIT":
        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.edges.layers.bool.get(BOUNDARY_ATTRIBUTE)
        if layer is None:
            return []
        return [vert.co.copy() for edge in bm.edges if edge[layer] and not edge.hide
                for vert in edge.verts]
    attribute = mesh.attributes.get(BOUNDARY_ATTRIBUTE)
    if attribute is None:
        return []
    return [mesh.vertices[v].co.copy()
            for edge, flag in zip(mesh.edges, attribute.data) if flag.value
            for v in edge.vertices]


def _draw_boundaries():
    context = bpy.context
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return
    if not (obj.mode == "EDIT" or getattr(context.scene, "substance_painter_mode", False)):
        return
    if context.space_data is None or not context.space_data.overlay.show_overlays:
        return
    key = (obj.data.session_uid, obj.mode, _revision)
    lines = _line_cache.get(key)
    if lines is None:
        _line_cache.clear()
        lines = _line_cache[key] = boundary_lines(obj)
    if not lines:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    shader.uniform_float("viewportSize", (context.region.width, context.region.height))
    shader.uniform_float("lineWidth", 3.0)
    shader.uniform_float("color", (0.1, 1.0, 0.35, 1.0))
    gpu.state.depth_test_set("LESS_EQUAL")
    with gpu.matrix.push_pop():
        gpu.matrix.multiply_matrix(obj.matrix_world)
        batch_for_shader(shader, "LINES", {"pos": lines}).draw(shader)
    gpu.state.depth_test_set("NONE")


# ---------------------------------------------------------------- polygon outlines (Polygon Fill)

def _polygon_fill_object(context):
    """The mesh whose polygons should be outlined, or None when Polygon Fill is off."""
    scene = context.scene
    if not (getattr(scene, "substance_painter_mode", False)
            and getattr(scene, "atlas_polygon_fill_active", False)):
        return None
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return None
    space = context.space_data
    overlay = getattr(space, "overlay", None)
    if overlay is not None and hasattr(overlay, "show_overlays") and not overlay.show_overlays:
        return None
    return obj


def polygon_edge_lines(mesh):
    """Object-space end points of every polygon edge, lifted slightly off the surface."""
    if not mesh.vertices:
        return []
    low = [min(v.co[i] for v in mesh.vertices) for i in range(3)]
    high = [max(v.co[i] for v in mesh.vertices) for i in range(3)]
    lift = max(h - l for l, h in zip(low, high)) * 0.0015
    points = [v.co + v.normal * lift for v in mesh.vertices]
    return [points[v] for edge in mesh.edges for v in edge.vertices]


def uv_edge_lines(mesh):
    """UV end points of every polygon edge, two per edge, shared edges drawn once."""
    layer = mesh.uv_layers.active
    if layer is None:
        return []
    uvs = [(uv.vector.x, uv.vector.y) for uv in layer.uv]
    seen = set()
    lines = []
    for polygon in mesh.polygons:
        loops = polygon.loop_indices
        for i in range(len(loops)):
            a, b = uvs[loops[i]], uvs[loops[(i + 1) % len(loops)]]
            key = (a, b) if a <= b else (b, a)
            if key not in seen:
                seen.add(key)
                lines += (a, b)
    return lines


def _cached_lines(obj, kind, build):
    key = (obj.data.session_uid, kind)
    entry = _wire_cache.get(key)
    if entry is None or entry[0] != _revision:
        entry = _wire_cache[key] = (_revision, build(obj.data))
    return entry[1]


def _line_shader(context, width):
    import gpu

    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    shader.uniform_float("viewportSize", (context.region.width, context.region.height))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", POLYGON_LINE_COLOR)
    return shader


def _draw_polygons_3d():
    context = bpy.context
    obj = _polygon_fill_object(context)
    if obj is None or obj.mode == "EDIT":
        return
    lines = _cached_lines(obj, "3D", polygon_edge_lines)
    if not lines:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = _line_shader(context, 1.2)
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("LESS_EQUAL")
    with gpu.matrix.push_pop():
        gpu.matrix.multiply_matrix(obj.matrix_world)
        batch_for_shader(shader, "LINES", {"pos": lines}).draw(shader)
    gpu.state.depth_test_set("NONE")
    gpu.state.blend_set("NONE")


def _draw_polygons_uv():
    context = bpy.context
    obj = _polygon_fill_object(context)
    if obj is None or obj.mode == "EDIT" or context.region is None:
        return
    lines = _cached_lines(obj, "UV", uv_edge_lines)
    if not lines:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    view = context.region.view2d
    x0, y0 = view.view_to_region(0.0, 0.0, clip=False)
    x1, y1 = view.view_to_region(100.0, 100.0, clip=False)
    sx, sy = (x1 - x0) / 100.0, (y1 - y0) / 100.0
    pos = [(x0 + u * sx, y0 + v * sy) for u, v in lines]
    shader = _line_shader(context, 1.2)
    gpu.state.blend_set("ALPHA")
    batch_for_shader(shader, "LINES", {"pos": pos}).draw(shader)
    gpu.state.blend_set("NONE")


@bpy.app.handlers.persistent
def _invalidate_lines(*_args):
    global _revision
    _revision += 1


_CLASSES = (MESH_OT_atlas_paint_boundary, PAINT_OT_atlas_fill_faces)


def register(resolve_target, commit):
    global _draw_handle
    _hooks.update(resolve_target=resolve_target, commit=commit)
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_edit_mesh_edges.append(_draw_edge_menu)
    bpy.app.handlers.depsgraph_update_post.append(_invalidate_lines)
    bpy.app.handlers.undo_post.append(_invalidate_lines)
    bpy.app.handlers.redo_post.append(_invalidate_lines)
    _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_boundaries, (), "WINDOW", "POST_VIEW")
    for space, draw, region_pass in (
            (bpy.types.SpaceView3D, _draw_polygons_3d, "POST_VIEW"),
            (bpy.types.SpaceImageEditor, _draw_polygons_uv, "POST_PIXEL")):
        _wire_handles.append((space, space.draw_handler_add(draw, (), "WINDOW", region_pass)))


def unregister():
    global _draw_handle
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    while _wire_handles:
        space, handle = _wire_handles.pop()
        space.draw_handler_remove(handle, "WINDOW")
    _wire_cache.clear()
    for handlers in (bpy.app.handlers.depsgraph_update_post,
                     bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _invalidate_lines in handlers:
            handlers.remove(_invalidate_lines)
    bpy.types.VIEW3D_MT_edit_mesh_edges.remove(_draw_edge_menu)
    _line_cache.clear()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)

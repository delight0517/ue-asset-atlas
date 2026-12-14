"""Painter style smart materials: layers whose masks follow the shape of the mesh.

Each preset is made of ordinary Ucupaint layers. The generator is a mask image
computed from the geometry (sharp edges, creases, occlusion, up facing sides,
noise), so it shows in every render engine and can be painted over. Its range
is a Color Ramp modifier on the mask, so changing it never repaints pixels.
"""

import math
import os
import sys

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty

import atlas_material_studio as ams

GEN_KEY = "ams_generator"   # image property: which field the mask image holds
MASK_SIZE = 1024
PREVIEW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "atlas_smart_previews")
SHARP = math.radians(12)    # flatter than this is not an edge (smooth round surfaces)

# Colors are linear. A layer without "field" covers the whole surface.
PRESETS = (
    ("EDGE_WEAR", "모서리 마모", "튀어나온 모서리가 닳아 금속이 드러남", (
        dict(name="모서리 마모", field="EDGE", color=(0.62, 0.6, 0.57), metallic=1.0, roughness=0.32,
             range=0.55),)),
    ("CAVITY_DIRT", "틈새 때", "파인 곳과 그늘진 틈에 때가 낌", (
        dict(name="틈새 때", field="CAVITY", color=(0.035, 0.022, 0.012), metallic=0.0, roughness=0.9,
             range=0.75),)),
    ("TOP_DUST", "윗면 먼지", "위를 보는 면에 먼지가 쌓임", (
        dict(name="윗면 먼지", field="DUST", color=(0.42, 0.33, 0.2), metallic=0.0, roughness=1.0,
             range=0.6),)),
    ("SCRATCHES", "긁힘", "표면 전체의 가는 긁힌 자국", (
        dict(name="긁힘", field="SCRATCH", color=(0.75, 0.74, 0.72), metallic=1.0, roughness=0.22,
             range=0.55),)),
    ("RUST", "녹", "틈새부터 번지는 녹 얼룩", (
        dict(name="녹", field="RUST", color=(0.23, 0.055, 0.01), metallic=0.0, roughness=0.85,
             range=0.5),)),
    ("RUSTY_METAL", "녹슨 금속", "철 바탕 + 녹 + 모서리 마모", (
        dict(name="철 바탕", color=(0.13, 0.14, 0.15), metallic=1.0, roughness=0.45),
        dict(name="녹 얼룩", field="RUST", color=(0.23, 0.055, 0.01), metallic=0.0, roughness=0.85,
             range=0.55),
        dict(name="닳은 모서리", field="EDGE", color=(0.55, 0.53, 0.5), metallic=1.0, roughness=0.3,
             range=0.45))),
)


# ---------------------------------------------------------------- geometry fields

def _noise(points, scale, seed=0):
    """Smooth 3D value noise in 0..1. In object space, so UV seams do not show."""
    import numpy

    p = points * scale + seed * 17.31
    base = numpy.floor(p).astype(numpy.int64)
    f = p - base
    f = f * f * (3.0 - 2.0 * f)

    def corner(dx, dy, dz):
        h = ((base[:, 0] + dx) * 73856093) ^ ((base[:, 1] + dy) * 19349663) ^ ((base[:, 2] + dz) * 83492791)
        h = (h ^ (h >> 13)) * 1274126177
        return ((h ^ (h >> 16)) & 0xFFFF).astype(numpy.float64) / 65535.0

    x = [corner(0, dy, dz) * (1 - f[:, 0]) + corner(1, dy, dz) * f[:, 0]
         for dz in (0, 1) for dy in (0, 1)]
    low = x[0] * (1 - f[:, 1]) + x[1] * f[:, 1]
    high = x[2] * (1 - f[:, 1]) + x[3] * f[:, 1]
    return low * (1 - f[:, 2]) + high * f[:, 2]


def _fbm(points, scale, seed=0):
    return sum(_noise(points, scale * 2 ** i, seed + i) * w for i, w in enumerate((0.55, 0.3, 0.15)))


class _Shape:
    """World space copy of the mesh: sharp edges, occlusion and a size to scale by."""

    def __init__(self, obj):
        import bmesh
        import numpy
        from mathutils.bvhtree import BVHTree

        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.transform(obj.matrix_world)
        points = numpy.array([v.co for v in bm.verts])
        self.low = points.min(axis=0)
        self.size = float(max((points.max(axis=0) - self.low).max(), 1e-6))
        # Imported meshes are often split along seams: weld so the edges are seen.
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=self.size * 1e-5)
        bm.normal_update()
        self.edges = {"convex": [], "concave": []}
        for edge in bm.edges:
            if len(edge.link_faces) != 2:
                continue
            angle = edge.calc_face_angle_signed(0.0)
            if abs(angle) < SHARP:
                continue
            a, b = (v.co.copy() for v in edge.verts)
            self.edges["convex" if angle > 0 else "concave"].append(
                (a, b, min(1.0, abs(angle) / math.radians(45))))
        self.tree = BVHTree.FromBMesh(bm)
        self.edges["scratch"] = self._scratches(bm)
        bm.free()
        self._occlusion = {}

    def _scratches(self, bm, count=900):
        """Short straight cuts lying on the surface, the same ones every time."""
        import bisect
        import random

        rng = random.Random(7)
        triangles = bm.calc_loop_triangles()
        total, sums = 0.0, []
        for tri in triangles:
            a, b, c = (loop.vert.co for loop in tri)
            total += (b - a).cross(c - a).length
            sums.append(total)
        cuts = []
        for _ in range(count if total else 0):
            a, b, c = (loop.vert.co for loop in triangles[bisect.bisect_left(sums, rng.random() * total)])
            u, v = rng.random(), rng.random()
            if u + v > 1:
                u, v = 1 - u, 1 - v
            start = a + (b - a) * u + (c - a) * v
            normal = (b - a).cross(c - a).normalized()
            side = normal.orthogonal().normalized()
            turn = rng.uniform(0, math.tau)
            direction = side * math.cos(turn) + normal.cross(side) * math.sin(turn)
            half = direction * self.size * rng.uniform(0.015, 0.09)
            cuts.append((start - half, start + half, rng.uniform(0.5, 1.0)))
        return cuts

    def near_edges(self, kind, points, reach):
        """1 on a sharp edge of this kind, fading to 0 at `reach`."""
        import numpy

        out = numpy.zeros(len(points))
        low, high = points.min(axis=0) - reach, points.max(axis=0) + reach
        for a, b, weight in self.edges[kind]:
            a, b = numpy.array(a), numpy.array(b)
            if (numpy.minimum(a, b) > high).any() or (numpy.maximum(a, b) < low).any():
                continue
            ab = b - a
            t = numpy.clip((points - a) @ ab / max(float(ab @ ab), 1e-12), 0, 1)
            distance = numpy.linalg.norm(points - a - t[:, None] * ab, axis=1)
            numpy.maximum(out, weight * numpy.clip(1 - distance / reach, 0, 1), out=out)
        return out

    def occlusion(self, points, normal):
        """Share of the hemisphere blocked nearby, computed once per small cell."""
        import numpy
        from mathutils import Vector

        cell = self.size / 90
        normal = Vector(normal).normalized()
        side = normal.orthogonal().normalized()
        other = normal.cross(side)
        rays = []
        for i in range(16):
            up = math.sqrt((i + 0.5) / 16)
            around = i * 2.39996
            flat = math.sqrt(1 - up * up)
            rays.append(normal * up + side * flat * math.cos(around) + other * flat * math.sin(around))
        keys = numpy.floor((points - self.low) / cell).astype(numpy.int64)
        unique, first, inverse = numpy.unique(keys, axis=0, return_index=True, return_inverse=True)
        values = numpy.zeros(len(unique))
        face = tuple(round(c, 2) for c in normal)
        for i, key in enumerate(map(tuple, unique.tolist())):
            value = self._occlusion.get((key, face))
            if value is None:
                origin = Vector(points[first[i]]) + normal * self.size * 1e-3
                hits = sum(self.tree.ray_cast(origin, ray, self.size * 0.3)[0] is not None for ray in rays)
                value = self._occlusion[(key, face)] = hits / len(rays)
            values[i] = value
        return values[inverse.ravel()]

    def field(self, kind, points, normal):
        """Raw mask values 0..1 for surface points that share one face normal."""
        import numpy

        size = self.size
        if kind == "EDGE":
            edge = self.near_edges("convex", points, size * 0.09)
            return numpy.clip(edge * (0.45 + 1.1 * _fbm(points, 22 / size)), 0, 1)
        if kind == "CAVITY":
            crease = self.near_edges("concave", points, size * 0.2)
            cavity = numpy.maximum(crease, numpy.clip(self.occlusion(points, normal) * 1.8, 0, 1))
            return numpy.clip(cavity * (0.5 + _fbm(points, 14 / size, 3)), 0, 1)
        if kind == "DUST":
            up = numpy.clip((normal[2] - 0.35) / 0.55, 0, 1)
            return numpy.clip(up * (0.35 + 1.2 * _fbm(points, 9 / size, 5)), 0, 1)
        if kind == "SCRATCH":
            cut = self.near_edges("scratch", points, size * 0.005)
            return numpy.clip(cut * 2.2 * (0.6 + 0.8 * _noise(points, 25 / size, 9)), 0, 1)
        if kind == "RUST":
            blotch = numpy.clip((_fbm(points, 6 / size, 11) - 0.45) * 3 + 0.3, 0, 1)
            crease = self.near_edges("concave", points, size * 0.12)
            speck = _noise(points, 45 / size, 13)
            return numpy.clip(numpy.maximum(blotch, crease * 0.9) * (0.7 + 0.6 * speck), 0, 1)
        raise ValueError(kind)


def paint_field(obj, shape, image, uv_name, kind):
    """Write a generator field into the UV area of every face."""
    import numpy

    mesh = obj.data
    width, height = image.size
    canvas = numpy.zeros((height, width), dtype=numpy.float32)
    core = numpy.zeros((height, width), dtype=bool)
    uvs = mesh.uv_layers[uv_name].uv
    matrix = obj.matrix_world
    normal_matrix = matrix.to_3x3().inverted_safe().transposed()
    mesh.calc_loop_triangles()
    world = numpy.array([matrix @ v.co for v in mesh.vertices])
    size = numpy.array((width, height), dtype=numpy.float64)
    for tri in mesh.loop_triangles:
        a, b, c = (numpy.array(uvs[i].vector) * size for i in tri.loops)
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-9:
            continue
        # Three pixels of bleed so texture filtering finds no black border.
        low = numpy.clip(numpy.floor(numpy.minimum(numpy.minimum(a, b), c)) - 3, 0, size).astype(int)
        high = numpy.clip(numpy.ceil(numpy.maximum(numpy.maximum(a, b), c)) + 3, 0, size).astype(int)
        if (high <= low).any():
            continue
        ys, xs = numpy.mgrid[low[1]:high[1], low[0]:high[0]] + 0.5
        inside = numpy.ones(xs.shape, dtype=bool)
        near = numpy.ones(xs.shape, dtype=bool)
        weights = []
        for p, q in ((b, c), (c, a), (a, b)):
            edge = q - p
            cross = (edge[0] * (ys - p[1]) - edge[1] * (xs - p[0])) * numpy.sign(area)
            weights.append(cross / abs(area))
            inside &= cross >= 0
            near &= cross >= -3 * numpy.hypot(*edge)
        rows, cols = slice(low[1], high[1]), slice(low[0], high[0])
        # Bleed only fills pixels that no triangle really covers.
        use = inside | (near & ~core[rows, cols])
        if not use.any():
            continue
        bary = numpy.clip(numpy.stack([w[use] for w in weights], axis=1), 0, None)
        bary /= bary.sum(axis=1, keepdims=True)
        points = bary @ world[list(tri.vertices)]
        normal = numpy.array((normal_matrix @ tri.normal).normalized())
        canvas[rows, cols][use] = shape.field(kind, points, normal)
        core[rows, cols] |= inside
    pixels = numpy.ones((height, width, 4), dtype=numpy.float32)
    pixels[..., :3] = canvas[..., None]
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    image.pack()
    ams._refresh_thumb(image)


# ---------------------------------------------------------------- UV

def _collapsed(mesh, uv_name):
    """True when a face is squashed on the UV map: a shaped mask would smear across it."""
    import numpy

    uvs = mesh.uv_layers[uv_name].uv
    mesh.calc_loop_triangles()
    narrow, density = [], []
    for tri in mesh.loop_triangles:
        p = [mesh.vertices[i].co for i in tri.vertices]
        e1, e2 = p[1] - p[0], p[2] - p[0]
        length = e1.length
        if tri.area < 1e-10 or length < 1e-9:
            continue
        x = e1 / length
        side = e2 - x * e2.dot(x)
        flat = numpy.array(((length, e2.dot(x)), (0.0, side.length)))
        if abs(side.length) < 1e-9:
            continue
        a, b, c = (numpy.array(uvs[i].vector) for i in tri.loops)
        stretch = numpy.linalg.svd(numpy.stack((b - a, c - a), axis=1) @ numpy.linalg.inv(flat),
                                   compute_uv=False)
        narrow.append(stretch[1])
        density.append(math.sqrt(stretch[0] * stretch[1]))
    if not density:
        return False
    return min(narrow) < 0.2 * float(numpy.median(density))


def mask_uv(context, obj):
    """A UV map where every face has its own, undistorted place. Existing maps are kept."""
    mesh = obj.data
    groups = list(range(len(mesh.polygons)))
    for name in (mesh.uv_layers.active.name, ams.MASK_UV):
        if name in mesh.uv_layers and not ams.uv_problem(mesh, name, groups) and not _collapsed(mesh, name):
            return name
    active = mesh.uv_layers.active.name
    render_map = next((l.name for l in mesh.uv_layers if l.active_render), active)
    layer = mesh.uv_layers.get(ams.MASK_UV) or mesh.uv_layers.new(name=ams.MASK_UV, do_init=True)
    if layer is None:
        raise RuntimeError("UV 맵이 8개라 마스크용 UV를 더 만들 수 없습니다")
    name = layer.name
    mesh.uv_layers.active = mesh.uv_layers[name]
    ams._activate(context, obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.reveal()
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.005)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.data.uv_layers.active = obj.data.uv_layers[active]
    obj.data.uv_layers[render_map].active_render = True
    return name


# ---------------------------------------------------------------- layers

def _painter():
    return sys.modules["atlas_painter_layers"]


def _mask_of(context, layer_name, mask_name):
    yp = ams._active_yp(context)
    layer = next(l for l in yp.layers if l.name == layer_name)
    return layer, next(m for m in layer.masks if m.name == mask_name)


def _new_image_mask(context, layer_name, label, color, blend, uv):
    yp = ams._active_yp(context)
    index = next(i for i, l in enumerate(yp.layers) if l.name == layer_name)
    _painter()._point_ucupaint(context, yp, index)
    name = ams._unique(f"{layer_name} {label}", yp.layers[index].masks)
    result = bpy.ops.wm.y_new_layer_mask(
        type="IMAGE", name=name, color_option=color, blend_type=blend, uv_map=uv,
        width=MASK_SIZE, height=MASK_SIZE, use_image_atlas=False, use_udim=False)
    if "FINISHED" not in result:
        raise RuntimeError(f"{label} 마스크를 만들지 못했습니다")
    _mask_of(context, layer_name, name)[1].active_edit = False
    return name


def _set_ramp(mask, value):
    """A wider range lets more of the field through."""
    tree = ams._uc("common").get_mask_tree(mask)
    for modifier in mask.modifiers:
        if modifier.type == "RAMP":
            elements = tree.nodes.get(modifier.ramp).color_ramp.elements
            start = 0.02 + (1.0 - value) * 0.8
            elements[0].position = 0.0
            elements[len(elements) - 1].position = 1.0
            elements[len(elements) - 1].position = min(1.0, start + 0.18)
            elements[0].position = start


def _range_changed(image, _context):
    common = ams._uc("common")
    for material in bpy.data.materials:
        node = ams.yp_node_of(material) if material.use_nodes else None
        if node is None:
            continue
        for layer in node.node_tree.yp.layers:
            for mask in layer.masks:
                if mask.type != "IMAGE":
                    continue
                source = common.get_mask_source(mask)
                if source is not None and source.image == image:
                    _set_ramp(mask, image.ams_range)


def _generator_layer(context, shape, uv, spec):
    """One fill layer of a preset on top of the stack."""
    painter = _painter()
    obj = context.active_object
    yp = painter.ensure_stack(context)
    if yp.layers:
        yp.active_layer_index = 0
    name = painter._numbered(yp, spec["name"])
    bpy.ops.wm.y_new_layer(type="COLOR", name=name, solid_color=spec["color"], uv_map=uv, add_mask=False)
    ams.override_channel(ams._active_yp(context), name, "Metallic", spec["metallic"])
    ams.override_channel(ams._active_yp(context), name, "Roughness", spec["roughness"])
    if "field" not in spec:
        return name
    mask_name = _new_image_mask(context, name, "자동", "BLACK", "MULTIPLY", uv)
    mask = _mask_of(context, name, mask_name)[1]
    image = ams._uc("common").get_mask_source(mask).image
    image.colorspace_settings.name = "Non-Color"
    paint_field(obj, shape, image, uv, spec["field"])
    ams._uc("MaskModifier").add_new_mask_modifier(mask, "RAMP")
    painter._rewire_layer(_mask_of(context, name, mask_name)[0])
    image[GEN_KEY] = spec["field"]
    image.ams_range = spec["range"]
    _set_ramp(_mask_of(context, name, mask_name)[1], spec["range"])
    # Painting over the generator: one mask adds, one erases.
    _new_image_mask(context, name, "더하기", "BLACK", "ADD", uv)
    _new_image_mask(context, name, "지우기", "WHITE", "MULTIPLY", uv)
    return name


def apply_preset(context, key):
    """Put a preset on the active mesh. Returns the names of the new layers."""
    obj = context.active_object
    specs = next(layers for preset, _, _, layers in PRESETS if preset == key)
    if obj.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    if not obj.data.polygons:
        raise RuntimeError("면이 있는 메시를 선택해주세요")
    painter = _painter()
    painter.ensure_stack(context)
    ams.ensure_uv(context, obj)
    # A mesh shaped mask needs every face in its own place on the UV map.
    uv = mask_uv(context, obj)
    shape = _Shape(obj)
    names = [_generator_layer(context, shape, uv, spec) for spec in specs]
    yp = ams._active_yp(context)
    index = next(i for i, l in enumerate(yp.layers) if l.name == names[-1])
    painter.select_layer(context, index)
    if not bpy.app.background:
        ams._show_shading(context)
    painter.redraw_docks()
    return names


class AMS_OT_smart_material(bpy.types.Operator):
    """메시 모양에 맞춰 자동으로 입혀지는 레이어를 맨 위에 더합니다"""
    bl_idname = "ams.smart_material"
    bl_label = "스마트 머티리얼 적용"
    bl_options = {"REGISTER", "UNDO"}

    preset: EnumProperty(items=tuple((key, label, tip) for key, label, tip, _ in PRESETS))

    @classmethod
    def poll(cls, context):
        return ams.AMS_OT_texture_material.poll(context)

    def execute(self, context):
        try:
            names = apply_preset(context, self.preset)
        except Exception as exc:
            self.report({"ERROR"}, f"스마트 머티리얼을 만들지 못했습니다: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"{', '.join(names)} 추가. 범위와 불투명도를 조절할 수 있습니다")
        return {"FINISHED"}


# ---------------------------------------------------------------- picker and settings

_previews = None


def preview_icon(key):
    if _previews is None:
        return 0
    if key not in _previews:
        path = os.path.join(PREVIEW_DIR, key + ".png")
        if not os.path.isfile(path):
            return 0
        _previews.load(key, path, "IMAGE")
    return _previews[key].icon_id


class AMS_OT_smart_picker(bpy.types.Operator):
    """미리보기를 보고 스마트 머티리얼을 고릅니다"""
    bl_idname = "ams.smart_picker"
    bl_label = "스마트 머티리얼"

    def invoke(self, context, _event):
        return context.window_manager.invoke_popup(self, width=520)

    def execute(self, _context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        layout.label(text="스마트 머티리얼 · 메시 모양을 따라 입혀집니다")
        grid = layout.grid_flow(row_major=True, columns=3, even_columns=True)
        for key, label, _tip, _ in PRESETS:
            cell = grid.box().column(align=True)
            icon = preview_icon(key)
            if icon:
                cell.template_icon(icon_value=icon, scale=7.0)
            cell.operator("ams.smart_material", text=label).preset = key
        obj = context.active_object
        own = [m for m in bpy.data.materials
               if obj and m != obj.active_material and not m.is_grease_pencil]
        if own:
            layout.separator()
            layout.label(text="내 머티리얼 위에 얹기 (원본은 그대로)")
            grid = layout.grid_flow(row_major=True, columns=4, even_columns=True)
            for material in own[:12]:
                material.preview_ensure()
                cell = grid.box().column(align=True)
                cell.template_icon(icon_value=material.preview.icon_id, scale=5.0)
                cell.operator("ams.dock_stack", text=material.name).name = material.name
        row = layout.row()
        row.operator_context = "INVOKE_DEFAULT"
        row.operator("ams.texture_material", text="텍스처 폴더에서…", icon="TEXTURE").target = "ON_TOP"
        row.menu("AMS_MT_mixed", text="믹스 머티리얼 바로 적용")


def draw_settings(layout, context, layer):
    """Range slider and paint-over buttons for a layer made by a preset."""
    common = ams._uc("common")
    generator = None
    for mask in layer.masks:
        source = common.get_mask_source(mask) if mask.type == "IMAGE" else None
        if source is not None and source.image and source.image.get(GEN_KEY):
            generator = source.image
    if generator is None:
        return
    box = layout.box()
    box.label(text="스마트 마스크")
    box.prop(generator, "ams_range", slider=True)
    yp = ams._active_yp(context)
    index = next((i for i, l in enumerate(yp.layers) if l.name == layer.name), -1)
    row = box.row(align=True)
    for i, mask in enumerate(layer.masks):
        for suffix, text, value in (("더하기", "손으로 더 칠하기", 1.0), ("지우기", "손으로 지우기", 0.0)):
            if index >= 0 and mask.name.endswith(suffix):
                button = row.operator("ams.smart_paint", text=text)
                button.layer_index, button.mask_index, button.value = index, i, value


class AMS_OT_smart_paint(bpy.types.Operator):
    """자동 마스크 위에 손으로 덧칠합니다"""
    bl_idname = "ams.smart_paint"
    bl_label = "덧칠"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    mask_index: IntProperty()
    value: FloatProperty()

    def execute(self, context):
        bpy.ops.ams.paint(layer_index=self.layer_index, mask_index=self.mask_index)
        ams._brush_color(context, (self.value,) * 3)
        return {"FINISHED"}


CLASSES = (AMS_OT_smart_material, AMS_OT_smart_picker, AMS_OT_smart_paint)


def register():
    global _previews
    import bpy.utils.previews

    if _previews is not None:
        return
    _previews = bpy.utils.previews.new()
    bpy.types.Image.ams_range = FloatProperty(
        name="범위", description="마스크가 퍼지는 정도", min=0.0, max=1.0, default=0.5,
        update=_range_changed)
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    global _previews
    if _previews is None:
        return
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    del bpy.types.Image.ams_range
    bpy.utils.previews.remove(_previews)
    _previews = None

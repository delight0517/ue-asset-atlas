"""Atlas Material Studio: one workflow panel on top of Ucupaint.

1 material (build from textures, reuse on other objects) -> 2 layers (stack a
material on top) -> 3 mask and paint -> 4 check, bake, export.
"""

import os
import re
import sys

import bpy
from bpy.props import CollectionProperty, EnumProperty, IntProperty, StringProperty

bl_info = {
    "name": "Atlas Material Studio",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Seam & Painter",
    "category": "Material",
}

CATEGORY = "Seam & Painter"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".tga", ".bmp", ".webp"}
# Older scattered sidebar panels whose tools now live in this panel.
LEGACY_PANELS = ("VIEW3D_PT_substance_painter_mode", "VIEW3D_PT_substance_low_high_bake")


# ---------------------------------------------------------------- Ucupaint access

def _uc(sub):
    for name, module in list(sys.modules.items()):
        if module is not None and (name == "ucupaint." + sub or name.endswith(".ucupaint." + sub)):
            return module
    raise RuntimeError("Ucupaint 애드온을 먼저 켜주세요")


def _ucupaint_ready():
    return "y_quick_ypaint_node_setup" in dir(bpy.ops.wm)


def yp_node_of(mat):
    if mat is None or mat.node_tree is None:
        return None
    for node in mat.node_tree.nodes:
        tree = getattr(node, "node_tree", None)
        yp = getattr(tree, "yp", None) if node.type == "GROUP" and tree else None
        if yp is not None and yp.is_ypaint_node:
            return node
    return None


def _active_yp(context):
    obj = context.active_object
    node = yp_node_of(obj.active_material) if obj and obj.type == "MESH" else None
    return node.node_tree.yp if node else None


def _activate(context, obj):
    if context.object and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.objects.active = obj
    obj.select_set(True)


def _put_material(obj, mat):
    if not obj.data.materials:
        obj.data.materials.append(mat)
        obj.active_material_index = 0
    else:
        obj.material_slots[obj.active_material_index].material = mat


def ensure_uv(context, obj, name=""):
    """Give obj a UV map (called `name` if given) without overwriting existing ones."""
    layers = obj.data.uv_layers
    if name and name in layers:
        return name
    if layers:
        if not name:
            return layers.active.name
        # new() copies the active map, so existing UVs keep their layout.
        return layers.new(name=name, do_init=True).name
    _activate(context, obj)
    layers.new(name=name or "UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.02)
    bpy.ops.object.mode_set(mode="OBJECT")
    return layers.active.name


def _unique(base, items):
    names = {item.name for item in items}
    name, index = base, 2
    while name in names or name in bpy.data.images:
        name, index = f"{base} {index}", index + 1
    return name


# ---------------------------------------------------------------- textures -> layer

def _words(filenames):
    words = set()
    for name in filenames:
        words.update(re.split(r"[^a-z0-9]+", os.path.splitext(name)[0].lower()))
    return words


def detect_channels(filenames):
    """Which optional Ucupaint channels the chosen texture names need."""
    words = _words(filenames)
    return {
        "enable_ao": bool(words & {"ao", "occlusion", "ambientocclusion"}),
        "enable_alpha": bool(words & {"alpha", "opacity"}),
        "enable_emission": bool(words & {"emission", "emissive"}),
    }


def material_name_from_files(filenames, folder):
    stems = [os.path.splitext(f)[0] for f in filenames]
    prefix = os.path.commonprefix(stems).rstrip(" _-.") if len(stems) > 1 else ""
    if len(prefix) >= 3:
        return prefix
    return os.path.basename(os.path.normpath(folder)) or "Material"


def _quick_setup(context, mat, **channels):
    bpy.ops.wm.y_quick_ypaint_node_setup(
        type="BSDF_PRINCIPLED", tree_name="Ucupaint " + mat.name,
        switch_to_material_view=False, **channels)
    if yp_node_of(mat) is None:
        raise RuntimeError("Ucupaint 노드를 만들지 못했습니다")


def _open_images(context, folder, filenames, on_top):
    obj = context.active_object
    yp = _active_yp(context)
    uv = ensure_uv(context, obj)
    if on_top and yp.layers:
        yp.active_layer_index = 0
    before = len(yp.layers)
    words = _words(filenames)
    has_normal = bool(words & {"normal", "nrm", "nor", "normalgl", "normaldx", "n"})
    has_height = bool(words & {"height", "displacement", "disp", "bump"})
    # Ucupaint's default (height only) would switch a lone normal map off.
    priority = "HEIGHT_ONLY" if not has_normal else "BOTH" if has_height else "NORMAL_ONLY"
    bpy.ops.wm.y_open_images_as_single_layer(
        directory=folder + os.sep, files=[{"name": f} for f in filenames],
        relative=False, uv_map=uv, add_mask=on_top, mask_color="BLACK", mask_uv_name=uv,
        normal_height_priority=priority)
    yp = _active_yp(context)
    if len(yp.layers) == before:
        raise RuntimeError("파일 이름에 채널 표시가 필요합니다 (예: _color, _roughness, _normal)")
    layer = yp.layers[yp.active_layer_index]
    layer.name = _unique(material_name_from_files(filenames, folder), yp.layers)


class AMS_OT_texture_material(bpy.types.Operator):
    """Pick PBR textures (or just a folder): material, layer, channels and mapping are set up at once"""
    bl_idname = "ams.texture_material"
    bl_label = "텍스처로 만들기"
    bl_options = {"REGISTER", "UNDO"}

    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})
    target: EnumProperty(
        items=(("NEW", "새 머티리얼", ""), ("ON_TOP", "위에 겹치기", "")),
        default="NEW", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == "MESH" and _ucupaint_ready())

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        folder = os.path.abspath(bpy.path.abspath(self.directory)) if self.directory else ""
        if not os.path.isdir(folder):
            self.report({"ERROR"}, "텍스처 폴더를 선택해주세요")
            return {"CANCELLED"}
        names = [f.name for f in self.files if f.name] or sorted(os.listdir(folder))
        names = [f for f in names if os.path.splitext(f)[1].lower() in IMAGE_EXTS]
        if not names:
            self.report({"ERROR"}, "이미지 파일이 없습니다")
            return {"CANCELLED"}
        obj = context.active_object
        _activate(context, obj)
        try:
            if self.target == "NEW":
                mat = bpy.data.materials.new(material_name_from_files(names, folder))
                mat.use_nodes = True
                ensure_uv(context, obj)
                _put_material(obj, mat)
                _quick_setup(context, mat, **detect_channels(names))
                _open_images(context, folder, names, on_top=False)
            else:
                if _active_yp(context) is None:
                    convert_to_layers(context)
                _open_images(context, folder, names, on_top=True)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"FINISHED"}  # keep one undo step for whatever was created
        self.report({"INFO"}, f"{obj.active_material.name}: 텍스처 {len(names)}장 연결")
        return {"FINISHED"}


class AMS_OT_color_layer(bpy.types.Operator):
    """One-click solid color material, or a color layer stacked on top with a black mask"""
    bl_idname = "ams.color_layer"
    bl_label = "색으로 만들기"
    bl_options = {"REGISTER", "UNDO"}

    target: EnumProperty(items=(("NEW", "새 머티리얼", ""), ("ON_TOP", "위에 겹치기", "")), default="NEW")

    @classmethod
    def poll(cls, context):
        return AMS_OT_texture_material.poll(context)

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        color = tuple(context.scene.ams_color)
        uv = ensure_uv(context, obj)
        if self.target == "NEW":
            mat = bpy.data.materials.new(obj.name + "_Mat")
            mat.use_nodes = True
            _put_material(obj, mat)
            _quick_setup(context, mat)
        elif _active_yp(context) is None:
            convert_to_layers(context)
        yp = _active_yp(context)
        on_top = self.target == "ON_TOP"
        if yp.layers:
            yp.active_layer_index = 0
        base = "위 색상" if on_top else obj.active_material.name
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=_unique(base, yp.layers),
            solid_color=color, add_mask=on_top, mask_type="IMAGE", mask_color="BLACK",
            uv_map=uv, mask_uv_name=uv)
        return {"FINISHED"}


# ---------------------------------------------------------------- stack another material

def _has_images(mat):
    return bool(mat.node_tree) and any(
        n.type == "TEX_IMAGE" and n.image for n in mat.node_tree.nodes)


def _flat_color(mat):
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) \
        if mat.node_tree else None
    return tuple((bsdf.inputs["Base Color"].default_value if bsdf else mat.diffuse_color)[:3])


def convert_to_layers(context):
    """Turn a plain (non-Ucupaint) active material into a one-layer Ucupaint material."""
    obj = context.active_object
    _activate(context, obj)
    uv = ensure_uv(context, obj)
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.new(obj.name + "_Mat")
        mat.use_nodes = True
        _put_material(obj, mat)
    if yp_node_of(mat):
        return
    mat.use_nodes = True
    original = mat.copy()
    original.name = mat.name + " (원본)"
    original.use_fake_user = True
    color = _flat_color(mat)
    _quick_setup(context, mat)
    if _has_images(original):
        bpy.ops.wm.y_open_images_from_material_as_single_layer(
            mat_name=original.name, uv_map=uv, add_mask=False)
    if not _active_yp(context).layers:
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=_unique(mat.name, []), solid_color=color, uv_map=uv)


def stack_material(context, source):
    """Put `source` on top of the active material as new layer(s), hidden by a black mask."""
    obj = context.active_object
    if source is None or source == obj.active_material:
        raise RuntimeError("위에 얹을 다른 머티리얼을 골라주세요")
    convert_to_layers(context)
    uv = ensure_uv(context, obj)
    yp = _active_yp(context)
    before = {layer.name for layer in yp.layers}
    yp.active_layer_index = 0
    source_node = yp_node_of(source)
    if source_node:
        # Ucupaint's own "open layers" operator only works from its dialog.
        ok, message = _uc("Layer").copy_layers(
            source_node.node_tree.yp, yp, "", packed_duplicate=True, paste_blank=False,
            ondisk_duplicate=False, set_new_decal_position=False, rebake_bakeds=False)
        if not ok:
            raise RuntimeError(message)
    elif _has_images(source):
        bpy.ops.wm.y_open_images_from_material_as_single_layer(
            mat_name=source.name, uv_map=uv, add_mask=False)
    yp = _active_yp(context)
    added = [layer.name for layer in yp.layers if layer.name not in before]
    if not added:
        name = _unique(source.name, yp.layers)
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=name, solid_color=_flat_color(source), uv_map=uv)
        added = [name]
    if len(added) == 1 and added[0] != source.name:
        layer = next(layer for layer in yp.layers if layer.name == added[0])
        layer.name = _unique(source.name, yp.layers)
        added = [layer.name]
    for name in added:
        index = next(i for i, layer in enumerate(yp.layers) if layer.name == name)
        yp.active_layer_index = index
        layer = yp.layers[index]
        if not any(mask.type == "IMAGE" for mask in layer.masks):
            bpy.ops.wm.y_new_layer_mask(
                type="IMAGE", name=_unique(name + " 마스크", layer.masks),
                color_option="BLACK", uv_map=uv)
    return added


class AMS_OT_stack_material(bpy.types.Operator):
    """Stack the chosen material on top of the current one; paint its mask to reveal it"""
    bl_idname = "ams.stack_material"
    bl_label = "이 머티리얼을 위에 얹기"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return AMS_OT_texture_material.poll(context) and context.scene.ams_stack_source is not None

    def execute(self, context):
        try:
            added = stack_material(context, context.scene.ams_stack_source)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{len(added)}개 레이어를 위에 얹었습니다. 마스크를 칠하면 드러납니다.")
        return {"FINISHED"}


# ---------------------------------------------------------------- reuse on other objects

def _painted(image):
    """Painted-in-Blender images belong to one object; file textures are shared."""
    return image is not None and (image.source == "GENERATED" or not image.filepath)


def _fresh_image(source, fill, suffix):
    """Separate image for one object: filled with `fill`, or a copy of `source` if None."""
    width, height = source.size
    image = bpy.data.images.new(
        f"{source.name} - {suffix}", width, height, alpha=True, float_buffer=source.is_float)
    image.colorspace_settings.name = source.colorspace_settings.name
    if fill is None:
        pixels = [0.0] * len(source.pixels)
        source.pixels.foreach_get(pixels)
    else:
        image.generated_color = fill
        pixels = list(fill) * (width * height)
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


def apply_independent(context, material, target, mask_mode="BLACK"):
    """Give `target` its own copy of `material`: textures shared, masks and paint separate."""
    common, layer_common = _uc("common"), _uc("layer_common")
    node = yp_node_of(material)
    uv_names = set()
    for layer in node.node_tree.yp.layers:
        uv_names.add(layer.uv_name)
        uv_names.update(mask.uv_name for mask in layer.masks)
    _activate(context, target)
    for name in sorted(n for n in uv_names if n):
        ensure_uv(context, target, name)
    ensure_uv(context, target)

    copy = material.copy()
    copy.name = f"{material.name}.{target.name}"
    _put_material(target, copy)
    copy_node = yp_node_of(copy)
    copy_node.node_tree = copy_node.node_tree.copy()
    copy_node.node_tree.name = "Ucupaint " + copy.name
    tree = copy_node.node_tree
    yp = tree.yp
    layer_common.duplicate_layer_nodes_and_images(tree, packed_duplicate=False)
    for uv in yp.uvs:
        process = tree.nodes.get(uv.tangent_process)
        if process and process.node_tree:
            process.node_tree = process.node_tree.copy()

    fills = {"BLACK": (0.0, 0.0, 0.0, 1.0), "WHITE": (1.0, 1.0, 1.0, 1.0), "KEEP": None}
    for layer in yp.layers:
        if layer.type == "IMAGE":
            source = common.get_layer_source(layer)
            if source and _painted(source.image):
                clear = None if mask_mode == "KEEP" else (0.0, 0.0, 0.0, 0.0)
                source.image = _fresh_image(source.image, clear, target.name)
        for mask in layer.masks:
            if mask.type != "IMAGE":
                continue
            source = common.get_mask_source(mask)
            if not (source and _painted(source.image)):
                continue
            if source.image.yia.is_image_atlas or source.image.yua.is_udim_atlas:
                raise RuntimeError("Image Atlas 마스크는 아직 복사할 수 없습니다")
            source.image = _fresh_image(source.image, fills[mask_mode], target.name)
    yp.active_layer_index = yp.active_layer_index
    return copy


class AMS_OT_apply_to_selected(bpy.types.Operator):
    """Apply the active object's layered material to the other selected objects"""
    bl_idname = "ams.apply_to_selected"
    bl_label = "선택한 오브젝트에 적용"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None and any(
            o.type == "MESH" and o != context.active_object for o in context.selected_objects)

    def execute(self, context):
        source = context.active_object
        material = source.active_material
        targets = [o for o in context.selected_objects if o.type == "MESH" and o != source]
        mode = context.scene.ams_apply_mode
        try:
            for target in targets:
                if mode == "SHARED":
                    _activate(context, target)
                    layers = yp_node_of(material).node_tree.yp.layers
                    ensure_uv(context, target, next((l.uv_name for l in layers if l.uv_name), ""))
                    _put_material(target, material)
                else:
                    apply_independent(context, material, target, mode)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"FINISHED"}
        finally:
            _activate(context, source)
        self.report({"INFO"}, f"{len(targets)}개 오브젝트에 적용")
        return {"FINISHED"}


class AMS_OT_save_asset(bpy.types.Operator):
    """Mark the material as an asset so it can be dragged onto objects from the Asset Browser"""
    bl_idname = "ams.save_asset"
    bl_label = "에셋으로 저장"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.active_object and context.active_object.active_material)

    def execute(self, context):
        mat = context.active_object.active_material
        mat.asset_mark()
        mat.asset_generate_preview()
        mat.use_fake_user = True
        self.report({"INFO"}, f"'{mat.name}' 에셋 등록. 파일을 저장해야 남습니다.")
        return {"FINISHED"}


# ---------------------------------------------------------------- mask and paint

def _brush_color(context, color):
    paint = context.tool_settings.image_paint
    unified = getattr(paint, "unified_paint_settings", None) or getattr(
        context.tool_settings, "unified_paint_settings", None)
    for owner in (paint.brush, unified):
        if owner is not None:
            try:
                owner.color = color
            except (AttributeError, TypeError):
                pass


def _select_target(context, layer_index, mask_index):
    """Make a layer (mask_index -1) or one of its masks the thing the brush paints."""
    yp = _active_yp(context)
    yp.active_layer_index = layer_index
    layer = yp.layers[layer_index]
    for index, mask in enumerate(layer.masks):
        mask.active_edit = index == mask_index
    return yp, layer


class AMS_OT_paint(bpy.types.Operator):
    """Start painting this layer or its mask"""
    bl_idname = "ams.paint"
    bl_label = "칠하기"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    mask_index: IntProperty(default=-1)

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        yp, layer = _select_target(context, self.layer_index, self.mask_index)
        if self.mask_index < 0 and layer.type != "IMAGE":
            self.report({"INFO"}, "이 레이어는 마스크를 칠하거나 '색칠 레이어'를 추가하세요")
            return {"FINISHED"}
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
        context.tool_settings.image_paint.mode = "IMAGE"
        _uc("common").set_active_image_for_editor_and_painting(yp)
        if self.mask_index >= 0:
            _brush_color(context, (1.0, 1.0, 1.0))
        return {"FINISHED"}


class AMS_OT_add_paint_layer(bpy.types.Operator):
    """Add an empty layer on top and start painting color on it"""
    bl_idname = "ams.add_paint_layer"
    bl_label = "+ 색칠 레이어"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        uv = ensure_uv(context, obj)
        yp = _active_yp(context)
        if yp.layers:
            yp.active_layer_index = 0
        name = _unique(f"{obj.name} 색칠", yp.layers)
        bpy.ops.wm.y_new_layer(type="IMAGE", name=name, uv_map=uv, add_mask=False)
        index = next(i for i, layer in enumerate(yp.layers) if layer.name == name)
        bpy.ops.ams.paint(layer_index=index, mask_index=-1)
        _brush_color(context, tuple(context.scene.ams_color))
        return {"FINISHED"}


class AMS_OT_brush_value(bpy.types.Operator):
    """White reveals the layer, black hides it"""
    bl_idname = "ams.brush_value"
    bl_label = "브러시 값"

    value: bpy.props.FloatProperty(default=1.0, min=0.0, max=1.0)

    def execute(self, context):
        _brush_color(context, (self.value,) * 3)
        return {"FINISHED"}


class AMS_OT_add_mask(bpy.types.Operator):
    """Add a mask to the active layer. Edge and AO masks follow each object's shape"""
    bl_idname = "ams.add_mask"
    bl_label = "마스크 추가"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=(
        ("BLACK", "검정 (칠한 곳만 보임)", ""), ("WHITE", "흰색 (칠한 곳 지움)", ""),
        ("EDGE_DETECT", "모서리 마모", ""), ("AO", "틈새 때", "")))

    @classmethod
    def poll(cls, context):
        yp = _active_yp(context)
        return bool(yp and yp.layers)

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        uv = ensure_uv(context, obj)
        yp = _active_yp(context)
        layer = yp.layers[yp.active_layer_index]
        label = dict(BLACK="마스크", WHITE="마스크", EDGE_DETECT="모서리", AO="틈새")[self.kind]
        name = _unique(f"{layer.name} {label}", layer.masks)
        if self.kind in {"BLACK", "WHITE"}:
            bpy.ops.wm.y_new_layer_mask(type="IMAGE", name=name, color_option=self.kind, uv_map=uv)
        else:
            bpy.ops.wm.y_new_layer_mask(type=self.kind, name=name, uv_map=uv)
        return {"FINISHED"}


def _paint_target(context):
    """(image, uv_name) of whatever the brush currently paints."""
    common, yp = _uc("common"), _active_yp(context)
    if not yp or not yp.layers:
        return None, ""
    layer = yp.layers[yp.active_layer_index]
    for mask in layer.masks:
        if mask.active_edit and mask.type == "IMAGE":
            return common.get_mask_source(mask).image, mask.uv_name
    if layer.type == "IMAGE":
        return common.get_layer_source(layer).image, layer.uv_name
    return None, ""


def fill_faces(mesh, image, uv_name, color, face_indices=None):
    """Fill the UV area of the given faces (all faces when None)."""
    import numpy

    width, height = image.size
    pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    canvas = pixels.reshape(height, width, 4)
    if face_indices is None:
        canvas[:] = color
    else:
        uvs = (mesh.uv_layers.get(uv_name) or mesh.uv_layers.active).uv
        mesh.calc_loop_triangles()
        size = numpy.array((width, height), dtype=numpy.float64)
        for tri in mesh.loop_triangles:
            if tri.polygon_index not in face_indices:
                continue
            a, b, c = (numpy.array(uvs[i].vector) * size for i in tri.loops)
            low = numpy.clip(numpy.floor(numpy.minimum(numpy.minimum(a, b), c)) - 1, 0, size).astype(int)
            high = numpy.clip(numpy.ceil(numpy.maximum(numpy.maximum(a, b), c)) + 1, 0, size).astype(int)
            area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(area) < 1e-9 or (high <= low).any():
                continue
            ys, xs = numpy.mgrid[low[1]:high[1], low[0]:high[0]] + 0.5
            inside = numpy.ones(xs.shape, dtype=bool)
            for p, q in ((a, b), (b, c), (c, a)):
                edge = q - p
                distance = (edge[0] * (ys - p[1]) - edge[1] * (xs - p[0])) * numpy.sign(area)
                inside &= distance >= -numpy.hypot(*edge)  # one pixel of bleed
            canvas[low[1]:high[1], low[0]:high[0]][inside] = color
    image.pixels.foreach_set(pixels)
    image.update()
    image.pack()


class AMS_OT_fill(bpy.types.Operator):
    """Fill the whole mask, or only the selected faces"""
    bl_idname = "ams.fill"
    bl_label = "채우기"
    bl_options = {"REGISTER", "UNDO"}

    value: bpy.props.FloatProperty(default=1.0, min=0.0, max=1.0)
    selected_only: bpy.props.BoolProperty(default=False)

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        obj = context.active_object
        image, uv_name = _paint_target(context)
        if image is None:
            self.report({"ERROR"}, "먼저 칠할 마스크를 선택해주세요")
            return {"CANCELLED"}
        mode = obj.mode
        if mode == "EDIT":
            bpy.ops.object.mode_set(mode="OBJECT")
        faces = {p.index for p in obj.data.polygons if p.select} if self.selected_only else None
        fill_faces(obj.data, image, uv_name, (self.value, self.value, self.value, 1.0), faces)
        if mode == "EDIT":
            bpy.ops.object.mode_set(mode=mode)
        return {"FINISHED"}


# ---------------------------------------------------------------- panels

def _ops(layout, idname, text, icon="NONE", **props):
    """Draw an operator from another Atlas add-on only when it is installed."""
    category, name = idname.split(".")
    if name not in dir(getattr(bpy.ops, category)):
        return False
    button = layout.operator(idname, text=text, icon=icon)
    for key, value in props.items():
        setattr(button, key, value)
    return True


class _Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY


class AMS_PT_root(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_root"
    bl_label = "Material Studio"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        if not _ucupaint_ready():
            layout.label(text="Ucupaint 애드온을 켜주세요", icon="ERROR")
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            layout.label(text="메시 오브젝트를 선택하세요", icon="INFO")
        else:
            layout.template_ID(obj, "active_material")
        if hasattr(context.scene, "substance_painter_mode"):
            on = context.scene.substance_painter_mode
            _ops(layout, "paint.enter_substance_mode",
                 "섭페 화면 끄기" if on else "섭페 화면 켜기", "WORKSPACE")


class AMS_PT_material(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_material"
    bl_parent_id = "AMS_PT_root"
    bl_label = "1. 머티리얼 만들기 · 적용"

    def draw(self, context):
        layout = self.layout
        layout.label(text="새로 만들기")
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("ams.texture_material", icon="TEXTURE").target = "NEW"
        row = layout.row(align=True)
        row.prop(context.scene, "ams_color", text="")
        row.operator("ams.color_layer").target = "NEW"

        layout.separator()
        layout.label(text="다른 오브젝트에 적용 (마지막 선택이 원본)")
        layout.prop(context.scene, "ams_apply_mode", text="")
        layout.operator("ams.apply_to_selected", icon="DUPLICATE")
        layout.operator("ams.save_asset", icon="ASSET_MANAGER")


class AMS_PT_layers(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_layers"
    bl_parent_id = "AMS_PT_root"
    bl_label = "2. 레이어 겹치기"

    def draw(self, context):
        layout = self.layout
        column = layout.column(align=True)
        column.prop(context.scene, "ams_stack_source", text="")
        column.operator("ams.stack_material", icon="TRIA_UP_BAR")
        row = layout.row(align=True)
        row.operator("ams.texture_material", text="+ 텍스처", icon="TEXTURE").target = "ON_TOP"
        row.operator("ams.color_layer", text="+ 색").target = "ON_TOP"
        row.operator("ams.add_paint_layer", text="+ 색칠", icon="BRUSH_DATA")

        yp = _active_yp(context)
        if yp is None:
            return
        for index, layer in enumerate(yp.layers):
            active = index == yp.active_layer_index
            row = layout.box().row(align=True)
            row.prop(layer, "enable", text="", icon="HIDE_OFF" if layer.enable else "HIDE_ON")
            select = row.operator("ams.paint", text=layer.name, depress=active,
                                  icon="BRUSH_DATA" if layer.type == "IMAGE" else "MATERIAL")
            select.layer_index, select.mask_index = index, -1
            for mask_index, mask in enumerate(layer.masks):
                button = row.operator(
                    "ams.paint", text="", icon="MOD_MASK", depress=active and mask.active_edit)
                button.layer_index, button.mask_index = index, mask_index
        if yp.layers:
            self._mapping(layout, yp.layers[yp.active_layer_index])

    @staticmethod
    def _mapping(layout, layer):
        if layer.type != "IMAGE":
            return
        try:
            mapping = _uc("common").get_layer_mapping(layer)
        except (RuntimeError, AttributeError):
            return
        if mapping is None:
            return
        box = layout.box()
        box.label(text="선택 레이어 무늬 (모든 채널 동시)")
        box.column().prop(mapping.inputs["Scale"], "default_value", text="반복")
        box.prop(mapping.inputs["Rotation"], "default_value", index=2, text="회전")


class AMS_PT_paint(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_paint"
    bl_parent_id = "AMS_PT_root"
    bl_label = "3. 마스크 · 색칠"

    def draw(self, context):
        layout = self.layout
        layout.operator_menu_enum("ams.add_mask", "kind", text="선택 레이어에 마스크 추가", icon="ADD")
        row = layout.row(align=True)
        row.operator("ams.brush_value", text="드러내기 (흰)").value = 1.0
        row.operator("ams.brush_value", text="숨기기 (검)").value = 0.0
        brush = context.tool_settings.image_paint.brush
        if brush is not None:
            column = layout.column(align=True)
            column.prop(brush, "size", text="크기")
            column.prop(brush, "strength", text="세기")
        row = layout.row(align=True)
        row.label(text="전체")
        row.operator("ams.fill", text="보이기").value = 1.0
        row.operator("ams.fill", text="숨기기").value = 0.0
        row = layout.row(align=True)
        row.label(text="선택 면")
        for text, value in (("보이기", 1.0), ("숨기기", 0.0)):
            button = row.operator("ams.fill", text=text)
            button.value, button.selected_only = value, True
        _ops(layout, "paint.atlas_pack_all_masks", "칠한 내용 저장", "PACKAGE")


class AMS_PT_output(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_output"
    bl_parent_id = "AMS_PT_root"
    bl_label = "4. 확인 · 베이크 · 내보내기"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        if hasattr(scene, "substance_view_mode"):
            layout.prop(scene, "substance_view_mode", text="채널 보기")
        _ops(layout, "paint.substance_bake_window", "메시 맵 베이크", "RENDER_STILL")
        row = layout.row(align=True)
        _ops(row, "paint.atlas_make_highpoly_from_low", "Low → High")
        _ops(row, "paint.atlas_make_lowpoly_from_high", "High → Low")
        _ops(layout, "paint.atlas_auto_pair_and_cage", "Low/High 자동 페어")
        _ops(layout, "paint.atlas_easy_bake_all", "1클릭 전체 베이크")
        column = layout.column(align=True)
        _ops(column, "paint.atlas_build_stylized_painterly_shader", "스타일라이즈 셰이더 만들기")
        _ops(column, "paint.atlas_bake_stylized_painterly", "가벼운 맵으로 베이크")
        for name, text in (("atlas_stylized_bake_res", "해상도"), ("atlas_stylized_export_dir", "폴더")):
            if hasattr(scene, name):
                column.prop(scene, name, text=text)
        _ops(column, "paint.atlas_export_stylized_bundle", "UE5 · Roblox 내보내기", "EXPORT")


class AMS_PT_tools(_Panel, bpy.types.Panel):
    bl_idname = "AMS_PT_tools"
    bl_parent_id = "AMS_PT_root"
    bl_label = "도구 (UV · 상세 설정)"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        _ops(layout, "paint.substance_auto_uv_unwrap", "UV 자동 펴기", "UV_DATA")
        _ops(layout, "paint.open_atlas_ucupaint_layer_stack", "Ucupaint 상세 창", "RENDERLAYERS")
        brush = context.tool_settings.image_paint.brush
        if brush is not None:
            layout.prop(brush, "texture", text="브러시 알파")
            layout.prop(brush.texture_slot, "map_mode", text="알파 정렬")
            layout.prop(context.tool_settings.image_paint, "stencil_image", text="스텐실")


CLASSES = (
    AMS_OT_texture_material, AMS_OT_color_layer, AMS_OT_stack_material,
    AMS_OT_apply_to_selected, AMS_OT_save_asset, AMS_OT_paint, AMS_OT_add_paint_layer,
    AMS_OT_brush_value, AMS_OT_add_mask, AMS_OT_fill,
    AMS_PT_root, AMS_PT_material, AMS_PT_layers, AMS_PT_paint, AMS_PT_output, AMS_PT_tools,
)


# ---------------------------------------------------------------- hide the old scattered panels

def _never(cls, context):
    return False


def _hide_legacy():
    for name in LEGACY_PANELS:
        cls = getattr(bpy.types, name, None)
        if cls is None or cls.__dict__.get("_ams_hidden"):
            continue
        cls._ams_original_poll = cls.__dict__.get("poll")
        bpy.utils.unregister_class(cls)
        cls.poll = classmethod(_never)
        cls._ams_hidden = True
        bpy.utils.register_class(cls)  # stays registered so its owner can unregister it


def _restore_legacy():
    for name in LEGACY_PANELS:
        cls = getattr(bpy.types, name, None)
        if cls is None or not cls.__dict__.get("_ams_hidden"):
            continue
        bpy.utils.unregister_class(cls)
        if cls._ams_original_poll is None:
            del cls.poll
        else:
            cls.poll = cls._ams_original_poll
        del cls._ams_hidden, cls._ams_original_poll
        bpy.utils.register_class(cls)


def _hide_later():
    _hide_legacy()
    return None


@bpy.app.handlers.persistent
def _on_load(_dummy):
    _hide_legacy()


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    scene = bpy.types.Scene
    scene.ams_color = bpy.props.FloatVectorProperty(
        name="색", subtype="COLOR", size=3, min=0.0, max=1.0, default=(0.5, 0.3, 0.15))
    scene.ams_stack_source = bpy.props.PointerProperty(name="위에 얹을 머티리얼", type=bpy.types.Material)
    scene.ams_apply_mode = EnumProperty(name="적용 방식", items=(
        ("BLACK", "따로 칠하기 · 마스크 비우고 시작", "무늬는 공유, 마스크는 오브젝트마다 새로"),
        ("WHITE", "따로 칠하기 · 마스크 꽉 채우고 시작", "위 레이어가 전부 보이는 상태에서 지워 나감"),
        ("KEEP", "따로 칠하기 · 원본 칠을 복사", "UV 배치가 같은 복제 오브젝트용"),
        ("SHARED", "완전히 같은 머티리얼 공유", "한 곳에서 칠하면 모두 바뀜"),
    ), default="BLACK")
    bpy.app.handlers.load_post.append(_on_load)
    bpy.app.timers.register(_hide_later, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_hide_later):
        bpy.app.timers.unregister(_hide_later)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    _restore_legacy()
    for name in ("ams_color", "ams_stack_source", "ams_apply_mode"):
        delattr(bpy.types.Scene, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

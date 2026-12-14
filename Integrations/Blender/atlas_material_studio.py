"""Atlas Material Studio: one workflow panel on top of Ucupaint.

1 material (build from textures, reuse on other objects) -> 2 layers and masks
(mixing creates a new, nameable material; originals stay) -> 3 paint on the
real colors -> 4 check, bake, export.
"""

import importlib
import os
import re
import sys

import bpy
import bpy.utils.previews
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty)

bl_info = {
    "name": "Atlas Material Studio",
    "author": "UE Asset Atlas",
    "version": (1, 2, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Seam & Painter",
    "category": "Material",
}

CATEGORY = "Painting"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".tga", ".bmp", ".webp"}
MIX_TAG = "ams_mix"  # custom property marking a mixed material
PICK_TAG = "ams_picked"  # names of the checked layers, stored on the layer tree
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


# ---------------------------------------------------------------- layer values
#
# Ucupaint keeps opacities and constant channel values on the layer's node
# inputs. Writing only the property changes the number on screen, not the render.

def value_target(entity, prop):
    """(owner, attribute) that really drives the render; pass to layout.prop."""
    socket = _uc("common").get_entity_prop_input(entity, prop)
    return (socket, "default_value") if socket else (entity, prop)


def get_value(entity, prop):
    return getattr(*value_target(entity, prop))


def set_value(entity, prop, value):
    socket = _uc("common").get_entity_prop_input(entity, prop)
    if isinstance(value, (tuple, list)):
        setattr(entity, prop, tuple(value[:3]))
        if socket:
            socket.default_value = (*value[:3], 1.0)
    else:
        setattr(entity, prop, value)
        if socket:
            socket.default_value = value


def override_channel(yp, layer_name, channel_name, value):
    """Give a layer a constant value on one channel."""
    for index, root in enumerate(yp.channels):
        if root.name != channel_name:
            continue
        def channel():  # enabling rebuilds the layer, so look it up again
            return next(l for l in yp.layers if l.name == layer_name).channels[index]
        channel().enable = True
        channel().override = True
        set_value(channel(), "override_color" if isinstance(value, tuple) else "override_value", value)


# ---------------------------------------------------------------- UV masks for faces

MASK_UV = "AMS_Mask"


def uv_problem(mesh, uv_name, face_groups, size=512):
    """Why one painted mask per face group cannot use this UV map, or "" when it can."""
    import numpy

    uvs = mesh.uv_layers[uv_name].uv
    owner = numpy.full((size, size), -1, dtype=numpy.int32)
    mesh.calc_loop_triangles()
    clashes = 0
    for tri in mesh.loop_triangles:
        corners = [tuple(uvs[i].vector) for i in tri.loops]
        if any(v < -1e-4 or v > 1.0001 for corner in corners for v in corner):
            return "UV가 0~1 밖에 있습니다"
        hit = _raster(corners, size, size, -0.01)
        if hit is None:
            continue
        rows, columns, inside = hit
        group = face_groups[tri.polygon_index]
        region = owner[rows, columns]
        clashes += int(((region >= 0) & (region != group) & inside).sum())
        region[inside] = group
    return "부위끼리 UV가 겹칩니다" if clashes > 4 else ""


def mask_uv(context, obj, face_groups):
    """(UV map to paint the masks on, why a new one was needed). Existing maps are kept."""
    layers = obj.data.uv_layers
    active = layers.active.name
    problem = uv_problem(obj.data, active, face_groups)
    if not problem:
        return active, ""
    if MASK_UV in layers and not uv_problem(obj.data, MASK_UV, face_groups):
        return MASK_UV, problem
    render = next((layer.name for layer in layers if layer.active_render), active)
    new = layers.new(name=MASK_UV, do_init=True)
    if new is None:
        raise RuntimeError("UV 맵이 8개라 마스크용 UV를 더 만들 수 없습니다")
    name = new.name
    layers.active = layers[name]
    _activate(context, obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.reveal()
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.005)
    bpy.ops.object.mode_set(mode="OBJECT")
    layers = obj.data.uv_layers
    layers.active = layers[active]
    layers[render].active_render = True
    return name, problem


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
                ensure_mix(context, mix_name_for(
                    obj.active_material, material_name_from_files(names, folder)))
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
        else:
            ensure_mix(context, mix_name_for(obj.active_material, "색"))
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


def _layers_from_plain(context, mat, source, uv):
    """Give the plain material `mat` a Ucupaint layer that looks like `source`."""
    mat.use_nodes = True
    color = _flat_color(source)
    _quick_setup(context, mat)
    if _has_images(source):
        bpy.ops.wm.y_open_images_from_material_as_single_layer(
            mat_name=source.name, uv_map=uv, add_mask=False)
    if not _active_yp(context).layers:
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=_unique(source.name, []), solid_color=color, uv_map=uv)


def is_mix(mat):
    return bool(mat and mat.get(MIX_TAG) and yp_node_of(mat))


def mix_name_for(base, added):
    return f"{base.name} + {added}" if base else f"{added} 믹스"


def ensure_mix(context, name):
    """Make the active material a mixed material, leaving the original untouched.

    A material that already is a mix is edited in place; anything else is
    copied into a new material, which takes over the slot.
    """
    obj = context.active_object
    _activate(context, obj)
    base = obj.active_material
    if is_mix(base):
        return base
    uv = ensure_uv(context, obj)
    if base is None:
        mix = bpy.data.materials.new(name)
        mix.use_nodes = True
        _put_material(obj, mix)
        _quick_setup(context, mix)
    else:
        base.use_fake_user = True  # the original stays in the file
        mix = base.copy()
        mix.name = name
        _put_material(obj, mix)
        if yp_node_of(base):
            for layer_uv in _uv_names(base):
                ensure_uv(context, obj, layer_uv)
            _detach(mix, "KEEP", mix.name)
        else:
            _layers_from_plain(context, mix, base, uv)
    mix[MIX_TAG] = True
    mix.use_fake_user = True
    return mix


def stack_material(context, source, name=""):
    """Mix `source` over the active material: new layer(s) hidden by a black mask."""
    obj = context.active_object
    previous = obj.active_material
    if source is None or source == previous:
        raise RuntimeError("위에 얹을 다른 머티리얼을 골라주세요")
    had_slot = bool(obj.data.materials)
    mix = ensure_mix(context, name or mix_name_for(previous, source.name))
    try:
        return _stack_onto(context, source)
    except RuntimeError:
        if mix != previous:  # do not leave a half-made mix behind
            if had_slot:
                _put_material(obj, previous)
            else:
                obj.data.materials.clear()
            bpy.data.materials.remove(mix)
        raise


def _stack_onto(context, source, mask=True):
    obj = context.active_object
    uv = ensure_uv(context, obj)
    yp = _active_yp(context)
    before = {layer.name for layer in yp.layers}
    if yp.layers:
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
        if mask and not any(item.type == "IMAGE" for item in layer.masks):
            bpy.ops.wm.y_new_layer_mask(
                type="IMAGE", name=_unique(name + " 마스크", layer.masks),
                color_option="BLACK", uv_map=uv)
    _clear_thumbs()
    return added


class AMS_OT_stack_material(bpy.types.Operator):
    """Stack the chosen material on top of the current one; paint its mask to reveal it"""
    bl_idname = "ams.stack_material"
    bl_label = "이 머티리얼을 위에 얹기"
    bl_options = {"REGISTER", "UNDO"}

    mix_name: StringProperty(name="새 이름", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return AMS_OT_texture_material.poll(context) and context.scene.ams_stack_source is not None

    def invoke(self, context, event):
        current = context.active_object.active_material
        if is_mix(current):
            return self.execute(context)
        self.mix_name = mix_name_for(current, context.scene.ams_stack_source.name)
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        self.layout.label(text="원본은 그대로 두고 새 머티리얼을 만듭니다")
        self.layout.prop(self, "mix_name")

    def execute(self, context):
        try:
            added = stack_material(context, context.scene.ams_stack_source, self.mix_name.strip())
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        name = context.active_object.active_material.name
        self.report({"INFO"}, f"'{name}': {len(added)}개 레이어를 얹었습니다. 마스크를 칠하면 드러납니다.")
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


def _uv_names(material):
    names = set()
    for layer in yp_node_of(material).node_tree.yp.layers:
        names.add(layer.uv_name)
        names.update(mask.uv_name for mask in layer.masks)
    return sorted(name for name in names if name)


def apply_independent(context, material, target, mask_mode="BLACK"):
    """Give `target` its own copy of `material`: textures shared, masks and paint separate."""
    _activate(context, target)
    for name in _uv_names(material):
        ensure_uv(context, target, name)
    ensure_uv(context, target)

    copy = material.copy()
    copy.name = f"{material.name}.{target.name}"
    _put_material(target, copy)
    _detach(copy, mask_mode, target.name)
    return copy


def _detach(copy, mask_mode, suffix):
    """Give the material copy its own layer tree and painted images."""
    common, layer_common = _uc("common"), _uc("layer_common")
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
                source.image = _fresh_image(source.image, clear, suffix)
        for mask in layer.masks:
            if mask.type != "IMAGE":
                continue
            source = common.get_mask_source(mask)
            if not (source and _painted(source.image)):
                continue
            if source.image.yia.is_image_atlas or source.image.yua.is_udim_atlas:
                raise RuntimeError("Image Atlas 마스크는 아직 복사할 수 없습니다")
            source.image = _fresh_image(source.image, fills[mask_mode], suffix)
    yp.active_layer_index = yp.active_layer_index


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


def assign_material(context, obj, mat):
    """Put `mat` on obj (on the selected faces in edit mode), keeping the old one in the file."""
    editing = obj.mode == "EDIT"
    if editing:
        bpy.ops.object.mode_set(mode="OBJECT")
    faces = [p.index for p in obj.data.polygons if p.select] if editing else []
    _activate(context, obj)
    if yp_node_of(mat):
        for name in _uv_names(mat):
            ensure_uv(context, obj, name)
    ensure_uv(context, obj)
    old = obj.active_material
    if old is not None:
        old.use_fake_user = True
    if old is not None and 0 < len(faces) < len(obj.data.polygons):
        if mat.name not in obj.data.materials:
            obj.data.materials.append(mat)
        index = obj.data.materials.find(mat.name)
        for face in faces:
            obj.data.polygons[face].material_index = index
        obj.active_material_index = index
    else:
        _put_material(obj, mat)
    if editing:
        bpy.ops.object.mode_set(mode="EDIT")


class AMS_OT_assign_material(bpy.types.Operator):
    """Assign this mixed material to the object (only the selected faces in edit mode)"""
    bl_idname = "ams.assign_material"
    bl_label = "믹스 머티리얼 적용"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty()

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == "MESH")

    def execute(self, context):
        mat = bpy.data.materials.get(self.name)
        if mat is None:
            self.report({"ERROR"}, "머티리얼을 찾을 수 없습니다")
            return {"CANCELLED"}
        assign_material(context, context.active_object, mat)
        self.report({"INFO"}, f"'{mat.name}' 적용")
        return {"FINISHED"}


def mixed_materials():
    return [mat for mat in bpy.data.materials if is_mix(mat)]


class AMS_MT_mixed(bpy.types.Menu):
    bl_idname = "AMS_MT_mixed"
    bl_label = "새 머티리얼 / 믹스 머티리얼"

    def draw(self, context):
        layout = self.layout
        layout.label(text="믹스 머티리얼 (누르면 바로 적용)")
        mixes = mixed_materials()
        if not mixes:
            layout.label(text="아직 없습니다 · 2번에서 겹치면 생깁니다", icon="INFO")
        for mat in mixes:
            icon = mat.preview.icon_id if mat.preview else 0
            args = {"icon_value": icon} if icon else {"icon": "MATERIAL"}
            layout.operator("ams.assign_material", text=mat.name, **args).name = mat.name
        layout.separator()
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator("ams.color_layer", text="새 색 머티리얼", icon="ADD").target = "NEW"
        layout.operator("ams.texture_material", text="새 텍스처 머티리얼", icon="TEXTURE").target = "NEW"


def _draw_in_material_tab(self, context):
    obj = context.active_object
    if obj is not None and obj.type == "MESH":
        self.layout.menu("AMS_MT_mixed", text="+ 믹스 머티리얼", icon="ADD")


MATERIAL_TAB_PANELS = ("EEVEE_MATERIAL_PT_context_material", "CYCLES_PT_context_material")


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


def leave_mask_view(yp):
    """Back from the grayscale mask view to the material (a single channel view stays)."""
    if yp.preview_mode and yp.preview_mode_type != "CHANNEL":
        yp.preview_mode = False


def _select_target(context, layer_index, mask_index):
    """Make a layer (mask_index -1) or one of its masks the thing the brush paints."""
    yp = _active_yp(context)
    # Before the index changes: Ucupaint cannot rebuild the mask view for another layer.
    leave_mask_view(yp)
    yp.active_layer_index = layer_index
    layer = yp.layers[layer_index]
    for index, mask in enumerate(layer.masks):
        mask.active_edit = index == mask_index
    return yp, layer


def _show_real_colors(context, yp):
    """Paint masks while the viewport keeps showing the finished material."""
    # A single channel view chosen in the Painter screen stays while painting.
    if yp.preview_mode and yp.preview_mode_type != "CHANNEL":
        yp.preview_mode = False
    _show_shading(context)


def _show_shading(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            shading = area.spaces.active.shading
            if shading.type in {"SOLID", "WIREFRAME"}:
                shading.type = "MATERIAL"
            area.tag_redraw()


def _brush_is_gray(context):
    brush = context.tool_settings.image_paint.brush
    if brush is None:
        return False
    low, high = min(brush.color), max(brush.color)
    return high - low < 1e-4 and (high < 1e-4 or low > 0.999)


class AMS_OT_paint(bpy.types.Operator):
    """Paint this layer or mask while the viewport keeps the real colors. Shift-click checks the layer"""
    bl_idname = "ams.paint"
    bl_label = "칠하기"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    mask_index: IntProperty(default=-1)

    def invoke(self, context, event):
        if event.shift and self.mask_index < 0:
            return bpy.ops.ams.pick_layer(layer_index=self.layer_index)
        return self.execute(context)

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        yp, layer = _select_target(context, self.layer_index, self.mask_index)
        mask = layer.masks[self.mask_index] if self.mask_index >= 0 else None
        if mask is not None and mask.type != "IMAGE":
            self.report({"INFO"}, "효과 마스크입니다. 영역은 검정/흰 마스크를 더해서 칠하세요")
            return {"FINISHED"}
        if mask is None and layer.type != "IMAGE":
            self.report({"INFO"}, "이 레이어는 마스크를 칠하거나 '색칠 레이어'를 추가하세요")
            return {"FINISHED"}
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
        context.tool_settings.image_paint.mode = "IMAGE"
        _uc("common").set_active_image_for_editor_and_painting(yp)
        _show_real_colors(context, yp)
        if mask is not None and not _brush_is_gray(context):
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


# ---------------------------------------------------------------- checked layers

def picked_indices(yp):
    names = set(yp.id_data.get(PICK_TAG, []))
    return [i for i, layer in enumerate(yp.layers) if layer.name in names]


def target_indices(yp):
    """Checked layers, or the active one when nothing is checked."""
    return picked_indices(yp) or ([yp.active_layer_index] if yp.layers else [])


class AMS_OT_pick_layer(bpy.types.Operator):
    """Check this layer so the mask buttons apply to every checked layer"""
    bl_idname = "ams.pick_layer"
    bl_label = "레이어 선택"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        yp = _active_yp(context)
        name = yp.layers[self.layer_index].name
        picked = [yp.layers[i].name for i in picked_indices(yp)]
        picked = [n for n in picked if n != name] if name in picked else picked + [name]
        yp.id_data[PICK_TAG] = picked
        return {"FINISHED"}


# ---------------------------------------------------------------- masks

MASK_LABELS = {
    "BLACK": "검정", "WHITE": "흰색", "EDGE_DETECT": "모서리", "AO": "틈새",
    "NOISE": "얼룩", "VORONOI": "셀",
}


def add_mask(context, kind):
    """Add one mask to the active layer and return its index."""
    uv = ensure_uv(context, context.active_object)
    yp = _active_yp(context)
    layer = yp.layers[yp.active_layer_index]
    name = _unique(f"{layer.name} {MASK_LABELS[kind]}", layer.masks)
    options = {"name": name, "uv_map": uv, "blend_type": "MULTIPLY"}
    if kind in {"BLACK", "WHITE"}:
        options.update(type="IMAGE", color_option=kind)
    elif kind in {"NOISE", "VORONOI"}:
        # Object coordinates: the effect does not depend on the UV layout.
        options.update(type=kind, texcoord_type="Object")
    else:
        options.update(type=kind)
    bpy.ops.wm.y_new_layer_mask(**options)
    _clear_thumbs()  # a deleted mask image's name may have been reused
    yp = _active_yp(context)
    masks = yp.layers[yp.active_layer_index].masks
    return next(i for i, mask in enumerate(masks) if mask.name == name)


class AMS_OT_add_mask(bpy.types.Operator):
    """Add a mask to the checked layers (or the active one). Black/white start painting right away"""
    bl_idname = "ams.add_mask"
    bl_label = "마스크 추가"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=(
        ("BLACK", "검정 마스크 (칠한 곳만 보임)", ""), ("WHITE", "흰 마스크 (칠한 곳 지움)", ""),
        ("EDGE_DETECT", "모서리 마모", ""), ("AO", "틈새 때", ""),
        ("NOISE", "얼룩 (노이즈)", ""), ("VORONOI", "셀 무늬", "")))

    @classmethod
    def poll(cls, context):
        yp = _active_yp(context)
        return bool(yp and yp.layers)

    def execute(self, context):
        _activate(context, context.active_object)
        yp = _active_yp(context)
        targets = target_indices(yp)
        active = yp.active_layer_index
        active = active if active in targets else targets[0]
        made = {}
        for index in targets:
            _active_yp(context).active_layer_index = index
            made[index] = add_mask(context, self.kind)
        _active_yp(context).active_layer_index = active
        if self.kind in {"BLACK", "WHITE"}:
            bpy.ops.ams.paint(layer_index=active, mask_index=made[active])
            _brush_color(context, (1.0,) * 3 if self.kind == "BLACK" else (0.0,) * 3)
        self.report({"INFO"}, f"{len(made)}개 레이어에 {MASK_LABELS[self.kind]} 마스크 추가")
        return {"FINISHED"}


class AMS_OT_effect_layer(bpy.types.Operator):
    """New layer in the chosen color, shaped by an effect mask and limited by a paintable mask"""
    bl_idname = "ams.effect_layer"
    bl_label = "+ 효과 레이어"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=(
        ("NOISE", "얼룩 (노이즈)", ""), ("VORONOI", "셀 무늬", ""),
        ("EDGE_DETECT", "모서리 마모", ""), ("AO", "틈새 때", "")))

    @classmethod
    def poll(cls, context):
        return AMS_OT_texture_material.poll(context)

    def execute(self, context):
        obj = context.active_object
        _activate(context, obj)
        ensure_mix(context, mix_name_for(obj.active_material, MASK_LABELS[self.kind]))
        uv = ensure_uv(context, obj)
        yp = _active_yp(context)
        if yp.layers:
            yp.active_layer_index = 0
        name = _unique(f"{MASK_LABELS[self.kind]} 효과", yp.layers)
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=name, solid_color=tuple(context.scene.ams_color),
            uv_map=uv, add_mask=False)
        yp = _active_yp(context)
        index = next(i for i, layer in enumerate(yp.layers) if layer.name == name)
        yp.active_layer_index = index
        add_mask(context, self.kind)
        painted = add_mask(context, "WHITE")
        bpy.ops.ams.paint(layer_index=index, mask_index=painted)
        _brush_color(context, (0.0, 0.0, 0.0))
        self.report({"INFO"}, "검정으로 칠하면 그 자리의 효과가 지워집니다")
        return {"FINISHED"}


def _mask_at(context, layer_index, mask_index):
    layer = _active_yp(context).layers[layer_index]
    return layer, layer.masks[mask_index]


def invert_pixels(image):
    import numpy

    pixels = numpy.empty(len(image.pixels), dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    shaped = pixels.reshape(-1, image.channels)
    shaped[:, :3] = 1.0 - shaped[:, :3]
    image.pixels.foreach_set(pixels)
    image.update()
    image.pack()


class AMS_OT_invert_mask(bpy.types.Operator):
    """Swap the shown and hidden areas of this mask"""
    bl_idname = "ams.invert_mask"
    bl_label = "마스크 반전"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    mask_index: IntProperty()

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        layer, mask = _mask_at(context, self.layer_index, self.mask_index)
        image = _uc("common").get_mask_source(mask).image if mask.type == "IMAGE" else None
        if image is not None and not (image.yia.is_image_atlas or image.yua.is_udim_atlas):
            # Real pixels, so white keeps meaning "show" while painting.
            invert_pixels(image)
            _refresh_thumb(image)
        else:
            modifier = next((m for m in mask.modifiers if m.type == "INVERT"), None)
            if modifier is not None:
                modifier.enable = not modifier.enable
            else:
                # Ucupaint's operator also pokes its own UI list, which is empty here.
                _uc("MaskModifier").add_new_mask_modifier(mask, "INVERT")
                _uc("node_arrangements").rearrange_layer_nodes(layer)
                _uc("node_connections").reconnect_layer_nodes(layer)
        return {"FINISHED"}


class AMS_OT_remove_mask(bpy.types.Operator):
    """Delete this mask"""
    bl_idname = "ams.remove_mask"
    bl_label = "마스크 삭제"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    mask_index: IntProperty()

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        obj = context.active_object
        mode = obj.mode
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        tree = _active_yp(context).id_data
        tree.yp.active_layer_index = self.layer_index
        layer, mask = _mask_at(context, self.layer_index, self.mask_index)
        _uc("Mask").remove_mask(layer, mask, obj)
        layer = tree.yp.layers[self.layer_index]
        connections, arrangements = _uc("node_connections"), _uc("node_arrangements")
        connections.reconnect_layer_nodes(layer)
        arrangements.rearrange_layer_nodes(layer)
        connections.reconnect_yp_nodes(tree)
        arrangements.rearrange_yp_nodes(tree)
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
        return {"FINISHED"}


class AMS_OT_mask_view(bpy.types.Operator):
    """Switch the viewport between the finished material and the active mask in grayscale"""
    bl_idname = "ams.mask_view"
    bl_label = "보기 전환"
    bl_options = {"REGISTER", "UNDO"}

    mask_only: BoolProperty()

    @classmethod
    def poll(cls, context):
        return _active_yp(context) is not None

    def execute(self, context):
        yp = _active_yp(context)
        if self.mask_only:
            layer = yp.layers[yp.active_layer_index] if yp.layers else None
            if layer is None or not any(mask.active_edit for mask in layer.masks):
                self.report({"ERROR"}, "먼저 마스크 썸네일 아래의 '칠하기'를 눌러주세요")
                return {"CANCELLED"}
        yp.preview_mode = False
        _show_real_colors(context, yp)
        if self.mask_only:
            yp.preview_mode_type = "SPECIFIC_MASK"
            yp.preview_mode = True
        return {"FINISHED"}


# ---------------------------------------------------------------- mask thumbnails

THUMB = 64
_thumbs = None
thumb_listeners = []  # callbacks(image or None) for other thumbnail caches


def thumb_pixels(image):
    """Flat RGBA of a THUMB x THUMB downsample."""
    import numpy

    width, height = image.size
    pixels = numpy.empty(len(image.pixels), dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, image.channels)
    rows = numpy.arange(THUMB) * height // THUMB
    cols = numpy.arange(THUMB) * width // THUMB
    small = numpy.ones((THUMB, THUMB, 4), dtype=numpy.float32)
    small[:, :, :3] = pixels[rows][:, cols][:, :, :3]
    return small.ravel()


def _fill_thumb(preview, image):
    flat = thumb_pixels(image)
    preview.image_size = (THUMB, THUMB)
    preview.image_pixels_float.foreach_set(flat)
    preview.icon_size = (THUMB, THUMB)
    preview.icon_pixels_float.foreach_set(flat)


def _thumb(image):
    if _thumbs is None or image is None or not image.size[0] or image.channels < 3:
        return None
    preview = _thumbs.get(image.name_full)
    if preview is None:
        preview = _thumbs.new(image.name_full)
        _fill_thumb(preview, image)
    return preview


def _refresh_thumb(image):
    """Re-read a cached thumbnail; True when it actually changed."""
    if image is not None:
        for callback in thumb_listeners:
            callback(image)
    if _thumbs is None or image is None or image.name_full not in _thumbs:
        return False
    preview = _thumbs[image.name_full]
    before = list(preview.image_pixels_float)
    _fill_thumb(preview, image)
    return before != list(preview.image_pixels_float)


def _clear_thumbs():
    if _thumbs is not None:
        _thumbs.clear()
    for callback in thumb_listeners:
        callback(None)


def _watch_strokes():
    """Keep the thumbnail of the mask being painted up to date."""
    context = bpy.context
    try:
        if context.mode == "PAINT_TEXTURE" and _ucupaint_ready():
            image, _uv = _paint_target(context)
            if image is not None and image.is_dirty and _refresh_thumb(image):
                for window in context.window_manager.windows:
                    for area in window.screen.areas:
                        if area.type != "VIEW_3D":
                            continue
                        for region in area.regions:
                            if region.type == "UI":
                                region.tag_redraw()
    except (RuntimeError, AttributeError, ReferenceError):
        pass
    return 1.0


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


def _raster(corners, width, height, bleed):
    """(row slice, column slice, inside mask) of one UV triangle, or None.

    `bleed` is in pixels: positive grows the triangle, negative shrinks it.
    """
    import numpy

    size = numpy.array((width, height), dtype=numpy.float64)
    a, b, c = (numpy.array(corner, dtype=numpy.float64) * size for corner in corners)
    low = numpy.clip(numpy.floor(numpy.minimum(numpy.minimum(a, b), c)) - 1, 0, size).astype(int)
    high = numpy.clip(numpy.ceil(numpy.maximum(numpy.maximum(a, b), c)) + 1, 0, size).astype(int)
    area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if abs(area) < 1e-9 or (high <= low).any():
        return None
    ys, xs = numpy.mgrid[low[1]:high[1], low[0]:high[0]] + 0.5
    inside = numpy.ones(xs.shape, dtype=bool)
    for p, q in ((a, b), (b, c), (c, a)):
        edge = q - p
        distance = (edge[0] * (ys - p[1]) - edge[1] * (xs - p[0])) * numpy.sign(area)
        inside &= distance >= -bleed * numpy.hypot(*edge)
    return slice(low[1], high[1]), slice(low[0], high[0]), inside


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
        for tri in mesh.loop_triangles:
            if tri.polygon_index not in face_indices:
                continue
            corners = [tuple(uvs[i].vector) for i in tri.loops]
            hit = _raster(corners, width, height, 1.0)  # one pixel of bleed
            if hit is not None:
                rows, columns, inside = hit
                canvas[rows, columns][inside] = color
    image.pixels.foreach_set(pixels)
    image.update()
    image.pack()
    _refresh_thumb(image)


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
            row = layout.row(align=True)
            row.template_ID(obj, "active_material")
            row.menu("AMS_MT_mixed", text="", icon="ADD")
            if is_mix(obj.active_material):
                layout.prop(obj.active_material, "name", text="믹스 이름")
            elif len(obj.material_slots) > 1 and _painter_layers() is not None:
                layout.label(text="슬롯은 면별 재질이라 서로 겹치지 않습니다", icon="INFO")
                layout.operator(
                    "ams.convert_material_slots", text="슬롯을 겹치는 레이어로 변환",
                    icon="NODE_MATERIAL")
            if "restore_material_slots" in dir(bpy.ops.ams) and bpy.ops.ams.restore_material_slots.poll():
                layout.operator("ams.restore_material_slots", icon="LOOP_BACK")
        if "painter_screen" in dir(bpy.ops.ams):
            row = layout.row()
            row.scale_y = 1.4
            row.operator("ams.painter_screen", icon="RENDERLAYERS")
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
    bl_label = "2. 레이어 · 마스크"

    def draw(self, context):
        layout = self.layout
        column = layout.column(align=True)
        column.prop(context.scene, "ams_stack_source", text="")
        column.operator("ams.stack_material", icon="TRIA_UP_BAR")
        row = layout.row(align=True)
        row.operator("ams.texture_material", text="+ 텍스처", icon="TEXTURE").target = "ON_TOP"
        row.operator("ams.color_layer", text="+ 색").target = "ON_TOP"
        row.operator("ams.add_paint_layer", text="+ 색칠", icon="BRUSH_DATA")

        layout.operator_menu_enum("ams.effect_layer", "kind", text="+ 효과 레이어", icon="TEXTURE_DATA")

        yp = _active_yp(context)
        if yp is None or not yp.layers:
            return
        picked = set(picked_indices(yp))
        layout.label(text="체크(또는 Shift+클릭)로 여러 레이어 선택")
        for index, layer in enumerate(yp.layers):
            self._layer(layout, yp, index, layer, index in picked)

        box = layout.box()
        box.label(text=f"체크한 {len(picked)}개 레이어에 마스크" if picked else "선택 레이어에 마스크")
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator("ams.add_mask", text="+ 검정 마스크", icon="IMAGE_ALPHA").kind = "BLACK"
        row.operator("ams.add_mask", text="+ 흰 마스크", icon="IMAGE_DATA").kind = "WHITE"
        box.operator_menu_enum("ams.add_mask", "kind", text="효과 마스크 더하기", icon="ADD")
        self._mapping(layout, yp.layers[yp.active_layer_index])

    @staticmethod
    def _layer(layout, yp, index, layer, checked):
        active = index == yp.active_layer_index
        box = layout.box()
        row = box.row(align=True)
        row.operator(
            "ams.pick_layer", text="", emboss=False,
            icon="CHECKBOX_HLT" if checked else "CHECKBOX_DEHLT").layer_index = index
        row.prop(layer, "enable", text="", icon="HIDE_OFF" if layer.enable else "HIDE_ON")
        select = row.operator("ams.paint", text=layer.name, depress=active,
                              icon="BRUSH_DATA" if layer.type == "IMAGE" else "MATERIAL")
        select.layer_index, select.mask_index = index, -1
        if not layer.masks:
            return
        grid = box.grid_flow(row_major=True, columns=3, even_columns=True)
        for mask_index, mask in enumerate(layer.masks):
            column = grid.column(align=True)
            preview = None
            if mask.type == "IMAGE":
                source = _uc("common").get_mask_source(mask)
                preview = _thumb(source.image) if source else None
            if preview is not None and preview.icon_id:
                column.template_icon(icon_value=preview.icon_id, scale=3.0)
            else:
                placeholder = column.column()
                placeholder.scale_y = 3.0
                placeholder.label(text=MASK_LABELS.get(mask.type, "마스크"), icon="MOD_MASK")
            if mask.type == "IMAGE":
                button = column.operator(
                    "ams.paint", text="칠하기", depress=active and mask.active_edit)
                button.layer_index, button.mask_index = index, mask_index
            else:
                column.label(text="자동 모양")
            tools = column.row(align=True)
            tools.prop(mask, "enable", text="", icon="HIDE_OFF" if mask.enable else "HIDE_ON")
            for idname, icon in (("ams.invert_mask", "ARROW_LEFTRIGHT"), ("ams.remove_mask", "X")):
                button = tools.operator(idname, text="", icon=icon)
                button.layer_index, button.mask_index = index, mask_index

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
    bl_label = "3. 칠하기"

    def draw(self, context):
        layout = self.layout
        yp = _active_yp(context)
        masked = bool(yp is not None and yp.preview_mode)
        row = layout.row(align=True)
        row.operator("ams.mask_view", text="실제 색 보기", depress=not masked).mask_only = False
        row.operator("ams.mask_view", text="마스크만 보기", depress=masked).mask_only = True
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
    AMS_OT_brush_value, AMS_OT_add_mask, AMS_OT_fill, AMS_OT_pick_layer,
    AMS_OT_effect_layer, AMS_OT_invert_mask, AMS_OT_remove_mask, AMS_OT_mask_view,
    AMS_OT_assign_material, AMS_MT_mixed,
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
    _clear_thumbs()


@bpy.app.handlers.persistent
def _on_undo(_scene, _depsgraph=None):
    _clear_thumbs()  # undo/redo can change mask pixels


def smart():
    """The smart materials shipped next to this file (it imports this module)."""
    module = importlib.import_module("atlas_smart_materials")
    if module.ams is not sys.modules[__name__]:
        module = importlib.reload(module)  # an add-on update reloaded this module
    return module


def register():
    global _thumbs
    sys.modules.setdefault("atlas_material_studio", sys.modules[__name__])
    smart().register()
    _thumbs = bpy.utils.previews.new()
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
    bpy.app.handlers.undo_post.append(_on_undo)
    bpy.app.handlers.redo_post.append(_on_undo)
    bpy.app.timers.register(_hide_later, first_interval=1.0, persistent=True)
    bpy.app.timers.register(_watch_strokes, first_interval=1.0, persistent=True)
    for name in MATERIAL_TAB_PANELS:
        panel = getattr(bpy.types, name, None)
        if panel is not None:
            panel.append(_draw_in_material_tab)
    layers = _painter_layers()
    if layers is not None:
        layers.register()


def _painter_layers():
    """The Painter style layer stack, shipped next to this file."""
    # Under its add-on name this module must be importable as "atlas_material_studio".
    sys.modules.setdefault("atlas_material_studio", sys.modules[__name__])
    try:
        import atlas_painter_layers
    except ModuleNotFoundError as exc:
        if exc.name != "atlas_painter_layers":
            raise
        return None
    if atlas_painter_layers.ams is not sys.modules["atlas_material_studio"]:
        # This module was reloaded (add-on update): the stack must see the new one.
        sys.modules["atlas_material_studio"] = sys.modules[__name__]
        atlas_painter_layers = importlib.reload(atlas_painter_layers)
    return atlas_painter_layers


def unregister():
    global _thumbs
    smart().unregister()
    layers = sys.modules.get("atlas_painter_layers")
    if layers is not None:
        layers.unregister()
    for timer in (_hide_later, _watch_strokes):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    for name in MATERIAL_TAB_PANELS:
        panel = getattr(bpy.types, name, None)
        if panel is not None:
            panel.remove(_draw_in_material_tab)
    if _thumbs is not None:
        bpy.utils.previews.remove(_thumbs)
        _thumbs = None
    for handlers, handler in (
            (bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.undo_post, _on_undo),
            (bpy.app.handlers.redo_post, _on_undo)):
        if handler in handlers:
            handlers.remove(handler)
    _restore_legacy()
    for name in ("ams_color", "ams_stack_source", "ams_apply_mode"):
        delattr(bpy.types.Scene, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

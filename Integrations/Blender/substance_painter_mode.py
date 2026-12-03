# SPDX-License-Identifier: GPL-3.0-or-later
bl_info = {
    "name": "Substance Painter Mode (All-in-One)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D View Header & N-Panel > Seam & Painter (Ctrl+Alt+Shift+P)",
    "description": "One-click Substance Painter Mode: activates Ucupaint layers, smart Edge Wear / AO Dirt masks, PBR channels, and Texture Paint workspace",
    "category": "Paint",
}

import json
import os
import shutil
import uuid
import subprocess
import tempfile
import bpy
import bmesh
import addon_utils
from colorsys import hsv_to_rgb
from math import atan2, floor, pi
from random import Random
from bpy.props import BoolProperty, EnumProperty, FloatProperty

_addon_keymaps = []
_active_stencil_bypass = {}
_substance_asset_preview_collection = None


def _brush_curve_floor_get(brush, curve_name):
    mapping = getattr(brush, curve_name, None)
    if mapping is None:
        return 0.0
    try:
        mapping.update()
        points = list(mapping.curves[0].points)
        if not points:
            return 0.0
        point = min(points, key=lambda item: float(item.location[0]))
        return max(0.0, min(100.0, float(point.location[1]) * 100.0))
    except (AttributeError, IndexError, TypeError, ValueError, ReferenceError):
        return 0.0


def _brush_curve_floor_set(brush, curve_name, value):
    mapping = getattr(brush, curve_name, None)
    if mapping is None:
        return
    try:
        mapping.update()
        points = list(mapping.curves[0].points)
        if not points:
            return
        point = min(points, key=lambda item: float(item.location[0]))
        point.location[1] = max(0.0, min(100.0, float(value))) / 100.0
        mapping.update()
        brush.update_tag()
    except (AttributeError, IndexError, TypeError, ValueError, ReferenceError):
        return


def _register_painter_brush_curve_controls():
    if not hasattr(bpy.types.Brush, "atlas_painter_minimum_size"):
        bpy.types.Brush.atlas_painter_minimum_size = FloatProperty(
            name="Minimum Size (%)",
            min=0.0,
            max=100.0,
            subtype="PERCENTAGE",
            get=lambda brush: _brush_curve_floor_get(brush, "curve_size"),
            set=lambda brush, value: _brush_curve_floor_set(brush, "curve_size", value),
        )
    if not hasattr(bpy.types.Brush, "atlas_painter_minimum_opacity"):
        bpy.types.Brush.atlas_painter_minimum_opacity = FloatProperty(
            name="Minimum Stroke Opacity (%)",
            min=0.0,
            max=100.0,
            subtype="PERCENTAGE",
            get=lambda brush: _brush_curve_floor_get(brush, "curve_strength"),
            set=lambda brush, value: _brush_curve_floor_set(brush, "curve_strength", value),
        )


def _unregister_painter_brush_curve_controls():
    for name in ("atlas_painter_minimum_size", "atlas_painter_minimum_opacity"):
        if hasattr(bpy.types.Brush, name):
            delattr(bpy.types.Brush, name)


def _disable_stencil_temporarily(brush):
    if brush is None:
        return False
    try:
        pointer = brush.as_pointer()
        texture = brush.mask_texture
    except (AttributeError, ReferenceError):
        return False
    if pointer in _active_stencil_bypass:
        return True
    if texture is None:
        return False
    _active_stencil_bypass[pointer] = (brush, texture)
    try:
        brush.mask_texture = None
    except Exception:
        _active_stencil_bypass.pop(pointer, None)
        return False
    return True


def _restore_stencil_temporarily(brush=None):
    pointers = (
        [brush.as_pointer()]
        if brush is not None
        else list(_active_stencil_bypass)
    )
    restored = False
    for pointer in pointers:
        entry = _active_stencil_bypass.pop(pointer, None)
        if entry is None:
            continue
        target, texture = entry
        try:
            # Preserve a texture the user may have assigned while the bypass was held.
            if target.mask_texture is None:
                target.mask_texture = texture
                restored = True
        except (AttributeError, ReferenceError):
            pass
    return restored



PAINTER_OPEN_SOURCE_ADDONS = (
    "atlas_psd_texture_bridge",
    "bl_ext.user_default.open_painter",
    "open_painter",
    "ucupaint",
    "auto_uv_texture_preview",
    "substance_painter_export",
    "uv_seam_autobake",
    "Principled-Baker-master",
    "Principled-Baker",
)

BLENDER52_OPEN_PAINTER_EXE = os.environ.get(
    "UE_ASSET_ATLAS_BLENDER52_EXE",
    os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Programs",
        "Blender Foundation",
        "Blender 5.2.5",
        "blender-5.2.5-windows-x64",
        "blender.exe",
    ),
)


def _open_painter_runtime_ready():
    """Return true when Open Painter is already registered, even if Blender's add-on registry is stale."""
    if not hasattr(bpy.types.Scene, "open_painter"):
        return False
    try:
        for operator in ("texture_set", "layer", "native_asset", "native_view"):
            getattr(bpy.ops.open_painter, operator).get_rna_type()
        return True
    except (AttributeError, RuntimeError):
        return False


def _enable_installed_painter_addons():
    enabled = []
    for mod_name in PAINTER_OPEN_SOURCE_ADDONS:
        try:
            if (
                mod_name in {"bl_ext.user_default.open_painter", "open_painter"}
                and _open_painter_runtime_ready()
            ):
                enabled.append(mod_name)
                continue
            loaded_default, loaded_state = addon_utils.check(mod_name)
            if not loaded_state:
                addon_utils.enable(mod_name, default_set=True, persistent=True)
            enabled.append(mod_name)
        except Exception:
            pass
    return enabled


def _ensure_material(obj):
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.new(name=f"{obj.name}_PainterMat")
        mat.use_nodes = True
        obj.data.materials.append(mat)
        obj.active_material = mat
    if not mat.use_nodes:
        mat.use_nodes = True
    return mat


def _ensure_ucupaint_on_material(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return False

    def _ensure_base_layer(yp_node):
        yp_tree = getattr(yp_node, "node_tree", None)
        yp = getattr(yp_tree, "yp", None) if yp_tree else None
        if yp is None:
            return False
        if len(yp.layers) == 0 and hasattr(bpy.ops.wm, "y_new_layer"):
            try:
                bpy.ops.wm.y_new_layer(name="Base Layer", type="IMAGE")
            except Exception as exc:
                print("UCUPAINT_BASE_LAYER_CREATE_FAILED:", exc)
        return True

    # Ucupaint stores its editable stack on the inner group node tree.
    for node in mat.node_tree.nodes:
        yp_tree = getattr(node, "node_tree", None)
        yp = getattr(yp_tree, "yp", None) if yp_tree else None
        if yp is not None and getattr(yp, "is_ypaint_node", False):
            return _ensure_base_layer(node)

    if hasattr(bpy.ops, "wm") and hasattr(bpy.ops.wm, "y_quick_ypaint_node_setup"):
        try:
            bpy.ops.wm.y_quick_ypaint_node_setup()
        except Exception:
            return False
        for node in mat.node_tree.nodes:
            yp_tree = getattr(node, "node_tree", None)
            yp = getattr(yp_tree, "yp", None) if yp_tree else None
            if yp is not None and getattr(yp, "is_ypaint_node", False):
                return _ensure_base_layer(node)
    return False


def _sync_ucupaint_texture_paint_target(context):
    """Select Ucupaint's active layer/mask image as Blender's live paint canvas."""
    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH" or obj.mode != "TEXTURE_PAINT":
        return None
    mat = getattr(obj, "active_material", None)
    if mat is None:
        return None
    try:
        import importlib
        ucupaint_common = importlib.import_module("ucupaint.common")
        yp_node = ucupaint_common.get_active_ypaint_node(obj=obj, mat=mat)
        if yp_node is None or not yp_node.node_tree.yp.layers:
            return None
        ucupaint_common.set_active_image_for_editor_and_painting(yp_node.node_tree.yp)
        return context.scene.tool_settings.image_paint.canvas
    except Exception as exc:
        print("UCUPAINT_PAINT_CANVAS_SYNC_FAILED:", exc)
        return None


def _get_active_ucupaint_mask(context):
    """Resolve the active image mask, or the most recent image mask on the active layer."""
    obj = getattr(context, "active_object", None)
    mat = getattr(obj, "active_material", None) if obj and obj.type == "MESH" else None
    if mat is None:
        return None
    try:
        import importlib
        ucupaint_common = importlib.import_module("ucupaint.common")
        yp_node = ucupaint_common.get_active_ypaint_node(obj=obj, mat=mat)
        yp = getattr(getattr(yp_node, "node_tree", None), "yp", None) if yp_node else None
        if yp is None:
            return None
        layer = ucupaint_common.get_active_layer(yp)
        if layer is None:
            return None
        mask = next((candidate for candidate in layer.masks if candidate.active_edit), None)
        if mask is None:
            for index in range(len(layer.masks) - 1, -1, -1):
                candidate = layer.masks[index]
                if candidate.type == "IMAGE":
                    mask = candidate
                    break
        return (ucupaint_common, yp, layer, mask) if mask is not None else None
    except Exception as exc:
        print("UCUPAINT_ACTIVE_MASK_LOOKUP_FAILED:", exc)
        return None




_QUICK_MASK_STATE_KEY = "_atlas_substance_quick_mask_state"
_QUICK_MASK_PREFIX = "__ATLAS_QUICK_MASK_"


def _quick_mask_context(context):
    obj = getattr(context, "active_object", None)
    mat = getattr(obj, "active_material", None) if obj and obj.type == "MESH" else None
    if obj is None or mat is None or not mat.use_nodes:
        return None
    try:
        import importlib
        common = importlib.import_module("ucupaint.common")
        yp_node = common.get_active_ypaint_node(obj=obj, mat=mat)
        yp = getattr(getattr(yp_node, "node_tree", None), "yp", None) if yp_node else None
        layer = common.get_active_layer(yp) if yp is not None else None
        if yp_node is None or yp is None or layer is None:
            return None
        return common, yp_node, yp, layer, obj, mat
    except Exception as exc:
        print("ATLAS_QUICK_MASK_CONTEXT_FAILED:", exc)
        return None


def _quick_mask_read_state(scene):
    raw = scene.get(_QUICK_MASK_STATE_KEY, "")
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return state if isinstance(state, dict) and state.get("token") else None


def _quick_mask_restore_editor(context, state):
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    image_name = state.get("previous_canvas_image", "")
    previous_image = bpy.data.images.get(image_name) if image_name else None
    paint = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
    if paint is not None:
        try:
            paint.canvas = previous_image
        except (TypeError, RuntimeError):
            pass
    screen = getattr(context, "screen", None)
    if screen is not None:
        for entry in state.get("previous_editor_images", ()):
            index = entry.get("area_index", -1)
            if not isinstance(index, int) or index < 0 or index >= len(screen.areas):
                continue
            area = screen.areas[index]
            if area.type != "IMAGE_EDITOR":
                continue
            image = bpy.data.images.get(entry.get("image", ""))
            for space in area.spaces:
                if space.type == "IMAGE_EDITOR":
                    space.image = image
                    break


def _quick_mask_resolve_target(state):
    obj = bpy.data.objects.get(state.get("object", ""))
    mat = bpy.data.materials.get(state.get("material", ""))
    if obj is None or mat is None or not mat.use_nodes or not mat.node_tree:
        return None
    node = next(
        (candidate for candidate in mat.node_tree.nodes
         if candidate.name == state.get("yp_node", "")
         and getattr(getattr(candidate, "node_tree", None), "yp", None) is not None),
        None,
    )
    if node is None:
        return None
    yp = node.node_tree.yp
    layer = next((candidate for candidate in yp.layers if candidate.name == state.get("layer", "")), None)
    return (obj, mat, node, yp, layer) if layer is not None else None


def _quick_mask_clear(context):
    scene = getattr(context, "scene", None)
    state = _quick_mask_read_state(scene) if scene is not None else None
    if state is None:
        return False, "No temporary Quick Mask is active."
    target = _quick_mask_resolve_target(state)
    image_name = state.get("image", "")
    if target is not None:
        obj, mat, node, yp, layer = target
        mask = next(
            (candidate for candidate in layer.masks
             if candidate.name == state.get("mask", "")
             and candidate.name.startswith(_QUICK_MASK_PREFIX + state["token"])),
            None,
        )
        if mask is not None:
            try:
                import importlib
                mask.active_edit = False
                _quick_mask_restore_editor(context, state)
                mask_module = importlib.import_module("ucupaint.Mask")
                mask_module.remove_mask(layer, mask, obj, refresh_list=False)
                if "layer_enable_masks" in state and hasattr(layer, "enable_masks"):
                    layer.enable_masks = bool(state["layer_enable_masks"])
                for entry in state.get("previous_mask_edits", ()):
                    previous = next(
                        (candidate for candidate in layer.masks if candidate.name == entry.get("name")),
                        None,
                    )
                    if previous is not None:
                        previous.active_edit = bool(entry.get("active_edit", False))
                from ucupaint.node_connections import reconnect_layer_nodes, reconnect_yp_nodes
                from ucupaint.node_arrangements import rearrange_layer_nodes, rearrange_yp_nodes
                from ucupaint import ListItem
                reconnect_layer_nodes(layer)
                rearrange_layer_nodes(layer)
                reconnect_yp_nodes(node.node_tree)
                rearrange_yp_nodes(node.node_tree)
                ListItem.refresh_list_items(yp)
            except Exception as exc:
                return False, f"Could not remove temporary Quick Mask: {exc}"
    image = bpy.data.images.get(image_name) if image_name else None
    if (
        image is not None
        and image.name.startswith(_QUICK_MASK_PREFIX + state["token"])
        and image.users == 0
    ):
        bpy.data.images.remove(image)
    if _QUICK_MASK_STATE_KEY in scene:
        del scene[_QUICK_MASK_STATE_KEY]
    _quick_mask_restore_editor(context, state)
    return True, "Temporary Quick Mask cleared."


def _quick_mask_begin(context):
    scene = getattr(context, "scene", None)
    target = _quick_mask_context(context)
    if scene is None or target is None:
        return False, "Quick Mask needs an active Ucupaint image layer on a mesh."
    if _quick_mask_read_state(scene) is not None:
        return False, "A temporary Quick Mask is already active."
    common, yp_node, yp, layer, obj, mat = target
    token = uuid.uuid4().hex
    prefix = _QUICK_MASK_PREFIX + token
    mask_name = prefix + "_Mask"
    image_name = prefix + "_Image"
    source = common.get_layer_source(layer)
    source_image = getattr(source, "image", None) if source is not None else None
    default_resolution = 1024
    try:
        import importlib
        prefs = importlib.import_module("ucupaint.common").get_user_preferences()
        value = getattr(prefs, "default_image_resolution", default_resolution)
        if str(value).isdigit():
            default_resolution = int(value)
    except Exception:
        pass
    width = int(source_image.size[0]) if source_image and source_image.size[0] else default_resolution
    height = int(source_image.size[1]) if source_image and source_image.size[1] else default_resolution
    width = min(16384, max(1, width))
    height = min(16384, max(1, height))
    paint = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
    previous_canvas = getattr(paint, "canvas", None) if paint is not None else None
    screen = getattr(context, "screen", None)
    editor_images = []
    if screen is not None:
        for index, area in enumerate(screen.areas):
            if area.type == "IMAGE_EDITOR":
                space = next((space for space in area.spaces if space.type == "IMAGE_EDITOR"), None)
                if space is not None and space.image is not None:
                    editor_images.append({"area_index": index, "image": space.image.name})
    previous_edits = [
        {"name": candidate.name, "active_edit": bool(candidate.active_edit)}
        for candidate in layer.masks
    ]
    state = {
        "token": token,
        "object": obj.name,
        "material": mat.name,
        "yp_node": yp_node.name,
        "layer": layer.name,
        "mask": mask_name,
        "image": image_name,
        "layer_enable_masks": bool(getattr(layer, "enable_masks", True)),
        "previous_mask_edits": previous_edits,
        "previous_canvas_image": previous_canvas.name if previous_canvas else "",
        "previous_editor_images": editor_images,
    }
    scene[_QUICK_MASK_STATE_KEY] = json.dumps(state, ensure_ascii=True)
    image = None
    try:
        image = bpy.data.images.new(image_name, width=width, height=height, alpha=False)
        image.generated_color = (1.0, 1.0, 1.0, 1.0)
        try:
            image.colorspace_settings.name = "Non-Color"
        except TypeError:
            pass
        for candidate in layer.masks:
            if candidate.active_edit:
                candidate.active_edit = False
        uv_layers = getattr(obj.data, "uv_layers", None)
        uv_name = uv_layers.active.name if uv_layers and uv_layers.active else ""
        mask_common = __import__("ucupaint.mask_common", fromlist=["add_new_mask"])
        mask = mask_common.add_new_mask(layer, mask_name, "IMAGE", "UV", uv_name, image=image)
        if mask is None:
            raise RuntimeError("Ucupaint did not create an image mask")
        mask.enable = True
        mask.active_edit = True
        if hasattr(layer, "enable_masks"):
            layer.enable_masks = True
        common.set_active_image_for_editor_and_painting(yp)
        return True, f"Quick Mask edit active ({width}×{height}). Press U to paint through it; Y clears it."
    except Exception as exc:
        _quick_mask_clear(context)
        image = bpy.data.images.get(image_name)
        if image is not None and image.users == 0:
            bpy.data.images.remove(image)
        return False, f"Could not create temporary Quick Mask: {exc}"


def _quick_mask_set_edit(context, enabled):
    scene = getattr(context, "scene", None)
    state = _quick_mask_read_state(scene) if scene is not None else None
    target = _quick_mask_resolve_target(state) if state else None
    if target is None:
        return False, "Press Y to create a temporary Quick Mask first."
    obj, mat, node, yp, layer = target
    mask = next((candidate for candidate in layer.masks if candidate.name == state.get("mask")), None)
    if mask is None:
        return False, "The temporary Quick Mask was removed; press Y to create another."
    mask.active_edit = bool(enabled)
    try:
        import importlib
        importlib.import_module("ucupaint.common").set_active_image_for_editor_and_painting(yp)
    except Exception as exc:
        return False, f"Could not switch Quick Mask editing: {exc}"
    if enabled:
        return True, "Quick Mask edit active."
    _quick_mask_restore_editor(context, state)
    return True, "Quick Mask active; paint is now on the previous tool."


def _quick_mask_invert(context):
    scene = getattr(context, "scene", None)
    state = _quick_mask_read_state(scene) if scene is not None else None
    target = _quick_mask_resolve_target(state) if state else None
    if target is None:
        return False, "Press Y to create a temporary Quick Mask first."
    obj, mat, node, yp, layer = target
    mask = next((candidate for candidate in layer.masks if candidate.name == state.get("mask")), None)
    if mask is None or not mask.active_edit:
        return False, "I inverts values while Quick Mask editing is active."
    try:
        import importlib
        modifier_module = importlib.import_module("ucupaint.MaskModifier")
        marker = _QUICK_MASK_PREFIX + state["token"] + "_Invert"
        invert = next(
            (modifier for modifier in mask.modifiers
             if modifier.type == "INVERT" and modifier.name == marker),
            None,
        )
        if invert is None:
            modifier_module.add_new_mask_modifier(mask, "INVERT")
            invert = mask.modifiers[-1]
            invert.name = marker
            invert.enable = True
            report = "Quick Mask inverted."
        else:
            invert.enable = not invert.enable
            report = "Quick Mask inversion " + ("enabled" if invert.enable else "disabled") + "."
        from ucupaint.node_connections import reconnect_layer_nodes
        from ucupaint.node_arrangements import rearrange_layer_nodes
        reconnect_layer_nodes(layer)
        rearrange_layer_nodes(layer)
        return True, report
    except Exception as exc:
        return False, f"Could not invert the temporary Quick Mask: {exc}"




def _create_smart_mask_nodes(mat, mask_type: str):
    """Build procedural Substance-style Edge Wear or AO Dirt mask in Shader Node Tree."""
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")

    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.label = f"SmartMask_{mask_type}"
    mix.location = (bsdf.location.x - 240, bsdf.location.y + 180)

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (mix.location.x - 260, mix.location.y + 100)

    if mask_type == "EDGE_WEAR":
        geom = nodes.new("ShaderNodeNewGeometry")
        geom.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.51
        ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.58
        ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        links.new(geom.outputs["Pointiness"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.18, 0.22, 0.26, 1.0)  # Base
        mix.inputs[7].default_value = (0.78, 0.80, 0.84, 1.0)  # Edge metal wear
    elif mask_type == "AO_DIRT":
        ao = nodes.new("ShaderNodeAmbientOcclusion")
        ao.samples = 8
        ao.inputs["Distance"].default_value = 0.35
        ao.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.25
        ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.78
        ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
        links.new(ao.outputs["AO"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.48, 0.45, 0.42, 1.0)  # Clean
        mix.inputs[7].default_value = (0.12, 0.09, 0.07, 1.0)  # Crevice dirt
    else:  # RUST_GRUNGE
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 12.0
        noise.inputs["Detail"].default_value = 6.0
        noise.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.42
        ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.65
        ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.28, 0.30, 0.33, 1.0)
        mix.inputs[7].default_value = (0.45, 0.19, 0.08, 1.0)

    links.new(ramp.outputs["Color"], mix.inputs[0])
    links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    return mix


def _find_rust_atlas_exe():
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "UEAssetAtlas", "App", "ue_asset_atlas.exe"),

    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return shutil.which("ue_asset_atlas")


def _ensure_smart_uv_mask_nodes(mat, mask_img):
    """Connect mask_img as Factor of a Substance-style SmartLayerMask Mix node on Base Color."""
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")

    tex = next((n for n in nodes if n.type == "TEX_IMAGE" and n.label == "SmartUVMaskTex"), None)
    if tex is None:
        tex = nodes.new("ShaderNodeTexImage")
        tex.label = "SmartUVMaskTex"
        tex.location = (bsdf.location.x - 500, bsdf.location.y + 320)
    tex.image = mask_img
    if hasattr(mask_img, "colorspace_settings"):
        mask_img.colorspace_settings.name = "Non-Color"

    mix = next((n for n in nodes if n.type == "MIX" and n.label == "SmartLayerMaskMix"), None)
    if mix is None:
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.label = "SmartLayerMaskMix"
        mix.location = (bsdf.location.x - 240, bsdf.location.y + 220)
        # Preserve existing Base Color link as slot A (unmasked base)
        if bsdf.inputs["Base Color"].is_linked:
            prev_sock = bsdf.inputs["Base Color"].links[0].from_socket
            links.new(prev_sock, mix.inputs[6])
        else:
            mix.inputs[6].default_value = (0.22, 0.22, 0.24, 1.0)
        mix.inputs[7].default_value = (0.85, 0.45, 0.18, 1.0)  # Masked active layer tint
        links.new(mix.outputs[2], bsdf.inputs["Base Color"])

    links.new(tex.outputs["Color"], mix.inputs[0])
    return tex, mix


class PAINT_OT_open_painter_mask_from_faces(bpy.types.Operator):
    """Freeze selected mesh faces into an editable Open Painter layer mask."""

    bl_idname = "paint.open_painter_mask_from_faces"
    bl_label = "Selected Faces to Painter Layer Mask"
    bl_description = "선택한 면을 현재 Open Painter 레이어에 저장형 REGION 마스크로 추가합니다"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
        )

    def execute(self, context):
        obj = context.active_object
        if obj.mode != "EDIT":
            self.report({"WARNING"}, "Edit Mode에서 마스크에 포함할 면을 선택한 뒤 실행하세요.")
            return {"CANCELLED"}
        if not hasattr(bpy.ops, "open_painter") or not hasattr(bpy.ops.open_painter, "mask"):
            self.report({"ERROR"}, "Open Painter가 필요합니다. Blender 5.2 이상에서 무료 Open Painter를 활성화하세요.")
            return {"CANCELLED"}

        existing_ids = set()
        created_mask_id = None
        previous_active = 0
        layer = None
        texture_set = None
        try:
            from bl_ext.user_default.open_painter.authoring.regions import capture, selector
            from bl_ext.user_default.open_painter.core.layer_stack import active, invalidate
            from bl_ext.user_default.open_painter.core.project_manager import active_set

            texture_set = active_set(context)
            if texture_set is None:
                raise ValueError("먼저 Open Painter에서 이 메시의 Texture Set을 여세요.")
            layer = active(texture_set)
            if layer is None:
                raise ValueError("면 마스크를 추가할 레이어를 Open Painter Layers에서 선택하세요.")
            if not any(ref.object == obj for ref in texture_set.assignments):
                raise ValueError("현재 메시가 Open Painter Texture Set에 할당되어 있지 않습니다.")

            objects = {"object:selection": obj}
            regions = capture(texture_set, objects)
            selected = [
                item for item in regions
                if item.get("kind") == "ARTIST_SELECTION"
                and item.get("object_id") == "object:selection"
            ]
            if not selected:
                raise ValueError("할당된 메시의 Edit Mode에서 면을 하나 이상 선택하세요.")

            face_ids = set()
            provenance = []
            for item in selected:
                values = selector(texture_set, item["id"], objects)
                face_ids.update(json.loads(values["region_faces"]))
                provenance.append(values)
            if not face_ids:
                raise ValueError("선택 면이 현재 Texture Set의 할당 범위에 없습니다.")

            previous_active = int(layer.active_mask)
            existing_ids = {mask.id for mask in layer.masks}
            result = bpy.ops.open_painter.mask("EXEC_DEFAULT", action="ADD", source="MESH")
            if "FINISHED" not in result:
                raise ValueError("Open Painter가 새 Mesh Mask를 만들지 못했습니다.")
            new_mask = next((mask for mask in layer.masks if mask.id not in existing_ids), None)
            if new_mask is None:
                raise ValueError("Open Painter가 새 마스크를 레이어에 추가하지 않았습니다.")
            created_mask_id = new_mask.id

            primary = provenance[0]
            new_mask.name = "Selected Faces"
            new_mask.mesh.kind = "REGION"
            new_mask.mesh.object = obj
            new_mask.mesh.region_id = uuid.uuid4().hex
            new_mask.mesh.region_faces = json.dumps(sorted(face_ids), separators=(",", ":"))
            new_mask.mesh.region_topology = primary["region_topology"]
            new_mask.mesh.region_provenance = "Frozen artist-selected faces from Atlas Painter mode."
            invalidate(texture_set)

            from bl_ext.user_default.open_painter.painting.paint_session import synchronize
            synchronize(context, mask=True)
            self.report(
                {"INFO"},
                f"Open Painter 레이어 마스크 생성: 선택한 면 {len(face_ids)}개",
            )
            return {"FINISHED"}
        except Exception as exc:
            try:
                if texture_set is not None and layer is not None:
                    from bl_ext.user_default.open_painter.core.layer_stack import invalidate
                    if created_mask_id is not None:
                        index = next(
                            (i for i, mask in enumerate(layer.masks) if mask.id == created_mask_id),
                            None,
                        )
                        if index is not None:
                            layer.masks.remove(index)
                            layer.active_mask = min(previous_active, max(0, len(layer.masks) - 1))
                            invalidate(texture_set)
            except Exception:
                pass
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_smart_uv_mask_from_selection(bpy.types.Operator):
    """Create/update a Smart Layer UV Mask from selected faces/UV islands using the Rust engine"""

    bl_idname = "paint.smart_uv_mask_from_selection"
    bl_label = "Smart UV Mask from Faces"
    bl_description = "붓으로 칠하지 않고 분리된 면(Face)이나 UV 아일랜드를 선택해 Rust 고속 엔진으로 Smart Layer Mask를 생성/갱신합니다"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(
        name="Mask Action",
        items=[
            ("REPLACE_WHITE", "Black Mask (선택 면만 열기)", "검정 마스크 바탕에 선택한 면만 흰색으로 엽니다"),
            ("ADD_WHITE", "선택 면 추가 (+)", "기존 마스크에 선택한 면을 추가로 엽니다"),
            ("SUB_BLACK", "선택 면 빼기 (-)", "기존 마스크에서 선택한 면을 다시 가립니다"),
        ],
        default="REPLACE_WHITE",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        import numpy as np

        rust_exe = _find_rust_atlas_exe()
        if not rust_exe:
            self.report({"ERROR"}, "ue_asset_atlas.exe (Rust UV Mask 엔진)를 찾을 수 없습니다.")
            return {"CANCELLED"}

        obj = context.active_object
        was_edit = obj.mode == "EDIT"
        if was_edit:
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)

        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            if not was_edit:
                bm.free()
            self.report({"WARNING"}, "먼저 오브젝트의 UV를 생성(Unwrap)해 주세요.")
            return {"CANCELLED"}

        sel_faces = [f for f in bm.faces if not f.hide and f.select]
        if not sel_faces:
            if not was_edit:
                bm.free()
            self.report({"WARNING"}, "Edit Mode(또는 면 마스크)에서 마스킹할 면을 1개 이상 선택하세요.")
            return {"CANCELLED"}

        tris_lines = []
        for f in sel_faces:
            loops = f.loops
            if len(loops) < 3:
                continue
            u0 = loops[0][uv_layer].uv
            p0x, p0y = u0.x % 1.0, u0.y % 1.0
            for i in range(1, len(loops) - 1):
                u1 = loops[i][uv_layer].uv
                u2 = loops[i + 1][uv_layer].uv
                tris_lines.append(
                    f"tri={p0x:.6f},{p0y:.6f},{u1.x % 1.0:.6f},{u1.y % 1.0:.6f},{u2.x % 1.0:.6f},{u2.y % 1.0:.6f}"
                )

        if not was_edit:
            bm.free()

        mask_name = f"{obj.name}_SmartUVMask"
        w, h = 1024, 1024
        mask_img = bpy.data.images.get(mask_name)
        if mask_img is None:
            mask_img = bpy.data.images.new(mask_name, width=w, height=h, alpha=True)
            mask_img.generated_color = (0.0, 0.0, 0.0, 1.0)
        else:
            w, h = mask_img.size[0], mask_img.size[1]

        tmp_dir = tempfile.gettempdir()
        job_file = os.path.join(tmp_dir, "ue_atlas_uvmask_job.txt")
        in_raw = os.path.join(tmp_dir, "ue_atlas_uvmask_in.rgba")
        out_raw = os.path.join(tmp_dir, "ue_atlas_uvmask_out.rgba")

        if self.action in ("ADD_WHITE", "SUB_BLACK"):
            cur_arr = np.empty(w * h * 4, dtype=np.float32)
            mask_img.pixels.foreach_get(cur_arr)
            cur_arr.tofile(in_raw)

        header = [
            f"width={w}",
            f"height={h}",
            f"mode={self.action}",
            f"out={out_raw}",
            f"in={in_raw}",
            "pad=2",
        ]
        with open(job_file, "w", encoding="utf-8") as fp:
            fp.write("\n".join(header + tris_lines))

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([rust_exe, "--bake-uv-mask", job_file], capture_output=True, text=True, creationflags=flags)
        if proc.returncode != 0 or not os.path.isfile(out_raw):
            self.report({"ERROR"}, f"Rust UV Mask 베이킹 실패: {proc.stderr.strip()}")
            return {"CANCELLED"}

        out_arr = np.fromfile(out_raw, dtype=np.float32)
        if out_arr.size == w * h * 4:
            mask_img.pixels.foreach_set(out_arr)
            mask_img.update()
            try:
                mask_img.pack()
            except Exception:
                pass

        for p in (job_file, in_raw, out_raw):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass

        mat = _ensure_material(obj)
        _ensure_smart_uv_mask_nodes(mat, mask_img)
        if hasattr(context.scene.tool_settings, "image_paint"):
            context.scene.tool_settings.image_paint.canvas = mask_img
        if hasattr(obj.data, "use_paint_mask"):
            obj.data.use_paint_mask = True

        if context.screen:
            for area in context.screen.areas:
                if area.type in ("VIEW_3D", "IMAGE_EDITOR"):
                    area.tag_redraw()

        self.report(
            {"INFO"},
            f"Rust UV Mask ({self.action}) 완료: 선택된 {len(sel_faces)}개 면 ({len(tris_lines)} tris) 적용됨!",
        )
        return {"FINISHED"}


def _substance_properties_dock_available(screen):
    return bool(
        screen is not None
        and getattr(bpy.types, "OP_PT_properties_painter_dock", None) is not None
        and any(
            area.type == "PROPERTIES"
            and any(
                space.type == "PROPERTIES" and space.context == "PHYSICS"
                for space in area.spaces
            )
            for area in screen.areas
        )
    )


def _hide_substance_asset_shelves(screen):
    """Hide Blender's bottom shelf; Painter assets live in the dedicated left panel."""
    if screen is None:
        return
    scene = next(
        (
            window.scene
            for window in bpy.context.window_manager.windows
            if window.screen == screen
        ),
        bpy.context.scene,
    )
    if not getattr(scene, "substance_painter_mode", False):
        return
    for area in screen.areas:
        if area.type not in {"VIEW_3D", "IMAGE_EDITOR"}:
            continue
        space = next((item for item in area.spaces if item.type == area.type), None)
        if space is None or not hasattr(space, "show_region_asset_shelf"):
            continue
        try:
            if space.show_region_asset_shelf:
                space.show_region_asset_shelf = False
            area.tag_redraw()
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            print("SUBSTANCE_SHELF_STATE_ERR:", area.type, repr(exc))


def _hide_substance_2d_sidebar(screen):
    """Keep the shared Painter dock in 3D; prevent its duplicate in the 2D canvas."""
    if screen is None:
        return
    for area in screen.areas:
        if area.type != "IMAGE_EDITOR":
            continue
        space = next((item for item in area.spaces if item.type == "IMAGE_EDITOR"), None)
        if space is not None and getattr(space, "show_region_ui", False):
            space.show_region_ui = False
            area.tag_redraw()


def _show_substance_painter_sidebar(screen, window=None):
    """Show the Painter asset grid in the dedicated left 3D pane."""
    if screen is None:
        return
    target_window = window or bpy.context.window
    views = sorted(
        (area for area in screen.areas if area.type == "VIEW_3D"),
        key=lambda area: (area.x, -area.width),
    )
    asset_view = views[0] if views else None
    for area in views:
        space = next((item for item in area.spaces if item.type == "VIEW_3D"), None)
        show_sidebar = area == asset_view
        if space is not None:
            if getattr(space, "show_region_ui", False) != show_sidebar:
                space.show_region_ui = show_sidebar
            if area == asset_view:
                if hasattr(space, "show_region_toolbar"):
                    space.show_region_toolbar = False
                if hasattr(space, "show_region_asset_shelf"):
                    space.show_region_asset_shelf = False
                try:
                    space.overlay.show_overlays = False
                    space.shading.type = "SOLID"
                except (AttributeError, RuntimeError, TypeError, ValueError):
                    pass
        region = next((item for item in area.regions if item.type == "UI"), None)
        if region is not None and show_sidebar:
            override = {"screen": screen, "area": area, "region": region}
            if target_window is not None:
                override["window"] = target_window
            try:
                with bpy.context.temp_override(**override):
                    region.active_panel_category = "Painter Assets"
            except Exception as exc:
                print("SUBSTANCE_ASSET_PANEL_ERR:", repr(exc))
        area.tag_redraw()


def _show_substance_asset_previews(screen):
    """Give the Asset Browser's main window room to display Painter library previews."""
    if screen is None:
        return
    for area in screen.areas:
        if area.type != "FILE_BROWSER" or getattr(area, "ui_type", "") != "ASSETS":
            continue
        space = next(
            (item for item in area.spaces if item.type == "FILE_BROWSER"), None
        )
        if space is None:
            continue
        changed = False
        for name in ("show_region_toolbar", "show_region_tool_props"):
            if hasattr(space, name) and getattr(space, name):
                setattr(space, name, False)
                changed = True
        if changed:
            area.tag_redraw()


def _schedule_substance_asset_shelf_hide(window=None, screen=None, retries=6):
    """Keep the Painter dock singular while Blender and Open Painter finish rebuilding."""
    attempts = {"count": 0}

    def _hide_later():
        target = window.screen if window is not None else screen
        scene = window.scene if window is not None else bpy.context.scene
        if not getattr(scene, "substance_painter_mode", False):
            return None
        _hide_substance_asset_shelves(target)
        _show_substance_painter_sidebar(target, window)
        attempts["count"] += 1
        return 0.4 if attempts["count"] < retries else None

    try:
        bpy.app.timers.register(_hide_later, first_interval=0.25)
    except Exception:
        pass


def _build_substance_6pane_layout(win):
    """Build Painter 3D and 2D canvases with visible asset and layer controls."""
    screen = win.screen
    if screen is None or not screen.areas:
        return

    def _close_area(area):
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        override = {"window": win, "screen": screen, "area": area}
        if region is not None:
            override["region"] = region
        try:
            with bpy.context.temp_override(**override):
                result = bpy.ops.screen.area_close("EXEC_DEFAULT")
            return "FINISHED" in result
        except Exception as exc:
            print("SUBSTANCE_AREA_CLOSE_ERR:", area.type, repr(exc))
            return False

    def _complete():
        views = [area for area in screen.areas if area.type == "VIEW_3D"]
        images = [area for area in screen.areas if area.type == "IMAGE_EDITOR"]
        assets = [
            area for area in screen.areas
            if area.type == "FILE_BROWSER" and getattr(area, "ui_type", "") == "ASSETS"
        ]
        has_timeline = any(area.type == "DOPESHEET_EDITOR" for area in screen.areas)
        return (
            len(views) == 2
            and len(images) == 1
            and len(assets) == 0
            and not has_timeline
            and sum(area.type == "PROPERTIES" for area in screen.areas) == 1
        )

    # Remove the inherited Timeline before measuring or splitting the main panes.
    timeline = next(
        (area for area in screen.areas if area.type == "DOPESHEET_EDITOR"),
        None,
    )
    if timeline is not None:
        if not _close_area(timeline):
            print("SUBSTANCE_TIMELINE_CLOSE_FAILED")
        return

    # Remove the generic Blender Asset Browser; Painter assets use the dedicated library panel.
    assets = [
        area for area in screen.areas
        if area.type == "FILE_BROWSER" and getattr(area, "ui_type", "") == "ASSETS"
    ]
    if assets:
        if not _close_area(assets[0]):
            print("SUBSTANCE_UNUSED_BRUSH_BROWSER_CLOSE_FAILED")
        return

    views = [area for area in screen.areas if area.type == "VIEW_3D"]
    main_v3d = max(views, key=lambda area: (area.width, area.x)) if views else max(
        screen.areas, key=lambda area: area.width * area.height
    )
    if _complete():
        _hide_substance_2d_sidebar(screen)
        _hide_substance_asset_shelves(screen)
        _show_substance_painter_sidebar(screen, win)
        return

    def _split(area, direction, factor):
        before = list(screen.areas)
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        override = {"window": win, "screen": screen, "area": area}
        if region is not None:
            override["region"] = region
        try:
            with bpy.context.temp_override(**override):
                result = bpy.ops.screen.area_split(
                    "EXEC_DEFAULT", direction=direction, factor=factor
                )
            if "FINISHED" not in result:
                print("SPLIT_CANCELLED:", direction, result)
                return None
        except Exception as exc:
            print("SPLIT_ERR:", direction, exc)
            return None
        created = [area for area in screen.areas if area not in before]
        if not created:
            print("SPLIT_NO_NEW_AREA:", direction)
            return None
        return created[0]

    # Keep the existing right-side Material/Node editors where available.
    if main_v3d.type != "VIEW_3D":
        main_v3d.type = "VIEW_3D"
    for area in list(screen.areas):
        if area == main_v3d:
            continue
        if area.type == "OUTLINER":
            try:
                area.type = "PROPERTIES"
                for space in area.spaces:
                    if space.type == "PROPERTIES":
                        space.context = "MATERIAL"
            except Exception:
                pass
        elif (
            area.type == "PROPERTIES"
            and area.x >= main_v3d.x + main_v3d.width
            and not any(item.type == "NODE_EDITOR" for item in screen.areas)
        ):
            try:
                area.type = "NODE_EDITOR"
                area.ui_type = "ShaderNodeTree"
                for space in area.spaces:
                    if space.type == "NODE_EDITOR":
                        space.show_region_ui = True
            except Exception:
                pass

    views = [area for area in screen.areas if area.type == "VIEW_3D"]
    main_v3d = max(views, key=lambda area: (area.width, area.x)) if views else main_v3d
    # Reserve a full-height left column for the material browser. The panel itself
    # is drawn in its own 3D View sidebar, while painting stays in the center canvas.
    if len(views) == 1 and main_v3d.width > 420:
        fraction = min(0.35, max(0.22, 300.0 / float(main_v3d.width)))
        if _split(main_v3d, "VERTICAL", fraction) is not None:
            print("SUBSTANCE_ASSET_PANE_SPLIT:", fraction)
        return

    views = [area for area in screen.areas if area.type == "VIEW_3D"]
    main_v3d = max(views, key=lambda area: (area.width, area.x)) if views else main_v3d

    # Split the wide center into one 3D view and one 2D texture view.
    has_image = any(area.type == "IMAGE_EDITOR" for area in screen.areas)
    if not has_image and main_v3d.width > 420:
        center_right = _split(main_v3d, "VERTICAL", 0.52)
        if center_right is not None:
            try:
                center_right.type = "IMAGE_EDITOR"
                for space in center_right.spaces:
                    if space.type == "IMAGE_EDITOR":
                        if hasattr(space, "ui_mode"):
                            space.ui_mode = "VIEW"
                        space.show_region_ui = False
            except Exception as exc:
                print("CENTER_2D_SETUP_ERR:", exc)

    # Keep the material preview on the main 3D painting view.
    main_v3d = max(
        (area for area in screen.areas if area.type == "VIEW_3D"),
        key=lambda area: (area.width, area.x),
        default=None,
    )
    if main_v3d is not None:
        try:
            for space in main_v3d.spaces:
                if space.type == "VIEW_3D":
                    space.shading.type = "MATERIAL"
                    space.show_region_ui = True
                    space.show_region_toolbar = True
        except Exception:
            pass

    # Replace the right shader graph with the Painter dock surface.
    right_nodes = [
        area for area in screen.areas
        if area.type == "NODE_EDITOR" and area.x >= main_v3d.x + main_v3d.width
    ]
    if right_nodes:
        dock = max(right_nodes, key=lambda area: area.width * area.height)
        try:
            dock.type = "PROPERTIES"
            for space in dock.spaces:
                if space.type == "PROPERTIES":
                    space.context = "PHYSICS"
        except Exception as exc:
            print("SUBSTANCE_PROPERTIES_DOCK_ERR:", repr(exc))

    # The duplicated startup screen can contain both an Outliner and a Properties
    # editor stacked in the right column. Keep the new Painter dock and reclaim the
    # spare short Properties area so the dock spans the full work height.
    right_properties = [
        area for area in screen.areas
        if area.type == "PROPERTIES"
        and area.x >= main_v3d.x + main_v3d.width
    ]
    painter_docks = [
        area for area in right_properties
        if any(
            space.type == "PROPERTIES" and space.context == "PHYSICS"
            for space in area.spaces
        )
    ]
    extras = [area for area in right_properties if area not in painter_docks]
    if painter_docks and extras:
        extra = min(extras, key=lambda area: area.width * area.height)
        if not _close_area(extra):
            print("SUBSTANCE_DUPLICATE_PROPERTIES_CLOSE_FAILED")
        return

    _hide_substance_2d_sidebar(screen)
    _hide_substance_asset_shelves(screen)
    _show_substance_painter_sidebar(screen, win)
    for area in screen.areas:
        area.tag_redraw()


def _substance_layout_complete(win):
    screen = getattr(win, "screen", None)
    if screen is None:
        return False
    return (
        sum(a.type == "VIEW_3D" for a in screen.areas) == 2
        and sum(a.type == "IMAGE_EDITOR" for a in screen.areas) == 1
        and sum(a.type == "PROPERTIES" for a in screen.areas) == 1
        and sum(a.type == "DOPESHEET_EDITOR" for a in screen.areas) == 0
        and sum(
            a.type == "FILE_BROWSER" and getattr(a, "ui_type", "") == "ASSETS"
            for a in screen.areas
        ) == 0
    )


def _schedule_substance_layout_rebuild(
    workspace_name="Substance Painter", first_interval=0.15, on_complete=None
):
    """Build the native Painter panes, then run an optional follow-up callback."""
    attempts = {"count": 0}

    def _rebuild():
        wm = bpy.context.window_manager
        if wm is None or not wm.windows:
            attempts["count"] += 1
            return 0.25 if attempts["count"] < 12 else None
        win = next(
            (item for item in wm.windows
             if item.workspace and item.workspace.name == workspace_name),
            None,
        )
        if win is None:
            attempts["count"] += 1
            return 0.25 if attempts["count"] < 12 else None
        try:
            _build_substance_6pane_layout(win)
        except Exception as exc:
            print("SUBSTANCE_LAYOUT_BUILD_ERR:", attempts["count"] + 1, repr(exc))
        attempts["count"] += 1
        counts = (
            sum(a.type == "VIEW_3D" for a in win.screen.areas),
            sum(a.type == "IMAGE_EDITOR" for a in win.screen.areas),
            sum(
                a.type == "FILE_BROWSER" and getattr(a, "ui_type", "") == "ASSETS"
                for a in win.screen.areas
            ),
        )
        print("SUBSTANCE_LAYOUT_RETRY:", attempts["count"], counts)
        if _substance_layout_complete(win):
            if on_complete is not None:
                try:
                    on_complete()
                except Exception as exc:
                    print("SUBSTANCE_LAYOUT_FOLLOWUP_ERR:", repr(exc))
            return None
        if attempts["count"] < 12:
            return 0.25
        return None

    bpy.app.timers.register(_rebuild, first_interval=first_interval)


def _setup_substance_workspace(context):
    """Create or switch to the exact Substance Painter workspace and build its layout."""
    sp_ws_name = "Substance Painter"
    win = context.window
    cur_ws = win.workspace
    if cur_ws and cur_ws.name != sp_ws_name:
        context.scene["substance_prev_workspace"] = cur_ws.name

    existing = bpy.data.workspaces.get(sp_ws_name)
    if existing is not None:
        win.workspace = existing
        return

    if bpy.app.background:
        return

    before_ws = set(bpy.data.workspaces)
    try:
        area = next((item for item in win.screen.areas if item.type == "VIEW_3D"), None)
        region = next(
            (item for item in area.regions if item.type == "WINDOW"), None
        ) if area is not None else None
        override = {"window": win, "screen": win.screen}
        if area is not None:
            override["area"] = area
        if region is not None:
            override["region"] = region
        with bpy.context.temp_override(**override):
            result = bpy.ops.workspace.duplicate()
        if "FINISHED" not in result:
            print("SUBSTANCE_WORKSPACE_DUPLICATE_CANCELLED:", result)
            return
        created = list(set(bpy.data.workspaces) - before_ws)
        new_ws = created[0] if created else win.workspace
        new_ws.name = sp_ws_name
        win.workspace = new_ws
    except Exception as exc:
        print("SUBSTANCE_WORKSPACE_DUPLICATE_ERR:", exc)
        return

class PAINT_OT_open_ucupaint_layer_stack(bpy.types.Operator):
    """Open Ucupaint's native editable layer and mask stack."""

    bl_idname = "paint.open_atlas_ucupaint_layer_stack"
    bl_label = "Ucupaint Layers and Masks"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
            and obj.active_material is not None
        )

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=460)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        obj = getattr(context, "active_object", None)
        mat = obj.active_material if obj and obj.type == "MESH" else None
        yp_panel = getattr(bpy.types, "VIEW3D_PT_YPaint_main_ui", None)

        layout.label(text="Ucupaint Layer and Mask Stack", icon="RENDERLAYERS")
        if mat is None:
            layout.label(text="Select a mesh with a material.", icon="INFO")
            return
        if yp_panel is not None:
            try:
                yp_panel.draw(self, context)
                return
            except Exception as exc:
                layout.label(text=f"Ucupaint panel unavailable: {exc}", icon="ERROR")

        layout.label(text="Ucupaint is not active. Enable it, then reopen this stack.", icon="INFO")
        if hasattr(bpy.ops.wm, "y_quick_ypaint_node_setup"):
            layout.operator("wm.y_quick_ypaint_node_setup", text="Set Up Ucupaint", icon="ADD")
        if hasattr(bpy.ops.wm, "y_new_layer"):
            add_layer = layout.operator("wm.y_new_layer", text="Add Image Layer", icon="ADD")
            add_layer.name = "Paint Layer"
            add_layer.type = "IMAGE"


class PAINT_OT_painter_shortcut(bpy.types.Operator):
    """Painter-style shortcuts, active only while Substance Painter Mode is enabled."""

    bl_idname = "paint.painter_shortcut"
    bl_label = "Substance Painter Shortcut"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and not _open_painter_area_registered(getattr(context, "area", None))
        )

    def execute(self, context):
        scene = context.scene
        channels = ("BASE_COLOR", "METALLIC", "ROUGHNESS", "NORMAL", "HEIGHT", "NORMAL_HEIGHT_MESH", "MASK", "EMISSIVE")
        mesh_maps = ("AO", "CURVATURE", "POSITION", "THICKNESS", "ID")
        mode = getattr(scene, "substance_view_mode", "MATERIAL")

        if self.action in {"CHANNEL_NEXT", "CHANNEL_PREVIOUS"}:
            sequence = channels
            step = -1 if self.action == "CHANNEL_PREVIOUS" else 1
            index = sequence.index(mode) if mode in sequence else (-1 if step > 0 else 0)
            scene.substance_view_mode = sequence[(index + step) % len(sequence)]
        elif self.action in {"MAP_NEXT", "MAP_PREVIOUS"}:
            sequence = mesh_maps
            step = -1 if self.action == "MAP_PREVIOUS" else 1
            index = sequence.index(mode) if mode in sequence else (-1 if step > 0 else 0)
            scene.substance_view_mode = sequence[(index + step) % len(sequence)]
        elif self.action == "MATERIAL":
            scene.substance_view_mode = "MATERIAL"
        elif self.action in {"TOOL_PAINT", "TOOL_ERASER", "TOOL_FILL", "TOOL_SMEAR", "TOOL_CLONE"}:
            brush = getattr(getattr(scene.tool_settings, "image_paint", None), "brush", None)
            if brush is None:
                self.report({"WARNING"}, "No active texture paint brush")
                return {"CANCELLED"}
            image_brush_type = {
                "TOOL_PAINT": "DRAW",
                "TOOL_ERASER": "DRAW",
                "TOOL_FILL": "FILL",
                "TOOL_SMEAR": "SMEAR",
                "TOOL_CLONE": "CLONE",
            }[self.action]
            brush.image_brush_type = image_brush_type
            if self.action == "TOOL_PAINT":
                brush.blend = "MIX"
            elif self.action == "TOOL_ERASER":
                brush.blend = "ERASE_ALPHA"
        elif self.action == "PAINTING":
            obj = context.active_object
            if obj and obj.type == "MESH" and obj.mode != "TEXTURE_PAINT":
                if obj.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
            scene.substance_view_mode = "MATERIAL"
        elif self.action in {"BRUSH_SMALLER", "BRUSH_LARGER"}:
            brush = getattr(getattr(scene.tool_settings, "image_paint", None), "brush", None)
            if brush is None:
                self.report({"WARNING"}, "No active texture paint brush")
                return {"CANCELLED"}
            delta = max(1, round(brush.size * 0.1))
            brush.size = max(1, brush.size - delta) if self.action == "BRUSH_SMALLER" else min(5000, brush.size + delta)
        elif self.action == "INVERT_COLOR":
            paint_settings = getattr(scene.tool_settings, "image_paint", None)
            brush = getattr(paint_settings, "brush", None) if paint_settings else None
            if brush is None:
                self.report({"WARNING"}, "No active texture paint brush")
                return {"CANCELLED"}
            try:
                result = bpy.ops.paint.brush_colors_flip()
            except RuntimeError as exc:
                self.report({"WARNING"}, f"Could not swap brush colors: {exc}")
                return {"CANCELLED"}
            if "FINISHED" not in result:
                self.report({"WARNING"}, "Could not swap foreground and background colors")
                return {"CANCELLED"}
            self.report({"INFO"}, "Swapped foreground and background brush colors")
        elif self.action in {"QUICK_MASK_ENABLE", "QUICK_MASK_EDIT", "INVERT_MASK"}:
            active_mask_state = _get_active_ucupaint_mask(context)
            if active_mask_state is None:
                self.report({"WARNING"}, "Add a Ucupaint Image mask before using Quick Mask shortcuts")
                return {"CANCELLED"}
            ucupaint_common, yp, layer, active_mask = active_mask_state

            if self.action == "QUICK_MASK_ENABLE":
                active_mask.enable = not active_mask.enable
                ucupaint_common.set_active_image_for_editor_and_painting(yp)
                report = "Quick Mask " + ("enabled" if active_mask.enable else "disabled")
            elif self.action == "QUICK_MASK_EDIT":
                if not active_mask.enable:
                    active_mask.enable = True
                else:
                    active_mask.active_edit = not active_mask.active_edit
                ucupaint_common.set_active_image_for_editor_and_painting(yp)
                report = "Quick Mask editing " + ("enabled" if active_mask.active_edit else "disabled")
            else:
                try:
                    import importlib
                    ucupaint_mask_modifiers = importlib.import_module("ucupaint.MaskModifier")
                    marker = "Atlas Painter Invert"
                    invert = next(
                        (
                            modifier
                            for modifier in active_mask.modifiers
                            if modifier.type == "INVERT" and modifier.name.startswith(marker)
                        ),
                        None,
                    )
                    if invert is None:
                        existing_names = {modifier.name for modifier in active_mask.modifiers}
                        ucupaint_mask_modifiers.add_new_mask_modifier(active_mask, "INVERT")
                        invert = active_mask.modifiers[-1]
                        suffix = 1
                        name = marker
                        while name in existing_names:
                            suffix += 1
                            name = f"{marker} {suffix}"
                        invert.name = name
                        from ucupaint.node_arrangements import rearrange_layer_nodes
                        from ucupaint.node_connections import reconnect_layer_nodes
                        rearrange_layer_nodes(layer)
                        reconnect_layer_nodes(layer)
                        invert.enable = True
                        report = "Added non-destructive mask inversion"
                    else:
                        invert.enable = not invert.enable
                        report = "Mask inversion " + ("enabled" if invert.enable else "disabled")
                except Exception as exc:
                    self.report({"WARNING"}, f"Ucupaint mask inversion failed: {exc}")
                    return {"CANCELLED"}

            ypui = getattr(context.window_manager, "ypui", None)
            if ypui is not None:
                ypui.need_update = True
            for area in getattr(getattr(context, "screen", None), "areas", ()):
                area.tag_redraw()
            self.report({"INFO"}, report)
        return {"FINISHED"}

_OP_QUICK_MASK_NAME = "__ATLAS_QUICK_MASK"
_OP_QUICK_MASK_STATE_KEY = "_atlas_op_quick_mask_state"


def _op_quick_mask_context(context):
    area = getattr(context, "area", None)
    if not _open_painter_area_registered(area):
        return None
    scene = getattr(context, "scene", None)
    project = getattr(scene, "open_painter", None) if scene is not None else None
    if project is None:
        return None
    try:
        import importlib
        pm = importlib.import_module("bl_ext.user_default.open_painter.core.project_manager")
        ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")
        ms = importlib.import_module("bl_ext.user_default.open_painter.core.mask_stack")
        im = importlib.import_module("bl_ext.user_default.open_painter.core.image_manager")
        ps = importlib.import_module("bl_ext.user_default.open_painter.painting.paint_session")
        sp = importlib.import_module("bl_ext.user_default.open_painter.evaluation.shader_preview")
        ids = importlib.import_module("bl_ext.user_default.open_painter.utils.ids")
        ts = pm.active_set(context)
        layer = ls.active(ts) if ts is not None else None
        if ts is None or layer is None:
            return None
        return scene, project, ts, layer, ls, ms, im, ps, sp, ids
    except Exception:
        return None


def _op_quick_mask_find(layer):
    for idx, mask in enumerate(getattr(layer, "masks", ())):
        if getattr(mask, "name", "") == _OP_QUICK_MASK_NAME:
            return idx, mask
    return None, None


def _op_quick_mask_handle(context, action):
    resolved = _op_quick_mask_context(context)
    if resolved is None:
        return False, "Select an active Open Painter texture set and layer first."
    scene, project, ts, layer, ls, ms, im, ps, sp, ids = resolved
    qm_idx, qm = _op_quick_mask_find(layer)

    if action == "Y":
        if qm is None:
            prev_active_mask = int(getattr(layer, "active_mask", 0))
            scene[_OP_QUICK_MASK_STATE_KEY] = json.dumps({"active_mask": prev_active_mask})
            mask = layer.masks.add()
            mask.id = ids.new_id()
            mask.name = _OP_QUICK_MASK_NAME
            mask.source = "PAINT"
            mask.operation = "MULTIPLY"
            img = None
            try:
                img = im.create(f"{ts.name}_{layer.name}_QuickMask", int(ts.resolution), (1, 1, 1, 1))
                img.pack()
                mask.image = img
                layer.active_mask = len(layer.masks) - 1
                ls.invalidate(ts)
                ps.begin(context, ts, project.paint_channel, mask=True)
                sp.notify(ts, context)
            except Exception as exc:
                try:
                    ms.remove_block(layer, len(layer.masks) - 1)
                except Exception:
                    pass
                if img is not None and img.users == 0:
                    try:
                        bpy.data.images.remove(img)
                    except Exception:
                        pass
                layer.active_mask = min(max(0, prev_active_mask), max(0, len(layer.masks) - 1))
                scene.pop(_OP_QUICK_MASK_STATE_KEY, None)
                return False, f"Open Painter Quick Mask failed: {exc}"
            return True, f"Quick Mask created on {layer.name}. Paint black/white (U exits edit, I inverts, Y clears)."

        if project.paint_mask and project.paint_mask_id == qm.id and project.paint_image is not None:
            try:
                ps.finish(context)
            except Exception:
                pass
        qm_img = qm.image
        ms.remove_block(layer, qm_idx)
        if qm_img is not None and qm_img.users == 0:
            try:
                bpy.data.images.remove(qm_img)
            except Exception:
                pass
        prev_active_mask = 0
        raw = scene.get(_OP_QUICK_MASK_STATE_KEY, "")
        if raw:
            try:
                prev_active_mask = int(json.loads(raw).get("active_mask", 0))
            except Exception:
                prev_active_mask = 0
        scene.pop(_OP_QUICK_MASK_STATE_KEY, None)
        layer.active_mask = min(max(0, prev_active_mask), max(0, len(layer.masks) - 1))
        ls.invalidate(ts)
        try:
            ps.synchronize(context, mask=True)
        except Exception:
            pass
        sp.notify(ts, context)
        return True, f"Quick Mask cleared from {layer.name}."

    if qm is None:
        return False, "Press Y to create a temporary Quick Mask first."

    is_editing = bool(project.paint_mask and project.paint_mask_id == qm.id and project.paint_image is not None)

    if action == "U":
        if is_editing:
            ps.finish(context)
            sp.notify(ts, context)
            return True, "Exited Quick Mask editing (U resumes, Y clears)."
        layer.active_mask = qm_idx
        try:
            ps.begin(context, ts, project.paint_channel, mask=True)
            sp.notify(ts, context)
        except Exception as exc:
            return False, f"Cannot enter Quick Mask editing: {exc}"
        return True, "Editing Quick Mask (I inverts, U exits, Y clears)."

    if action == "I":
        if not is_editing:
            return False, "Enter Quick Mask editing (U) before inverting with I."
        qm.invert = not qm.invert
        ls.invalidate(ts)
        sp.notify(ts, context)
        return True, f"Quick Mask {'inverted' if qm.invert else 'uninverted'}."

    return False, f"Unknown Quick Mask action: {action}"


class PAINT_OT_quick_mask_shortcut(bpy.types.Operator):
    """Create, edit, invert or clear a temporary Quick Mask (Open Painter or Ucupaint)."""

    bl_idname = "paint.painter_quick_mask"
    bl_label = "Painter Quick Mask"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        if _open_painter_area_registered(getattr(context, "area", None)):
            return _op_quick_mask_context(context) is not None
        scene = getattr(context, "scene", None)
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(scene, "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
            and obj.mode == "TEXTURE_PAINT"
        )

    def execute(self, context):
        if _open_painter_area_registered(getattr(context, "area", None)):
            ok, message = _op_quick_mask_handle(context, self.action)
            self.report({"INFO" if ok else "WARNING"}, message)
            return {"FINISHED"} if ok else {"CANCELLED"}
        if self.action == "Y":
            state = _quick_mask_read_state(context.scene)
            ok, message = _quick_mask_clear(context) if state else _quick_mask_begin(context)
        elif self.action == "U":
            state = _quick_mask_read_state(context.scene)
            target = _quick_mask_resolve_target(state) if state else None
            if target is None:
                ok, message = False, "Press Y to create a temporary Quick Mask first."
            else:
                mask = next(
                    (candidate for candidate in target[4].masks
                     if candidate.name == state.get("mask")),
                    None,
                )
                ok, message = _quick_mask_set_edit(context, not bool(mask and mask.active_edit))
        elif self.action == "I":
            ok, message = _quick_mask_invert(context)
        else:
            ok, message = False, f"Unknown Quick Mask action: {self.action}"
        self.report({"INFO" if ok else "WARNING"}, message)
        return {"FINISHED"} if ok else {"CANCELLED"}


class PAINT_OT_swap_mask_color(bpy.types.Operator):
    """Legacy operator name retained for compatibility; performs grayscale inversion like Painter X."""

    bl_idname = "paint.swap_mask_color"
    bl_label = "Invert Grayscale (X)"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))

    def execute(self, context):
        return bpy.ops.paint.painter_shortcut(action="INVERT_COLOR")


class PAINT_OT_toggle_eraser_brush(bpy.types.Operator):
    """Explicitly toggle brush blend; this action is not bound to Painter E."""

    bl_idname = "paint.toggle_eraser_brush"
    bl_label = "Toggle Eraser"
    bl_options = {"REGISTER"}

    def execute(self, context):
        brush = getattr(getattr(context.scene.tool_settings, "image_paint", None), "brush", None)
        if brush is not None and hasattr(brush, "blend"):
            brush.blend = "MIX" if brush.blend == "ERASE_ALPHA" else "ERASE_ALPHA"
            self.report({"INFO"}, f"브러시 모드: {brush.blend}")
        return {"FINISHED"}


_PREVIEW_MARKER = "_uea_substance_preview_node"
_PREVIEW_ACTIVE_KEY = "_uea_substance_preview_active"
_PREVIEW_LINKED_KEY = "_uea_substance_preview_original_linked"
_PREVIEW_OUTPUT_KEY = "_uea_substance_preview_output"
_PREVIEW_SOURCE_NODE_KEY = "_uea_substance_preview_source_node"
_PREVIEW_SOURCE_SOCKET_KEY = "_uea_substance_preview_source_socket"


def _find_texture_preview_socket(mat, keywords):
    if not mat.use_nodes or not mat.node_tree:
        return None
    nodes = mat.node_tree.nodes
    for keyword in keywords:
        for node in nodes:
            if node.type == "TEX_IMAGE" and node.image is not None:
                if keyword in node.image.name.lower():
                    return node.outputs.get("Color")
    return None


def _channel_payload(socket):
    if socket is None:
        return None
    if socket.is_linked:
        return ("SOCKET", socket.links[0].from_socket)
    try:
        value = tuple(socket.default_value)
    except TypeError:
        value = (float(socket.default_value),) * 3
    if len(value) == 3:
        value = (*value, 1.0)
    elif len(value) == 1:
        value = (value[0], value[0], value[0], 1.0)
    return ("VALUE", value[:4])


def _resolve_substance_preview_payload(mat, mode, obj=None):
    if not mat.use_nodes or not mat.node_tree:
        return None
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    socket_names = {
        "BASE_COLOR": ("Base Color",),
        "METALLIC": ("Metallic",),
        "ROUGHNESS": ("Roughness",),
        "NORMAL": ("Normal",),
        "EMISSIVE": ("Emission Color", "Emission"),
    }
    if mode in socket_names and bsdf is not None:
        for socket_name in socket_names[mode]:
            socket = bsdf.inputs.get(socket_name)
            if socket is not None:
                return _channel_payload(socket)
    if mode == "HEIGHT":
        bump = next((n for n in nodes if n.type == "BUMP"), None)
        if bump is not None:
            payload = _channel_payload(bump.inputs.get("Height"))
            if payload is not None:
                return payload
        payload = _channel_payload_from_texture(mat, ("height", "bump", "displacement"))
        if payload is not None:
            return payload
        if obj is not None:
            height_image = bpy.data.images.get(f"{obj.name}_Bake_HEIGHT")
            if height_image is not None:
                return ("IMAGE", height_image)
        return None
    channel_keywords = {
        "MASK": ("mask", "opacity", "alpha"),
        "AO": ("ambientocclusion", "ambient_occlusion", "occlusion", "_ao", " ao"),
        "CURVATURE": ("curvature", "curv"),
        "POSITION": ("position", "pos"),
        "THICKNESS": ("thickness", "thick"),
        "ID": ("idmap", "id_map", "_id"),
        "MESH_MAP": ("ambientocclusion", "ambient_occlusion", "occlusion", "_ao", " ao",
                     "curvature", "position", "thickness", "idmap", "id_map"),
    }
    if mode in channel_keywords:
        return _channel_payload_from_texture(mat, channel_keywords[mode])
    return None


def _channel_payload_from_texture(mat, keywords):
    socket = _find_texture_preview_socket(mat, keywords)
    return ("SOCKET", socket) if socket is not None else None


def _preview_image_from_socket(socket, visited=None):
    """Find an image texture upstream of a material channel, including group outputs."""
    if socket is None:
        return None
    node = getattr(socket, "node", None)
    if node is None:
        return None
    if node.type == "TEX_IMAGE":
        return getattr(node, "image", None)
    visited = visited if visited is not None else set()
    try:
        node_key = node.as_pointer()
    except Exception:
        node_key = id(node)
    if node_key in visited:
        return None
    visited.add(node_key)

    for input_socket in getattr(node, "inputs", ()):
        for link in getattr(input_socket, "links", ()):
            image = _preview_image_from_socket(link.from_socket, visited)
            if image is not None:
                return image

    if node.type == "GROUP" and getattr(node, "node_tree", None) is not None:
        group_output = next(
            (candidate for candidate in node.node_tree.nodes if candidate.type == "GROUP_OUTPUT"),
            None,
        )
        if group_output is not None:
            identifier = getattr(socket, "identifier", "")
            name = getattr(socket, "name", "")
            inner_socket = next(
                (candidate for candidate in group_output.inputs
                 if candidate.identifier == identifier or candidate.name == name),
                None,
            )
            if inner_socket is not None:
                for link in inner_socket.links:
                    image = _preview_image_from_socket(link.from_socket, visited)
                    if image is not None:
                        return image
    return None


_SUBSTANCE_2D_MAP_MODES = {
    "BASE_COLOR": "BASE_COLOR",
    "METALLIC": "METALLIC",
    "ROUGHNESS": "ROUGHNESS",
    "NORMAL": "NORMAL",
    "HEIGHT": "HEIGHT",
    "AO": "AO",
    "CURVATURE": "CURVATURE",
    "POSITION": "POSITION",
    "THICKNESS": "THICKNESS",
    "ID": "ID",
    "OPACITY": "MASK",
    "EMISSIVE": "EMISSIVE",
}

_SUBSTANCE_2D_BAKED_MAP_KINDS = {
    "HEIGHT": "HEIGHT",
    "AO": "AO",
    "CURVATURE": "CURVATURE",
    "POSITION": "POSITION",
    "THICKNESS": "THICKNESS",
    "ID": ("ID", "MATERIAL_ID", "OBJECT_ID"),
    "BENT_NORMAL": "BENT_NORMAL",
    "OPACITY": "OPACITY",
}


def _open_painter_baked_2d_image(context, channel):
    """Resolve a registered Open Painter bake for the ordinary Blender 2D map picker."""
    kinds = _SUBSTANCE_2D_BAKED_MAP_KINDS.get(channel)
    if not kinds:
        return None
    if isinstance(kinds, str):
        kinds = (kinds,)
    try:
        import importlib
        texture_set = importlib.import_module(
            "bl_ext.user_default.open_painter.core.project_manager"
        ).active_set(context)
        baked_map = next(
            (entry for entry in getattr(texture_set, "baked_maps", ())
             if entry.kind in kinds and entry.image is not None),
            None,
        )
        return baked_map.image if baked_map is not None else None
    except Exception:
        return None


def _update_substance_2d_channel(self, context):
    """Show a selected material channel image in the Substance workspace's 2D editor."""
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    channel = getattr(scene, "substance_2d_channel", "ACTIVE")
    image = None
    if channel == "ACTIVE":
        image = getattr(
            getattr(getattr(scene, "tool_settings", None), "image_paint", None),
            "canvas",
            None,
        )
    else:
        obj = getattr(context, "active_object", None)
        mat = getattr(obj, "active_material", None) if obj and obj.type == "MESH" else None
        baked_image = _open_painter_baked_2d_image(context, channel)
        if baked_image is not None:
            image = baked_image
        else:
            mode = _SUBSTANCE_2D_MAP_MODES.get(channel)
            payload = _resolve_substance_preview_payload(mat, mode, obj) if mat and mode else None
            if payload:
                if payload[0] == "IMAGE":
                    image = payload[1]
                elif payload[0] == "SOCKET":
                    image = _preview_image_from_socket(payload[1])

    if image is None:
        scene.substance_view_status = (
            "No active paint image is available."
            if channel == "ACTIVE"
            else f"No image texture is connected to the selected {channel.replace('_', ' ').title()} map."
        )
        return

    screen = getattr(getattr(context, "window", None), "screen", None)
    shown = 0
    if screen is not None:
        for area in screen.areas:
            if area.type != "IMAGE_EDITOR" or _open_painter_area_registered(area):
                continue
            area.spaces.active.image = image
            area.spaces.active.ui_mode = "VIEW"
            area.tag_redraw()
            shown += 1
    scene.substance_view_status = (
        f"2D {channel.replace('_', ' ').title()} map: {image.name}"
        if shown
        else f"2D map selected: {image.name}"
    )



def _restore_material_substance_preview(mat):
    if not mat.use_nodes or not mat.node_tree:
        return
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    if mat.get(_PREVIEW_ACTIVE_KEY):
        output_name = mat.get(_PREVIEW_OUTPUT_KEY, "")
        output = next((n for n in nodes if n.name == output_name), None)
        surface = output.inputs.get("Surface") if output is not None else None
        if surface is not None:
            preview_link = next(
                (link for link in surface.links if link.from_node.get(_PREVIEW_MARKER)),
                None,
            )
            if preview_link is not None:
                links.remove(preview_link)
                if mat.get(_PREVIEW_LINKED_KEY, False):
                    source = next(
                        (n for n in nodes if n.name == mat.get(_PREVIEW_SOURCE_NODE_KEY, "")),
                        None,
                    )
                    if source is not None:
                        socket_id = mat.get(_PREVIEW_SOURCE_SOCKET_KEY, "")
                        source_socket = next(
                            (s for s in source.outputs if s.identifier == socket_id),
                            None,
                        )
                        if source_socket is not None:
                            links.new(source_socket, surface)
    for node in tuple(nodes):
        if node.get(_PREVIEW_MARKER):
            nodes.remove(node)
    for key in (
        _PREVIEW_ACTIVE_KEY,
        _PREVIEW_LINKED_KEY,
        _PREVIEW_OUTPUT_KEY,
        _PREVIEW_SOURCE_NODE_KEY,
        _PREVIEW_SOURCE_SOCKET_KEY,
    ):
        if key in mat:
            del mat[key]


def _restore_all_substance_previews(context=None):
    for mat in bpy.data.materials:
        _restore_material_substance_preview(mat)
    if context is not None and context.window_manager:
        for window in context.window_manager.windows:
            if window.screen:
                for area in window.screen.areas:
                    area.tag_redraw()


def _apply_material_substance_preview(mat, mode, obj=None, payload_override=None):
    payload = payload_override if payload_override is not None else _resolve_substance_preview_payload(mat, mode, obj)
    if payload is None:
        return False
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    output = next(
        (n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output),
        None,
    )
    if output is None:
        output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
    if output is None:
        return False
    surface = output.inputs.get("Surface")
    if surface is None:
        return False

    original_link = surface.links[0] if surface.is_linked else None
    mat[_PREVIEW_ACTIVE_KEY] = True
    mat[_PREVIEW_LINKED_KEY] = original_link is not None
    mat[_PREVIEW_OUTPUT_KEY] = output.name
    mat[_PREVIEW_SOURCE_NODE_KEY] = original_link.from_node.name if original_link else ""
    mat[_PREVIEW_SOURCE_SOCKET_KEY] = original_link.from_socket.identifier if original_link else ""
    if original_link is not None:
        links.remove(original_link)

    emission = nodes.new("ShaderNodeEmission")
    emission.name = "UEA Substance Channel Preview"
    emission.label = f"UEA Substance Preview — {mode}"
    emission.location = (-1200, -1000)
    emission[_PREVIEW_MARKER] = True
    kind, value = payload
    if kind == "SOCKET":
        links.new(value, emission.inputs["Color"])
    elif kind == "IMAGE":
        image_node = nodes.new("ShaderNodeTexImage")
        image_node.name = "UEA Substance Height Image Preview"
        image_node.label = f"UEA Substance Preview Image — {mode}"
        image_node.location = (-1500, -1000)
        image_node.image = value
        image_node[_PREVIEW_MARKER] = True
        links.new(image_node.outputs["Color"], emission.inputs["Color"])
    else:
        emission.inputs["Color"].default_value = value
    links.new(emission.outputs["Emission"], surface)
    return True




def _preview_payload_output(mat, payload, label, location):
    if payload is None:
        return None
    nodes = mat.node_tree.nodes
    kind, value = payload
    if kind == "SOCKET":
        return value
    if kind == "VALUE":
        node = nodes.new("ShaderNodeRGB")
        node.outputs["Color"].default_value = value
        node.location = location
        node[_PREVIEW_MARKER] = True
        return node.outputs["Color"]
    if kind != "IMAGE" or value is None:
        return None
    image_node = nodes.new("ShaderNodeTexImage")
    image_node.name = f"UEA Substance {label} Preview Image"
    image_node.label = f"UEA Substance Preview — {label}"
    image_node.location = location
    image_node.image = value
    image_node[_PREVIEW_MARKER] = True
    return image_node.outputs.get("Color")


def _apply_material_normal_height_mesh_preview(
    mat, obj=None, normal_payload=None, height_payload=None, ao_payload=None
):
    if not mat.use_nodes or not mat.node_tree:
        return False
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    source_bsdf = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
    output = next(
        (node for node in nodes if node.type == "OUTPUT_MATERIAL" and node.is_active_output),
        None,
    )
    if output is None:
        output = next((node for node in nodes if node.type == "OUTPUT_MATERIAL"), None)
    if source_bsdf is None or output is None:
        return False
    surface = output.inputs.get("Surface")
    if surface is None:
        return False

    source_normal = source_bsdf.inputs.get("Normal")
    source_normal_link = source_normal.links[0] if source_normal is not None and source_normal.is_linked else None
    if normal_payload is None and source_normal_link is None:
        normal_payload = _resolve_substance_preview_payload(mat, "NORMAL", obj)
    if height_payload is None:
        height_payload = _resolve_substance_preview_payload(mat, "HEIGHT", obj)
    if ao_payload is None:
        ao_payload = _resolve_substance_preview_payload(mat, "AO", obj)
    if normal_payload is None and source_normal_link is None and height_payload is None and ao_payload is None:
        return False

    original_link = surface.links[0] if surface.is_linked else None
    mat[_PREVIEW_ACTIVE_KEY] = True
    mat[_PREVIEW_LINKED_KEY] = original_link is not None
    mat[_PREVIEW_OUTPUT_KEY] = output.name
    mat[_PREVIEW_SOURCE_NODE_KEY] = original_link.from_node.name if original_link else ""
    mat[_PREVIEW_SOURCE_SOCKET_KEY] = original_link.from_socket.identifier if original_link else ""
    if original_link is not None:
        links.remove(original_link)

    preview_bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    preview_bsdf.name = "UEA Substance Normal Height Mesh Preview"
    preview_bsdf.label = "UEA Substance Preview — Normal + Height + Mesh"
    preview_bsdf.location = (-1100, -1000)
    preview_bsdf[_PREVIEW_MARKER] = True
    for source_input in source_bsdf.inputs:
        if source_input.name in {"Base Color", "Normal"}:
            continue
        target_input = preview_bsdf.inputs.get(source_input.name)
        if target_input is None:
            continue
        try:
            if source_input.is_linked:
                links.new(source_input.links[0].from_socket, target_input)
            else:
                target_input.default_value = source_input.default_value
        except (AttributeError, TypeError, ValueError, RuntimeError):
            pass

    base_input = source_bsdf.inputs.get("Base Color")
    target_base = preview_bsdf.inputs.get("Base Color")
    if base_input is not None and target_base is not None:
        if base_input.is_linked:
            links.new(base_input.links[0].from_socket, target_base)
        else:
            target_base.default_value = base_input.default_value

    normal_output = _preview_payload_output(mat, normal_payload, "Normal", (-1700, -1200))
    if normal_output is not None and normal_payload[0] == "IMAGE":
        normal_map = nodes.new("ShaderNodeNormalMap")
        normal_map.name = "UEA Substance Normal Map Preview"
        normal_map.location = (-1450, -1200)
        normal_map[_PREVIEW_MARKER] = True
        links.new(normal_output, normal_map.inputs["Color"])
        normal_output = normal_map.outputs.get("Normal")

    height_output = _preview_payload_output(mat, height_payload, "Height", (-1700, -1500))
    if height_output is not None:
        bump = nodes.new("ShaderNodeBump")
        bump.name = "UEA Substance Height Bump Preview"
        bump.location = (-1200, -1400)
        bump[_PREVIEW_MARKER] = True
        source_bump = next(
            (node for node in nodes if node.type == "BUMP" and not node.get(_PREVIEW_MARKER)),
            None,
        )
        if source_bump is not None:
            for name in ("Strength", "Distance"):
                src_socket = source_bump.inputs.get(name)
                dst_socket = bump.inputs.get(name)
                if src_socket is not None and dst_socket is not None:
                    dst_socket.default_value = src_socket.default_value
        else:
            bump.inputs["Strength"].default_value = 0.35
            bump.inputs["Distance"].default_value = 0.02
        links.new(height_output, bump.inputs["Height"])
        if normal_output is not None:
            links.new(normal_output, bump.inputs["Normal"])
        elif source_normal_link is not None:
            links.new(source_normal_link.from_socket, bump.inputs["Normal"])
        links.new(bump.outputs["Normal"], preview_bsdf.inputs["Normal"])
    elif normal_output is not None:
        links.new(normal_output, preview_bsdf.inputs["Normal"])
    elif source_normal_link is not None:
        links.new(source_normal_link.from_socket, preview_bsdf.inputs["Normal"])

    ao_output = _preview_payload_output(mat, ao_payload, "AO", (-1700, -1800))
    if ao_output is not None and target_base is not None:
        multiply = nodes.new("ShaderNodeMixRGB")
        multiply.name = "UEA Substance Mesh AO Preview"
        multiply.label = "UEA Substance Preview — Mesh AO"
        multiply.blend_type = "MULTIPLY"
        multiply.inputs["Fac"].default_value = 1.0
        multiply.location = (-900, -1600)
        multiply[_PREVIEW_MARKER] = True
        if base_input is not None and base_input.is_linked:
            links.new(base_input.links[0].from_socket, multiply.inputs["Color1"])
        elif base_input is not None:
            multiply.inputs["Color1"].default_value = base_input.default_value
        links.new(ao_output, multiply.inputs["Color2"])
        links.new(multiply.outputs["Color"], target_base)

    links.new(preview_bsdf.outputs.get("BSDF"), surface)
    return True



def _apply_substance_view_mode(context):
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    mode = getattr(scene, "substance_view_mode", "MATERIAL")
    _restore_all_substance_previews(context)
    if mode == "MATERIAL":
        scene.substance_view_status = "Showing material"
        return
    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH":
        scene.substance_view_status = "Select a mesh to preview its channel"
        return

    open_painter_channels = {
        "BASE_COLOR": "BASE_COLOR",
        "METALLIC": "METALLIC",
        "ROUGHNESS": "ROUGHNESS",
        "NORMAL": "NORMAL",
        "HEIGHT": "HEIGHT",
        "AO": "AO",
        "MASK": "OPACITY",
        "EMISSIVE": "EMISSION",
    }
    is_open_painter_area = _open_painter_area_registered(getattr(context, "area", None))
    uses_open_painter_data = is_open_painter_area or bool(
        getattr(scene, "substance_painter_mode", False)
    )
    texture_set = None
    if uses_open_painter_data:
        try:
            import importlib
            texture_set = importlib.import_module(
                "bl_ext.user_default.open_painter.core.project_manager"
            ).active_set(context)
        except Exception as exc:
            if mode in {"BENT_NORMAL", "OPACITY"}:
                scene.substance_view_status = f"Open Painter baked-map preview unavailable: {exc}"
                return

        if texture_set is None and mode in {"BENT_NORMAL", "OPACITY"}:
            scene.substance_view_status = "No active Open Painter texture set."
            return

        baked_kind = {
            "HEIGHT": "HEIGHT",
            "BENT_NORMAL": "BENT_NORMAL",
            "OPACITY": "OPACITY",
            "AO": "AO",
            "CURVATURE": "CURVATURE",
            "POSITION": "POSITION",
            "THICKNESS": "THICKNESS",
            "ID": ("ID", "MATERIAL_ID", "OBJECT_ID"),
        }.get(mode)
        baked_kinds = (
            baked_kind if isinstance(baked_kind, tuple) else (baked_kind,)
        )
        baked_map = next(
            (entry for entry in getattr(texture_set, "baked_maps", ())
             if entry.kind in baked_kinds and entry.image is not None),
            None,
        ) if texture_set is not None and baked_kind else None
        if baked_map is not None:
            materials = []
            texture_material = getattr(texture_set, "material", None)
            if texture_material is not None:
                materials.append(texture_material)
            else:
                for mat in obj.data.materials:
                    if mat is not None and mat not in materials:
                        materials.append(mat)
            payload = ("IMAGE", baked_map.image)
            applied = sum(
                1 for mat in materials
                if _apply_material_substance_preview(mat, mode, obj, payload_override=payload)
            )
            scene.substance_view_status = (
                f"Open Painter baked {mode.replace('_', ' ').title()} preview [{baked_map.image.name}]: "
                f"{applied}/{len(materials)} material(s)"
                if applied
                else f"No material target for Open Painter {mode.lower()} preview"
            )
            if context.window_manager:
                for window in context.window_manager.windows:
                    if window.screen:
                        for area in window.screen.areas:
                            area.tag_redraw()
            return
        if mode in {"BENT_NORMAL", "OPACITY"}:
            scene.substance_view_status = f"Bake the {mode.replace('_', ' ').title()} map first."
            return

    if mode == "NORMAL_HEIGHT_MESH":
        normal_payload = None
        height_payload = None
        ao_payload = None
        if uses_open_painter_data and texture_set is not None:
            try:
                import importlib
                request_snapshot = importlib.import_module(
                    "bl_ext.user_default.open_painter.evaluation.composite_snapshot"
                ).request
                normal_image = request_snapshot(scene, texture_set, "NORMAL")
                height_image = request_snapshot(scene, texture_set, "HEIGHT")
                if normal_image is not None:
                    normal_payload = ("IMAGE", normal_image)
                if height_image is not None:
                    height_payload = ("IMAGE", height_image)
            except Exception:
                pass
            ao_map = next(
                (entry for entry in getattr(texture_set, "baked_maps", ())
                 if entry.kind == "AO" and entry.image is not None),
                None,
            )
            if ao_map is not None:
                ao_payload = ("IMAGE", ao_map.image)

        materials = []
        texture_material = getattr(texture_set, "material", None)
        if texture_material is not None:
            materials.append(texture_material)
        else:
            for mat in obj.data.materials:
                if mat is not None and mat not in materials:
                    materials.append(mat)
        applied = sum(
            1 for mat in materials
            if _apply_material_normal_height_mesh_preview(
                mat, obj, normal_payload, height_payload, ao_payload
            )
        )
        source = "Open Painter" if uses_open_painter_data and texture_set is not None else "material"
        scene.substance_view_status = (
            f"{source} Normal + Height + Mesh preview: {applied}/{len(materials)} material(s)"
            if applied
            else "No Normal, Height, or AO input/map found for the combined preview"
        )
        if context.window_manager:
            for window in context.window_manager.windows:
                if window.screen:
                    for area in window.screen.areas:
                        area.tag_redraw()
        return

    channel = open_painter_channels.get(mode)
    if channel and uses_open_painter_data and texture_set is not None:
        try:
            import importlib
            image = importlib.import_module(
                "bl_ext.user_default.open_painter.evaluation.composite_snapshot"
            ).request(scene, texture_set, channel)
        except Exception as exc:
            scene.substance_view_status = f"Open Painter {channel.title()} preview unavailable: {exc}"
            return

        materials = []
        texture_material = getattr(texture_set, "material", None)
        if texture_material is not None:
            materials.append(texture_material)
        else:
            for mat in obj.data.materials:
                if mat is not None and mat not in materials:
                    materials.append(mat)
        payload = ("IMAGE", image)
        applied = sum(
            1 for mat in materials
            if _apply_material_substance_preview(mat, mode, obj, payload_override=payload)
        )
        scene.substance_view_status = (
            f"Open Painter {channel.replace('_', ' ').title()} preview: {applied}/{len(materials)} material(s)"
            if applied
            else f"No material target for Open Painter {channel.replace('_', ' ').lower()} preview"
        )
        if context.window_manager:
            for window in context.window_manager.windows:
                if window.screen:
                    for area in window.screen.areas:
                        area.tag_redraw()
        return

    materials = []
    for mat in obj.data.materials:
        if mat is not None and mat not in materials:
            materials.append(mat)
    applied = sum(1 for mat in materials if _apply_material_substance_preview(mat, mode, obj))
    scene.substance_view_status = (
        f"{mode.replace('_', ' ').title()} preview: {applied}/{len(materials)} material(s)"
        if applied
        else f"No {mode.replace('_', ' ').lower()} input or image found"
    )
    if context.window_manager:
        for window in context.window_manager.windows:
            if window.screen:
                for area in window.screen.areas:
                    area.tag_redraw()


def _update_substance_view_mode(self, context):
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    if scene.substance_view_mode == "MATERIAL":
        _restore_all_substance_previews(context)
        scene.substance_view_status = "Showing material"
    elif getattr(scene, "substance_painter_mode", False) or _open_painter_area_registered(getattr(context, "area", None)):
        _apply_substance_view_mode(context)


class PAINT_OT_enter_substance_mode(bpy.types.Operator):
    """Enter Substance Painter Mode: enable all Painter addons, Ucupaint layers, Material Preview & Texture Paint"""

    bl_idname = "paint.enter_substance_mode"
    bl_label = "섭페 모드 들어가기 / 토글"
    bl_description = "블렌더에서 섭페(Substance Painter) 모드로 진입해 레이어·스마트 마스크·브러시·Material 뷰를 한 번에 활성화합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        entering = not getattr(scene, "substance_painter_mode", False)
        scene.substance_painter_mode = entering

        if not entering:
            _restore_all_substance_previews(context)
            if hasattr(scene, "substance_view_mode"):
                scene.substance_view_mode = "MATERIAL"
            prev_ws_name = scene.get("substance_prev_workspace", "")
            if prev_ws_name and prev_ws_name in bpy.data.workspaces:
                try:
                    context.window.workspace = bpy.data.workspaces[prev_ws_name]
                except Exception:
                    pass
            obj = getattr(context, "active_object", None)
            if obj is not None and obj.mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except Exception:
                    pass
            self.report({"INFO"}, "섭페 모드를 종료했습니다.")
            return {"FINISHED"}

        enabled_addons = _enable_installed_painter_addons()
        _setup_substance_workspace(context)
        if bpy.app.version >= (5, 2, 0):
            open_painter_ops = getattr(bpy.ops, "open_painter", None)
            if open_painter_ops is not None and hasattr(open_painter_ops, "workspace"):
                _subscribe_open_painter_channel_refresh()
                _schedule_open_painter_dual_view(hide_asset_shelf=False)
            else:
                scene.substance_view_status = (
                    "Open Painter add-on unavailable; using Blender-native Painter tools."
                )
                window = context.window
                _schedule_substance_layout_rebuild(
                    "Substance Painter",
                    on_complete=lambda: _schedule_substance_asset_shelf_hide(
                        window=window, retries=6
                    ),
                )
        else:
            window = context.window
            _schedule_substance_layout_rebuild(
                "Substance Painter",
                on_complete=lambda: _schedule_substance_asset_shelf_hide(
                    window=window, retries=6
                ),
            )
        if getattr(scene, "substance_view_mode", "MATERIAL") != "MATERIAL":
            _apply_substance_view_mode(context)

        obj = getattr(context, "active_object", None)
        if obj is not None and obj.type == "MESH":
            mat = _ensure_material(obj)
            if not obj.data.uv_layers:
                try:
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action="SELECT")
                    bpy.ops.uv.smart_project(angle_limit=1.15192)
                except Exception:
                    pass
            _ensure_ucupaint_on_material(mat)
            if hasattr(obj.data, "use_paint_mask"):
                obj.data.use_paint_mask = True
            try:
                bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
            except Exception:
                pass
            _sync_ucupaint_texture_paint_target(context)

        self.report(
            {"INFO"},
            f"섭페 모드 활성화 완료! (활성 애드온 {len(enabled_addons)}개, Alt+L: 레이어창, Alt+Backspace: 선택 면 채우기)",
        )
        return {"FINISHED"}


class PAINT_OT_apply_smart_mask(bpy.types.Operator):
    """Apply Substance Painter-style Smart Mask (Edge Wear / AO Dirt / Rust Grunge)"""

    bl_idname = "paint.apply_smart_mask"
    bl_label = "Apply Smart Mask"
    bl_options = {"REGISTER", "UNDO"}

    mask_type: EnumProperty(
        name="Mask Type",
        items=[
            ("EDGE_WEAR", "Edge Wear (곡률 엣지 마모)", "Pointiness 기반 금속/엣지 마모 스마트 마스크"),
            ("AO_DIRT", "AO / Crevice Dirt (틈새 먼지)", "Ambient Occlusion 기반 틈새 먼지/음영 마스크"),
            ("RUST_GRUNGE", "Rust / Grunge Noise (녹/얼룩)", "Procedural Noise 기반 녹·얼룩 마스크"),
        ],
        default="EDGE_WEAR",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        mat = _ensure_material(obj)
        _create_smart_mask_nodes(mat, self.mask_type)
        self.report({"INFO"}, f"스마트 마스크 '{self.mask_type}' 노드를 적용했습니다.")
        return {"FINISHED"}


def _open_painter_area_registered(area):
    """Return whether this area is mounted as an Open Painter 3D/2D editor."""
    if area is None or bpy.app.version < (5, 2, 0):
        return False
    try:
        import importlib
        editor = importlib.import_module("bl_ext.user_default.open_painter.ui.editor")
        return bool(editor.is_area(area))
    except Exception:
        return False


_open_painter_baked_map_items_cache = [("CHANNEL", "PBR Channel", "Show the selected 2D Map channel")]


def _open_painter_baked_map_items(self, context):
    """List baked maps registered on the currently active Open Painter texture set."""
    global _open_painter_baked_map_items_cache
    items = [("CHANNEL", "PBR Channel", "Show the selected 2D Map channel")]
    try:
        import importlib
        texture_set = importlib.import_module(
            "bl_ext.user_default.open_painter.core.project_manager"
        ).active_set(context)
        if texture_set is not None:
            for baked_map in texture_set.baked_maps:
                if baked_map.image is None:
                    continue
                kind = str(baked_map.kind)
                label = kind.replace("_", " ").title()
                items.append((f"MAP_{kind}", label, f"Show the baked {label} map in the 2D view"))
    except Exception:
        pass
    _open_painter_baked_map_items_cache = items
    return _open_painter_baked_map_items_cache


def _update_open_painter_baked_map_view(self, context):
    """Show a registered baked mesh map in Open Painter's mounted Image Editor."""
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    value = getattr(scene, "substance_2d_baked_map", "CHANNEL")
    if value == "CHANNEL":
        _queue_open_painter_2d_snapshot_refresh()
        return
    kind = value[4:] if value.startswith("MAP_") else ""
    texture_set = None
    try:
        import importlib
        texture_set = importlib.import_module(
            "bl_ext.user_default.open_painter.core.project_manager"
        ).active_set(context)
    except Exception:
        pass
    baked_map = next(
        (item for item in getattr(texture_set, "baked_maps", ())
         if item.kind == kind and item.image is not None),
        None,
    )
    if baked_map is None:
        scene.substance_view_status = f"Open Painter {kind.replace('_', ' ').title()} map is unavailable."
        scene.substance_2d_baked_map = "CHANNEL"
        return
    shown = 0
    wm = getattr(context, "window_manager", None)
    for window in getattr(wm, "windows", ()):
        screen = getattr(window, "screen", None)
        if screen is None:
            continue
        for area in screen.areas:
            if area.type != "IMAGE_EDITOR" or not _open_painter_area_registered(area):
                continue
            area.spaces.active.image = baked_map.image
            area.tag_redraw()
            shown += 1
    scene.substance_view_status = (
        f"Open Painter 2D {kind.replace('_', ' ').title()} map shown in {shown} view(s)."
        if shown else f"Open Painter 2D {kind.replace('_', ' ').title()} map selected."
    )


def _draw_open_painter_view_buttons(layout, context):
    screen = getattr(context, "screen", None)
    areas = getattr(screen, "areas", ()) if screen is not None else ()
    has_3d = any(a.type == "VIEW_3D" and _open_painter_area_registered(a) for a in areas)
    has_2d = any(a.type == "IMAGE_EDITOR" and _open_painter_area_registered(a) for a in areas)
    row = layout.row(align=True)
    op_split = row.operator("paint.open_painter_view_layout", text="3D|2D", depress=bool(has_3d and has_2d))
    op_split.mode = "SPLIT_3D_2D"
    op_3d = row.operator("paint.open_painter_view_layout", text="3D", depress=bool(has_3d and not has_2d))
    op_3d.mode = "ONLY_3D"
    op_2d = row.operator("paint.open_painter_view_layout", text="2D", depress=bool(has_2d and not has_3d))
    op_2d.mode = "ONLY_2D"


def _draw_open_painter_channel_selector(self, context):
    """Show 2D map controls for Open Painter or the Blender material fallback."""
    area = getattr(context, "area", None)
    if area is None or area.type != "IMAGE_EDITOR":
        return
    scene = getattr(context, "scene", None)
    if _open_painter_area_registered(area):
        _draw_open_painter_view_buttons(self.layout, context)
        project = getattr(scene, "open_painter", None)
        if project is None or not hasattr(project, "display_channel"):
            return
        self.layout.prop(project, "display_channel", text="2D Map", icon="IMAGE_DATA")
        if hasattr(scene, "substance_2d_baked_map"):
            self.layout.prop(scene, "substance_2d_baked_map", text="Mesh Map", icon="IMAGE_DATA")
        return
    if scene is not None and getattr(scene, "substance_painter_mode", False):
        self.layout.prop(scene, "substance_2d_channel", text="2D Map", icon="IMAGE_DATA")


def _draw_open_painter_3d_channel_selector(self, context):
    """Expose the map selector in Substance Mode and Open Painter's native 3D viewport."""
    area = getattr(context, "area", None)
    if area is None or area.type != "VIEW_3D":
        return
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "substance_view_mode"):
        return
    is_op = _open_painter_area_registered(area)
    if not getattr(scene, "substance_painter_mode", False) and not is_op:
        return
    if is_op:
        _draw_open_painter_view_buttons(self.layout, context)
    self.layout.prop(scene, "substance_view_mode", text="3D Map", icon="IMAGE_DATA")


_OPEN_PAINTER_CHANNEL_MSG_OWNER = object()
_open_painter_channel_refresh_active = False
_open_painter_channel_refresh_pending = False


def _refresh_open_painter_2d_snapshot():
    """Refresh the mounted 2D composite after Open Painter's display channel changes."""
    global _open_painter_channel_refresh_pending
    _open_painter_channel_refresh_pending = False
    if not _open_painter_channel_refresh_active:
        return None
    wm = bpy.context.window_manager
    if wm is None:
        return None
    for window in wm.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in tuple(screen.areas):
            if area.type != "IMAGE_EDITOR" or not _open_painter_area_registered(area):
                continue
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            override = {"window": window, "screen": screen, "area": area}
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    bpy.ops.open_painter.native_snapshot()
            except Exception:
                # An inactive texture set or live paint canvas can make snapshot polling
                # unavailable; Open Painter's own panel remains the manual refresh path.
                pass
            area.tag_redraw()
    return None


def _queue_open_painter_2d_snapshot_refresh():
    """Debounce channel changes and refresh the final selected channel once."""
    global _open_painter_channel_refresh_pending
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and hasattr(scene, "substance_2d_baked_map") and scene.substance_2d_baked_map != "CHANNEL":
        scene.substance_2d_baked_map = "CHANNEL"
    if not _open_painter_channel_refresh_active or bpy.app.background:
        return
    if _open_painter_channel_refresh_pending:
        return
    _open_painter_channel_refresh_pending = True
    try:
        bpy.app.timers.register(_refresh_open_painter_2d_snapshot, first_interval=0.05)
    except Exception:
        _open_painter_channel_refresh_pending = False


def _subscribe_open_painter_channel_refresh():
    """Refresh the 2D composite automatically when Open Painter's view channel changes."""
    global _open_painter_channel_refresh_active
    try:
        import importlib
        project = importlib.import_module(
            "bl_ext.user_default.open_painter.properties.project"
        )
        bpy.msgbus.clear_by_owner(_OPEN_PAINTER_CHANNEL_MSG_OWNER)
        bpy.msgbus.subscribe_rna(
            key=(project.OP_Project, "display_channel"),
            owner=_OPEN_PAINTER_CHANNEL_MSG_OWNER,
            args=(),
            notify=_queue_open_painter_2d_snapshot_refresh,
        )
        _open_painter_channel_refresh_active = True
        return True
    except Exception:
        _open_painter_channel_refresh_active = False
        return False


def _unsubscribe_open_painter_channel_refresh():
    global _open_painter_channel_refresh_active, _open_painter_channel_refresh_pending
    _open_painter_channel_refresh_active = False
    _open_painter_channel_refresh_pending = False
    try:
        bpy.msgbus.clear_by_owner(_OPEN_PAINTER_CHANNEL_MSG_OWNER)
    except Exception:
        pass


def _open_painter_switch_area(area, view):
    """Switch one mounted Open Painter area while preserving the current screen."""
    if area is None or view not in {"VIEW_3D", "IMAGE_EDITOR"}:
        return {"CANCELLED"}
    window = bpy.context.window
    screen = window.screen if window is not None else bpy.context.screen
    if screen is None:
        return {"CANCELLED"}
    region = next((item for item in area.regions if item.type == "WINDOW"), None)
    override = {"area": area, "screen": screen}
    if window is not None:
        override["window"] = window
    if region is not None:
        override["region"] = region
    with bpy.context.temp_override(**override):
        result = bpy.ops.open_painter.native_view(view=view)
    target_screen = window.screen if window is not None else screen
    _hide_substance_asset_shelves(target_screen)
    _schedule_substance_asset_shelf_hide(window, target_screen)
    return result


class PAINT_OT_open_painter_view_layout(bpy.types.Operator):
    """Switch Open Painter between 3D | 2D split (F1), 3D Only (F2), and 2D Only (F3)."""

    bl_idname = "paint.open_painter_view_layout"
    bl_label = "Open Painter View Layout"
    bl_options = {"REGISTER"}

    mode: EnumProperty(
        name="Layout",
        items=[
            ("SPLIT_3D_2D", "3D | 2D", "Show 3D and 2D Open Painter views side by side"),
            ("ONLY_3D", "3D Only", "Show only the Open Painter 3D view"),
            ("ONLY_2D", "2D Only", "Show only the Open Painter 2D view"),
        ],
        default="SPLIT_3D_2D",
    )

    @classmethod
    def poll(cls, context):
        return _open_painter_area_registered(getattr(context, "area", None))

    def execute(self, context):
        window = getattr(context, "window", None)
        screen = window.screen if window is not None else getattr(context, "screen", None)
        area = getattr(context, "area", None)
        if screen is None or area is None:
            return {"CANCELLED"}

        views_3d = [a for a in screen.areas if a.type == "VIEW_3D" and _open_painter_area_registered(a)]
        views_2d = [a for a in screen.areas if a.type == "IMAGE_EDITOR" and _open_painter_area_registered(a)]

        if self.mode == "SPLIT_3D_2D":
            if views_3d and views_2d:
                _hide_substance_2d_sidebar(screen)
                for img_area in views_2d:
                    img_area.tag_redraw()
                _hide_substance_asset_shelves(screen)
                _schedule_substance_asset_shelf_hide(window, screen)
                self.report({"INFO"}, "3D | 2D split view active.")
                return {"FINISHED"}
            before = {a.as_pointer() for a in screen.areas}
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            override = {"screen": screen, "area": area}
            if window is not None:
                override["window"] = window
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    res = bpy.ops.screen.area_split('EXEC_DEFAULT', direction="VERTICAL", factor=0.5)
            except Exception as exc:
                self.report({"WARNING"}, f"Could not split area for 3D | 2D view: {exc}")
                return {"CANCELLED"}
            new_area = next((a for a in screen.areas if a.as_pointer() not in before), None)
            if new_area is None:
                self.report({"WARNING"}, f"Area split did not produce a second view ({res}).")
                return {"CANCELLED"}
            _open_painter_switch_area(area, "VIEW_3D")
            _open_painter_switch_area(new_area, "IMAGE_EDITOR")
            return {"FINISHED"}

        desired = "VIEW_3D" if self.mode == "ONLY_3D" else "IMAGE_EDITOR"
        unwanted = "IMAGE_EDITOR" if desired == "VIEW_3D" else "VIEW_3D"
        keep = next((a for a in screen.areas if a.type == desired and _open_painter_area_registered(a)), None)
        drop = [a for a in screen.areas if a.type == unwanted and _open_painter_area_registered(a)]
        if keep is not None and drop:
            keep_space_ptr = keep.spaces.active.as_pointer() if keep.spaces.active else None
            for unwanted_area in drop:
                region = next((r for r in unwanted_area.regions if r.type == "WINDOW"), None)
                override = {"screen": screen, "area": unwanted_area}
                if window is not None:
                    override["window"] = window
                if region is not None:
                    override["region"] = region
                try:
                    with bpy.context.temp_override(**override):
                        close_res = bpy.ops.screen.area_close('EXEC_DEFAULT')
                    if "FINISHED" not in close_res:
                        _open_painter_switch_area(area, desired)
                        break
                except Exception:
                    _open_painter_switch_area(area, desired)
                    break
            try:
                import importlib
                op_editor = importlib.import_module("bl_ext.user_default.open_painter.ui.editor")
                if window is not None:
                    op_editor.scan(window)
                survivor = next(
                    (a for a in screen.areas if a.type == desired and a.spaces.active and a.spaces.active.as_pointer() == keep_space_ptr),
                    next((a for a in screen.areas if a.type == desired), None),
                )
                if survivor is not None and not op_editor.is_area(survivor):
                    op_editor.set_view(survivor, desired)
                    op_editor.persist(screen)
            except Exception:
                pass
            # The survivor shelf is already configured by the split layout; avoid touching a live space after area_close.
            return {"FINISHED"}
        return _open_painter_switch_area(area, desired)


_OPEN_PAINTER_SYMMETRY_AXIS = "X"


def _toggle_open_painter_symmetry(context, axis=None):
    """Toggle a selected mirror axis and remember it for Painter's L shortcut."""
    global _OPEN_PAINTER_SYMMETRY_AXIS
    tool_settings = getattr(getattr(context, "scene", None), "tool_settings", None)
    image_paint = getattr(tool_settings, "image_paint", None)
    axis = str(axis or _OPEN_PAINTER_SYMMETRY_AXIS).upper()
    if axis not in {"X", "Y", "Z"} or image_paint is None:
        raise ValueError("Open Painter symmetry needs an Image Paint X, Y, or Z axis.")
    prop = f"use_symmetry_{axis.lower()}"
    if not hasattr(image_paint, prop):
        raise ValueError(f"Blender does not expose Image Paint {axis} symmetry.")
    _OPEN_PAINTER_SYMMETRY_AXIS = axis
    enabled = not bool(getattr(image_paint, prop))
    setattr(image_paint, prop, enabled)
    return axis, enabled


def _apply_open_painter_environment_rotation(shading, start_rotation, delta_x):
    """Rotate the Open Painter viewport environment from a horizontal drag."""
    shading.studiolight_rotate_z = (
        float(start_rotation) + float(delta_x) * 0.017453292519943295
    ) % 6.283185307179586


class PAINT_OT_open_painter_camera_control(bpy.types.Operator):
    """Route Painter Alt+mouse camera gestures to Blender's native viewport controls."""

    bl_idname = "paint.open_painter_camera_control"
    bl_label = "Open Painter Camera Control"
    bl_options = {"INTERNAL"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        area = getattr(context, "area", None)
        return (
            getattr(area, "type", None) == "VIEW_3D"
            and _open_painter_area_registered(area)
        )

    def invoke(self, context, event):
        area = context.area
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        override = {"area": area, "screen": context.screen}
        if context.window is not None:
            override["window"] = context.window
        if region is not None:
            override["region"] = region
        try:
            with bpy.context.temp_override(**override):
                if self.action == "CAMERA_ORBIT":
                    return bpy.ops.view3d.rotate("INVOKE_DEFAULT", use_cursor_init=True)
                if self.action == "CAMERA_PAN":
                    return bpy.ops.view3d.move("INVOKE_DEFAULT", use_cursor_init=True)
                if self.action == "CAMERA_ZOOM":
                    return bpy.ops.view3d.zoom(
                        "INVOKE_DEFAULT",
                        mx=event.mouse_x,
                        my=event.mouse_y,
                        use_cursor_init=True,
                    )
        except Exception as exc:
            self.report({"WARNING"}, f"Open Painter camera control failed: {exc}")
            return {"CANCELLED"}
        self.report({"WARNING"}, f"Unknown Open Painter camera action: {self.action}")
        return {"CANCELLED"}


def _painter_camera_snap_rotation(start_rotation, delta_x, delta_y, width, height):
    """Return a camera rotation quantized to 90-degree orbit steps."""
    from mathutils import Quaternion, Vector

    start = start_rotation.copy()
    start.normalize()
    quarter_width = max(1.0, float(width) * 0.25)
    quarter_height = max(1.0, float(height) * 0.25)
    yaw_steps = round(float(delta_x) / quarter_width)
    pitch_steps = round(-float(delta_y) / quarter_height)
    yaw = Quaternion(Vector((0.0, 0.0, 1.0)), yaw_steps * 1.5707963267948966)
    camera_right = start @ Vector((1.0, 0.0, 0.0))
    pitch_axis = yaw @ camera_right
    pitch = Quaternion(pitch_axis.normalized(), pitch_steps * 1.5707963267948966)
    return (pitch @ yaw @ start).normalized()


class PAINT_OT_open_painter_camera_snap(bpy.types.Operator):
    """Snap Open Painter camera orbit in 90-degree increments."""

    bl_idname = "paint.open_painter_camera_snap"
    bl_label = "Snap Open Painter Camera Rotation"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        area = getattr(context, "area", None)
        return (
            getattr(area, "type", None) == "VIEW_3D"
            and _open_painter_area_registered(area)
        )

    def invoke(self, context, event):
        area = context.area
        region = context.region
        view = getattr(getattr(area.spaces, "active", None), "region_3d", None)
        if view is None or region is None:
            return {"CANCELLED"}
        self._view = view
        self._area = area
        self._start_rotation = view.view_rotation.copy()
        self._start_mouse = (event.mouse_x, event.mouse_y)
        self._width = max(1, region.width)
        self._height = max(1, region.height)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            self._view.view_rotation = self._start_rotation
            self._area.tag_redraw()
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            self._view.view_rotation = _painter_camera_snap_rotation(
                self._start_rotation,
                event.mouse_x - self._start_mouse[0],
                event.mouse_y - self._start_mouse[1],
                self._width,
                self._height,
            )
            self._area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"}
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        try:
            self._view.view_rotation = self._start_rotation
            self._area.tag_redraw()
        except Exception:
            pass


class PAINT_OT_open_painter_environment_rotate(bpy.types.Operator):
    """Rotate viewport lighting with Substance Painter's Shift+right-drag gesture."""

    bl_idname = "paint.open_painter_environment_rotate"
    bl_label = "Rotate Open Painter Environment"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        area = getattr(context, "area", None)
        return (
            getattr(area, "type", None) == "VIEW_3D"
            and _open_painter_area_registered(area)
        )

    def invoke(self, context, event):
        shading = getattr(getattr(context.area.spaces, "active", None), "shading", None)
        if shading is None or not hasattr(shading, "studiolight_rotate_z"):
            self.report({"WARNING"}, "The Open Painter viewport has no rotatable environment.")
            return {"CANCELLED"}
        self._shading = shading
        self._start_rotation = float(shading.studiolight_rotate_z)
        self._start_x = event.mouse_x
        self._area = context.area
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            _apply_open_painter_environment_rotation(
                self._shading, self._start_rotation, 0
            )
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            _apply_open_painter_environment_rotation(
                self._shading, self._start_rotation, event.mouse_x - self._start_x
            )
            self._area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "RIGHTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"}
        return {"RUNNING_MODAL"}


class PAINT_OT_open_painter_symmetry_axis(bpy.types.Operator):
    """Toggle the selected mirror axis; Painter L toggles the last chosen axis."""

    bl_idname = "paint.open_painter_symmetry_axis"
    bl_label = "Toggle Open Painter Symmetry"
    bl_options = {"INTERNAL"}

    action: bpy.props.StringProperty(default="TOGGLE_ACTIVE")
    axis: bpy.props.StringProperty(default="")

    @classmethod
    def poll(cls, context):
        return _open_painter_area_registered(getattr(context, "area", None))

    def execute(self, context):
        try:
            axis, enabled = _toggle_open_painter_symmetry(
                context, self.axis if self.action == "TOGGLE_AXIS" else None
            )
        except Exception as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Symmetry {axis}: {'on' if enabled else 'off'}")
        return {"FINISHED"}


def _apply_open_painter_brush_drag(brush, action, start, delta_x, delta_y):
    """Apply Painter's paired horizontal/vertical brush adjustment gesture."""
    if action == "SIZE_HARDNESS":
        size = float(start["size"]) * (2.0 ** (float(delta_x) / 240.0))
        brush.size = max(1, min(5000, round(size)))
        brush.hardness = max(0.0, min(1.0, float(start["hardness"]) - float(delta_y) / 240.0))
    elif action == "FLOW_ROTATION":
        brush.flow = max(0.0, min(1.0, float(start["flow"]) + float(delta_x) / 300.0))
        slot = getattr(brush, "texture_slot", None)
        if slot is not None:
            slot.angle = (float(start["angle"]) - float(delta_y) * 0.017453292519943295) % 6.283185307179586
    else:
        raise ValueError(f"Unknown Painter brush adjustment: {action}")


class PAINT_OT_open_painter_brush_adjust(bpy.types.Operator):
    """Adjust Open Painter brush properties with Substance-style Ctrl-drag gestures."""

    bl_idname = "paint.open_painter_brush_adjust"
    bl_label = "Adjust Open Painter Brush"
    bl_options = {"INTERNAL"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return _open_painter_area_registered(getattr(context, "area", None))

    def invoke(self, context, event):
        paint = getattr(getattr(context.scene, "tool_settings", None), "image_paint", None)
        brush = getattr(paint, "brush", None)
        if brush is None or getattr(brush, "library", None):
            try:
                import importlib
                brush = importlib.import_module(
                    "bl_ext.user_default.open_painter.painting.brush_bridge"
                ).ensure_brush(context)
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter brush unavailable: {exc}")
                return {"CANCELLED"}
        self._brush = brush
        if self.action == "SIZE_HARDNESS":
            self._start_values = {
                "size": float(brush.size),
                "hardness": float(getattr(brush, "hardness", 0.0)),
            }
            self._mouse_button = "RIGHTMOUSE"
        elif self.action == "FLOW_ROTATION":
            slot = getattr(brush, "texture_slot", None)
            self._start_values = {
                "flow": float(getattr(brush, "flow", 1.0)),
                "angle": float(getattr(slot, "angle", 0.0)),
            }
            self._mouse_button = "LEFTMOUSE"
        else:
            return {"CANCELLED"}
        self._start_mouse = (event.mouse_x, event.mouse_y)
        self._adjust_area = context.area
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            _apply_open_painter_brush_drag(self._brush, self.action, self._start_values, 0, 0)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            delta_x = event.mouse_x - self._start_mouse[0]
            delta_y = event.mouse_y - self._start_mouse[1]
            try:
                _apply_open_painter_brush_drag(
                    self._brush, self.action, self._start_values, delta_x, delta_y
                )
                self._adjust_area.tag_redraw()
            except Exception as exc:
                self.report({"WARNING"}, f"Brush adjustment failed: {exc}")
                _apply_open_painter_brush_drag(self._brush, self.action, self._start_values, 0, 0)
                return {"CANCELLED"}
            return {"RUNNING_MODAL"}
        if event.type == self._mouse_button and event.value == "RELEASE":
            return {"FINISHED"}
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        brush = getattr(self, "_brush", None)
        start = getattr(self, "_start_values", None)
        if brush is not None and start is not None:
            try:
                _apply_open_painter_brush_drag(brush, self.action, start, 0, 0)
            except Exception:
                pass


class PAINT_OT_open_painter_stencil_bypass(bpy.types.Operator):
    """Hold N to temporarily ignore the active stencil."""

    bl_idname = "paint.open_painter_stencil_bypass"
    bl_label = "Temporarily Ignore Stencil"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return _open_painter_area_registered(getattr(context, "area", None))

    def invoke(self, context, event):
        paint = getattr(getattr(context.scene, "tool_settings", None), "image_paint", None)
        brush = getattr(paint, "brush", None)
        if brush is None or brush.mask_texture is None:
            self.report({"INFO"}, "Assign a stencil texture before holding N to ignore it.")
            return {"CANCELLED"}
        if not _disable_stencil_temporarily(brush):
            self.report({"WARNING"}, "Could not temporarily disable the active stencil.")
            return {"CANCELLED"}
        self._stencil_brush = brush
        try:
            context.window_manager.modal_handler_add(self)
        except Exception as exc:
            _restore_stencil_temporarily(brush)
            self.report({"WARNING"}, f"Stencil bypass could not start: {exc}")
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "N" and event.value == "RELEASE":
            _restore_stencil_temporarily(getattr(self, "_stencil_brush", None))
            return {"FINISHED"}
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            _restore_stencil_temporarily(getattr(self, "_stencil_brush", None))
            return {"CANCELLED"}
        return {"PASS_THROUGH"}

    def cancel(self, context):
        _restore_stencil_temporarily(getattr(self, "_stencil_brush", None))


class PAINT_OT_open_painter_shortcut(bpy.types.Operator):
    """Substance-style shortcuts routed to Open Painter's native Blender APIs."""

    bl_idname = "paint.open_painter_shortcut"
    bl_label = "Open Painter Shortcut"
    bl_options = {"REGISTER"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return _open_painter_area_registered(getattr(context, "area", None))

    def invoke(self, context, event):
        if self.action == "STENCIL_ROTATE" and event.shift:
            return self._invoke_stencil_snap_rotation(context, event)
        return self.execute(context)

    def _invoke_stencil_snap_rotation(self, context, event):
        area = getattr(context, "area", None)
        scene = getattr(context, "scene", None)
        tool_settings = getattr(scene, "tool_settings", None)
        paint_settings = getattr(tool_settings, "image_paint", None)
        brush = getattr(paint_settings, "brush", None)
        if brush is None or getattr(brush, "library", None):
            try:
                import importlib
                brush_bridge = importlib.import_module(
                    "bl_ext.user_default.open_painter.painting.brush_bridge"
                )
                brush = brush_bridge.ensure_brush(context)
            except Exception as exc:
                self.report({"WARNING"}, f"Stencil brush unavailable: {exc}")
                return {"CANCELLED"}

        if brush is None or getattr(brush, "mask_texture", None) is None:
            self.report({"INFO"}, "Assign or import a Brush Alpha / Stencil texture first.")
            return {"CANCELLED"}

        try:
            brush.mask_texture_slot.mask_map_mode = "STENCIL"
        except Exception:
            pass

        region = getattr(context, "region", None)
        if region is None or region.type != "WINDOW":
            region = next((item for item in getattr(area, "regions", ()) if item.type == "WINDOW"), None)
        if region is None:
            self.report({"WARNING"}, "Stencil rotation requires an Open Painter view region.")
            return {"CANCELLED"}

        self._stencil_brush = brush
        self._initial_rotation = float(brush.mask_mtex.rot)
        self._stencil_center = (
            float(brush.mask_stencil_pos[0]),
            float(brush.mask_stencil_pos[1]),
        )
        self._initial_mouse_angle = atan2(
            float(event.mouse_region_y) - self._stencil_center[1],
            float(event.mouse_region_x) - self._stencil_center[0],
        )
        self._stencil_area = area
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _restore_stencil_rotation(self):
        brush = getattr(self, "_stencil_brush", None)
        if brush is not None:
            brush.mask_mtex.rot = self._initial_rotation
            brush.update_tag()
        area = getattr(self, "_stencil_area", None)
        if area is not None:
            area.tag_redraw()

    def modal(self, context, event):
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            self._restore_stencil_rotation()
            return {"CANCELLED"}

        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"}

        if event.type == "MOUSEMOVE":
            brush = getattr(self, "_stencil_brush", None)
            if brush is None:
                return {"CANCELLED"}
            mouse_angle = atan2(
                float(event.mouse_region_y) - self._stencil_center[1],
                float(event.mouse_region_x) - self._stencil_center[0],
            )
            rotation = self._initial_rotation + mouse_angle - self._initial_mouse_angle
            full_turn = 2.0 * pi
            rotation %= full_turn
            if event.shift:
                quarter_turn = 0.5 * pi
                rotation = (floor(rotation / quarter_turn + 0.5) * quarter_turn) % full_turn
            brush.mask_mtex.rot = rotation
            brush.update_tag()
            area = getattr(self, "_stencil_area", None)
            if area is not None:
                area.tag_redraw()

        return {"RUNNING_MODAL"}

    def cancel(self, context):
        self._restore_stencil_rotation()

    def execute(self, context):
        scene = context.scene
        area = context.area
        if self.action == "FOCUS_VIEW":
            if area.type == "VIEW_3D" and getattr(context, "active_object", None) is None:
                self.report({"WARNING"}, "Select a mesh before framing the 3D view.")
                return {"CANCELLED"}
            if area.type == "IMAGE_EDITOR" and getattr(area.spaces.active, "image", None) is None:
                self.report({"WARNING"}, "Open a texture image before framing the 2D view.")
                return {"CANCELLED"}
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            override = {"area": area}
            if getattr(context, "window", None) is not None:
                override["window"] = context.window
            if getattr(context, "screen", None) is not None:
                override["screen"] = context.screen
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    if area.type == "VIEW_3D":
                        result = bpy.ops.view3d.view_selected(use_all_regions=True)
                    elif area.type == "IMAGE_EDITOR":
                        result = bpy.ops.image.view_all(fit_view=True)
                    else:
                        self.report({"WARNING"}, "Focus is only available in Open Painter 3D and 2D views.")
                        return {"CANCELLED"}
                return result
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter focus failed: {exc}")
                return {"CANCELLED"}

        if self.action == "TOOL_PROJECTION":
            if area.type != "VIEW_3D":
                self.report({"WARNING"}, "Projection painting is available from the Open Painter 3D View.")
                return {"CANCELLED"}
            settings = getattr(getattr(scene, "open_painter", None), "vector_brush", None)
            if settings is None:
                self.report({"WARNING"}, "Open Painter vector brush settings are unavailable.")
                return {"CANCELLED"}
            previous_projection = settings.projection
            try:
                import importlib
                vector_brush = importlib.import_module("bl_ext.user_default.open_painter.ui.vector_brush")
                if vector_brush.OP_OT_vector_brush._active is not None:
                    self.report({"WARNING"}, "Open Painter brush is already active; press Esc before switching tools.")
                    return {"CANCELLED"}
                settings.projection = "PLANAR"
                result = bpy.ops.open_painter.vector_brush("INVOKE_DEFAULT")
                if "RUNNING_MODAL" not in result:
                    settings.projection = previous_projection
                    return {"CANCELLED"}
                self.report({"INFO"}, "Projection brush active — drag on the 3D surface; Esc exits.")
                return result
            except Exception as exc:
                settings.projection = previous_projection
                self.report({"WARNING"}, f"Open Painter projection tool failed: {exc}")
                return {"CANCELLED"}

        if self.action == "INVERT_MASK_VALUE":
            try:
                import importlib
                project = scene.open_painter
                texture_set = importlib.import_module(
                    "bl_ext.user_default.open_painter.core.project_manager"
                ).active_set(context)
                layer = importlib.import_module(
                    "bl_ext.user_default.open_painter.core.layer_stack"
                ).active(texture_set) if texture_set is not None else None
                if (
                    layer is None
                    or not project.paint_mask
                    or not project.paint_mask_id
                    or project.paint_set_id != texture_set.id
                    or project.paint_layer_id != layer.id
                ):
                    self.report({"INFO"}, "Painter X only inverts the actively edited painted mask.")
                    return {"CANCELLED"}
                mask = next((item for item in layer.masks if item.id == project.paint_mask_id), None)
                if (
                    mask is None
                    or mask.source != "PAINT"
                    or mask.image is None
                    or mask.image != project.paint_image
                ):
                    self.report({"INFO"}, "Painter X only inverts the actively edited painted mask.")
                    return {"CANCELLED"}
                project.paint_value = 1.0 - float(project.paint_value)
                self.report({"INFO"}, f"Mask paint value: {project.paint_value:.3f}")
                return {"FINISHED"}
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter mask color inversion failed: {exc}")
                return {"CANCELLED"}

        if self.action in {"TOOL_PAINT", "TOOL_ERASER", "TOOL_FILL", "TOOL_SMEAR", "TOOL_CLONE", "BRUSH_SMALLER", "BRUSH_LARGER"}:
            paint_settings = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
            brush = getattr(paint_settings, "brush", None)
            if brush is None or getattr(brush, "library", None):
                try:
                    import importlib
                    brush_bridge = importlib.import_module(
                        "bl_ext.user_default.open_painter.painting.brush_bridge"
                    )
                    brush = brush_bridge.ensure_brush(context)
                except Exception as exc:
                    self.report({"WARNING"}, f"Open Painter brush unavailable: {exc}")
                    return {"CANCELLED"}
            if self.action in {"BRUSH_SMALLER", "BRUSH_LARGER"}:
                unified = getattr(paint_settings, "unified_paint_settings", None)
                target = unified if unified and getattr(unified, "use_unified_size", False) else brush
                delta = max(1, round(target.size * 0.1))
                if self.action == "BRUSH_SMALLER":
                    target.size = max(1, target.size - delta)
                else:
                    target.size = min(5000, target.size + delta)
                self.report({"INFO"}, f"Brush size: {target.size}")
                return {"FINISHED"}
            image_brush_type, blend = {
                "TOOL_PAINT": ("DRAW", "MIX"),
                "TOOL_ERASER": ("DRAW", "ERASE_ALPHA"),
                "TOOL_FILL": ("FILL", "MIX"),
                "TOOL_SMEAR": ("SMEAR", "MIX"),
                "TOOL_CLONE": ("CLONE", "MIX"),
            }[self.action]
            try:
                brush.image_brush_type = image_brush_type
                if blend is not None:
                    brush.blend = blend
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter tool switch failed: {exc}")
                return {"CANCELLED"}
            self.report({"INFO"}, f"Paint tool: {image_brush_type}")
            return {"FINISHED"}

        if self.action in {"CHANNEL_NEXT", "CHANNEL_PREVIOUS"}:
            try:
                import importlib
                channels = importlib.import_module(
                    "bl_ext.user_default.open_painter.constants"
                ).CHANNELS
                project = scene.open_painter
                step = -1 if self.action == "CHANNEL_PREVIOUS" else 1
                current = project.display_channel
                index = channels.index(current) if current in channels else (-1 if step > 0 else 0)
                project.display_channel = channels[(index + step) % len(channels)]
                self.report({"INFO"}, f"2D channel: {project.display_channel}")
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter channel switch failed: {exc}")
                return {"CANCELLED"}
            return {"FINISHED"}

        if self.action in {"MAP_NEXT", "MAP_PREVIOUS"}:
            try:
                import importlib
                active_set = importlib.import_module(
                    "bl_ext.user_default.open_painter.core.project_manager"
                ).active_set
                texture_set = active_set(context)
                image_area = next(
                    (
                        candidate for candidate in context.screen.areas
                        if candidate.type == "IMAGE_EDITOR"
                        and _open_painter_area_registered(candidate)
                    ),
                    None,
                )
                maps = [
                    item for item in getattr(texture_set, "baked_maps", ())
                    if getattr(item, "image", None) is not None
                ] if texture_set is not None else []
                if not maps or image_area is None:
                    self.report({"WARNING"}, "Bake a mesh map before cycling baked maps.")
                    return {"CANCELLED"}
                current_image = image_area.spaces.active.image
                current = next(
                    (i for i, item in enumerate(maps) if item.image == current_image),
                    -1,
                )
                step = -1 if self.action == "MAP_PREVIOUS" else 1
                index = (current + step) % len(maps)
                region = next((item for item in image_area.regions if item.type == "WINDOW"), None)
                override = {
                    "window": context.window,
                    "screen": context.screen,
                    "area": image_area,
                }
                if region is not None:
                    override["region"] = region
                with bpy.context.temp_override(**override):
                    result = bpy.ops.open_painter.bake_view_map(kind=maps[index].kind)
                if "FINISHED" not in result:
                    return {"CANCELLED"}
                self.report({"INFO"}, f"Mesh map: {maps[index].kind}")
                return {"FINISHED"}
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter mesh-map switch failed: {exc}")
                return {"CANCELLED"}

        if self.action in {"MATERIAL", "PAINTING", "BAKE", "EXPORT"}:
            if self.action == "MATERIAL":
                scene.open_painter.display_channel = "BASE_COLOR"
                task = "PAINTER"
            else:
                task = {
                    "PAINTING": "PAINTER",
                    "BAKE": "BAKE",
                    "EXPORT": "EXPORT",
                }[self.action]
            try:
                result = bpy.ops.open_painter.show_task(task=task)
                return result
            except Exception as exc:
                self.report({"WARNING"}, f"Open Painter task switch failed: {exc}")
                return {"CANCELLED"}

        if self.action == "TOOL_EYEDROPPER":
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            override = {"area": area, "screen": context.screen}
            if getattr(context, "window", None) is not None:
                override["window"] = context.window
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    if bpy.ops.paint.sample_color.poll():
                        return bpy.ops.paint.sample_color("INVOKE_DEFAULT")
            except Exception as exc:
                self.report({"WARNING"}, f"Eyedropper unavailable: {exc}")
                return {"CANCELLED"}
            self.report({"INFO"}, "Start painting a paint layer or painted mask (1) before sampling with 7.")
            return {"CANCELLED"}

        if self.action in {"STENCIL_PAN", "STENCIL_ROTATE", "STENCIL_SCALE"}:
            paint_settings = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
            brush = getattr(paint_settings, "brush", None)
            if brush is None or getattr(brush, "library", None):
                try:
                    import importlib
                    brush_bridge = importlib.import_module(
                        "bl_ext.user_default.open_painter.painting.brush_bridge"
                    )
                    brush = brush_bridge.ensure_brush(context)
                except Exception as exc:
                    self.report({"WARNING"}, f"Stencil brush unavailable: {exc}")
                    return {"CANCELLED"}
            if getattr(brush, "mask_texture", None) is None:
                self.report({"INFO"}, "Assign or import a Brush Alpha / Stencil texture first.")
                return {"CANCELLED"}
            try:
                brush.mask_texture_slot.mask_map_mode = "STENCIL"
            except Exception:
                pass
            stencil_mode = {
                "STENCIL_PAN": "TRANSLATION",
                "STENCIL_ROTATE": "ROTATION",
                "STENCIL_SCALE": "SCALE",
            }[self.action]
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            override = {"area": area, "screen": context.screen}
            if getattr(context, "window", None) is not None:
                override["window"] = context.window
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    if bpy.ops.brush.stencil_control.poll():
                        return bpy.ops.brush.stencil_control("INVOKE_DEFAULT", mode=stencil_mode, texmode="SECONDARY")
            except Exception as exc:
                self.report({"WARNING"}, f"Stencil transform failed: {exc}")
                return {"CANCELLED"}
            self.report({"INFO"}, "Enter Texture Paint / Image Paint mode to transform Stencil.")
            return {"CANCELLED"}

        if self.action in {"SPLIT_3D_2D", "VIEW_TOGGLE"}:
            return bpy.ops.paint.open_painter_view_layout(mode="SPLIT_3D_2D")
        if self.action in {"ONLY_3D", "VIEW_3D"}:
            return bpy.ops.paint.open_painter_view_layout(mode="ONLY_3D")
        if self.action in {"ONLY_2D", "VIEW_2D"}:
            return bpy.ops.paint.open_painter_view_layout(mode="ONLY_2D")
        if self.action == "SWAP_VIEWS":
            screen_areas = [
                item for item in context.screen.areas
                if _open_painter_area_registered(item)
                and item.type in {"VIEW_3D", "IMAGE_EDITOR"}
            ]
            if len(screen_areas) < 2:
                target = "IMAGE_EDITOR" if area.type == "VIEW_3D" else "VIEW_3D"
                return _open_painter_switch_area(area, target)
            original = [(item, item.type) for item in screen_areas]
            result = {"FINISHED"}
            for item, old_type in original:
                swapped = "IMAGE_EDITOR" if old_type == "VIEW_3D" else "VIEW_3D"
                result = _open_painter_switch_area(item, swapped)
                if "FINISHED" not in result:
                    return result
            return result

        return {"CANCELLED"}


def _schedule_open_painter_dual_view(hide_asset_shelf=False):
    """Build the dual view and mount Open Painter serially in one timer."""
    if bpy.app.background:
        return

    attempts = {"count": 0}

    def _mount():
        attempts["count"] += 1
        wm = bpy.context.window_manager
        if wm is None or not wm.windows:
            return 0.15 if attempts["count"] < 24 else None
        window = next(
            (item for item in wm.windows
             if item.workspace and item.workspace.name == "Substance Painter"),
            None,
        )
        if window is None:
            return 0.15 if attempts["count"] < 24 else None
        screen = window.screen
        if screen is None:
            return 0.15 if attempts["count"] < 24 else None

        if not _substance_layout_complete(window):
            try:
                _build_substance_6pane_layout(window)
            except Exception as exc:
                print("OPEN_PAINTER_LAYOUT_BUILD_ERR:", repr(exc))
            if not _substance_layout_complete(window):
                return 0.15 if attempts["count"] < 24 else None

        view = max(
            (area for area in screen.areas if area.type == "VIEW_3D"),
            key=lambda area: area.width * area.height,
            default=None,
        )
        image = next((area for area in screen.areas if area.type == "IMAGE_EDITOR"), None)
        if view is None or image is None:
            return 0.15 if attempts["count"] < 24 else None

        try:
            region = next((item for item in view.regions if item.type == "WINDOW"), None)
            override = {"window": window, "screen": screen, "area": view}
            if region is not None:
                override["region"] = region
            with bpy.context.temp_override(**override):
                if not _open_painter_area_registered(view):
                    result = bpy.ops.open_painter.workspace()
                    if "FINISHED" not in result:
                        raise RuntimeError(f"Open Painter 3D mount returned {result}")

            screen = window.screen
            image = next((area for area in screen.areas if area.type == "IMAGE_EDITOR"), None)
            if image is None:
                return 0.15 if attempts["count"] < 24 else None
            region = next((item for item in image.regions if item.type == "WINDOW"), None)
            override = {"window": window, "screen": screen, "area": image}
            if region is not None:
                override["region"] = region
            with bpy.context.temp_override(**override):
                result = bpy.ops.open_painter.native_view(view="IMAGE_EDITOR")
                if "FINISHED" not in result:
                    raise RuntimeError(f"Open Painter 2D mount returned {result}")
                # Painter opens with the active texture map visible. The Image Editor
                # cannot show the live shader graph directly, so materialize its first
                # composite snapshot as soon as the native 2D editor is mounted.
                snapshot_error = None
                if not window.scene.open_painter.paint_image:
                    try:
                        import importlib
                        project_manager = importlib.import_module(
                            "bl_ext.user_default.open_painter.core.project_manager"
                        )
                        if project_manager.active_set(bpy.context) is None:
                            snapshot_error = "Select an assigned texture set to display its 2D map."
                        else:
                            snapshot_result = bpy.ops.open_painter.native_snapshot()
                            if "FINISHED" not in snapshot_result:
                                snapshot_error = f"Initial 2D map snapshot returned {snapshot_result}."
                    except Exception as snapshot_exc:
                        snapshot_error = str(snapshot_exc)
                if snapshot_error:
                    screen["atlas_open_painter_2d_snapshot_error"] = snapshot_error
                else:
                    screen.pop("atlas_open_painter_2d_snapshot_error", None)
            screen["atlas_open_painter_dual_view"] = True
            screen.pop("atlas_open_painter_dual_view_error", None)
            if hide_asset_shelf:
                _schedule_substance_asset_shelf_hide(window=window, retries=6)
            return None
        except Exception as exc:
            try:
                screen["atlas_open_painter_dual_view_error"] = str(exc)
            except Exception:
                pass
            return 0.15 if attempts["count"] < 4 else None

    bpy.app.timers.register(_mount, first_interval=0.25)


class PAINT_OT_launch_open_painter_52(bpy.types.Operator):
    """Open the native Open Painter editor in Blender 5.2+ or launch the isolated candidate."""

    bl_idname = "paint.launch_open_painter_52"
    bl_label = "Open Painter 실행"
    bl_description = "Blender 안에서 Open Painter의 네이티브 PBR 페인팅 편집기를 엽니다"

    def execute(self, context):
        if bpy.app.version >= (5, 2, 0):
            try:
                if not _open_painter_runtime_ready():
                    addon_utils.enable("bl_ext.user_default.open_painter", default_set=True, persistent=True)
                if not _open_painter_runtime_ready():
                    raise RuntimeError("Open Painter did not register its texture and layer operators.")
                _subscribe_open_painter_channel_refresh()
                _setup_substance_workspace(context)
                if context.window is None or context.window.workspace.name != "Substance Painter":
                    raise RuntimeError("Painter 전용 작업공간을 만들지 못했습니다.")
                _schedule_open_painter_dual_view()
                self.report({"INFO"}, "3D 모델과 2D 텍스처를 함께 보는 섭페 작업공간을 엽니다.")
                return {"FINISHED"}
            except Exception as exc:
                self.report({"ERROR"}, f"Open Painter를 열 수 없습니다: {exc}")
                return {"CANCELLED"}

        exe = BLENDER52_OPEN_PAINTER_EXE
        if not os.path.isfile(exe):
            self.report({"ERROR"}, f"Blender 5.2.5 실행 파일을 찾을 수 없습니다: {exe}")
            return {"CANCELLED"}

        blend_path = getattr(bpy.data, "filepath", "") or ""
        if not blend_path or not os.path.isfile(blend_path):
            self.report({"ERROR"}, "먼저 .blend 파일을 저장해야 Blender 5.2.5로 가져갈 수 있습니다.")
            return {"CANCELLED"}
        cmd = [exe, blend_path]
        startup_code = """import addon_utils, bpy
def _atlas_open_painter_registered():
    if not hasattr(bpy.types.Scene, "open_painter"):
        return False
    try:
        for operator in ("texture_set", "layer", "native_asset", "native_view"):
            getattr(bpy.ops.open_painter, operator).get_rna_type()
        return True
    except (AttributeError, RuntimeError):
        return False
if not _atlas_open_painter_registered():
    addon_utils.enable("bl_ext.user_default.open_painter", default_set=True, persistent=True)
try:
    bpy.ops.paint.launch_open_painter_52.get_rna_type()
except (AttributeError, RuntimeError):
    addon_utils.enable("substance_painter_mode", default_set=True, persistent=True)
def _atlas_open_painter_startup():
    wm = bpy.context.window_manager
    if wm is None or not wm.windows:
        return 0.5
    for window in wm.windows:
        screen = window.screen
        area = next((candidate for candidate in screen.areas if candidate.type == "VIEW_3D"), None)
        if area is None:
            continue
        region = next((candidate for candidate in area.regions if candidate.type == "WINDOW"), None)
        override = {"window": window, "screen": screen, "area": area}
        if region is not None:
            override["region"] = region
        with bpy.context.temp_override(**override):
            bpy.ops.paint.launch_open_painter_52()
        return None
    return 0.5
bpy.app.timers.register(_atlas_open_painter_startup, first_interval=2.0)
"""
        cmd.extend(["--python-expr", startup_code])
        try:
            subprocess.Popen(cmd)
            self.report({"INFO"}, "격리된 Blender 5.2.5와 Open Painter를 실행합니다.")
        except Exception as exc:
            self.report({"ERROR"}, f"실행 실패: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}
def _zeeks_auto_uv_unwrap_available():
    try:
        bpy.ops.uv_fixer.auto_seams_unwrap.get_rna_type()
        return True
    except Exception:
        return False


class PAINT_OT_substance_auto_uv_unwrap(bpy.types.Operator):
    """Automatically unwrap the selected mesh with Zeeks Auto UV or Blender Smart UV Project."""
    bl_idname = "paint.substance_auto_uv_unwrap"
    bl_label = "Auto Unwrap UVs"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
        )

    def execute(self, context):
        view_layer = context.view_layer
        previous_active = view_layer.objects.active
        previous_selected = tuple(context.selected_objects)
        previous_mode = getattr(previous_active, "mode", "OBJECT")
        targets = [obj for obj in previous_selected if obj.type == "MESH"]
        active = context.active_object
        if active is not None and active.type == "MESH" and active not in targets:
            targets.insert(0, active)
        if not targets:
            self.report({"WARNING"}, "Select a mesh to unwrap.")
            return {"CANCELLED"}

        result = {"CANCELLED"}
        try:
            if previous_mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for obj in targets:
                if not obj.select_get():
                    obj.select_set(True)
            view_layer.objects.active = active if active in targets else targets[0]

            if _zeeks_auto_uv_unwrap_available():
                result = bpy.ops.uv_fixer.auto_seams_unwrap("EXEC_DEFAULT")
                if "FINISHED" in result:
                    self.report({"INFO"}, "Zeeks Auto UV Unwrap completed.")
                return result

            for obj in tuple(context.selected_objects):
                if obj.type != "MESH":
                    obj.select_set(False)
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project()
            bpy.ops.object.mode_set(mode="OBJECT")
            result = {"FINISHED"}
            self.report(
                {"INFO"},
                "Blender Smart UV Project completed. Enable Zeeks Auto UV for automatic seam detection.",
            )
            return result
        except Exception as exc:
            self.report({"ERROR"}, f"UV unwrap failed: {exc}")
            return {"CANCELLED"}
        finally:
            try:
                active_now = view_layer.objects.active
                if active_now is not None and getattr(active_now, "mode", "OBJECT") != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                for obj in view_layer.objects:
                    if obj.select_get():
                        obj.select_set(False)
                for obj in previous_selected:
                    if obj.name in bpy.data.objects:
                        obj.select_set(True)
                if previous_active is not None and previous_active.name in bpy.data.objects:
                    view_layer.objects.active = previous_active
                    if previous_mode != "OBJECT":
                        bpy.ops.object.mode_set(mode=previous_mode)
            except Exception:
                pass


class VIEW3D_PT_substance_painter_mode(bpy.types.Panel):
    bl_label = "Substance Mode (All-in-One)"
    bl_idname = "VIEW3D_PT_substance_painter_mode"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        is_on = getattr(scene, "substance_painter_mode", False)

        r0 = layout.row()
        r0.scale_y = 1.4
        r0.operator(
            PAINT_OT_enter_substance_mode.bl_idname,
            text="🎨 섭페 모드 종료" if is_on else "🎨 섭페 모드 시작 (현재 창)",
            icon="BRUSH_DATA",
            depress=is_on,
        )
        if bpy.app.version < (5, 2, 0) and not is_on:
            launcher = layout.row()
            launcher.operator(
                PAINT_OT_launch_open_painter_52.bl_idname,
                text="고급: Blender 5.2.5에서 Open Painter 별도 실행",
                icon="WINDOW",
            )

        box = layout.box()
        box.label(text="레이어 · 마스킹 (Alt+L / Alt+BS)", icon="RENDERLAYERS")
        r1 = box.row(align=True)
        if hasattr(bpy.ops.paint, "open_atlas_ucupaint_layer_stack"):
            r1.operator(PAINT_OT_open_ucupaint_layer_stack.bl_idname, text="Ucupaint Layers", icon="RENDERLAYERS")
        elif hasattr(bpy.ops.paint, "open_painter_layers_window"):
            r1.operator("paint.open_painter_layers_window", text="레이어 창", icon="RENDERLAYERS")
        if hasattr(bpy.ops.paint, "fill_selected_faces_mask"):
            r1.operator("paint.fill_selected_faces_mask", text="면 채우기", icon="FACESEL")

        if is_on:
            image_paint = scene.tool_settings.image_paint
            brush = getattr(image_paint, "brush", None)
            if brush is not None:
                brush_box = layout.box()
                brush_box.label(text="Brush", icon="BRUSH_DATA")
                size_flow = brush_box.row(align=True)
                size_flow.prop(brush, "size", text="Size")
                size_flow.prop(brush, "strength", text="Opacity")
                flow_spacing = brush_box.row(align=True)
                flow_spacing.prop(brush, "flow", text="Flow")
                flow_spacing.prop(brush, "spacing", text="Spacing")
                jitter_row = brush_box.row(align=True)
                jitter_row.prop(brush, "jitter", text="Jitter")
                jitter_row.prop(brush, "jitter_unit", text="Unit")
                pressure_row = brush_box.row(align=True)
                pressure_row.prop(brush, "use_pressure_size", text="Pressure Size")
                pressure_row.prop(brush, "use_pressure_strength", text="Pressure Opacity")
                pressure_flow = brush_box.row(align=True)
                pressure_flow.prop(brush, "use_flow_pressure", text="Pressure Flow")
                pressure_flow.prop(brush, "use_pressure_spacing", text="Pressure Spacing")
                pressure_jitter = brush_box.row(align=True)
                pressure_jitter.prop(brush, "use_pressure_jitter", text="Pressure Jitter")

                alpha_box = brush_box.box()
                alpha_box.label(text="Alpha / Stencil", icon="TEXTURE")
                alpha_box.prop(brush, "texture", text="Brush Alpha")
                alpha_box.prop(brush.texture_slot, "map_mode", text="Alignment")
                alpha_box.prop(brush.texture_slot, "angle", text="Angle")
                rotation_row = alpha_box.row(align=True)
                rotation_row.prop(brush.texture_slot, "use_rake", text="Follow Stroke")
                rotation_row.prop(brush.texture_slot, "use_random", text="Random Rotation")
                if brush.texture_slot.use_random:
                    alpha_box.prop(brush.texture_slot, "random_angle", text="Random Angle")
                alpha_box.prop(brush, "mask_texture", text="Brush Mask")
                alpha_box.prop(brush.mask_texture_slot, "map_mode", text="Mask Alignment")

                stencil_box = brush_box.box()
                stencil_box.label(text="Stencil", icon="IMAGE_DATA")
                stencil_box.prop(image_paint, "stencil_image", text="Stencil Image")
                stencil_options = stencil_box.row(align=True)
                stencil_options.prop(image_paint, "use_stencil_layer", text="Use Stencil Layer")
                stencil_options.prop(image_paint, "invert_stencil", text="Invert")

        if is_on:
            uv_box = layout.box()
            uv_box.label(text="UV Mapping", icon="UV_FACESEL")
            uv_box.label(
                text=(
                    "Zeeks Auto UV Unwrap"
                    if _zeeks_auto_uv_unwrap_available()
                    else "Blender Smart UV Project fallback"
                ),
                icon="CHECKMARK" if _zeeks_auto_uv_unwrap_available() else "INFO",
            )
            uv_box.operator(
                PAINT_OT_substance_auto_uv_unwrap.bl_idname,
                text="Auto Unwrap UVs",
                icon="MOD_UVPROJECT",
            )

        box2 = layout.box()
        box2.label(text="Smart Layer UV Mask · 선택 면", icon="UV_FACESEL")
        box2.operator(
            PAINT_OT_open_painter_mask_from_faces.bl_idname,
            text="Open Painter 레이어 마스크로 면 지정",
            icon="FACESEL",
        )
        box2.label(text="Edit Mode에서 면을 선택한 뒤 실행", icon="INFO")
        col_m = box2.column(align=True)
        m1 = col_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="Black Mask (선택 면만 열기)", icon="MOD_MASK")
        m1.action = "REPLACE_WHITE"
        r_m = col_m.row(align=True)
        m2 = r_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="+ 면 추가")
        m2.action = "ADD_WHITE"
        m3 = r_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="- 면 빼기")
        m3.action = "SUB_BLACK"

        box3 = layout.box()
        box3.label(text="스마트 마스크 · 제너레이터", icon="MOD_MASK")
        col = box3.column(align=True)
        op1 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="Edge Wear (엣지 마모)", icon="EDGESEL")
        op1.mask_type = "EDGE_WEAR"
        op2 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="AO / Crevice Dirt (틈새 먼지)", icon="SHADING_RENDERED")
        op2.mask_type = "AO_DIRT"
        op3 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="Rust / Grunge (녹/얼룩)", icon="TEXTURE")
        op3.mask_type = "RUST_GRUNGE"

        box4 = layout.box()
        box4.label(text="PBR 채널 프리뷰", icon="NODE_MATERIAL")
        box4.prop(scene, "substance_view_mode", text="3D View")
        box4.label(text=scene.substance_view_status, icon="INFO")
        if hasattr(scene, "auto_uv_channel_mode"):
            box4.prop(scene, "auto_uv_channel_mode", text="UV Image")

        box5 = layout.box()
        box5.label(text="Mesh Maps 베이킹 (섭페 스타일)", icon="RENDER_STILL")
        r_b = box5.row()
        r_b.scale_y = 1.25
        r_b.operator("paint.substance_bake_window", text="🔥 Bake Mesh Maps 창 열기", icon="RENDER_STILL")


class PAINT_OT_select_substance_texture_set(bpy.types.Operator):
    """Select a material slot as the active Substance-style texture set."""

    bl_idname = "paint.select_substance_texture_set"
    bl_label = "Select Texture Set"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(name="Material Slot Index", min=0)

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
        )

    def execute(self, context):
        obj = context.active_object
        if self.index >= len(obj.material_slots):
            self.report({"WARNING"}, "Texture set slot no longer exists")
            return {"CANCELLED"}
        obj.active_material_index = self.index
        material = obj.active_material
        if material is not None:
            _ensure_ucupaint_on_material(material)
            if obj.mode == "TEXTURE_PAINT":
                _sync_ucupaint_texture_paint_target(context)
        scene = getattr(context, "scene", None)
        if scene is not None and getattr(scene, "substance_2d_channel", "ACTIVE") != "ACTIVE":
            _update_substance_2d_channel(scene, context)
        for area in getattr(context.screen, "areas", ()) if context.screen else ():
            area.tag_redraw()
        return {"FINISHED"}


def _substance_material_resolution(material):
    """Find the first usable image size in a material, including nested Ucupaint trees."""
    root_tree = getattr(material, "node_tree", None)
    if root_tree is None:
        return "—"
    pending = [root_tree]
    seen = set()
    while pending:
        tree = pending.pop()
        try:
            tree_id = tree.as_pointer()
        except Exception:
            tree_id = id(tree)
        if tree_id in seen:
            continue
        seen.add(tree_id)
        try:
            nodes = tree.nodes
        except Exception:
            continue
        for node in nodes:
            image = getattr(node, "image", None)
            if image is not None:
                try:
                    width, height = image.size[:]
                    if width > 0 and height > 0:
                        return f"{width}×{height}"
                except Exception:
                    pass
            child_tree = getattr(node, "node_tree", None)
            if child_tree is not None:
                pending.append(child_tree)
    return "—"


class VIEW3D_PT_substance_texture_sets(bpy.types.Panel):
    bl_label = "Texture Set List"
    bl_idname = "VIEW3D_PT_substance_texture_sets"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
        )

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        slots = getattr(obj, "material_slots", ())
        if not slots:
            layout.label(text="Assign a material to create a texture set.", icon="INFO")
            return
        for index, slot in enumerate(slots):
            row = layout.row(align=True)
            material = slot.material
            if material is None:
                row.label(text=f"Slot {index + 1}: No material", icon="MATERIAL")
                continue
            select = row.operator(
                PAINT_OT_select_substance_texture_set.bl_idname,
                text=material.name,
                icon="MATERIAL",
                depress=(index == obj.active_material_index),
            )
            select.index = index
            row.label(text=_substance_material_resolution(material))


class VIEW3D_PT_substance_layers_and_masks(bpy.types.Panel):
    bl_label = "Layers & Masks"
    bl_idname = "VIEW3D_PT_substance_layers_and_masks"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and obj is not None
            and obj.type == "MESH"
            and obj.active_material is not None
        )

    def draw(self, context):
        layout = self.layout
        yp_panel = getattr(bpy.types, "VIEW3D_PT_YPaint_main_ui", None)
        if yp_panel is not None:
            try:
                yp_panel.draw(self, context)
                return
            except Exception as exc:
                layout.label(text=f"Ucupaint panel error: {exc}", icon="ERROR")
        else:
            layout.label(text="Enable Ucupaint to use editable layers and masks.", icon="INFO")
        if hasattr(bpy.ops.wm, "y_quick_ypaint_node_setup"):
            layout.operator("wm.y_quick_ypaint_node_setup", text="Set Up Ucupaint", icon="ADD")
        elif hasattr(bpy.ops.paint, "open_atlas_ucupaint_layer_stack"):
            layout.operator(PAINT_OT_open_ucupaint_layer_stack.bl_idname, text="Open Layers", icon="RENDERLAYERS")


def _open_painter_bake_settings(context):
    """Return the active Open Painter bake settings in its native editor."""
    if not _open_painter_area_registered(getattr(context, "area", None)):
        return None
    try:
        from bl_ext.user_default.open_painter.core.project_manager import active_set
        texture_set = active_set(context)
        return getattr(texture_set, "bake", None) if texture_set is not None else None
    except Exception:
        return None


def _update_substance_bake_diffusion(self, context):
    settings = _open_painter_bake_settings(context)
    if settings is None:
        return
    if self.apply_diffusion:
        settings.margin = max(0, int(self.dilation))
    else:
        current_margin = max(0, int(settings.margin))
        if current_margin:
            self.dilation = current_margin
        settings.margin = 0


def _update_substance_bake_dilation(self, context):
    if not self.apply_diffusion:
        return
    settings = _open_painter_bake_settings(context)
    if settings is not None:
        settings.margin = max(0, int(self.dilation))


class SubstanceBakeSettings(bpy.types.PropertyGroup):
    bake_normal: BoolProperty(name="Normal", default=True)
    bake_ws_normal: BoolProperty(name="World Space Normal", default=False)
    bake_bent_normal: BoolProperty(name="Bent Normal", default=False)
    bent_sample_count: bpy.props.IntProperty(name="Bent Samples", default=16, min=8, max=32)
    bent_step_count: bpy.props.IntProperty(name="Bent Steps", default=8, min=2, max=16)
    bent_radius_world: bpy.props.FloatProperty(name="Bent Radius", default=0.35, min=0.001, max=5.0)
    bake_id: BoolProperty(name="ID", default=False)
    id_map_source: EnumProperty(
        name="ID Source",
        items=[
            ("MATERIAL_SLOTS", "Material Slots", "Give each material slot a distinct baked color"),
            ("OBJECT_RANDOM", "Object Random", "Use Blender Object Info random colors"),
        ],
        default="MATERIAL_SLOTS",
    )
    id_map_seed: bpy.props.IntProperty(name="ID Palette Seed", default=1, min=0, max=1000000)
    bake_ao: BoolProperty(name="Ambient Occlusion", default=True)
    bake_curvature: BoolProperty(name="Curvature", default=True)
    bake_position: BoolProperty(name="Position", default=False)
    bake_thickness: BoolProperty(name="Thickness", default=False)
    bake_height: BoolProperty(name="Height", default=False)
    height_source: EnumProperty(
        name="Height Source",
        items=[
            ("HIGH_POLY", "High-Poly Geometric Raycast", "Cast 3D BVH rays against high-poly geometry"),
            ("MATERIAL_BUMP", "Material Bump", "Bake the material's Bump node height input"),
            ("MULTIRES", "Multires Displacement", "Bake displacement between Multires levels as grayscale height"),
        ],
        default="MATERIAL_BUMP",
    )
    bake_opacity: BoolProperty(name="Opacity (material alpha)", default=False)

    output_size: EnumProperty(
        name="Output Size",
        items=[("512", "512", ""), ("1024", "1024", ""), ("2048", "2048", ""), ("4096", "4096", "")],
        default="1024",
    )
    samples: bpy.props.IntProperty(name="Samples", default=8, min=1, max=64)
    dilation: bpy.props.IntProperty(name="Dilation Width", default=4, min=0, max=32, update=_update_substance_bake_dilation)
    apply_diffusion: BoolProperty(name="Apply Diffusion", default=True, update=_update_substance_bake_diffusion)
    dilation_mode: EnumProperty(
        name="Dilation Mode",
        items=[("EXTEND", "Diffusion (Extend)", "Extend edge pixels into the padding area"),
               ("ADJACENT_FACES", "Adjacent Faces", "Fill padding from neighboring faces")],
        default="EXTEND",
    )
    high_poly_obj: bpy.props.PointerProperty(name="High Poly Mesh", type=bpy.types.Object)
    use_cage: BoolProperty(name="Use Cage", default=False)
    cage_object: bpy.props.PointerProperty(name="Cage Object", type=bpy.types.Object)
    ray_distance: bpy.props.FloatProperty(name="Max Ray Distance", default=0.1, min=0.001, max=5.0)
    live_preview: BoolProperty(name="구워지는 즉시 뷰포트 반영", default=True)
    progress_text: bpy.props.StringProperty(name="Status", default="대기 중")
    bake_log: bpy.props.StringProperty(name="Baking Log", default="No bake records yet")
    is_baking: BoolProperty(name="Is Baking", default=False)


class VIEW3D_PT_substance_bake_diffusion(bpy.types.Panel):
    """Bridge the diffusion toggle to Open Painter’s native per-texture-set margin."""
    bl_idname = "VIEW3D_PT_substance_bake_diffusion"
    bl_label = "Atlas Diffusion"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Bake"
    bl_order = 3

    @classmethod
    def poll(cls, context):
        if not _open_painter_area_registered(getattr(context, "area", None)):
            return False
        try:
            from bl_ext.user_default.open_painter.ui.bake_view import is_bake_view
            from bl_ext.user_default.open_painter.core.project_manager import active_set
            return is_bake_view(context) and active_set(context) is not None
        except Exception:
            return False

    def draw(self, context):
        cfg = context.scene.substance_bake_settings
        self.layout.prop(cfg, "dilation", text="Dilation Width")
        self.layout.prop(cfg, "apply_diffusion", text="Apply Diffusion")
        if not cfg.apply_diffusion:
            self.layout.label(text="Open Painter bake margin is disabled", icon="INFO")


def _bake_material_slot_id_map(context, obj, img, cfg):
    """Bake a material-slot ID image using a temporary mesh/material copy."""
    scene = context.scene
    view_layer = context.view_layer
    original_mesh = obj.data
    temporary_mesh = None
    temporary_materials = []
    previous_active = view_layer.objects.active
    previous_selected = tuple(context.selected_objects)
    previous_mode = previous_active.mode if previous_active is not None else "OBJECT"
    previous_engine = scene.render.engine
    previous_samples = scene.cycles.samples if hasattr(scene, "cycles") else 16
    previous_margin = scene.render.bake.margin
    previous_margin_type = scene.render.bake.margin_type
    previous_selected_to_active = scene.render.bake.use_selected_to_active
    previous_cage_extrusion = scene.render.bake.cage_extrusion
    previous_max_ray_distance = scene.render.bake.max_ray_distance
    previous_use_cage = scene.render.bake.use_cage
    previous_cage_object = scene.render.bake.cage_object
    try:
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        # Isolate temporary nodes/materials from the user's mesh and materials.
        temporary_mesh = original_mesh.copy()
        obj.data = temporary_mesh
        slot_count = max(1, len(temporary_mesh.materials))
        if not temporary_mesh.materials:
            placeholder = bpy.data.materials.new(
                name=f".Atlas_IDSlot_{obj.name}_placeholder"
            )
            temporary_materials.append(placeholder)
            temporary_mesh.materials.append(placeholder)

        attribute_name = "Atlas_Material_Slot_ID"
        existing = temporary_mesh.color_attributes.get(attribute_name)
        if existing is not None:
            temporary_mesh.color_attributes.remove(existing)
        id_attribute = temporary_mesh.color_attributes.new(
            name=attribute_name, type="FLOAT_COLOR", domain="CORNER"
        )

        # Adapted from Ravage Lite v2.4.1's material-slot ID palette logic;
        # this portion remains GPL-3.0. See docs/THIRD_PARTY_NOTICES.md.
        # Palette spacing adapts Ravage Lite's material-slot ID workflow.
        # A local seed makes colors repeatable while letting the user vary the palette.
        seed_hue = Random(int(cfg.id_map_seed)).random()
        slot_colors = []
        for slot_index in range(slot_count):
            hue = ((seed_hue + slot_index) * (pi * 0.77)) % 1.0
            saturation = 0.90 + (slot_index % 10) / 50.0
            value = 0.55 + (slot_index % 10) / 20.0
            rgb = hsv_to_rgb(hue, min(saturation, 1.0), min(value, 1.0))
            slot_colors.append((*rgb, 1.0))
        for polygon in temporary_mesh.polygons:
            slot_index = min(max(int(polygon.material_index), 0), slot_count - 1)
            color = slot_colors[slot_index]
            for loop_index in polygon.loop_indices:
                id_attribute.data[loop_index].color = color

        for slot_index in range(slot_count):
            material = bpy.data.materials.new(
                name=f".Atlas_IDSlot_{obj.name}_{slot_index + 1}"
            )
            material.use_nodes = True
            temporary_materials.append(material)
            temporary_mesh.materials[slot_index] = material
            node_tree = material.node_tree
            node_tree.nodes.clear()
            output = node_tree.nodes.new("ShaderNodeOutputMaterial")
            emission = node_tree.nodes.new("ShaderNodeEmission")
            attribute = node_tree.nodes.new("ShaderNodeAttribute")
            attribute.attribute_name = attribute_name
            image_node = node_tree.nodes.new("ShaderNodeTexImage")
            image_node.image = img
            for node in node_tree.nodes:
                node.select = False
            image_node.select = True
            node_tree.nodes.active = image_node
            node_tree.links.new(attribute.outputs["Color"], emission.inputs["Color"])
            node_tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])

        scene.render.engine = "CYCLES"
        if hasattr(scene, "cycles"):
            scene.cycles.samples = max(1, int(cfg.samples))
            try:
                scene.cycles.use_denoising = False
            except Exception:
                pass
        scene.render.bake.margin = int(cfg.dilation) if cfg.apply_diffusion else 0
        scene.render.bake.margin_type = cfg.dilation_mode
        # ID maps describe low-poly slot assignments, so projection/cage settings
        # are not applied to this map.
        scene.render.bake.use_selected_to_active = False
        scene.render.bake.use_cage = False
        scene.render.bake.cage_object = None

        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        view_layer.objects.active = obj
        bpy.ops.object.bake(type="EMIT")
        img.pack()
    finally:
        try:
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        if obj.name in bpy.data.objects and temporary_mesh is not None:
            obj.data = original_mesh
        for material in temporary_materials:
            if material.name in bpy.data.materials:
                bpy.data.materials.remove(material, do_unlink=True)
        if temporary_mesh is not None and temporary_mesh.name in bpy.data.meshes:
            bpy.data.meshes.remove(temporary_mesh)
        scene.render.engine = previous_engine
        if hasattr(scene, "cycles"):
            scene.cycles.samples = previous_samples
        scene.render.bake.margin = previous_margin
        scene.render.bake.margin_type = previous_margin_type
        scene.render.bake.use_selected_to_active = previous_selected_to_active
        scene.render.bake.cage_extrusion = previous_cage_extrusion
        scene.render.bake.max_ray_distance = previous_max_ray_distance
        scene.render.bake.use_cage = previous_use_cage
        scene.render.bake.cage_object = previous_cage_object
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for selected in previous_selected:
                if selected.name in bpy.data.objects:
                    selected.select_set(True)
            if previous_active is not None and previous_active.name in bpy.data.objects:
                view_layer.objects.active = previous_active
                if previous_mode != "OBJECT":
                    bpy.ops.object.mode_set(mode=previous_mode)
        except Exception as restore_error:
            print("SUBSTANCE_ID_CONTEXT_RESTORE_ERR:", restore_error)

    if cfg.live_preview and context.screen:
        for area in context.screen.areas:
            if area.type == "IMAGE_EDITOR":
                for space in area.spaces:
                    if space.type == "IMAGE_EDITOR":
                        space.image = img
                area.tag_redraw()
            elif area.type == "VIEW_3D":
                area.tag_redraw()
    return img


def _bake_multires_height_map(context, obj, img, cfg):
    """Bake Multires displacement to a grayscale image without altering source materials."""
    scene = context.scene
    view_layer = context.view_layer
    original_mesh = obj.data
    temporary_mesh = None
    temporary_materials = []
    previous_active = view_layer.objects.active
    previous_selected = tuple(context.selected_objects)
    previous_mode = previous_active.mode if previous_active is not None else "OBJECT"
    previous_engine = scene.render.engine
    bake = scene.render.bake
    previous_bake_type = bake.type
    previous_use_multires = bake.use_multires
    previous_margin = bake.margin
    previous_margin_type = bake.margin_type
    previous_selected_to_active = bake.use_selected_to_active
    previous_cage_extrusion = bake.cage_extrusion
    previous_max_ray_distance = bake.max_ray_distance
    previous_use_cage = bake.use_cage
    previous_cage_object = bake.cage_object

    multires_modifiers = [modifier for modifier in obj.modifiers if modifier.type == "MULTIRES"]
    if not multires_modifiers:
        raise RuntimeError("Multires Height requires a Multires modifier on the active low-poly mesh.")
    if not any(getattr(modifier, "total_levels", 0) > 0 for modifier in multires_modifiers):
        raise RuntimeError("The Multires modifier has no sculpted subdivision level to bake.")

    try:
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        # Use per-slot temporary materials so every slot has the image target,
        # while leaving the user's mesh and material node trees unchanged.
        temporary_mesh = original_mesh.copy()
        obj.data = temporary_mesh
        slot_count = max(1, len(temporary_mesh.materials))
        if not temporary_mesh.materials:
            placeholder = bpy.data.materials.new(
                name=f".Atlas_MultiresHeight_{obj.name}_placeholder"
            )
            temporary_materials.append(placeholder)
            temporary_mesh.materials.append(placeholder)

        for slot_index in range(slot_count):
            material = bpy.data.materials.new(
                name=f".Atlas_MultiresHeight_{obj.name}_{slot_index + 1}"
            )
            material.use_nodes = True
            temporary_materials.append(material)
            temporary_mesh.materials[slot_index] = material
            nodes = material.node_tree.nodes
            nodes.clear()
            output = nodes.new("ShaderNodeOutputMaterial")
            image_node = nodes.new("ShaderNodeTexImage")
            image_node.image = img
            for node in nodes:
                node.select = False
            image_node.select = True
            nodes.active = image_node

        scene.render.engine = "CYCLES"
        bake.use_multires = True
        bake.type = "DISPLACEMENT"
        bake.margin = int(cfg.dilation) if cfg.apply_diffusion else 0
        bake.margin_type = cfg.dilation_mode
        bake.use_selected_to_active = False
        bake.use_cage = False
        bake.cage_object = None

        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        view_layer.objects.active = obj
        result = bpy.ops.object.bake_image()
        if "FINISHED" not in result:
            raise RuntimeError(f"Multires displacement bake returned {result}")
        img.pack()
    finally:
        try:
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        if obj.name in bpy.data.objects and temporary_mesh is not None:
            obj.data = original_mesh
        for material in temporary_materials:
            if material.name in bpy.data.materials:
                bpy.data.materials.remove(material, do_unlink=True)
        if temporary_mesh is not None and temporary_mesh.name in bpy.data.meshes:
            bpy.data.meshes.remove(temporary_mesh)
        scene.render.engine = previous_engine
        bake.type = previous_bake_type
        bake.use_multires = previous_use_multires
        bake.margin = previous_margin
        bake.margin_type = previous_margin_type
        bake.use_selected_to_active = previous_selected_to_active
        bake.cage_extrusion = previous_cage_extrusion
        bake.max_ray_distance = previous_max_ray_distance
        bake.use_cage = previous_use_cage
        bake.cage_object = previous_cage_object
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for selected in previous_selected:
                if selected.name in bpy.data.objects:
                    selected.select_set(True)
            if previous_active is not None and previous_active.name in bpy.data.objects:
                view_layer.objects.active = previous_active
                if previous_mode != "OBJECT":
                    bpy.ops.object.mode_set(mode=previous_mode)
        except Exception as restore_error:
            print("SUBSTANCE_HEIGHT_CONTEXT_RESTORE_ERR:", restore_error)

    if cfg.live_preview and context.screen:
        for area in context.screen.areas:
            if area.type == "IMAGE_EDITOR":
                for space in area.spaces:
                    if space.type == "IMAGE_EDITOR":
                        space.image = img
                area.tag_redraw()
            elif area.type == "VIEW_3D":
                area.tag_redraw()
    return img


# Bent-normal UV-atlas sampling adapts the hemisphere method from LKS_Baker.
# Copyright Liam Smyth; GPL-3.0-or-later. See docs/THIRD_PARTY_NOTICES.md.
def _bent_atlas_shift(field, dx, dy):
    """Read a UV-neighbor offset without wrapping across texture borders."""
    import numpy as np
    height, width = field.shape[:2]
    shifted = np.zeros_like(field)
    y0, y1 = max(0, -dy), min(height, height - dy)
    x0, x1 = max(0, -dx), min(width, width - dx)
    if y0 < y1 and x0 < x1:
        shifted[y0:y1, x0:x1] = field[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
    return shifted


def _build_world_bvh(context, objs):
    """Build a world-space BVHTree from evaluated mesh objects."""
    from mathutils.bvhtree import BVHTree

    depsgraph = context.evaluated_depsgraph_get()
    bm = bmesh.new()
    try:
        valid_objs = [o for o in objs if o is not None and o.type == "MESH"]
        if len(valid_objs) == 1:
            src = valid_objs[0]
            eval_obj = src.evaluated_get(depsgraph)
            me = eval_obj.to_mesh()
            if me is not None:
                try:
                    bm.from_mesh(me)
                    bmesh.ops.transform(bm, matrix=src.matrix_world, verts=bm.verts)
                finally:
                    eval_obj.to_mesh_clear()
        else:
            for src in valid_objs:
                eval_obj = src.evaluated_get(depsgraph)
                me = eval_obj.to_mesh()
                if me is None:
                    continue
                try:
                    temp_bm = bmesh.new()
                    temp_bm.from_mesh(me)
                    bmesh.ops.transform(temp_bm, matrix=src.matrix_world, verts=temp_bm.verts)
                    tmp_me = bpy.data.meshes.new("__atlas_bvh_tmp")
                    try:
                        temp_bm.to_mesh(tmp_me)
                        bm.from_mesh(tmp_me)
                    finally:
                        temp_bm.free()
                        bpy.data.meshes.remove(tmp_me)
                finally:
                    eval_obj.to_mesh_clear()
        if not bm.faces:
            return None
        return BVHTree.FromBMesh(bm, epsilon=1e-5)
    finally:
        bm.free()


def _dilate_rgba(rgba, valid_mask, passes):
    """Propagate valid RGB pixels into margin areas outside UV coverage."""
    import numpy as np

    if passes <= 0:
        return rgba
    out = rgba.copy()
    mask = valid_mask.copy()
    for _ in range(min(32, int(passes))):
        if np.all(mask):
            break
        acc = np.zeros_like(out)
        cnt = np.zeros(mask.shape, dtype=np.float32)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nb = _bent_atlas_shift(out, dx, dy)
            nb_m = _bent_atlas_shift(mask, dx, dy)
            acc += np.where(nb_m[..., None], nb, 0.0)
            cnt += nb_m.astype(np.float32)
        fill = (~mask) & (cnt > 0.0)
        if not np.any(fill):
            break
        out[fill] = acc[fill] / cnt[fill, None]
        out[fill, 3] = 1.0
        mask |= fill
    return out


def _ensure_target_pos_nrm(context, obj, cfg):
    pos_img = bpy.data.images.get(f"{obj.name}_Bake_POSITION")
    nrm_img = bpy.data.images.get(f"{obj.name}_Bake_WS_NORMAL")
    size = int(cfg.output_size)
    need_pos = pos_img is None or int(pos_img.size[0]) != size or int(pos_img.size[1]) != size or not pos_img.is_float
    need_nrm = nrm_img is None or int(nrm_img.size[0]) != size or int(nrm_img.size[1]) != size or not nrm_img.is_float
    if need_pos or need_nrm:
        from types import SimpleNamespace
        atlas_cfg = SimpleNamespace(**vars(cfg))
        atlas_cfg.high_poly_obj = None
        atlas_cfg.use_cage = False
        atlas_cfg.cage_object = None
        if need_pos:
            pos_img = _bake_single_mesh_map(context, obj, "POSITION", atlas_cfg)
        if need_nrm:
            nrm_img = _bake_single_mesh_map(context, obj, "WS_NORMAL", atlas_cfg)
    return pos_img, nrm_img


def _compute_tangent_frame(position, normal, valid):
    import numpy as np

    left, right = _bent_atlas_shift(position, -1, 0), _bent_atlas_shift(position, 1, 0)
    down, up = _bent_atlas_shift(position, 0, -1), _bent_atlas_shift(position, 0, 1)
    lv, rv = _bent_atlas_shift(valid, -1, 0), _bent_atlas_shift(valid, 1, 0)
    dv, uv = _bent_atlas_shift(valid, 0, -1), _bent_atlas_shift(valid, 0, 1)
    du = np.where((lv & rv)[..., None], right - left,
                  np.where(rv[..., None], right - position,
                           np.where(lv[..., None], position - left, 0.0)))
    vv = np.where((dv & uv)[..., None], up - down,
                  np.where(uv[..., None], up - position,
                           np.where(dv[..., None], position - down, 0.0)))
    tangent = du - normal * np.sum(du * normal, axis=-1, keepdims=True)
    tlen = np.linalg.norm(tangent, axis=-1, keepdims=True)
    tangent /= np.maximum(tlen, 1e-6)
    degenerate = tlen[..., 0] < 1e-6
    if np.any(degenerate):
        axis = np.zeros_like(normal)
        axis[..., 2] = 1.0
        choose_x = np.abs(normal[..., 2]) > 0.9
        axis[choose_x] = (1.0, 0.0, 0.0)
        fallback = np.cross(axis, normal)
        fallback /= np.maximum(np.linalg.norm(fallback, axis=-1, keepdims=True), 1e-6)
        tangent[degenerate] = fallback[degenerate]
    bitangent = np.cross(normal, tangent)
    bitangent /= np.maximum(np.linalg.norm(bitangent, axis=-1, keepdims=True), 1e-6)
    return tangent, bitangent


def _bake_bent_normal_map(context, obj, img, cfg):
    """Generate a tangent-space Bent Normal using 3D BVH hemisphere ray-tracing."""
    import math
    import numpy as np
    from mathutils import Vector

    pos_img, nrm_img = _ensure_target_pos_nrm(context, obj, cfg)
    width, height = int(pos_img.size[0]), int(pos_img.size[1])
    if width < 3 or height < 3:
        raise RuntimeError("Bent Normal needs a UV atlas at least 3 pixels wide and high.")
    pflat = np.empty(width * height * 4, dtype=np.float32)
    nflat = np.empty(width * height * 4, dtype=np.float32)
    pos_img.pixels.foreach_get(pflat)
    nrm_img.pixels.foreach_get(nflat)
    position = pflat.reshape((height, width, 4))[..., :3].copy()
    normal = nflat.reshape((height, width, 4))[..., :3].copy()
    nlen = np.linalg.norm(normal, axis=-1)
    valid = np.isfinite(position).all(axis=-1) & np.isfinite(normal).all(axis=-1) & (nlen > 0.25)
    if not np.any(valid):
        raise RuntimeError("Bent Normal could not find valid baked surface pixels.")
    normal /= np.maximum(nlen[..., None], 1e-6)
    normal[~valid] = 0.0

    tangent, bitangent = _compute_tangent_frame(position, normal, valid)
    ray_source = getattr(cfg, "high_poly_obj", None)
    bvh_objs = [ray_source] if (ray_source is not None and ray_source.type == "MESH") else [obj]
    bvh = _build_world_bvh(context, bvh_objs)
    if bvh is None:
        raise RuntimeError("Bent Normal could not build BVH from target/high-poly geometry.")

    count = max(8, int(cfg.bent_sample_count))
    radius = max(1e-3, float(cfg.bent_radius_world))
    eps = max(1e-4, radius * 0.01)
    golden = math.pi * (3.0 - math.sqrt(5.0))
    local_dirs = []
    for index in range(count):
        z = 1.0 - ((index + 0.5) / count)
        radial = math.sqrt(max(0.0, 1.0 - z * z))
        theta = golden * index
        local_dirs.append((math.cos(theta) * radial, math.sin(theta) * radial, z))

    step = max(1, (max(width, height) + 255) // 256)
    ys = np.arange(0, height, step)
    xs = np.arange(0, width, step)
    sub_valid = valid[np.ix_(ys, xs)]
    sub_local = np.zeros((len(ys), len(xs), 3), dtype=np.float32)
    sub_local[..., 2] = 1.0

    ray_cast = bvh.ray_cast
    valid_iy, valid_ix = np.where(sub_valid)
    for iy, ix in zip(valid_iy.tolist(), valid_ix.tolist()):
        py, px = int(ys[iy]), int(xs[ix])
        p_vec = Vector(position[py, px].tolist())
        n_vec = Vector(normal[py, px].tolist())
        t_vec = Vector(tangent[py, px].tolist())
        b_vec = Vector(bitangent[py, px].tolist())
        origin = p_vec + n_vec * eps
        sx = sy = sz = 0.0
        unoccluded = 0
        for lx, ly, lz in local_dirs:
            wdir = t_vec * lx + b_vec * ly + n_vec * lz
            hit_loc, _, _, _ = ray_cast(origin, wdir, radius)
            if hit_loc is None:
                sx += lx
                sy += ly
                sz += lz
                unoccluded += 1
        if unoccluded > 0:
            norm_len = math.sqrt(sx * sx + sy * sy + sz * sz)
            if norm_len > 1e-6:
                sub_local[iy, ix, 0] = sx / norm_len
                sub_local[iy, ix, 1] = sy / norm_len
                sub_local[iy, ix, 2] = sz / norm_len

    if step == 1:
        local = sub_local
    else:
        fy = np.clip(np.arange(height, dtype=np.float32) / step, 0.0, max(0, len(ys) - 1))
        fx = np.clip(np.arange(width, dtype=np.float32) / step, 0.0, max(0, len(xs) - 1))
        y0 = np.floor(fy).astype(np.int32)
        x0 = np.floor(fx).astype(np.int32)
        y1 = np.minimum(y0 + 1, len(ys) - 1)
        x1 = np.minimum(x0 + 1, len(xs) - 1)
        wy = (fy - y0)[:, None, None]
        wx = (fx - x0)[None, :, None]
        c00 = sub_local[y0[:, None], x0[None, :]]
        c01 = sub_local[y0[:, None], x1[None, :]]
        c10 = sub_local[y1[:, None], x0[None, :]]
        c11 = sub_local[y1[:, None], x1[None, :]]
        local = (c00 * (1.0 - wx) + c01 * wx) * (1.0 - wy) + (c10 * (1.0 - wx) + c11 * wx) * wy
        llen = np.linalg.norm(local, axis=-1, keepdims=True)
        local /= np.maximum(llen, 1e-6)

    rgba = np.zeros((height, width, 4), dtype=np.float32)
    rgba[..., :3] = np.clip(local * 0.5 + 0.5, 0.0, 1.0)
    rgba[..., 3] = 1.0
    rgba[~valid] = 0.0
    if getattr(cfg, "apply_diffusion", False):
        rgba = _dilate_rgba(rgba, valid, min(16, int(getattr(cfg, "dilation", 4))))
    img.pixels.foreach_set(rgba.reshape(-1))
    img.update()
    img.pack()
    img["atlas_bent_method"] = "3D_BVH_RAYTRACE"
    if cfg.live_preview and context.screen:
        for area in context.screen.areas:
            if area.type == "IMAGE_EDITOR":
                for space in area.spaces:
                    if space.type == "IMAGE_EDITOR":
                        space.image = img
                area.tag_redraw()
            elif area.type == "VIEW_3D":
                area.tag_redraw()
    return img


def _bake_highpoly_height_map(context, obj, high_obj, img, cfg):
    """Bake geometric High-Poly Height using directional 3D BVH raycasts within [rear, frontal]."""
    import numpy as np
    from mathutils import Vector

    pos_img, nrm_img = _ensure_target_pos_nrm(context, obj, cfg)
    width, height = int(pos_img.size[0]), int(pos_img.size[1])
    pflat = np.empty(width * height * 4, dtype=np.float32)
    nflat = np.empty(width * height * 4, dtype=np.float32)
    pos_img.pixels.foreach_get(pflat)
    nrm_img.pixels.foreach_get(nflat)
    position = pflat.reshape((height, width, 4))[..., :3].copy()
    normal = nflat.reshape((height, width, 4))[..., :3].copy()
    nlen = np.linalg.norm(normal, axis=-1)
    valid = np.isfinite(position).all(axis=-1) & np.isfinite(normal).all(axis=-1) & (nlen > 0.25)
    if not np.any(valid):
        raise RuntimeError("High-Poly Height could not find valid target UV pixels.")
    normal /= np.maximum(nlen[..., None], 1e-6)

    target_objs = [high_obj] if (high_obj is not None and high_obj.type == "MESH") else [obj]
    bvh = _build_world_bvh(context, target_objs)
    if bvh is None:
        raise RuntimeError("High-Poly Height could not build BVH from target/high-poly geometry.")

    frontal = max(1e-5, float(getattr(cfg, "max_frontal_distance", getattr(cfg, "cage_extrusion", 0.01))))
    rear = max(1e-5, float(getattr(cfg, "max_rear_distance", getattr(cfg, "ray_distance", 0.01))))
    span = frontal + rear
    neutral = rear / span

    step = max(1, (max(width, height) + 511) // 512)
    ys = np.arange(0, height, step)
    xs = np.arange(0, width, step)
    sub_valid = valid[np.ix_(ys, xs)]
    sub_h = np.full((len(ys), len(xs)), neutral, dtype=np.float32)

    ray_cast = bvh.ray_cast
    valid_iy, valid_ix = np.where(sub_valid)
    for iy, ix in zip(valid_iy.tolist(), valid_ix.tolist()):
        py, px = int(ys[iy]), int(xs[ix])
        p_vec = Vector(position[py, px].tolist())
        n_vec = Vector(normal[py, px].tolist())
        hit_loc, _, _, _ = ray_cast(p_vec + n_vec * frontal, -n_vec, span)
        if hit_loc is None:
            # Bidirectional check from surface if cage start skipped an internal layer
            hit_f, _, _, _ = ray_cast(p_vec - n_vec * 1e-4, n_vec, frontal)
            hit_b, _, _, _ = ray_cast(p_vec + n_vec * 1e-4, -n_vec, rear)
            if hit_f is not None and hit_b is not None:
                df = (hit_f - p_vec).length
                db = (hit_b - p_vec).length
                hit_loc = hit_f if df <= db else hit_b
            else:
                hit_loc = hit_f if hit_f is not None else hit_b
        if hit_loc is not None:
            signed_h = (hit_loc - p_vec).dot(n_vec)
            sub_h[iy, ix] = min(1.0, max(0.0, (signed_h + rear) / span))

    if step == 1:
        h_grid = sub_h
    else:
        fy = np.clip(np.arange(height, dtype=np.float32) / step, 0.0, max(0, len(ys) - 1))
        fx = np.clip(np.arange(width, dtype=np.float32) / step, 0.0, max(0, len(xs) - 1))
        y0 = np.floor(fy).astype(np.int32)
        x0 = np.floor(fx).astype(np.int32)
        y1 = np.minimum(y0 + 1, len(ys) - 1)
        x1 = np.minimum(x0 + 1, len(xs) - 1)
        wy = (fy - y0)[:, None]
        wx = (fx - x0)[None, :]
        h_grid = (sub_h[y0[:, None], x0[None, :]] * (1.0 - wx) + sub_h[y0[:, None], x1[None, :]] * wx) * (1.0 - wy) +                  (sub_h[y1[:, None], x0[None, :]] * (1.0 - wx) + sub_h[y1[:, None], x1[None, :]] * wx) * wy

    rgba = np.zeros((height, width, 4), dtype=np.float32)
    rgba[..., 0] = h_grid
    rgba[..., 1] = h_grid
    rgba[..., 2] = h_grid
    rgba[..., 3] = 1.0
    rgba[~valid] = (neutral, neutral, neutral, 0.0)
    if getattr(cfg, "apply_diffusion", False):
        rgba = _dilate_rgba(rgba, valid, min(16, int(getattr(cfg, "dilation", 4))))
    img.pixels.foreach_set(rgba.reshape(-1))
    img.update()
    img.pack()
    img["atlas_height_method"] = "3D_BVH_HIGH_POLY"
    return img


def _bake_single_mesh_map_impl(context, obj, map_type: str, cfg):
    """Bake one Blender-supported mesh/material map and attach the image to the material."""
    scene = context.scene
    size = int(cfg.output_size)
    img_name = f"{obj.name}_Bake_{map_type}"
    img = bpy.data.images.get(img_name)
    float_buffer = map_type in {"POSITION", "WS_NORMAL"}
    if (
        img is None
        or img.size[0] != size
        or img.size[1] != size
        or (float_buffer and not img.is_float)
    ):
        if img is not None:
            bpy.data.images.remove(img)
        img = bpy.data.images.new(
            img_name, width=size, height=size, alpha=False, float_buffer=float_buffer
        )
    if hasattr(img, "colorspace_settings"):
        img.colorspace_settings.name = "Non-Color"

    if map_type == "ID" and cfg.id_map_source == "MATERIAL_SLOTS":
        return _bake_material_slot_id_map(context, obj, img, cfg)
    if map_type == "HEIGHT" and cfg.height_source == "HIGH_POLY":
        return _bake_highpoly_height_map(context, obj, cfg.high_poly_obj, img, cfg)
    if map_type == "HEIGHT" and cfg.height_source == "MULTIRES":
        return _bake_multires_height_map(context, obj, img, cfg)
    if map_type == "BENT_NORMAL":
        return _bake_bent_normal_map(context, obj, img, cfg)

    mat = _ensure_material(obj)
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links

    # Save current render engine & samples
    prev_engine = scene.render.engine
    prev_samples = scene.cycles.samples if hasattr(scene, "cycles") else 16
    prev_margin = scene.render.bake.margin
    prev_sel_to_act = scene.render.bake.use_selected_to_active
    prev_ray = scene.render.bake.cage_extrusion
    prev_max_ray = scene.render.bake.max_ray_distance
    prev_margin_type = scene.render.bake.margin_type
    prev_use_cage = scene.render.bake.use_cage
    prev_cage_object = scene.render.bake.cage_object
    prev_mode = obj.mode

    if prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    scene.render.engine = "CYCLES"
    if hasattr(scene, "cycles"):
        scene.cycles.samples = cfg.samples
        try:
            scene.cycles.use_denoising = False
        except Exception:
            pass
    scene.render.bake.margin = int(cfg.dilation) if cfg.apply_diffusion else 0
    scene.render.bake.margin_type = cfg.dilation_mode

    use_hi = cfg.high_poly_obj is not None and cfg.high_poly_obj != obj and cfg.high_poly_obj.type == "MESH"
    scene.render.bake.use_selected_to_active = use_hi
    scene.render.bake.cage_extrusion = float(getattr(cfg, "cage_extrusion", cfg.ray_distance))
    scene.render.bake.max_ray_distance = cfg.ray_distance
    use_cage = use_hi and cfg.use_cage and cfg.cage_object is not None and cfg.cage_object.type == "MESH"
    scene.render.bake.use_cage = use_cage
    scene.render.bake.cage_object = cfg.cage_object if use_cage else None

    # Create or reuse target image node (selected & active for Cycles bake)
    tex_node = next((n for n in nodes if n.type == "TEX_IMAGE" and n.label == f"BakeMap_{map_type}"), None)
    if tex_node is None:
        tex_node = nodes.new("ShaderNodeTexImage")
        tex_node.label = f"BakeMap_{map_type}"
        tex_node.location = (-680, -120)
    tex_node.image = img
    for n in nodes:
        n.select = False
    tex_node.select = True
    nodes.active = tex_node

    # Temporary emit setup for Curvature / Position / Thickness / WS_Normal
    temp_nodes = []
    orig_surface_link = None
    out_node = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out_node is None:
        out_node = nodes.new("ShaderNodeOutputMaterial")

    try:
        if map_type in ("CURVATURE", "THICKNESS", "WS_NORMAL", "ID", "HEIGHT", "OPACITY"):
            if out_node.inputs["Surface"].is_linked:
                orig_surface_link = out_node.inputs["Surface"].links[0].from_socket
            emit = nodes.new("ShaderNodeEmission")
            temp_nodes.append(emit)

            if map_type == "ID":
                obj_info = nodes.new("ShaderNodeObjectInfo")
                ramp = nodes.new("ShaderNodeValToRGB")
                ramp.color_ramp.elements[0].color = (0.95, 0.25, 0.25, 1.0)
                ramp.color_ramp.elements[1].color = (0.20, 0.75, 0.95, 1.0)
                temp_nodes.extend([obj_info, ramp])
                links.new(obj_info.outputs["Random"], ramp.inputs["Fac"])
                links.new(ramp.outputs["Color"], emit.inputs["Color"])
            elif map_type == "CURVATURE":
                geom = nodes.new("ShaderNodeNewGeometry")
                ramp = nodes.new("ShaderNodeValToRGB")
                ramp.color_ramp.elements[0].position = 0.45
                ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
                ramp.color_ramp.elements[1].position = 0.55
                ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
                temp_nodes.extend([geom, ramp])
                links.new(geom.outputs["Pointiness"], ramp.inputs["Fac"])
                links.new(ramp.outputs["Color"], emit.inputs["Color"])
            elif map_type == "POSITION":
                geom = nodes.new("ShaderNodeNewGeometry")
                temp_nodes.append(geom)
                links.new(geom.outputs["Position"], emit.inputs["Color"])
            elif map_type == "WS_NORMAL":
                geom = nodes.new("ShaderNodeNewGeometry")
                temp_nodes.append(geom)
                links.new(geom.outputs["Normal"], emit.inputs["Color"])
            elif map_type == "THICKNESS":
                ao = nodes.new("ShaderNodeAmbientOcclusion")
                ao.inside = True
                ao.samples = max(4, cfg.samples)
                ao.inputs["Distance"].default_value = 0.5
                temp_nodes.append(ao)
                links.new(ao.outputs["AO"], emit.inputs["Color"])
            elif map_type == "HEIGHT":
                bump = next((n for n in nodes if n.type == "BUMP"), None)
                if bump is not None and bump.inputs["Height"].is_linked:
                    links.new(bump.inputs["Height"].links[0].from_socket, emit.inputs["Color"])
                else:
                    value = float(bump.inputs["Height"].default_value) if bump is not None else 0.0
                    emit.inputs["Color"].default_value = (value, value, value, 1.0)
            elif map_type == "OPACITY":
                bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
                alpha = bsdf.inputs.get("Alpha") if bsdf is not None else None
                if alpha is not None and alpha.is_linked:
                    links.new(alpha.links[0].from_socket, emit.inputs["Color"])
                else:
                    value = float(alpha.default_value) if alpha is not None else 1.0
                    emit.inputs["Color"].default_value = (value, value, value, 1.0)

            links.new(emit.outputs["Emission"], out_node.inputs["Surface"])
            bake_type = "EMIT"
        elif map_type == "AO":
            bake_type = "AO"
        elif map_type == "POSITION":
            bake_type = "POSITION"
        else:
            bake_type = "NORMAL"

        bpy.ops.object.select_all(action="DESELECT")
        if use_hi:
            cfg.high_poly_obj.select_set(True)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        bpy.ops.object.bake(type=bake_type)
        img.pack()
    finally:
        if orig_surface_link is not None:
            links.new(orig_surface_link, out_node.inputs["Surface"])
        for tn in temp_nodes:
            try:
                nodes.remove(tn)
            except Exception:
                pass
        scene.render.engine = prev_engine
        if hasattr(scene, "cycles"):
            scene.cycles.samples = prev_samples
        scene.render.bake.margin = prev_margin
        scene.render.bake.use_selected_to_active = prev_sel_to_act
        scene.render.bake.cage_extrusion = prev_ray
        scene.render.bake.max_ray_distance = prev_max_ray
        scene.render.bake.margin_type = prev_margin_type
        scene.render.bake.use_cage = prev_use_cage
        scene.render.bake.cage_object = prev_cage_object

    # Live preview in UV Editor & Material
    if cfg.live_preview and context.screen:
        for area in context.screen.areas:
            if area.type == "IMAGE_EDITOR":
                for sp in area.spaces:
                    if sp.type == "IMAGE_EDITOR":
                        sp.image = img
                area.tag_redraw()
            elif area.type == "VIEW_3D":
                area.tag_redraw()
    return img


def _bake_single_mesh_map(context, obj, map_type: str, cfg):
    """Bake one map while restoring the user's active object, selection and mode."""
    view_layer = context.view_layer
    previous_active = view_layer.objects.active
    previous_selected = tuple(context.selected_objects)
    previous_mode = previous_active.mode if previous_active is not None else "OBJECT"
    try:
        return _bake_single_mesh_map_impl(context, obj, map_type, cfg)
    finally:
        # Baking requires temporary object selection; restore the exact prior set.
        try:
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for selected in previous_selected:
                if selected.name in bpy.data.objects:
                    selected.select_set(True)
            if previous_active is not None and previous_active.name in bpy.data.objects:
                view_layer.objects.active = previous_active
                if previous_mode != "OBJECT":
                    bpy.ops.object.mode_set(mode=previous_mode)
        except Exception as restore_error:
            print("SUBSTANCE_BAKE_CONTEXT_RESTORE_ERR:", restore_error)


def _atlas_open_painter_map_baker(context, texture_set, kind):
    """Bridge Atlas's Height/Bent Normal/Opacity generators into Open Painter."""
    from types import SimpleNamespace

    if kind not in {"HEIGHT", "BENT_NORMAL", "OPACITY"}:
        raise ValueError(f"Unsupported Atlas mesh map: {kind}")
    targets = [ref.object for ref in texture_set.assignments if ref.object and ref.object.type == "MESH"]
    if len(targets) != 1:
        raise ValueError("Atlas extra mesh maps currently require exactly one mesh per Open Painter texture set.")
    obj = targets[0]
    native = texture_set.bake
    if getattr(context.scene, "substance_bake_settings", None) is None:
        raise ValueError("Enable the Atlas Substance Painter Mode add-on to provide these extra maps.")

    distance_scale = 1.0
    if getattr(native, "relative_to_bounds", False):
        import importlib
        dimensions = importlib.import_module(
            "bl_ext.user_default.open_painter.ui.bake_view"
        ).model_dimensions(texture_set)
        if dimensions is None:
            raise ValueError("Relative projection distance needs an assigned mesh bounding box.")
        distance_scale = max(float(value) for value in dimensions)
    relative = bool(getattr(native, "relative_to_bounds", False))
    separate_cage = bool(getattr(native, "separate_cage_distance", False))
    raw_frontal = float(getattr(native, "max_frontal_distance", 0.01))
    raw_rear = float(getattr(native, "max_rear_distance", 0.01))
    if separate_cage:
        ray_ratio = float(native.relative_ray_distance_factor) if relative else float(native.ray_distance)
        cage_ratio = float(native.relative_cage_extrusion_factor) if relative else float(native.cage_extrusion)
        extrusion_distance = cage_ratio * distance_scale
        ray_distance = ray_ratio * distance_scale
        max_frontal = extrusion_distance
        max_rear = max(1e-5, ray_distance - extrusion_distance) if ray_distance > extrusion_distance else ray_distance
    elif abs(raw_frontal - 0.01) > 1e-6 or abs(raw_rear - 0.01) > 1e-6:
        max_frontal = raw_frontal * distance_scale
        max_rear = raw_rear * distance_scale
        extrusion_distance = max_frontal
        ray_distance = max_frontal + max_rear
    else:
        ray_ratio = float(native.relative_ray_distance_factor) if relative else float(native.ray_distance)
        extrusion_distance = ray_ratio * distance_scale
        ray_distance = ray_ratio * distance_scale
        max_frontal = raw_frontal * distance_scale
        max_rear = raw_rear * distance_scale

    sources = [ref for ref in native.high_objects if ref.object and ref.object.type == "MESH"]
    if native.selected_to_active and len(sources) > 1:
        raise ValueError("Atlas extra maps currently accept one high-poly source per texture set.")
    high = sources[0] if native.selected_to_active and sources else None
    cage = high.cage if high and native.cage_mode == "CUSTOM" else native.cage_object
    cfg = SimpleNamespace(
        output_size=str(int(texture_set.resolution)),
        samples=int(native.samples),
        dilation=int(native.margin),
        apply_diffusion=bool(getattr(native, "apply_diffusion", True)),
        dilation_mode="ADJACENT_FACES" if getattr(native, "apply_diffusion", False) else "EXTEND",
        high_poly_obj=high.object if high else None,
        use_cage=bool(high and native.cage_mode == "CUSTOM" and cage),
        cage_object=cage,
        ray_distance=ray_distance,
        max_frontal_distance=max_frontal,
        max_rear_distance=max_rear,
        live_preview=False,
        height_source=native.atlas_height_source,
        bent_sample_count=int(native.atlas_bent_samples),
        bent_step_count=int(native.atlas_bent_steps),
        bent_radius_world=float(native.atlas_bent_radius),
        cage_extrusion=extrusion_distance,
    )
    if kind == "BENT_NORMAL":
        # This Atlas approximation samples the target UV atlas, not high-poly ray visibility.
        atlas_cfg = SimpleNamespace(**vars(cfg))
        atlas_cfg.high_poly_obj = None
        atlas_cfg.use_cage = False
        atlas_cfg.cage_object = None
        _bake_single_mesh_map(context, obj, "POSITION", atlas_cfg)
        _bake_single_mesh_map(context, obj, "WS_NORMAL", atlas_cfg)
    image = _bake_single_mesh_map(context, obj, kind, cfg)
    image["op_bake_result"] = texture_set.id
    image["atlas_open_painter_map"] = kind
    return image


def _append_bake_log(cfg, message: str):
    """Append one readable bake event and retain only the latest 40 lines."""
    lines = [] if cfg.bake_log == "No bake records yet" else cfg.bake_log.splitlines()
    lines.append(message)
    cfg.bake_log = "\n".join(lines[-40:])


class PAINT_OT_substance_bake_run(bpy.types.Operator):
    """Run real-time Substance Painter-style Mesh Map baking with live step-by-step progress"""

    bl_idname = "paint.substance_bake_run"
    bl_label = "Bake Selected Textures"
    bl_options = {"REGISTER"}

    _timer = None
    _queue = []
    _total = 0
    _obj = None

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def _build_queue(self, cfg):
        q = []
        if cfg.bake_normal: q.append("NORMAL")
        if cfg.bake_ws_normal: q.append("WS_NORMAL")
        if cfg.bake_id: q.append("ID")
        if cfg.bake_ao: q.append("AO")
        if cfg.bake_curvature: q.append("CURVATURE")
        if cfg.bake_position: q.append("POSITION")
        if cfg.bake_thickness: q.append("THICKNESS")
        if cfg.bake_height: q.append("HEIGHT")
        if cfg.bake_opacity: q.append("OPACITY")
        if cfg.bake_bent_normal:
            if "POSITION" not in q: q.append("POSITION")
            if "WS_NORMAL" not in q: q.append("WS_NORMAL")
            q.append("BENT_NORMAL")
        return q

    def execute(self, context):
        cfg = context.scene.substance_bake_settings
        self._queue = self._build_queue(cfg)
        self._obj = context.active_object
        if not self._queue:
            self.report({"WARNING"}, "베이크할 Mesh Map을 1개 이상 선택하세요.")
            return {"CANCELLED"}
        if not self._obj.data.uv_layers:
            self.report({"WARNING"}, "먼저 오브젝트의 UV를 생성(Unwrap)해 주세요.")
            return {"CANCELLED"}

        self._total = len(self._queue)
        cfg.is_baking = True
        cfg.bake_log = ""
        _append_bake_log(cfg, f"Started: {self._total} map(s) on {self._obj.name}")
        cfg.progress_text = f"베이킹 시작 (0/{self._total})..."

        # In background/headless tests, execute synchronously
        if bpy.app.background:
            for idx, mtype in enumerate(self._queue, start=1):
                cfg.progress_text = f"실시간 베이킹 중: {mtype} ({idx}/{self._total})"
                try:
                    image = _bake_single_mesh_map(context, self._obj, mtype, cfg)
                    _append_bake_log(cfg, f"Done: {mtype} -> {image.name}")
                except Exception as exc:
                    _append_bake_log(cfg, f"FAILED: {mtype} — {exc}")
                    cfg.progress_text = f"실패: {mtype}"
                    cfg.is_baking = False
                    self.report({"ERROR"}, cfg.progress_text)
                    return {"CANCELLED"}
            cfg.is_baking = False
            _append_bake_log(cfg, f"Completed: {self._total} map(s)")
            cfg.progress_text = f"완료! ({self._total}개 Mesh Map 생성됨)"
            self.report({"INFO"}, cfg.progress_text)
            return {"FINISHED"}

        context.window_manager.progress_begin(0, self._total)
        self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        cfg = context.scene.substance_bake_settings
        if not self._queue:
            context.window_manager.event_timer_remove(self._timer)
            context.window_manager.progress_end()
            cfg.is_baking = False
            _append_bake_log(cfg, f"Completed: {self._total} map(s)")
            cfg.progress_text = f"✅ 베이킹 완료! ({self._total}개 Mesh Map 실시간 적용됨)"
            self.report({"INFO"}, cfg.progress_text)
            return {"FINISHED"}

        done = self._total - len(self._queue)
        mtype = self._queue.pop(0)
        cfg.progress_text = f"⏳ 실시간 베이킹: {mtype} ({done + 1}/{self._total})..."
        context.window_manager.progress_update(done)
        try:
            image = _bake_single_mesh_map(context, self._obj, mtype, cfg)
            _append_bake_log(cfg, f"Done: {mtype} -> {image.name}")
        except Exception as exc:
            _append_bake_log(cfg, f"FAILED: {mtype} — {exc}")
            cfg.is_baking = False
            context.window_manager.event_timer_remove(self._timer)
            context.window_manager.progress_end()
            cfg.progress_text = f"실패: {mtype}"
            self.report({"ERROR"}, cfg.progress_text)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


class PAINT_OT_substance_bake_window(bpy.types.Operator):
    """Open Substance 3D Painter-style Bake Mesh Maps window (Ctrl+Shift+B)"""

    bl_idname = "paint.substance_bake_window"
    bl_label = "Bake Mesh Maps (Substance Style)"
    bl_description = "섭페와 동일한 Bake Mesh Maps 창을 열어 Normal/AO/Curvature/Position/Thickness를 실시간으로 굽습니다"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        if _open_painter_area_registered(getattr(context, "area", None)):
            return bpy.ops.open_painter.show_task(task="BAKE")
        return context.window_manager.invoke_popup(self, width=440)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        cfg = context.scene.substance_bake_settings
        obj = getattr(context, "active_object", None)

        header = layout.row(align=True)
        header.label(text="Baking — Mesh Maps (Substance Style)", icon="RENDER_STILL")
        header.label(text=obj.name if obj else "No Mesh")
        layout.separator()

        split = layout.split(factor=0.45)
        left = split.box()
        left.label(text="Mesh Map Bakers", icon="IMAGE_DATA")
        left.prop(cfg, "bake_normal")
        left.prop(cfg, "bake_ws_normal")
        left.prop(cfg, "bake_id")
        if cfg.bake_id:
            left.prop(cfg, "id_map_source", text="ID Source")
            if cfg.id_map_source == "MATERIAL_SLOTS":
                left.prop(cfg, "id_map_seed", text="Palette Seed")
        left.prop(cfg, "bake_ao")
        left.prop(cfg, "bake_curvature")
        left.prop(cfg, "bake_position")
        left.prop(cfg, "bake_thickness")
        left.prop(cfg, "bake_height")
        if cfg.bake_height:
            left.prop(cfg, "height_source")
            if cfg.height_source == "HIGH_POLY":
                left.label(text="3D BVH raycast against High-Poly mesh.", icon="INFO")
            elif cfg.height_source == "MULTIRES":
                left.label(text="Requires a Multires modifier with a detail level.", icon="INFO")
            else:
                left.label(text="Uses the material Bump node height input.", icon="INFO")
        left.prop(cfg, "bake_opacity")
        left.prop(cfg, "bake_bent_normal")
        if cfg.bake_bent_normal:
            left.label(text="3D BVH geometric hemisphere ray-trace against high-poly or target mesh.", icon="INFO")

        right = split.box()
        right.label(text="Common Parameters", icon="PREFERENCES")
        right.prop(cfg, "output_size", text="Output Size")
        right.prop(cfg, "samples", text="Samples")
        right.prop(cfg, "dilation", text="Dilation Width")
        right.prop(cfg, "apply_diffusion", text="Apply Diffusion")
        right.prop(cfg, "dilation_mode", text="Padding")
        right.prop(cfg, "high_poly_obj", text="High Poly")
        if cfg.high_poly_obj is not None:
            right.prop(cfg, "ray_distance", text="Max Ray")
            right.prop(cfg, "use_cage")
            if cfg.use_cage:
                right.prop(cfg, "cage_object", text="Cage Object")
        right.prop(cfg, "live_preview")
        if cfg.bake_bent_normal:
            right.separator()
            right.label(text="Bent Normal Sampling", icon="NORMALS_FACE")
            right.prop(cfg, "bent_sample_count")
            right.prop(cfg, "bent_step_count")
            right.prop(cfg, "bent_radius_world")

        layout.separator()
        log_box = layout.box()
        log_box.label(text="Baking Log", icon="TEXT")
        log_lines = cfg.bake_log.splitlines()[-6:]
        if log_lines:
            for line in log_lines:
                log_box.label(text=line[:110])
        else:
            log_box.label(text="Waiting for bake results")

        status_row = layout.row()
        status_row.label(text=cfg.progress_text, icon="TIME" if cfg.is_baking else "CHECKMARK")

        btn_row = layout.row()
        btn_row.scale_y = 1.4
        btn_row.enabled = (obj is not None and obj.type == "MESH" and not cfg.is_baking)
        btn_row.operator(PAINT_OT_substance_bake_run.bl_idname, text="🔥 Bake Selected Textures (실시간)", icon="RENDER_STILL")


class PAINT_OT_import_pbr_material_folder(bpy.types.Operator):
    """Import a folder of PBR texture maps (BaseColor/Roughness/Metallic/Normal/Height/AO) as a Fill Layer."""

    bl_idname = "paint.import_pbr_material_folder"
    bl_label = "Import PBR Material Folder"
    bl_options = {"REGISTER", "UNDO"}

    directory: bpy.props.StringProperty(subtype="DIR_PATH")
    layer_name: bpy.props.StringProperty(name="Layer Name", default="")

    def invoke(self, context, event):
        if self.directory and os.path.isdir(self.directory):
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        folder = os.path.abspath(self.directory) if self.directory else ""
        if not folder or not os.path.isdir(folder):
            self.report({"ERROR"}, "Choose a valid PBR texture folder.")
            return {"CANCELLED"}
        exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".tga", ".bmp"}
        files = sorted(
            f for f in os.listdir(folder)
            if os.path.splitext(f)[1].lower() in exts and os.path.isfile(os.path.join(folder, f))
        )
        if not files:
            self.report({"WARNING"}, "No image textures found in that folder.")
            return {"CANCELLED"}

        tokens = {
            "BASE_COLOR": ("basecolor", "base_color", "albedo", "diffuse", "diff", "col", "color"),
            "ROUGHNESS": ("roughness", "rough", "rgh"),
            "METALLIC": ("metallic", "metalness", "metal", "met"),
            "NORMAL": ("normal", "nrm", "norm", "nor"),
            "HEIGHT": ("height", "displacement", "disp", "bump"),
            "AO": ("ambient_occlusion", "ao", "occlusion"),
            "OPACITY": ("opacity", "alpha"),
            "EMISSION": ("emissive", "emission", "emit"),
        }
        matched = {}
        for fname in files:
            stem = os.path.splitext(fname)[0].lower()
            for ch, keys in tokens.items():
                if ch in matched:
                    continue
                if any(k in stem for k in keys):
                    matched[ch] = os.path.join(folder, fname)
        if not matched:
            self.report({"WARNING"}, "Could not match any PBR channel names (albedo/roughness/metallic/normal/height/ao).")
            return {"CANCELLED"}

        name = self.layer_name.strip() or os.path.basename(os.path.normpath(folder)) or "PBR Material"
        try:
            import importlib
            pm = importlib.import_module("bl_ext.user_default.open_painter.core.project_manager")
            ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")
            sp = importlib.import_module("bl_ext.user_default.open_painter.evaluation.shader_preview")
            ts = pm.active_set(context)
            if ts is not None:
                layer = ls.add(ts, "FILL", name)
                for ch_name, img_path in matched.items():
                    ch = ls.channel_for(layer, ch_name)
                    if ch is None:
                        continue
                    img = bpy.data.images.load(img_path, check_existing=True)
                    if ch_name != "BASE_COLOR" and hasattr(img, "colorspace_settings"):
                        img.colorspace_settings.name = "Non-Color"
                    ch.enabled = True
                    ch.image = img
                ls.invalidate(ts)
                sp.notify(ts, context)
                self.report({"INFO"}, f"Imported PBR layer '{name}' ({len(matched)} channels).")
                return {"FINISHED"}
        except Exception:
            pass

        obj = getattr(context, "active_object", None)
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh or create an Open Painter Texture Set first.")
            return {"CANCELLED"}
        mat = _ensure_material(obj)
        mat.name = name
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if bsdf is None:
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        for ch_name, img_path in matched.items():
            img = bpy.data.images.load(img_path, check_existing=True)
            if ch_name != "BASE_COLOR" and hasattr(img, "colorspace_settings"):
                img.colorspace_settings.name = "Non-Color"
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            tex.label = ch_name
            if ch_name == "BASE_COLOR" and "Base Color" in bsdf.inputs:
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            elif ch_name == "ROUGHNESS" and "Roughness" in bsdf.inputs:
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
            elif ch_name == "METALLIC" and "Metallic" in bsdf.inputs:
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])
            elif ch_name == "NORMAL" and "Normal" in bsdf.inputs:
                nmap = nt.nodes.new("ShaderNodeNormalMap")
                nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
                nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
        self.report({"INFO"}, f"Imported PBR material '{name}' ({len(matched)} channels).")
        return {"FINISHED"}


def _draw_open_painter_brush_bar(self, context):
    """Show Painter-style Size / Flow / Opacity / Spacing / Symmetry bar in the tool header."""
    area = getattr(context, "area", None)
    if not _open_painter_area_registered(area):
        return
    scene = getattr(context, "scene", None)
    ip = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
    brush = getattr(ip, "brush", None) if ip is not None else None
    if brush is None:
        return
    unified = getattr(ip, "unified_paint_settings", None)
    size_owner = unified if unified and getattr(unified, "use_unified_size", False) else brush
    str_owner = unified if unified and getattr(unified, "use_unified_strength", False) else brush

    row = self.layout.row(align=True)
    space = getattr(getattr(area, "spaces", None), "active", None)
    is_paint_header = getattr(context, "mode", "") == "PAINT_TEXTURE" or (
        getattr(area, "type", "") == "IMAGE_EDITOR" and getattr(space, "mode", "") == "PAINT"
    )
    if not is_paint_header:
        row.prop(size_owner, "size", text="Size")
    if hasattr(brush, "flow"):
        row.prop(brush, "flow", text="Flow")
    if not is_paint_header:
        row.prop(str_owner, "strength", text="Opacity")
    row.prop(brush, "spacing", text="Spacing")
    sym = self.layout.row(align=True)
    for axis, prop in (("X", "use_symmetry_x"), ("Y", "use_symmetry_y"), ("Z", "use_symmetry_z")):
        if hasattr(ip, prop):
            button = sym.operator(
                PAINT_OT_open_painter_symmetry_axis.bl_idname,
                text=axis,
                depress=bool(getattr(ip, prop)),
            )
            button.action = "TOGGLE_AXIS"
            button.axis = axis

def _draw_view3d_header_substance_btn(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "substance_painter_mode"):
        return
    row = self.layout.row(align=True)
    row.operator(
        PAINT_OT_launch_open_painter_52.bl_idname,
        text="Painter",
        icon="BRUSH_DATA",
    )
    row.operator(
        PAINT_OT_substance_bake_window.bl_idname,
        text="Bake",
        icon="RENDER_STILL",
    )
    row.operator(
        PAINT_OT_import_pbr_material_folder.bl_idname,
        text="PBR",
        icon="FILE_FOLDER",
    )


class PAINT_OT_apply_substance_asset(bpy.types.Operator):
    """Apply a Painter library asset as a new layer from the left thumbnail grid."""

    bl_idname = "paint.apply_substance_asset"
    bl_label = "Apply Painter Asset"
    bl_options = {"REGISTER", "UNDO"}

    entry_key: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and hasattr(bpy.ops, "open_painter")
            and hasattr(bpy.ops.open_painter, "native_asset")
        )

    def execute(self, context):
        try:
            result = bpy.ops.open_painter.native_asset(
                "EXEC_DEFAULT", entry_key=self.entry_key, apply_now=True
            )
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"Painter asset could not be applied: {exc}")
            return {"CANCELLED"}
        if "FINISHED" not in result:
            self.report({"WARNING"}, "Select or create an Open Painter texture set first.")
            return {"CANCELLED"}
        return {"FINISHED"}


def _substance_asset_icon(native, name, entry=None):
    global _substance_asset_preview_collection
    try:
        import bpy.utils.previews
        if _substance_asset_preview_collection is None:
            _substance_asset_preview_collection = bpy.utils.previews.new()
        key = str(name)
        if key in _substance_asset_preview_collection:
            return _substance_asset_preview_collection[key].icon_id
        addon_root = os.path.dirname(os.path.dirname(native.__file__))
        preview_path = os.path.join(
            addon_root, "assets", "previews", key.replace(" ", "_") + ".png"
        )
        if os.path.isfile(preview_path):
            return _substance_asset_preview_collection.load(
                key, preview_path, "IMAGE"
            ).icon_id
        if entry is None:
            entry = next(
                (item for item in native.catalog() if str(item[0]) == key),
                None,
            )
        if entry is None:
            return 0
        rgba = native.categories.make_preview(entry)
        preview = _substance_asset_preview_collection.new(key)
        preview.image_size = (rgba.shape[1], rgba.shape[0])
        preview.image_pixels_float = rgba.ravel()
        return preview.icon_id
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return 0


class VIEW3D_PT_substance_asset_browser(bpy.types.Panel):
    """Painter-style material thumbnails in the dedicated left column."""

    bl_idname = "VIEW3D_PT_substance_asset_browser"
    bl_label = "Materials"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Painter Assets"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        return bool(
            getattr(getattr(context, "scene", None), "substance_painter_mode", False)
            and hasattr(bpy.types.Scene, "open_painter")
        )

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        settings = scene.open_painter
        layout.prop(settings, "asset_category", text="")
        layout.prop(scene, "substance_asset_search", text="", icon="VIEWZOOM")
        try:
            import importlib
            native = importlib.import_module(
                "bl_ext.user_default.open_painter.ui.native"
            )
            entries = native.catalog()
        except Exception as exc:
            layout.label(text=f"Asset library unavailable: {exc}", icon="ERROR")
            return
        category = str(getattr(settings, "asset_category", "ALL"))
        search = str(getattr(scene, "substance_asset_search", "")).strip().casefold()
        grid = layout.grid_flow(columns=2, align=True, even_columns=True)
        shown = 0
        for entry in entries:
            name = str(entry[0])
            kind_category = native.categories.KIND_CATEGORY.get(entry[1], "")
            if category not in {"ALL", kind_category}:
                continue
            if search and search not in name.casefold():
                continue
            tile = grid.column(align=True)
            icon_id = _substance_asset_icon(native, name, entry)
            if icon_id:
                tile.template_icon(icon_value=icon_id, scale=5.0)
            else:
                tile.label(text="", icon="MATERIAL")
            tile.label(text=name)
            button = tile.operator(
                PAINT_OT_apply_substance_asset.bl_idname,
                text="Apply",
                icon="ADD",
            )
            button.entry_key = native.categories.key(entry)
            shown += 1
        if not shown:
            layout.label(text="No matching materials", icon="INFO")


_CLASSES = (
    SubstanceBakeSettings,
    VIEW3D_PT_substance_bake_diffusion,
    PAINT_OT_open_ucupaint_layer_stack,
    PAINT_OT_select_substance_texture_set,
    VIEW3D_PT_substance_texture_sets,
    VIEW3D_PT_substance_layers_and_masks,
    PAINT_OT_painter_shortcut,
    PAINT_OT_quick_mask_shortcut,
    PAINT_OT_import_pbr_material_folder,
    PAINT_OT_apply_substance_asset,
    VIEW3D_PT_substance_asset_browser,
    PAINT_OT_open_painter_view_layout,
    PAINT_OT_open_painter_shortcut,
    PAINT_OT_open_painter_symmetry_axis,
    PAINT_OT_open_painter_camera_control,
    PAINT_OT_open_painter_camera_snap,
    PAINT_OT_open_painter_environment_rotate,
    PAINT_OT_open_painter_brush_adjust,
    PAINT_OT_open_painter_stencil_bypass,
    PAINT_OT_swap_mask_color,
    PAINT_OT_toggle_eraser_brush,
    PAINT_OT_open_painter_mask_from_faces,
    PAINT_OT_smart_uv_mask_from_selection,
    PAINT_OT_enter_substance_mode,
    PAINT_OT_apply_smart_mask,
    PAINT_OT_substance_bake_run,
    PAINT_OT_substance_bake_window,
    PAINT_OT_launch_open_painter_52,
    PAINT_OT_substance_auto_uv_unwrap,
    VIEW3D_PT_substance_painter_mode,
)


def register():
    bpy.app.driver_namespace["ATLAS_OPEN_PAINTER_MAP_BAKER"] = _atlas_open_painter_map_baker
    _register_painter_brush_curve_controls()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.substance_painter_mode = BoolProperty(
        name="Substance Painter Mode",
        default=False,
        description="Activate all Substance Painter-style tools, layers, smart masks, and PBR Texture Paint view",
    )
    bpy.types.Scene.substance_asset_search = bpy.props.StringProperty(
        name="Search materials",
        default="",
    )
    bpy.types.Scene.substance_bake_settings = bpy.props.PointerProperty(type=SubstanceBakeSettings)
    bpy.types.Scene.substance_view_mode = EnumProperty(
        name="3D Channel Preview",
        items=[
            ("MATERIAL", "Material", "Restore and show the original material"),
            ("BASE_COLOR", "Base Color", "Preview the material Base Color channel"),
            ("METALLIC", "Metallic", "Preview the material Metallic channel"),
            ("ROUGHNESS", "Roughness", "Preview the material Roughness channel"),
            ("NORMAL", "Normal", "Preview the material Normal channel"),
            ("HEIGHT", "Height", "Preview a Bump Height input or height texture"),
            ("NORMAL_HEIGHT_MESH", "Normal+Height+Mesh", "Preview the material normal and height with an optional baked ambient-occlusion mesh map"),
            ("MASK", "Mask", "Preview a named mask, opacity or alpha texture"),
            ("MESH_MAP", "Mesh Map", "Preview an available AO, curvature, position, thickness or ID image"),
            ("AO", "Ambient Occlusion", "Preview an ambient occlusion image"),
            ("CURVATURE", "Curvature", "Preview a curvature image"),
            ("POSITION", "Position", "Preview a position image"),
            ("THICKNESS", "Thickness", "Preview a thickness image"),
            ("ID", "ID", "Preview the Open Painter ID map"),
            ("BENT_NORMAL", "Bent Normal", "Preview the Open Painter baked Bent Normal map"),
            ("OPACITY", "Opacity", "Preview the Open Painter baked Opacity map"),
            ("EMISSIVE", "Emissive", "Preview the material Emission channel"),
        ],
        default="MATERIAL",
        update=_update_substance_view_mode,
    )
    bpy.types.Scene.substance_view_status = bpy.props.StringProperty(name="Preview Status", default="Showing material")
    bpy.types.Scene.substance_2d_baked_map = EnumProperty(
        name="2D Mesh Map", items=_open_painter_baked_map_items,
        update=_update_open_painter_baked_map_view,
    )
    bpy.types.Scene.substance_2d_channel = EnumProperty(
        name="2D Material Map",
        items=[
            ("ACTIVE", "Active Paint Image", "Show the current Blender paint canvas"),
            ("BASE_COLOR", "Base Color", "Show the connected Base Color image"),
            ("METALLIC", "Metallic", "Show the connected Metallic image"),
            ("ROUGHNESS", "Roughness", "Show the connected Roughness image"),
            ("NORMAL", "Normal", "Show the connected Normal image"),
            ("HEIGHT", "Height", "Show the connected Height image"),
            ("BENT_NORMAL", "Bent Normal", "Show the registered Open Painter baked Bent Normal map"),
            ("AO", "Ambient Occlusion", "Show a connected AO image"),
            ("CURVATURE", "Curvature", "Show a connected Curvature image"),
            ("POSITION", "Position", "Show a connected Position image"),
            ("THICKNESS", "Thickness", "Show a connected Thickness image"),
            ("ID", "ID", "Show a connected ID map image"),
            ("OPACITY", "Opacity", "Show a connected opacity or mask image"),
            ("EMISSIVE", "Emissive", "Show the connected Emission image"),
        ],
        default="ACTIVE",
        update=_update_substance_2d_channel,
    )
    bpy.types.VIEW3D_HT_header.append(_draw_view3d_header_substance_btn)
    bpy.types.VIEW3D_HT_header.prepend(_draw_open_painter_3d_channel_selector)
    bpy.types.IMAGE_HT_header.prepend(_draw_open_painter_channel_selector)
    bpy.types.VIEW3D_HT_tool_header.append(_draw_open_painter_brush_bar)
    bpy.types.IMAGE_HT_tool_header.append(_draw_open_painter_brush_bar)
    _subscribe_open_painter_channel_refresh()

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new(
            PAINT_OT_launch_open_painter_52.bl_idname,
            type="P",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi_b = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="B",
            value="PRESS",
            ctrl=True,
            shift=True,
        )
        kmi_f8 = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="F8",
            value="PRESS",
        )
        # Painter mappings are scoped to these Blender editor keymaps and every
        # operator polls Substance Mode, preserving Blender behavior elsewhere.
        km_tp = kc.keymaps.new(name="Image Paint", space_type="EMPTY")
        for key in ("Y", "U", "I"):
            kmi_quick = km.keymap_items.new(
                PAINT_OT_quick_mask_shortcut.bl_idname, type=key, value="PRESS"
            )
            kmi_quick.properties.action = key
            _addon_keymaps.append((km, kmi_quick))
        kmi_x = km_tp.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type="X", value="PRESS")
        kmi_x.properties.action = "INVERT_COLOR"
        for key, action in (("LEFT_BRACKET", "BRUSH_SMALLER"), ("RIGHT_BRACKET", "BRUSH_LARGER")):
            kmi_size = km_tp.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type=key, value="PRESS")
            kmi_size.properties.action = action
            _addon_keymaps.append((km_tp, kmi_size))

        for key, action in (
            ("ONE", "TOOL_PAINT"),
            ("TWO", "TOOL_ERASER"),
            ("FOUR", "TOOL_FILL"),
            ("FIVE", "TOOL_SMEAR"),
            ("SIX", "TOOL_CLONE"),
        ):
            kmi_tool = km.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type=key, value="PRESS")
            kmi_tool.properties.action = action
            _addon_keymaps.append((km, kmi_tool))

        for key, shift, action in (
            ("C", False, "CHANNEL_NEXT"),
            ("C", True, "CHANNEL_PREVIOUS"),
            ("B", False, "MAP_NEXT"),
            ("B", True, "MAP_PREVIOUS"),
            ("M", False, "MATERIAL"),
            ("F9", False, "PAINTING"),
        ):
            kmi_shortcut = km.keymap_items.new(
                PAINT_OT_painter_shortcut.bl_idname,
                type=key,
                value="PRESS",
                shift=shift,
            )
            kmi_shortcut.properties.action = action
            _addon_keymaps.append((km, kmi_shortcut))

        # Open Painter native-view bindings are isolated to registered Open Painter areas.
        # Painter 3 is Open Painter's view-planar vector projection brush.
        kmi_projection = km.keymap_items.new(
            PAINT_OT_open_painter_shortcut.bl_idname, type="THREE", value="PRESS"
        )
        kmi_projection.properties.action = "TOOL_PROJECTION"
        _addon_keymaps.append((km, kmi_projection))

        km_image = kc.keymaps.new(name="Image", space_type="IMAGE_EDITOR")
        for key in ("Y", "U", "I"):
            kmi_quick = km_image.keymap_items.new(
                PAINT_OT_quick_mask_shortcut.bl_idname, type=key, value="PRESS"
            )
            kmi_quick.properties.action = key
            _addon_keymaps.append((km_image, kmi_quick))
        open_painter_shortcuts = (
            ("F", False, False, False, "FOCUS_VIEW"),
            ("ONE", False, False, False, "TOOL_PAINT"),
            ("TWO", False, False, False, "TOOL_ERASER"),
            ("FOUR", False, False, False, "TOOL_FILL"),
            ("FIVE", False, False, False, "TOOL_SMEAR"),
            ("SIX", False, False, False, "TOOL_CLONE"),
            ("SEVEN", False, False, False, "TOOL_EYEDROPPER"),
            ("LEFT_BRACKET", False, False, False, "BRUSH_SMALLER"),
            ("RIGHT_BRACKET", False, False, False, "BRUSH_LARGER"),
            ("X", False, False, False, "INVERT_MASK_VALUE"),
            ("F1", False, False, False, "SPLIT_3D_2D"),
            ("F2", False, False, False, "ONLY_3D"),
            ("F3", False, False, False, "ONLY_2D"),
            ("F4", False, False, False, "SWAP_VIEWS"),
            ("C", False, False, False, "CHANNEL_NEXT"),
            ("C", True, False, False, "CHANNEL_PREVIOUS"),
            ("B", False, False, False, "MAP_NEXT"),
            ("B", True, False, False, "MAP_PREVIOUS"),
            ("M", False, False, False, "MATERIAL"),
            ("B", True, True, False, "BAKE"),  # Substance Painter: Ctrl+Shift+B opens bake settings.
            ("F8", False, False, False, "BAKE"),
            ("F9", False, False, False, "PAINTING"),
            ("E", True, True, False, "EXPORT"),
        )
        for keymap in (km, km_image):
            for key, shift, ctrl, alt, action in open_painter_shortcuts:
                kmi_open = keymap.keymap_items.new(
                    PAINT_OT_open_painter_shortcut.bl_idname,
                    type=key,
                    value="PRESS",
                    shift=shift,
                    ctrl=ctrl,
                    alt=alt,
                )
                kmi_open.properties.action = action
                _addon_keymaps.append((keymap, kmi_open))

        # Substance Painter uses S+mouse chords; keep them scoped to registered Open Painter areas.
        stencil_transform_bindings = (
            ("LEFTMOUSE", False, "STENCIL_ROTATE"),
            ("LEFTMOUSE", True, "STENCIL_ROTATE"),
            ("MIDDLEMOUSE", False, "STENCIL_PAN"),
            ("RIGHTMOUSE", False, "STENCIL_SCALE"),
        )
        for keymap in (km, km_image):
            for mouse_button, shift, action in stencil_transform_bindings:
                kmi_stencil = keymap.keymap_items.new(
                    PAINT_OT_open_painter_shortcut.bl_idname,
                    type=mouse_button,
                    value="PRESS",
                    key_modifier="S",
                    shift=shift,
                )
                kmi_stencil.properties.action = action
                _addon_keymaps.append((keymap, kmi_stencil))

        # Painter Alt+mouse orbit, pan, and zoom are scoped to mounted Open Painter 3D views.
        for mouse_button, action in (
            ("LEFTMOUSE", "CAMERA_ORBIT"),
            ("MIDDLEMOUSE", "CAMERA_PAN"),
            ("RIGHTMOUSE", "CAMERA_ZOOM"),
        ):
            kmi_camera = km.keymap_items.new(
                PAINT_OT_open_painter_camera_control.bl_idname,
                type=mouse_button,
                value="PRESS",
                alt=True,
            )
            kmi_camera.properties.action = action
            _addon_keymaps.append((km, kmi_camera))

        # Painter Alt+Shift+LMB snaps 3D camera orbit to 90-degree increments.
        kmi_camera_snap = km.keymap_items.new(
            PAINT_OT_open_painter_camera_snap.bl_idname,
            type="LEFTMOUSE",
            value="PRESS",
            alt=True,
            shift=True,
        )
        _addon_keymaps.append((km, kmi_camera_snap))

        # Substance Painter Shift+RMB rotates the viewport lighting environment.
        kmi_environment = km.keymap_items.new(
            PAINT_OT_open_painter_environment_rotate.bl_idname,
            type="RIGHTMOUSE",
            value="PRESS",
            shift=True,
        )
        _addon_keymaps.append((km, kmi_environment))

        # Painter L toggles the last selected symmetry axis in Open Painter views.
        for keymap in (km, km_image):
            kmi_symmetry = keymap.keymap_items.new(
                PAINT_OT_open_painter_symmetry_axis.bl_idname,
                type="L",
                value="PRESS",
            )
            kmi_symmetry.properties.action = "TOGGLE_ACTIVE"
            _addon_keymaps.append((keymap, kmi_symmetry))

        # Painter Ctrl-drag gestures adjust brush parameters only in mounted Open Painter views.
        for keymap in (km, km_image):
            for mouse_button, action in (
                ("RIGHTMOUSE", "SIZE_HARDNESS"),
                ("LEFTMOUSE", "FLOW_ROTATION"),
            ):
                kmi_adjust = keymap.keymap_items.new(
                    PAINT_OT_open_painter_brush_adjust.bl_idname,
                    type=mouse_button,
                    value="PRESS",
                    ctrl=True,
                )
                kmi_adjust.properties.action = action
                _addon_keymaps.append((keymap, kmi_adjust))

        # Painter N temporarily ignores the active stencil only in Open Painter views.
        for keymap in (km, km_image):
            kmi_bypass = keymap.keymap_items.new(
                PAINT_OT_open_painter_stencil_bypass.bl_idname,
                type="N",
                value="PRESS",
            )
            _addon_keymaps.append((keymap, kmi_bypass))

        # Painter E rotates the active tool. Preserve Blender's native E behavior.
        _addon_keymaps.extend([(km, kmi), (km, kmi_b), (km, kmi_f8), (km_tp, kmi_x)])


def unregister():
    global _substance_asset_preview_collection
    if _substance_asset_preview_collection is not None:
        try:
            bpy.utils.previews.remove(_substance_asset_preview_collection)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
        _substance_asset_preview_collection = None
    if bpy.app.driver_namespace.get("ATLAS_OPEN_PAINTER_MAP_BAKER") is _atlas_open_painter_map_baker:
        del bpy.app.driver_namespace["ATLAS_OPEN_PAINTER_MAP_BAKER"]
    _unsubscribe_open_painter_channel_refresh()
    _restore_all_substance_previews(bpy.context)
    _restore_stencil_temporarily()
    for km, kmi in _addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _addon_keymaps.clear()
    bpy.types.VIEW3D_HT_header.remove(_draw_view3d_header_substance_btn)
    bpy.types.VIEW3D_HT_header.remove(_draw_open_painter_3d_channel_selector)
    bpy.types.IMAGE_HT_header.remove(_draw_open_painter_channel_selector)
    bpy.types.VIEW3D_HT_tool_header.remove(_draw_open_painter_brush_bar)
    bpy.types.IMAGE_HT_tool_header.remove(_draw_open_painter_brush_bar)
    if hasattr(bpy.types.Scene, "substance_bake_settings"):
        del bpy.types.Scene.substance_bake_settings
    if hasattr(bpy.types.Scene, "substance_asset_search"):
        del bpy.types.Scene.substance_asset_search
    if hasattr(bpy.types.Scene, "substance_painter_mode"):
        del bpy.types.Scene.substance_painter_mode
    if hasattr(bpy.types.Scene, "substance_view_mode"):
        del bpy.types.Scene.substance_view_mode
    if hasattr(bpy.types.Scene, "substance_view_status"):
        del bpy.types.Scene.substance_view_status
    if hasattr(bpy.types.Scene, "substance_2d_baked_map"):
        del bpy.types.Scene.substance_2d_baked_map
    if hasattr(bpy.types.Scene, "substance_2d_channel"):
        del bpy.types.Scene.substance_2d_channel
    _unregister_painter_brush_curve_controls()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

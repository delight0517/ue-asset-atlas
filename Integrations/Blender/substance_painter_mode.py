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
import math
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
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, StringProperty

_addon_keymaps = []
_substance_mode_keymaps = []
_active_stencil_bypass = {}
_substance_asset_preview_collection = None


def _sync_substance_keymaps(enabled: bool):
    """Enable Substance Painter shortcuts/navigation only when SP Mode is ON; disable cleanly when OFF."""
    active_flag = bool(enabled)
    for _km, kmi in list(_substance_mode_keymaps):
        try:
            kmi.active = active_flag
        except Exception:
            pass


def _update_substance_painter_mode(self, context):
    enabled = bool(getattr(self, "substance_painter_mode", False))
    if not enabled:
        if hasattr(self, "atlas_polygon_fill_active") and self.atlas_polygon_fill_active:
            self.atlas_polygon_fill_active = False
        _set_polygon_fill_wireframe_overlay(context, False)
    _sync_substance_keymaps(enabled)
    wm = getattr(context, "window_manager", None) or getattr(bpy.context, "window_manager", None)
    if wm is not None:
        for window in wm.windows:
            if window.screen:
                for area in window.screen.areas:
                    area.tag_redraw()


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

def _resolve_latest_blender_exe():
    env_exe = os.environ.get("UE_ASSET_ATLAS_BLENDER52_EXE", "").strip()
    if env_exe and os.path.isfile(env_exe):
        return env_exe
    pf_root = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Blender Foundation")
    if os.path.isdir(pf_root):
        candidates = sorted(
            (d for d in os.listdir(pf_root) if d.startswith("Blender ")),
            reverse=True,
        )
        for d in candidates:
            exe = os.path.join(pf_root, d, "blender.exe")
            if os.path.isfile(exe):
                return exe
    return os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Programs",
        "Blender Foundation",
        "Blender 5.2.5",
        "blender-5.2.5-windows-x64",
        "blender.exe",
    )


BLENDER52_OPEN_PAINTER_EXE = _resolve_latest_blender_exe()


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
        r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\ue_asset_atlas.exe",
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
        prev_mode = obj.mode
        if prev_mode != "EDIT":
            has_sel = any(p.select for p in obj.data.polygons)
            if not has_sel:
                self.report({"WARNING"}, "Paint Mode(면 마스크) 또는 Edit Mode에서 면을 선택한 뒤 실행하세요.")
                return {"CANCELLED"}
            try:
                bpy.ops.object.mode_set(mode="EDIT")
            except Exception as exc:
                self.report({"WARNING"}, f"Edit Mode 전환 실패: {exc}")
                return {"CANCELLED"}
        if not hasattr(bpy.ops, "open_painter") or not hasattr(bpy.ops.open_painter, "mask"):
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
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
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
            return {"FINISHED"}
        except Exception as exc:
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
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


class PAINT_OT_open_painter_mask_from_uv_islands(bpy.types.Operator):
    """Follow connected UV islands of selected mesh faces as an Open Painter layer mask."""

    bl_idname = "paint.open_painter_mask_from_uv_islands"
    bl_label = "Selected UV Island to Painter Layer Mask"
    bl_description = "선택한 면이 속한 UV 아일랜드를 현재 Open Painter 레이어에 UV_ISLAND 마스크로 추가합니다"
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
        prev_mode = obj.mode
        if prev_mode != "EDIT":
            has_sel = any(p.select for p in obj.data.polygons)
            if not has_sel:
                self.report({"WARNING"}, "Paint Mode(면 마스크) 또는 Edit Mode에서 UV 아일랜드 면을 선택한 뒤 실행하세요.")
                return {"CANCELLED"}
            try:
                bpy.ops.object.mode_set(mode="EDIT")
            except Exception as exc:
                self.report({"WARNING"}, f"Edit Mode 전환 실패: {exc}")
                return {"CANCELLED"}
        if not hasattr(bpy.ops, "open_painter") or not hasattr(bpy.ops.open_painter, "mask"):
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
            self.report({"ERROR"}, "Open Painter가 필요합니다. Blender 5.2 이상에서 무료 Open Painter를 활성화하세요.")
            return {"CANCELLED"}

        created_mask_id = None
        previous_active = 0
        layer = None
        texture_set = None
        try:
            from bl_ext.user_default.open_painter.core.layer_stack import active, invalidate
            from bl_ext.user_default.open_painter.core.project_manager import active_set

            texture_set = active_set(context)
            if texture_set is None:
                raise ValueError("먼저 Open Painter에서 이 메시의 Texture Set을 여세요.")
            layer = active(texture_set)
            if layer is None:
                raise ValueError("UV 아일랜드 마스크를 추가할 레이어를 Open Painter Layers에서 선택하세요.")
            if not any(ref.object == obj for ref in texture_set.assignments):
                raise ValueError("현재 메시가 Open Painter Texture Set에 할당되어 있지 않습니다.")

            previous_active = int(layer.active_mask)
            existing_ids = {mask.id for mask in layer.masks}
            result = bpy.ops.open_painter.mask("EXEC_DEFAULT", action="ADD", source="MESH")
            if "FINISHED" not in result:
                raise ValueError("Open Painter가 새 Mesh Mask를 만들지 못했습니다.")
            new_mask = next((mask for mask in layer.masks if mask.id not in existing_ids), None)
            if new_mask is None:
                raise ValueError("Open Painter가 새 마스크를 레이어에 추가하지 않았습니다.")
            created_mask_id = new_mask.id

            new_mask.name = "Selected UV Island"
            new_mask.mesh.kind = "UV_ISLAND"
            new_mask.mesh.object = obj
            new_mask.mesh.island = -1
            invalidate(texture_set)

            from bl_ext.user_default.open_painter.painting.paint_session import synchronize
            synchronize(context, mask=True)
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
            self.report({"INFO"}, "Open Painter 레이어 마스크 생성: Selected UV Island")
            return {"FINISHED"}
        except Exception as exc:
            if prev_mode != "EDIT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass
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


def _atlas_open_painter_active(context, require_layer=True):
    """Resolve active Open Painter (ts, layer, invalidate, synchronize) cleanly."""
    if not hasattr(bpy.ops, "open_painter"):
        raise ValueError("Open Painter 애드온이 활성화되어 있지 않습니다.")
    from bl_ext.user_default.open_painter.core.layer_stack import active, invalidate
    from bl_ext.user_default.open_painter.core.project_manager import active_set
    from bl_ext.user_default.open_painter.painting.paint_session import synchronize

    ts = active_set(context)
    if ts is None:
        raise ValueError("먼저 Open Painter에서 이 메시의 Texture Set을 여세요.")
    layer = active(ts)
    if require_layer and layer is None:
        raise ValueError("Open Painter Layers에서 활성 레이어를 먼저 선택하세요.")
    return ts, layer, invalidate, synchronize


def _atlas_sync_open_painter(context, ts, invalidate, synchronize, *, mask=False):
    invalidate(ts)
    try:
        synchronize(context, mask=mask)
    except Exception:
        pass


def _atlas_has_active_painter_target(context):
    """Allow Top 10 Painter actions whenever Open Painter has an active Texture Set (even if a Decal Empty is selected)."""
    scene = getattr(context, "scene", None)
    op = getattr(scene, "open_painter", None) if scene is not None else None
    if op is not None and len(getattr(op, "texture_sets", ())) > 0:
        return True
    obj = getattr(context, "active_object", None)
    return obj is not None and obj.type == "MESH"


def _atlas_set_paint_brush_grayscale(context, value: float) -> None:
    """Switch active mesh to TEXTURE_PAINT and set primary/secondary brush grayscale color."""
    scene = getattr(context, "scene", None)
    obj = getattr(context, "active_object", None)
    if obj is not None and obj.type == "MESH" and obj.mode != "TEXTURE_PAINT":
        try:
            if obj.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
        except Exception:
            pass
    if scene is None:
        return
    ip = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
    brush = getattr(ip, "brush", None) if ip is not None else None
    if brush is not None:
        v = max(0.0, min(1.0, float(value)))
        inv = 1.0 - v
        try:
            brush.color = (v, v, v)
            brush.secondary_color = (inv, inv, inv)
        except Exception:
            pass
        unified = getattr(ip, "unified_paint_settings", None)
        if unified is not None:
            try:
                unified.color = (v, v, v)
                unified.secondary_color = (inv, inv, inv)
            except Exception:
                pass


class PAINT_OT_atlas_ucupaint_add_masked_layer(bpy.types.Operator):
    """Add a new PBR Fill/Color Layer with a Black Mask and immediately start painting White on the mask."""

    bl_idname = "paint.atlas_ucupaint_add_masked_layer"
    bl_label = "+ Layer + Black Mask (White Brush)"
    bl_description = "새 채색 레이어 + 블랙 마스크를 한 번에 만들고, 즉시 화이트 브러시로 페인팅 모드로 전환합니다"
    bl_options = {"REGISTER", "UNDO"}

    mask_color: EnumProperty(
        name="Mask Color",
        items=[("BLACK", "Black Mask", ""), ("WHITE", "White Mask", "")],
        default="BLACK",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        scene = context.scene
        obj = context.active_object
        if not obj.data.uv_layers:
            _atlas_ensure_uv_for_bake(obj)
        mat = _ensure_material(obj)

        col = tuple(getattr(scene, "atlas_quick_layer_color", (0.85, 0.35, 0.18)))
        layer_num = 1
        if hasattr(bpy.ops.wm, "y_new_layer"):
            _ensure_ucupaint_on_material(mat)
            try:
                yp_node = None
                if getattr(mat, "node_tree", None) is not None:
                    yp_node = next(
                        (
                            n
                            for n in mat.node_tree.nodes
                            if n.type == "GROUP"
                            and getattr(n, "node_tree", None) is not None
                            and getattr(n.node_tree, "yp", None) is not None
                            and getattr(n.node_tree.yp, "is_ypaint_node", False)
                        ),
                        None,
                    )
                if yp_node is not None:
                    existing_names = {l.name for l in yp_node.node_tree.yp.layers}
                    while f"Layer {layer_num}" in existing_names:
                        layer_num += 1
            except Exception:
                pass
            res = bpy.ops.wm.y_new_layer(
                "EXEC_DEFAULT",
                name=f"Layer {layer_num}",
                type="COLOR",
                solid_color=col,
                add_mask=True,
                mask_type="IMAGE",
                mask_color=self.mask_color,
            )
            if "FINISHED" in res:
                _sync_ucupaint_texture_paint_target(context)
                _atlas_set_paint_brush_grayscale(context, 1.0 if self.mask_color == "BLACK" else 0.0)
                self.report(
                    {"INFO"},
                    f"Layer {layer_num} + {self.mask_color} Mask 생성 완료 (화이트 브러시 준비됨)",
                )
                return {"FINISHED"}

        # Fallback: Open Painter if active
        if _open_painter_runtime_ready():
            try:
                bpy.ops.open_painter.layer("EXEC_DEFAULT", action="ADD", source="FILL")
                bpy.ops.paint.atlas_quick_mask_add("EXEC_DEFAULT", mask_mode=self.mask_color)
                _atlas_set_paint_brush_grayscale(context, 1.0 if self.mask_color == "BLACK" else 0.0)
                return {"FINISHED"}
            except Exception as exc:
                self.report({"ERROR"}, f"Open Painter layer creation failed: {exc}")
                return {"CANCELLED"}

        self.report({"ERROR"}, "Ucupaint 또는 Open Painter 애드온이 활성화되어 있어야 합니다.")
        return {"CANCELLED"}


class PAINT_OT_atlas_select_ucupaint_layer(bpy.types.Operator):
    """Select a Ucupaint layer and immediately focus its mask/image for Texture Painting."""

    bl_idname = "paint.atlas_select_ucupaint_layer"
    bl_label = "Select Ucupaint Layer"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(name="Layer Index", min=0)

    def execute(self, context):
        obj = getattr(context, "active_object", None)
        mat = obj.active_material if obj and obj.type == "MESH" else None
        if mat is None:
            return {"CANCELLED"}
        try:
            import importlib
            ucupaint_common = importlib.import_module("ucupaint.common")
            yp_node = ucupaint_common.get_active_ypaint_node(obj=obj, mat=mat)
            if yp_node is None:
                return {"CANCELLED"}
            yp = yp_node.node_tree.yp
            if 0 <= self.index < len(yp.layers):
                yp.active_layer_index = self.index
                layer = yp.layers[self.index]
                if len(layer.masks) > 0:
                    layer.active_mask_index = 0
                    layer.masks[0].active_edit = True
                ucupaint_common.set_active_image_for_editor_and_painting(yp)
                _atlas_set_paint_brush_grayscale(context, 1.0)
                return {"FINISHED"}
        except Exception as exc:
            self.report({"WARNING"}, f"Layer switch failed: {exc}")
        return {"CANCELLED"}


class PAINT_OT_atlas_pack_all_masks(bpy.types.Operator):
    """Pack all painted mask and layer images into the .blend file so nothing is lost."""

    bl_idname = "paint.atlas_pack_all_masks"
    bl_label = "Save / Pack All Masks"
    bl_description = "그린 모든 마스크 및 레이어 이미지를 .blend 파일 내부에 안전하게 저장(Pack)합니다"
    bl_options = {"REGISTER"}

    def execute(self, context):
        packed = 0
        for img in bpy.data.images:
            if img.source == "GENERATED" and img.is_dirty:
                try:
                    img.pack()
                    packed += 1
                except Exception:
                    pass
        try:
            bpy.ops.file.pack_all()
        except Exception:
            pass
        self.report({"INFO"}, f"마스크/텍스처 {packed}개를 .blend에 안전 저장(Pack)했습니다.")
        return {"FINISHED"}


_ATLAS_LAYER_BLEND_ITEMS = [
    ("MIX", "Mix (Normal)", "Standard alpha blend"),
    ("MULTIPLY", "Multiply", "Multiply blend"),
    ("SCREEN", "Screen", "Screen brighten blend"),
    ("OVERLAY", "Overlay", "Overlay contrast blend"),
    ("SOFT_LIGHT", "Soft Light", "Soft Light subtle highlight/shadow blend"),
    ("DODGE", "Highlight (Dodge)", "Color Dodge highlight boost"),
    ("ADD", "Add (Linear Dodge)", "Additive highlight blend"),
    ("LIGHTEN", "Lighten", "Keep brighter pixels"),
    ("DARKEN", "Darken", "Keep darker pixels"),
    ("BURN", "Color Burn", "Color Burn shadow blend"),
    ("LINEAR_LIGHT", "Linear Light", "Linear Light contrast blend"),
    ("DIFFERENCE", "Difference", "Difference blend"),
    ("SUBTRACT", "Subtract", "Subtract blend"),
]


def _blend_rgb_numpy(dst_rgb, src_rgb, blend_type):
    import numpy as np

    b = (blend_type or "MIX").upper()
    if b == "MULTIPLY":
        return dst_rgb * src_rgb
    if b == "SCREEN":
        return 1.0 - (1.0 - dst_rgb) * (1.0 - src_rgb)
    if b == "OVERLAY":
        return np.where(
            dst_rgb < 0.5,
            2.0 * dst_rgb * src_rgb,
            1.0 - 2.0 * (1.0 - dst_rgb) * (1.0 - src_rgb),
        )
    if b == "SOFT_LIGHT":
        return (1.0 - 2.0 * src_rgb) * (dst_rgb * dst_rgb) + 2.0 * src_rgb * dst_rgb
    if b == "DODGE":
        return np.clip(dst_rgb / np.maximum(1.0 - src_rgb, 1e-4), 0.0, 1.0)
    if b == "ADD":
        return np.clip(dst_rgb + src_rgb, 0.0, 1.0)
    if b == "LIGHTEN":
        return np.maximum(dst_rgb, src_rgb)
    if b == "DARKEN":
        return np.minimum(dst_rgb, src_rgb)
    if b == "BURN":
        return 1.0 - np.clip((1.0 - dst_rgb) / np.maximum(src_rgb, 1e-4), 0.0, 1.0)
    if b == "LINEAR_LIGHT":
        return np.clip(dst_rgb + 2.0 * src_rgb - 1.0, 0.0, 1.0)
    if b == "DIFFERENCE":
        return np.abs(dst_rgb - src_rgb)
    if b == "SUBTRACT":
        return np.clip(dst_rgb - src_rgb, 0.0, 1.0)
    return src_rgb


class PAINT_OT_atlas_drop_image_as_layer(bpy.types.Operator):
    """Drop a PNG/JPG directly onto UV Editing to add it as a Photoshop-style Layer or Alpha/Stain Mask."""

    bl_idname = "paint.atlas_drop_image_as_layer"
    bl_label = "Drop Image as Layer / Alpha Mask"
    bl_description = "UV Editing에 드롭한 PNG/JPG를 현재 머티리얼 위에 포토샵 레이어 또는 알파/스테인 마스크로 바로 얹습니다"
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    drop_mode: EnumProperty(
        name="Drop As",
        items=[
            ("LAYER", "Image Layer (위에 얹기)", "현재 텍스처 위에 포토샵 이미지/스테인 레이어로 추가"),
            ("MASK", "Alpha / Stain Mask", "현재 활성 레이어의 알파/스테인 마스크로 추가"),
        ],
        default="LAYER",
        options={"SKIP_SAVE"},
    )
    blend_type: EnumProperty(
        name="Blend",
        items=_ATLAS_LAYER_BLEND_ITEMS,
        default="MIX",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        area = getattr(context, "area", None)
        if obj is not None and obj.type == "MESH":
            return True
        return area is not None and area.type == "VIEW_3D"

    def invoke(self, context, event):
        scene = getattr(context, "scene", None)
        area = getattr(context, "area", None)
        region = getattr(context, "region", None)
        if area is not None and area.type == "VIEW_3D" and region is not None:
            try:
                from bpy_extras import view3d_utils
                rv3d = getattr(area.spaces.active, "region_3d", None)
                if rv3d is not None:
                    coord = (event.mouse_region_x, event.mouse_region_y)
                    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
                    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
                    hit, _loc, _norm, _idx, hit_obj, _mat = scene.ray_cast(
                        context.view_layer.depsgraph, origin, direction
                    )
                    if hit and hit_obj is not None and hit_obj.type == "MESH":
                        bpy.ops.object.select_all(action="DESELECT")
                        hit_obj.select_set(True)
                        context.view_layer.objects.active = hit_obj
            except Exception:
                pass
        if scene is not None:
            self.drop_mode = getattr(scene, "atlas_uv_drop_mode", "LAYER")
            self.blend_type = getattr(scene, "atlas_uv_drop_blend", "MIX")
            if getattr(event, "alt", False):
                self.drop_mode = "MASK"
        if self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not self.filepath or not os.path.isfile(self.filepath):
            self.report({"WARNING"}, "유효한 PNG/JPG 이미지 파일이 아닙니다.")
            return {"CANCELLED"}

        scene = context.scene
        obj = getattr(context, "active_object", None)
        if obj is None or obj.type != "MESH":
            self.report({"WARNING"}, "텍스처를 적용할 메시 오브젝트를 선택하거나 오브젝트 위에 드롭하세요.")
            return {"CANCELLED"}
        if not obj.data.uv_layers:
            _atlas_ensure_uv_for_bake(obj)
        mat = _ensure_material(obj)

        # Preserve any existing plain Principled Base Color image before setting up Ucupaint
        existing_bc_img = None
        has_yp = False
        if getattr(mat, "use_nodes", False) and mat.node_tree is not None:
            for n in mat.node_tree.nodes:
                if n.type == "GROUP" and getattr(getattr(n, "node_tree", None), "yp", None) and n.node_tree.yp.is_ypaint_node:
                    has_yp = True
                    break
            if not has_yp:
                bsdf = next((n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
                if bsdf and "Base Color" in bsdf.inputs and bsdf.inputs["Base Color"].links:
                    src_node = bsdf.inputs["Base Color"].links[0].from_node
                    if src_node.bl_idname == "ShaderNodeTexImage" and getattr(src_node, "image", None) is not None:
                        existing_bc_img = src_node.image

        # 1. Preferred: Ucupaint Photoshop-style Layer / Mask
        if hasattr(bpy.ops.wm, "y_open_image_as_layer") and hasattr(bpy.ops.wm, "y_new_layer_mask"):
            _ensure_ucupaint_on_material(mat)
            if existing_bc_img is not None and hasattr(bpy.ops.wm, "y_open_existing_data_as_layer"):
                try:
                    bpy.ops.wm.y_open_existing_data_as_layer("EXEC_DEFAULT", image_name=existing_bc_img.name)
                except Exception:
                    pass
            try:
                override_kwargs = {}
                if getattr(context, "area", None) is None and getattr(context, "screen", None) is not None:
                    fallback_area = next(
                        (a for a in context.screen.areas if a.type in {"IMAGE_EDITOR", "VIEW_3D"}),
                        context.screen.areas[0] if context.screen.areas else None,
                    )
                    if fallback_area is not None:
                        override_kwargs["area"] = fallback_area
                with context.temp_override(**override_kwargs):
                    dir_path = os.path.dirname(self.filepath)
                    base_name = os.path.basename(self.filepath)
                    if self.drop_mode == "MASK":
                        mask_blend = self.blend_type if self.blend_type in {"MIX", "MULTIPLY", "ADD"} else "MIX"
                        res = bpy.ops.wm.y_new_layer_mask(
                            "EXEC_DEFAULT",
                            type="IMAGE",
                            color_option="BLACK",
                            blend_type=mask_blend,
                        )
                        if "FINISHED" in res:
                            img = bpy.data.images.load(self.filepath, check_existing=True)
                            try:
                                img.colorspace_settings.name = "Non-Color"
                            except Exception:
                                pass
                            yp_node = next(
                                (
                                    n
                                    for n in mat.node_tree.nodes
                                    if n.type == "GROUP"
                                    and getattr(n, "node_tree", None) is not None
                                    and getattr(n.node_tree, "yp", None) is not None
                                    and getattr(n.node_tree.yp, "is_ypaint_node", False)
                                ),
                                None,
                            )
                            if yp_node is not None:
                                yp = yp_node.node_tree.yp
                                lyr = yp.layers[yp.active_layer_index]
                                if len(lyr.masks) > 0:
                                    m_idx = getattr(lyr, "active_mask_index", 0)
                                    m = lyr.masks[m_idx] if 0 <= m_idx < len(lyr.masks) else lyr.masks[0]
                                    m.name = base_name
                                    import importlib
                                    mask_common = importlib.import_module("ucupaint.mask_common")
                                    m_src = mask_common.get_mask_source(m)
                                    if m_src is not None and hasattr(m_src, "image"):
                                        m_src.image = img
                    else:
                        try:
                            res = bpy.ops.wm.y_open_image_as_layer(
                                "EXEC_DEFAULT",
                                filepath=self.filepath,
                                directory=dir_path,
                                files=[{"name": base_name}],
                                blend_type=self.blend_type,
                            )
                        except TypeError:
                            res = bpy.ops.wm.y_open_image_as_layer(
                                "EXEC_DEFAULT",
                                filepath=self.filepath,
                                directory=dir_path,
                                files=[{"name": base_name}],
                                blend_type="MIX",
                            )
                            if "FINISHED" in res:
                                yp_node = next(
                                    (
                                        n
                                        for n in mat.node_tree.nodes
                                        if n.type == "GROUP"
                                        and getattr(n, "node_tree", None) is not None
                                        and getattr(n.node_tree, "yp", None) is not None
                                        and getattr(n.node_tree.yp, "is_ypaint_node", False)
                                    ),
                                    None,
                                )
                                if yp_node is not None:
                                    yp_tree = yp_node.node_tree.yp
                                    lyr = yp_tree.layers[yp_tree.active_layer_index]
                                    for ch in getattr(lyr, "channels", ()):
                                        if getattr(ch, "enable", False) and hasattr(ch, "blend_type"):
                                            try:
                                                ch.blend_type = self.blend_type
                                            except Exception:
                                                pass
                if "FINISHED" in res:
                    _sync_ucupaint_texture_paint_target(context)
                    screen = getattr(context, "screen", None)
                    if screen is not None:
                        for area in screen.areas:
                            if area.type == "VIEW_3D":
                                sp = getattr(area.spaces, "active", None)
                                if sp is not None and getattr(sp.shading, "type", "") == "SOLID":
                                    sp.shading.type = "MATERIAL"
                                area.tag_redraw()
                    fname = os.path.basename(self.filepath)
                    self.report(
                        {"INFO"},
                        f"'{fname}' -> '{obj.name}' Ucupaint {self.drop_mode} ({self.blend_type}) 적용 완료!",
                    )
                    return {"FINISHED"}
            except Exception as exc:
                self.report({"WARNING"}, f"Ucupaint drop fallback: {exc}")

        # 2. Fallback: Alpha-composite directly onto active Image Editor / Paint canvas
        space = getattr(getattr(context, "area", None), "spaces", None)
        active_space = getattr(space, "active", None) if space else None
        target_img = getattr(active_space, "image", None)
        if target_img is None:
            ip = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
            target_img = getattr(ip, "canvas", None) if ip is not None else None
        if target_img is None:
            loaded = bpy.data.images.load(self.filepath, check_existing=True)
            if active_space is not None and hasattr(active_space, "image"):
                active_space.image = loaded
            self.report({"INFO"}, f"Opened '{loaded.name}' in Image Editor.")
            return {"FINISHED"}

        import numpy as np

        src_img = bpy.data.images.load(self.filepath, check_existing=False)
        try:
            tw, th = int(target_img.size[0]), int(target_img.size[1])
            if tw <= 0 or th <= 0:
                return {"CANCELLED"}
            if int(src_img.size[0]) != tw or int(src_img.size[1]) != th:
                src_img.scale(tw, th)
            dst_px = np.empty(tw * th * 4, dtype=np.float32)
            src_px = np.empty(tw * th * 4, dtype=np.float32)
            target_img.pixels.foreach_get(dst_px)
            src_img.pixels.foreach_get(src_px)
            dst = dst_px.reshape((th, tw, 4))
            src = src_px.reshape((th, tw, 4))
            alpha = src[:, :, 3:4]
            if self.drop_mode == "MASK":
                luma = 0.2126 * src[:, :, 0:1] + 0.7152 * src[:, :, 1:2] + 0.0722 * src[:, :, 2:3]
                out = np.concatenate([dst[:, :, :3] * luma, dst[:, :, 3:4]], axis=2)
            else:
                blended_rgb = _blend_rgb_numpy(dst[:, :, :3], src[:, :, :3], self.blend_type)
                out_rgb = blended_rgb * alpha + dst[:, :, :3] * (1.0 - alpha)
                out_a = np.maximum(dst[:, :, 3:4], alpha)
                out = np.concatenate([out_rgb, out_a], axis=2)
            target_img.pixels.foreach_set(out.ravel())
            target_img.update()
            self.report({"INFO"}, f"Composited '{os.path.basename(self.filepath)}' onto '{target_img.name}'.")
            return {"FINISHED"}
        finally:
            bpy.data.images.remove(src_img)


if hasattr(bpy.types, "FileHandler"):
    class IMAGE_FH_atlas_drop_layer(bpy.types.FileHandler):
        """Intercept PNG/JPG OS drag-and-drop over UV/Image Editor to add as Layer or Mask."""

        bl_idname = "IMAGE_FH_atlas_drop_layer"
        bl_label = "Drop Image as Layer / Alpha Mask"
        bl_import_operator = "paint.atlas_drop_image_as_layer"
        bl_file_extensions = ".png;.jpg;.jpeg;.tga;.bmp;.tif;.tiff;.webp;.exr"

        @classmethod
        def poll_drop(cls, context):
            area = getattr(context, "area", None)
            scene = getattr(context, "scene", None)
            obj = getattr(context, "active_object", None)
            if scene is None or not getattr(scene, "atlas_uv_drop_as_layer", True):
                return False
            if area is None:
                return False
            if area.type == "IMAGE_EDITOR":
                return obj is not None and obj.type == "MESH"
            if area.type == "VIEW_3D":
                return True
            return False
else:
    IMAGE_FH_atlas_drop_layer = None


def _draw_image_editor_drop_bar(self, context):
    """Show UV Editing Drop-as-Layer / Alpha Mask controls in Image Editor header."""
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "atlas_uv_drop_as_layer"):
        return
    row = self.layout.row(align=True)
    row.prop(scene, "atlas_uv_drop_as_layer", text="UV Drop", icon="IMAGE_DATA", toggle=True)
    if scene.atlas_uv_drop_as_layer:
        row.prop(scene, "atlas_uv_drop_mode", text="")
        row.prop(scene, "atlas_uv_drop_blend", text="")
        row.operator(PAINT_OT_atlas_drop_image_as_layer.bl_idname, text="", icon="FILE_FOLDER")


class PAINT_OT_atlas_quick_mask_add(bpy.types.Operator):
    """Add a native Black or White Paint Mask to the active Open Painter or Ucupaint layer."""

    bl_idname = "paint.atlas_quick_mask_add"
    bl_label = "Add Black/White Mask"
    bl_description = "활성 레이어에 Black Mask 또는 White Mask를 1클릭으로 추가합니다"
    bl_options = {"REGISTER", "UNDO"}

    mask_mode: EnumProperty(
        name="Mask Mode",
        items=[
            ("BLACK", "Black Mask (모두 가리기)", "검정 마스크(0)를 추가해 붓/생성기로 원하는 부분만 드러냅니다"),
            ("WHITE", "White Mask (모두 보이기)", "흰색 마스크(1)를 추가해 붓으로 원하는 부분을 지웁니다"),
        ],
        default="BLACK",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return _atlas_has_active_painter_target(context) or (obj is not None and obj.type == "MESH")

    def execute(self, context):
        if _open_painter_runtime_ready():
            try:
                ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
                existing_ids = {m.id for m in layer.masks}
                result = bpy.ops.open_painter.mask(
                    "EXEC_DEFAULT",
                    action="ADD",
                    source="PAINT",
                    black=(self.mask_mode == "BLACK"),
                )
                if "FINISHED" not in result:
                    raise ValueError("Open Painter가 새 Paint Mask를 만들지 못했습니다.")
                new_mask = next((m for m in layer.masks if m.id not in existing_ids), None)
                if new_mask is not None:
                    new_mask.name = "Black Mask" if self.mask_mode == "BLACK" else "White Mask"
                _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=True)
                _atlas_set_paint_brush_grayscale(context, 1.0 if self.mask_mode == "BLACK" else 0.0)
                self.report({"INFO"}, f"{self.mask_mode} 마스크를 '{layer.name}'에 추가했습니다.")
                return {"FINISHED"}
            except Exception as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}

        if hasattr(bpy.ops.wm, "y_new_layer_mask"):
            obj = context.active_object
            mat = _ensure_material(obj)
            _ensure_ucupaint_on_material(mat)
            try:
                res = bpy.ops.wm.y_new_layer_mask(
                    "EXEC_DEFAULT",
                    type="IMAGE",
                    color_option=self.mask_mode,
                )
                if "FINISHED" in res:
                    _sync_ucupaint_texture_paint_target(context)
                    _atlas_set_paint_brush_grayscale(context, 1.0 if self.mask_mode == "BLACK" else 0.0)
                    self.report({"INFO"}, f"Ucupaint {self.mask_mode} 마스크 추가 완료 (브러시 자동 세팅)")
                    return {"FINISHED"}
            except Exception as exc:
                self.report({"ERROR"}, f"Ucupaint mask failed: {exc}")
                return {"CANCELLED"}

        self.report({"ERROR"}, "Ucupaint 또는 Open Painter가 필요합니다.")
        return {"CANCELLED"}


class PAINT_OT_open_painter_mask_from_color_id(bpy.types.Operator):
    """Create a Substance-style Color Selection mask bound to an ID color on the active layer."""

    bl_idname = "paint.open_painter_mask_from_color_id"
    bl_label = "Color Selection (ID Mask)"
    bl_description = "Color ID 맵 기반 Color Selection 마스크(MATERIAL_ID)를 현재 Open Painter 레이어에 추가합니다"
    bl_options = {"REGISTER", "UNDO"}

    id_color: FloatVectorProperty(
        name="ID Color",
        size=3,
        subtype="COLOR",
        min=0.0,
        max=1.0,
        default=(1.0, 0.0, 0.0),
    )
    tolerance: FloatProperty(
        name="Tolerance",
        min=0.001,
        max=1.0,
        default=0.08,
    )

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        try:
            ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
            existing_ids = {m.id for m in layer.masks}
            result = bpy.ops.open_painter.mask("EXEC_DEFAULT", action="ADD", source="GENERATOR")
            if "FINISHED" not in result:
                raise ValueError("Open Painter가 Generator Mask를 만들지 못했습니다.")
            new_mask = next((m for m in layer.masks if m.id not in existing_ids), None)
            if new_mask is None:
                raise ValueError("새 Color Selection 마스크가 레이어에 추가되지 않았습니다.")
            new_mask.name = "Color Selection"
            new_mask.generator = "MATERIAL_ID"
            new_mask.id_color = (
                float(self.id_color[0]),
                float(self.id_color[1]),
                float(self.id_color[2]),
            )
            if hasattr(new_mask, "contrast"):
                new_mask.contrast = max(0.01, min(20.0, 0.5 / max(0.005, float(self.tolerance))))
            _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=True)
            self.report({"INFO"}, f"Color Selection 마스크 생성 완료 ({tuple(round(c, 2) for c in new_mask.id_color)})")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_create_smart_material(bpy.types.Operator):
    """Save the active layer folder (or full Texture Set) as a portable .openpaintmaterial."""

    bl_idname = "paint.atlas_create_smart_material"
    bl_label = "Create Smart Material"
    bl_description = "선택한 폴더(또는 Texture Set 전체)를 .openpaintmaterial 스마트 머티리얼로 저장합니다"
    bl_options = {"REGISTER", "UNDO"}

    material_name: StringProperty(name="Name", default="Atlas Smart Material")
    filepath: StringProperty(name="File Path", subtype="FILE_PATH", default="")
    save_selected_folder: BoolProperty(name="Active Folder Only", default=True)

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        import re as _re
        import tempfile as _tempfile
        from pathlib import Path as _Path

        try:
            ts, layer, _invalidate, _synchronize = _atlas_open_painter_active(context, require_layer=False)
            from bl_ext.user_default.open_painter.smart_materials.serializer import save as save_smart_material

            root_id = layer.id if (self.save_selected_folder and layer is not None and layer.type == "FOLDER") else None
            module_meta = {"id": f"atlas_{layer.id}", "version": 1, "name": self.material_name or layer.name} if root_id else None
            if self.filepath:
                dest = _Path(bpy.path.abspath(self.filepath))
                if dest.exists():
                    dest.unlink()
            else:
                slug = _re.sub(r"[^A-Za-z0-9_.-]+", "_", self.material_name or ts.name).strip("._") or "AtlasSmartMaterial"
                out_dir = _Path(_tempfile.gettempdir()) / "atlas_smart_materials"
                out_dir.mkdir(parents=True, exist_ok=True)
                dest = out_dir / f"{slug}.openpaintmaterial"
                idx = 1
                while dest.exists():
                    dest = out_dir / f"{slug}_{idx:02d}.openpaintmaterial"
                    idx += 1

            saved_path = save_smart_material(ts, dest, root_id=root_id, module=module_meta)
            context.scene["atlas_last_smart_material_path"] = str(saved_path)
            self.report({"INFO"}, f"Smart Material 저장 완료: {saved_path}")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_load_smart_material(bpy.types.Operator):
    """Load a portable .openpaintmaterial preset onto the active Texture Set."""

    bl_idname = "paint.atlas_load_smart_material"
    bl_label = "Load Smart Material"
    bl_description = "저장된 .openpaintmaterial 스마트 머티리얼을 현재 Texture Set에 불러옵니다"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(name="File Path", subtype="FILE_PATH", default="")

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        from pathlib import Path as _Path

        try:
            ts, _layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=False)
            from bl_ext.user_default.open_painter.smart_materials.loader import apply as load_smart_material

            raw_path = self.filepath or context.scene.get("atlas_last_smart_material_path", "")
            if not raw_path:
                raise ValueError("불러올 .openpaintmaterial 경로가 없습니다.")
            src = _Path(bpy.path.abspath(str(raw_path)))
            if not src.exists():
                raise ValueError(f"Smart Material 파일을 찾을 수 없습니다: {src}")

            roots = load_smart_material(ts, src)
            _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=False)
            self.report({"INFO"}, f"Smart Material 로드 완료: {len(roots)}개 루트 레이어 ({src.name})")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_toggle_triplanar(bpy.types.Operator):
    """Switch active Fill layer channels (or active mask) between UV and Tri-Planar projection."""

    bl_idname = "paint.atlas_toggle_triplanar"
    bl_label = "Toggle Tri-Planar Projection"
    bl_description = "활성 Fill 레이어의 투영 모드를 UV와 심리스 Tri-Planar 사이에서 전환합니다"
    bl_options = {"REGISTER", "UNDO"}

    mode: EnumProperty(
        name="Projection Mode",
        items=[
            ("TOGGLE", "Toggle UV/Triplanar", "UV ↔ Tri-Planar 전환"),
            ("TRIPLANAR", "Force Triplanar", "Tri-Planar 투영 강제 적용"),
            ("UV", "Force UV", "UV 투영 강제 적용"),
        ],
        default="TOGGLE",
    )
    triplanar_hardness: FloatProperty(name="Hardness", min=1.0, max=64.0, default=4.0)

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        try:
            ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
            if layer.type == "FILL" and len(layer.channels) > 0:
                current = getattr(layer.channels[0], "projection", "UV")
                target_proj = ("TRIPLANAR" if current != "TRIPLANAR" else "UV") if self.mode == "TOGGLE" else self.mode
                if hasattr(layer.channels[0], "fill_projection"):
                    layer.channels[0].fill_projection = target_proj
                    layer.channels[0].fill_triplanar_hardness = float(self.triplanar_hardness)
                for ch in layer.channels:
                    ch.projection = target_proj
                    if hasattr(ch, "triplanar_hardness"):
                        ch.triplanar_hardness = float(self.triplanar_hardness)
                _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=False)
                self.report({"INFO"}, f"'{layer.name}' Projection -> {target_proj} (Hardness {self.triplanar_hardness:.1f})")
                return {"FINISHED"}
            if layer.masks:
                idx = max(0, min(int(layer.active_mask), len(layer.masks) - 1))
                mask = layer.masks[idx]
                current = getattr(mask, "projection", "UV")
                target_proj = ("TRIPLANAR" if current != "TRIPLANAR" else "UV") if self.mode == "TOGGLE" else self.mode
                mask.projection = target_proj
                mask.triplanar_hardness = float(self.triplanar_hardness)
                _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=True)
                self.report({"INFO"}, f"Mask '{mask.name}' Projection -> {target_proj}")
                return {"FINISHED"}
            raise ValueError("Tri-Planar 전환은 Fill 레이어 또는 마스크가 있는 레이어에서 사용 가능합니다.")
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_add_anchor_point(bpy.types.Operator):
    """Add an Anchor Point to the active layer mask stack or channel filters."""

    bl_idname = "paint.atlas_add_anchor_point"
    bl_label = "Add Anchor Point"
    bl_description = "다른 레이어나 스마트 마스크가 참조할 수 있는 Anchor Point를 추가합니다"
    bl_options = {"REGISTER", "UNDO"}

    target: EnumProperty(
        name="Anchor Target",
        items=[
            ("MASK", "Mask Stack Anchor", "마스크 스택의 현재 위치를 Anchor Point로 발행"),
            ("CHANNEL", "Channel Filters Anchor", "채널 필터 스택의 현재 위치를 Anchor Point로 발행"),
        ],
        default="MASK",
    )
    anchor_name: StringProperty(name="Anchor Name", default="")

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        try:
            ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
            if self.target == "CHANNEL" and layer.type == "FOLDER":
                raise ValueError("Channel Anchor Point는 Paint 또는 Fill 레이어에서 추가하세요.")
            op_action = "ADD_MASK" if self.target == "MASK" else "ADD_CHANNEL"
            result = bpy.ops.open_painter.anchor("EXEC_DEFAULT", action=op_action)
            if "FINISHED" not in result:
                raise ValueError("Open Painter Anchor Point 생성에 실패했습니다.")
            if self.anchor_name:
                if self.target == "MASK" and layer.masks:
                    layer.masks[layer.active_mask].name = self.anchor_name
                else:
                    from bl_ext.user_default.open_painter.core.layer_stack import channel_for
                    project = context.scene.open_painter
                    key = project.paint_channel if layer.type == "PAINT" else project.properties_channel
                    prop = channel_for(layer, key)
                    if prop is not None and prop.effects:
                        prop.effects[prop.active_effect].name = self.anchor_name
            _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=(self.target == "MASK"))
            self.report({"INFO"}, f"Anchor Point ({self.target}) 추가 완료")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_add_filter_effect(bpy.types.Operator):
    """Add an Open Painter Filter (Levels / Blur / HSL / Sharpen / Slope Blur) cleanly."""

    bl_idname = "paint.atlas_add_filter_effect"
    bl_label = "Add Filter Effect"
    bl_description = "활성 레이어 또는 마스크 스택에 Levels / Blur / HSL / Sharpen / Slope Blur 필터를 추가합니다"
    bl_options = {"REGISTER", "UNDO"}

    filter_kind: EnumProperty(
        name="Filter",
        items=[
            ("LEVELS", "Levels (레벨 보정)", "명암/감마 리매핑"),
            ("BLUR", "Blur (블러)", "표면/이미지 블러"),
            ("HSL", "HSL (색상/채도/명도)", "색상/채도/명도 조정"),
            ("SHARPEN", "Sharpen (선명화)", "언샤프 마스크 디테일 강조"),
            ("SLOPE_BLUR", "Slope Blur (슬로프 블러)", "노이즈/높이 경사 기반 브러시 왜곡 블러"),
        ],
        default="LEVELS",
    )
    on_mask: BoolProperty(name="Apply on Mask Stack", default=False)

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        try:
            ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
            if not self.on_mask and layer.type == "FOLDER":
                raise ValueError("채널 필터는 Paint 또는 Fill 레이어에서 추가하거나 Apply on Mask Stack을 켜세요.")
            target = "MASK" if self.on_mask else "CHANNEL"
            result = bpy.ops.open_painter.choose_filter(
                "EXEC_DEFAULT",
                choice=self.filter_kind,
                target=target,
                create=True,
            )
            if "FINISHED" not in result:
                raise ValueError(f"Open Painter 필터 '{self.filter_kind}' 추가에 실패했습니다.")
            _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=self.on_mask)
            self.report({"INFO"}, f"필터 '{self.filter_kind}' ({target}) 추가 완료")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_add_decal_layer(bpy.types.Operator):
    """Create a 3D Decal Empty + Decal-projected Fill Layer."""

    bl_idname = "paint.atlas_add_decal_layer"
    bl_label = "Add 3D Decal Layer"
    bl_description = "3D 뷰포트에서 이동/회전/크기 조절 가능한 Decal Empty와 데칼 Fill 레이어를 생성합니다"
    bl_options = {"REGISTER", "UNDO"}

    decal_name: StringProperty(name="Decal Name", default="Atlas_Decal")
    size: FloatProperty(name="Size", default=0.5, min=0.01, subtype="DISTANCE", unit="LENGTH")
    image_name: StringProperty(name="Image", default="")

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        try:
            ts, _layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=False)
            result = bpy.ops.open_painter.decal(
                "EXEC_DEFAULT",
                action="ADD",
                name=self.decal_name,
                image=self.image_name,
                size=float(self.size),
            )
            if "FINISHED" not in result:
                raise ValueError("Open Painter Decal 레이어 생성에 실패했습니다.")
            _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=False)
            self.report({"INFO"}, f"Decal 레이어 '{self.decal_name}' 생성 완료")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class PAINT_OT_atlas_quick_export_preset(bpy.types.Operator):
    """Export evaluated PBR maps using Open Painter channel-packed engine presets (UE5 / Unity / glTF / Blender)."""

    bl_idname = "paint.atlas_quick_export_preset"
    bl_label = "Quick Export Preset"
    bl_description = "UE5(ORM+DX) / Unity URP / glTF 2.0 / Blender 프리셋으로 PBR 텍스처를 내보냅니다"
    bl_options = {"REGISTER", "UNDO"}

    preset: EnumProperty(
        name="Preset",
        items=[
            ("UNREAL", "Unreal Engine 5 (ORM + DX)", "BaseColor, Normal(DX), OcclusionRoughnessMetallic"),
            ("UNITY_URP", "Unity URP", "BaseMap, MetallicSmoothness, Normal(GL)"),
            ("GLTF", "glTF 2.0", "BaseColorOpacity, ORM, Normal(GL)"),
            ("BLENDER", "Blender PBR", "Separate PBR channels (OpenGL Normal + Height)"),
        ],
        default="UNREAL",
    )
    export_dir: StringProperty(name="Directory", subtype="DIR_PATH", default="")
    overwrite: BoolProperty(name="Overwrite", default=True)

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        import tempfile as _tempfile
        from pathlib import Path as _Path

        try:
            ts, _layer, _invalidate, _synchronize = _atlas_open_painter_active(context, require_layer=False)
            from bl_ext.user_default.open_painter.export.exporter import export as run_export

            raw_dir = self.export_dir or ts.export.directory
            if raw_dir:
                out_dir = _Path(bpy.path.abspath(raw_dir))
            elif bpy.data.filepath:
                out_dir = _Path(bpy.path.abspath("//exports"))
            else:
                out_dir = _Path(_tempfile.gettempdir()) / "atlas_painter_exports"
            out_dir.mkdir(parents=True, exist_ok=True)

            ts.export.follow_target = False
            ts.export.preset = self.preset
            ts.export.file_format = "PNG"
            ts.export.directory = str(out_dir)

            paths = run_export(context, ts, ts.export, directory=out_dir, overwrite=self.overwrite)
            context.scene["atlas_last_export_paths"] = "|".join(str(p) for p in paths)
            self.report({"INFO"}, f"{self.preset} 내보내기 완료: {len(paths)}개 파일 → {out_dir}")
            return {"FINISHED"}
        except Exception as exc:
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
    has_dock_panel = (
        getattr(bpy.types, "OP_PT_properties_painter_dock", None) is not None
        or getattr(bpy.types, "PROPERTIES_PT_substance_painter_dock", None) is not None
    )
    return bool(
        screen is not None
        and has_dock_panel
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
    """Hide Blender's bottom shelf in auxiliary panes; keep the main 3D Painter shelf."""
    if screen is None:
        return
    target_window = getattr(bpy.context, "window", None) or next(
        (window for window in bpy.context.window_manager.windows if window.screen == screen),
        None,
    )
    scene = target_window.scene if target_window is not None else bpy.context.scene
    if not getattr(scene, "substance_painter_mode", False):
        return
    views = sorted(
        (area for area in screen.areas if area.type == "VIEW_3D"),
        key=lambda area: (area.x, -area.width),
    )
    asset_view = views[0] if len(views) > 1 else None
    for area in screen.areas:
        if area.type not in {"VIEW_3D", "IMAGE_EDITOR"}:
            continue
        if area.type == "VIEW_3D" and _open_painter_area_registered(area):
            continue
        space = next((item for item in area.spaces if item.type == area.type), None)
        if space is None or not hasattr(space, "show_region_asset_shelf"):
            continue
        want_shelf = (area.type == "VIEW_3D") and (area != asset_view)
        try:
            if space.show_region_asset_shelf != want_shelf and target_window is not None:
                with bpy.context.temp_override(window=target_window, screen=screen, area=area):
                    space.show_region_asset_shelf = want_shelf
            area.tag_redraw()
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            print("SUBSTANCE_SHELF_STATE_ERR:", area.type, repr(exc))


def _hide_substance_2d_sidebar(screen, window=None):
    """Keep the shared Painter dock in 3D; prevent its duplicate in the 2D canvas."""
    if screen is None:
        return
    target_window = window or getattr(bpy.context, "window", None) or next(
        (w for w in bpy.context.window_manager.windows if w.screen == screen),
        None,
    )
    if target_window is None:
        return
    for area in screen.areas:
        if area.type != "IMAGE_EDITOR":
            continue
        space = next((item for item in area.spaces if item.type == "IMAGE_EDITOR"), None)
        if space is not None and getattr(space, "show_region_ui", False):
            with bpy.context.temp_override(window=target_window, screen=screen, area=area):
                space.show_region_ui = False
                area.tag_redraw()


def _show_substance_painter_sidebar(screen, window=None):
    """Show the Painter asset grid in the dedicated left 3D pane."""
    if screen is None:
        return
    target_window = window or getattr(bpy.context, "window", None) or next(
        (w for w in bpy.context.window_manager.windows if w.screen == screen),
        None,
    )
    views = sorted(
        (area for area in screen.areas if area.type == "VIEW_3D"),
        key=lambda area: (area.x, -area.width),
    )
    asset_view = views[0] if views else None
    for area in views:
        space = next((item for item in area.spaces if item.type == "VIEW_3D"), None)
        show_sidebar = (area == asset_view) and (
            len(views) > 1 or not _substance_properties_dock_available(screen)
        )
        if space is not None and target_window is not None:
            with bpy.context.temp_override(window=target_window, screen=screen, area=area):
                if getattr(space, "show_region_ui", False) != show_sidebar:
                    space.show_region_ui = show_sidebar
                if area == asset_view:
                    try:
                        if hasattr(space, "show_gizmo"):
                            space.show_gizmo = False
                        if hasattr(space, "show_region_toolbar"):
                            space.show_region_toolbar = False
                        if hasattr(space, "show_region_asset_shelf"):
                            space.show_region_asset_shelf = False
                        if hasattr(space, "show_region_tool_header"):
                            space.show_region_tool_header = False
                        if hasattr(space, "show_region_header") and len(views) > 1:
                            space.show_region_header = False
                    except (AttributeError, RuntimeError, TypeError, ValueError):
                        pass
            if area == asset_view:
                try:
                    space.overlay.show_overlays = False
                    space.shading.type = "SOLID"
                except (AttributeError, RuntimeError, TypeError, ValueError):
                    pass
            elif area != asset_view and space is not None:
                try:
                    space.overlay.show_floor = False
                    space.overlay.show_axis_x = False
                    space.overlay.show_axis_y = False
                    space.overlay.show_cursor = False
                    space.shading.type = "MATERIAL"
                    space.shading.use_scene_lights = False
                    space.shading.use_scene_world = False
                    if hasattr(space.shading, "studiolight_intensity"):
                        space.shading.studiolight_intensity = 1.15
                    if hasattr(space.shading, "studiolight_background_alpha"):
                        space.shading.studiolight_background_alpha = 0.0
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
        _hide_substance_2d_sidebar(target, window)
        _ensure_open_painter_2d_image(window, target)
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
            target_window = getattr(bpy.context, "window", None) or next(
                (w for w in bpy.context.window_manager.windows if w.screen == screen),
                None,
            )
            for space in main_v3d.spaces:
                if space.type == "VIEW_3D":
                    space.shading.type = "MATERIAL"
                    space.shading.use_scene_lights = False
                    space.shading.use_scene_world = False
                    if hasattr(space.shading, "studiolight_intensity"):
                        space.shading.studiolight_intensity = 1.15
                    if hasattr(space.shading, "studiolight_background_alpha"):
                        space.shading.studiolight_background_alpha = 0.0
                    try:
                        space.overlay.show_floor = False
                        space.overlay.show_axis_x = False
                        space.overlay.show_axis_y = False
                        space.overlay.show_cursor = False
                    except Exception:
                        pass
                    if target_window is not None:
                        with bpy.context.temp_override(window=target_window, screen=screen, area=main_v3d):
                            space.show_region_ui = not _substance_properties_dock_available(screen)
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

    # Also ensure at least one Properties editor on the right is switched to PHYSICS (Painter Dock).
    right_properties = [
        area for area in screen.areas
        if area.type == "PROPERTIES"
        and area.x >= main_v3d.x + main_v3d.width
    ]
    all_properties = [area for area in screen.areas if area.type == "PROPERTIES"]
    painter_docks = [
        area for area in all_properties
        if any(
            space.type == "PROPERTIES" and space.context == "PHYSICS"
            for space in area.spaces
        )
    ]
    if not painter_docks:
        target_prop = (
            max(right_properties, key=lambda area: area.width * area.height)
            if right_properties
            else (max(all_properties, key=lambda area: area.width * area.height) if all_properties else None)
        )
        if target_prop is not None:
            try:
                for space in target_prop.spaces:
                    if space.type == "PROPERTIES":
                        space.context = "PHYSICS"
                painter_docks = [target_prop]
            except Exception as exc:
                print("SUBSTANCE_PROPERTIES_CONTEXT_ERR:", repr(exc))
    extras = [area for area in all_properties if area not in painter_docks]
    if painter_docks and extras:
        extra = min(extras, key=lambda area: area.width * area.height)
        if _close_area(extra):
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
        and _substance_properties_dock_available(screen)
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
            if hasattr(scene, "atlas_polygon_fill_active"):
                scene.atlas_polygon_fill_active = (self.action == "TOOL_FILL")
            _set_polygon_fill_wireframe_overlay(context, self.action == "TOOL_FILL")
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
            if hasattr(scene, "atlas_polygon_fill_value"):
                scene.atlas_polygon_fill_value = (
                    0.0 if float(scene.atlas_polygon_fill_value) >= 0.5 else 1.0
                )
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
        open_painter_active = False
        if bpy.app.version >= (5, 2, 0):
            if not _open_painter_runtime_ready():
                try:
                    addon_utils.enable("bl_ext.user_default.open_painter", default_set=True, persistent=True)
                except Exception:
                    pass
            open_painter_ops = getattr(bpy.ops, "open_painter", None)
            if open_painter_ops is not None and hasattr(open_painter_ops, "workspace"):
                open_painter_active = True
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
        if obj is not None and obj.type == "MESH" and not open_painter_active:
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
    """Apply Substance Painter-style Smart Mask (Edge Wear / AO Dirt / Top Dust / Rust Grunge)"""

    bl_idname = "paint.apply_smart_mask"
    bl_label = "Apply Smart Mask"
    bl_options = {"REGISTER", "UNDO"}

    mask_type: EnumProperty(
        name="Mask Type",
        items=[
            ("EDGE_WEAR", "Edge Wear (곡률 엣지 마모)", "곡률/Pointiness 기반 금속·엣지 마모 스마트 마스크"),
            ("AO_DIRT", "AO / Crevice Dirt (틈새 먼지)", "Ambient Occlusion 기반 틈새 먼지/음영 마스크"),
            ("DUST", "Top Dust (상단 먼지)", "World Normal 상단 누적 먼지 스마트 마스크"),
            ("RUST_GRUNGE", "Rust / Grunge Noise (녹/얼룩)", "Procedural/Rust 기반 녹·얼룩 마스크"),
            ("UV_ISLAND", "UV Island (UV 아일랜드 마스크)", "UV Island ID 맵 기반 아일랜드별 스마트 마스크"),
        ],
        default="EDGE_WEAR",
    )

    @classmethod
    def poll(cls, context):
        return _atlas_has_active_painter_target(context)

    def execute(self, context):
        obj = context.active_object
        if hasattr(bpy.ops, "open_painter") and hasattr(bpy.ops.open_painter, "mask"):
            try:
                ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=True)
                if self.mask_type == "UV_ISLAND":
                    has_uv_island_map = any(
                        m.kind == "UV_ISLAND" and m.image is not None for m in ts.baked_maps
                    )
                    if not has_uv_island_map and hasattr(bpy.ops.open_painter, "bake_selected"):
                        ts.bake.uv_island = True
                        bpy.ops.open_painter.bake_selected("EXEC_DEFAULT")
                generator_map = {
                    "EDGE_WEAR": ("EDGE_WEAR", "MG Edge Wear"),
                    "AO_DIRT": ("DIRT", "MG Dirt"),
                    "DUST": ("DUST", "MG Top Dust"),
                    "RUST_GRUNGE": ("RUST", "MG Rust Grunge"),
                    "UV_ISLAND": ("UV_ISLAND", "MG UV Island"),
                }
                gen_kind, mask_label = generator_map.get(self.mask_type, ("EDGE_WEAR", "MG Edge Wear"))
                existing_ids = {m.id for m in layer.masks}
                result = bpy.ops.open_painter.mask("EXEC_DEFAULT", action="ADD", source="GENERATOR")
                if "FINISHED" in result:
                    new_mask = next((m for m in layer.masks if m.id not in existing_ids), None)
                    if new_mask is not None:
                        new_mask.name = mask_label
                        new_mask.generator = gen_kind
                        _atlas_sync_open_painter(context, ts, invalidate, synchronize, mask=True)
                        self.report({"INFO"}, f"Open Painter Smart Mask '{gen_kind}' 적용 완료")
                        return {"FINISHED"}
            except Exception:
                pass
        mat = _ensure_material(obj)
        _create_smart_mask_nodes(mat, self.mask_type)
        self.report({"INFO"}, f"스마트 마스크 '{self.mask_type}' 노드를 적용했습니다.")
        return {"FINISHED"}


def _atlas_polygon_fill_resolve_target(context):
    """Resolve the active mask/paint image for Substance-style Polygon Fill."""
    scene = getattr(context, "scene", None)
    if scene is None:
        return None, "NONE", None
    if _open_painter_runtime_ready():
        try:
            project = getattr(scene, "open_painter", None)
            ts, layer, invalidate, synchronize = _atlas_open_painter_active(context, require_layer=False)
            if project is not None and getattr(project, "paint_image", None) is not None:
                return project.paint_image, "OPEN_PAINTER", ts
            if layer is not None:
                if getattr(project, "paint_mask", False) and getattr(layer, "masks", None):
                    mask_id = getattr(project, "paint_mask_id", "")
                    m = next((item for item in layer.masks if item.id == mask_id), None)
                    if m is not None and getattr(m, "image", None) is not None:
                        return m.image, "OPEN_PAINTER", ts
                if getattr(layer, "masks", None) and 0 <= int(getattr(layer, "active_mask", -1)) < len(layer.masks):
                    m = layer.masks[int(layer.active_mask)]
                    if getattr(m, "source", "") == "PAINT" and getattr(m, "image", None) is not None:
                        return m.image, "OPEN_PAINTER", ts
                if getattr(layer, "source", "") == "PAINT" and getattr(layer, "image", None) is not None:
                    return layer.image, "OPEN_PAINTER", ts
        except Exception:
            pass
    ucupaint_state = _get_active_ucupaint_mask(context)
    if ucupaint_state is not None:
        _, _, _, active_mask = ucupaint_state
        mask_img = getattr(active_mask, "image", None)
        if mask_img is not None:
            return mask_img, "UCUPAINT", None
    ip = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
    canvas = getattr(ip, "canvas", None) if ip is not None else None
    if canvas is not None:
        return canvas, "IMAGE_PAINT", None
    return None, "NONE", None


def _atlas_polygon_fill_commit(context, img, target_kind, texture_set):
    """Update the modified image and synchronize Open Painter / viewports."""
    if img is not None:
        try:
            img.update()
        except Exception:
            pass
    if target_kind == "OPEN_PAINTER" and texture_set is not None:
        try:
            from bl_ext.user_default.open_painter.core.layer_stack import invalidate
            from bl_ext.user_default.open_painter.painting.paint_session import synchronize
            project = getattr(context.scene, "open_painter", None)
            invalidate(texture_set)
            synchronize(context, mask=bool(getattr(project, "paint_mask", False)))
        except Exception:
            pass
    screen = getattr(context, "screen", None)
    if screen is not None:
        for area in screen.areas:
            if area.type in {"VIEW_3D", "IMAGE_EDITOR"}:
                area.tag_redraw()


def _atlas_point_in_tri_2d(px, py, a, b, c):
    """Return True if 2D point (px, py) lies inside triangle (a, b, c)."""
    v0x, v0y = c[0] - a[0], c[1] - a[1]
    v1x, v1y = b[0] - a[0], b[1] - a[1]
    v2x, v2y = px - a[0], py - a[1]
    dot00 = v0x * v0x + v0y * v0y
    dot01 = v0x * v1x + v0y * v1y
    dot02 = v0x * v2x + v0y * v2y
    dot11 = v1x * v1x + v1y * v1y
    dot12 = v1x * v2x + v1y * v2y
    denom = dot00 * dot11 - dot01 * dot01
    if abs(denom) < 1e-12:
        return False
    inv = 1.0 / denom
    u = (dot11 * dot02 - dot01 * dot12) * inv
    v = (dot00 * dot12 - dot01 * dot02) * inv
    return u >= -1e-6 and v >= -1e-6 and (u + v) <= 1.0 + 1e-6


def _atlas_point_tri_dist_sq_3d(p, a, b, c):
    """Return squared distance from 3D point p to triangle (a, b, c) centroid/plane approximation."""
    ab = b - a
    ac = c - a
    n = ab.cross(ac)
    n_len_sq = n.length_squared
    if n_len_sq < 1e-12:
        return (p - (a + b + c) / 3.0).length_squared
    # Check barycentric projection onto triangle plane
    ap = p - a
    d = ap.dot(n) / n_len_sq
    proj = p - n * d
    v0 = c - a
    v1 = b - a
    v2 = proj - a
    d00 = v0.dot(v0)
    d01 = v0.dot(v1)
    d02 = v0.dot(v2)
    d11 = v1.dot(v1)
    d12 = v1.dot(v2)
    denom = d00 * d11 - d01 * d01
    if abs(denom) > 1e-12:
        inv = 1.0 / denom
        u = (d11 * d02 - d01 * d12) * inv
        v = (d00 * d12 - d01 * d02) * inv
        if u >= -1e-4 and v >= -1e-4 and (u + v) <= 1.0 + 1e-4:
            return (p - proj).length_squared
    return (p - (a + b + c) / 3.0).length_squared + 1.0


def _atlas_collect_fill_uv_triangles(mesh, face_index, mode, hit_point_local=None, hit_uv=None):
    """Collect UV triangles and a stroke-dedup key for TRIANGLE / POLYGON / MESH / UV_CHUNK."""
    import bmesh

    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None or face_index < 0 or face_index >= len(bm.faces):
            return [], None

        hit_face = bm.faces[face_index]
        loops = hit_face.loops
        if len(loops) < 3:
            return [], None

        if mode == "TRIANGLE":
            tris = [(loops[0], loops[i], loops[i + 1]) for i in range(1, len(loops) - 1)]
            best_idx = 0
            if hit_uv is not None:
                for idx, (l0, l1, l2) in enumerate(tris):
                    if _atlas_point_in_tri_2d(
                        hit_uv[0], hit_uv[1], l0[uv_layer].uv, l1[uv_layer].uv, l2[uv_layer].uv
                    ):
                        best_idx = idx
                        break
            elif hit_point_local is not None and len(tris) > 1:
                best_idx = min(
                    range(len(tris)),
                    key=lambda idx: _atlas_point_tri_dist_sq_3d(
                        hit_point_local,
                        tris[idx][0].vert.co,
                        tris[idx][1].vert.co,
                        tris[idx][2].vert.co,
                    ),
                )
            l0, l1, l2 = tris[best_idx]
            uv_tris = [
                (
                    (l0[uv_layer].uv.x, l0[uv_layer].uv.y),
                    (l1[uv_layer].uv.x, l1[uv_layer].uv.y),
                    (l2[uv_layer].uv.x, l2[uv_layer].uv.y),
                )
            ]
            return uv_tris, (face_index, best_idx)

        if mode == "POLYGON":
            uv_tris = [
                (
                    (loops[0][uv_layer].uv.x, loops[0][uv_layer].uv.y),
                    (loops[i][uv_layer].uv.x, loops[i][uv_layer].uv.y),
                    (loops[i + 1][uv_layer].uv.x, loops[i + 1][uv_layer].uv.y),
                )
                for i in range(1, len(loops) - 1)
            ]
            return uv_tris, (face_index, -1)

        # MESH or UV_CHUNK: BFS flood fill across connected faces
        visited = {hit_face.index}
        queue = [hit_face]
        collected_faces = [hit_face]
        uv_eps_sq = 1e-9

        def _edge_uv_match(f_a, f_b, edge):
            v1, v2 = edge.verts[0], edge.verts[1]
            uv_a1 = uv_a2 = uv_b1 = uv_b2 = None
            for lp in f_a.loops:
                if lp.vert == v1:
                    uv_a1 = lp[uv_layer].uv
                elif lp.vert == v2:
                    uv_a2 = lp[uv_layer].uv
            for lp in f_b.loops:
                if lp.vert == v1:
                    uv_b1 = lp[uv_layer].uv
                elif lp.vert == v2:
                    uv_b2 = lp[uv_layer].uv
            if uv_a1 is None or uv_a2 is None or uv_b1 is None or uv_b2 is None:
                return False
            return (uv_a1 - uv_b1).length_squared <= uv_eps_sq and (uv_a2 - uv_b2).length_squared <= uv_eps_sq

        while queue:
            curr = queue.pop()
            for edge in curr.edges:
                for nbr in edge.link_faces:
                    if nbr.index in visited:
                        continue
                    if mode == "UV_CHUNK" and not _edge_uv_match(curr, nbr, edge):
                        continue
                    visited.add(nbr.index)
                    queue.append(nbr)
                    collected_faces.append(nbr)

        uv_tris = []
        for f in collected_faces:
            fl = f.loops
            if len(fl) < 3:
                continue
            u0 = (fl[0][uv_layer].uv.x, fl[0][uv_layer].uv.y)
            for i in range(1, len(fl) - 1):
                uv_tris.append(
                    (
                        u0,
                        (fl[i][uv_layer].uv.x, fl[i][uv_layer].uv.y),
                        (fl[i + 1][uv_layer].uv.x, fl[i + 1][uv_layer].uv.y),
                    )
                )
        return uv_tris, (min(visited), len(visited))
    finally:
        bm.free()


def _atlas_rasterize_uv_triangles(img, uv_tris, fill_value, bleed_px=2):
    """Rasterize UV triangles into img.pixels using vectorized numpy edge functions."""
    import numpy as np

    if img is None or not uv_tris:
        return 0
    w, h = int(img.size[0]), int(img.size[1])
    if w <= 0 or h <= 0:
        return 0

    mask = np.zeros((h, w), dtype=bool)
    for (u0, v0), (u1, v1), (u2, v2) in uv_tris:
        x0, y0 = u0 * w, v0 * h
        x1, y1 = u1 * w, v1 * h
        x2, y2 = u2 * w, v2 * h

        area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
        if abs(area) < 1e-6:
            continue

        xmin = max(0, int(math.floor(min(x0, x1, x2))))
        xmax = min(w - 1, int(math.ceil(max(x0, x1, x2))))
        ymin = max(0, int(math.floor(min(y0, y1, y2))))
        ymax = min(h - 1, int(math.ceil(max(y0, y1, y2))))
        if xmax < xmin or ymax < ymin:
            continue

        xs = np.arange(xmin, xmax + 1, dtype=np.float32) + 0.5
        ys = np.arange(ymin, ymax + 1, dtype=np.float32) + 0.5
        gx, gy = np.meshgrid(xs, ys)

        e0 = (x1 - x0) * (gy - y0) - (y1 - y0) * (gx - x0)
        e1 = (x2 - x1) * (gy - y1) - (y2 - y1) * (gx - x1)
        e2 = (x0 - x2) * (gy - y2) - (y0 - y2) * (gx - x2)

        if area > 0.0:
            inside = (e0 >= -1e-4) & (e1 >= -1e-4) & (e2 >= -1e-4)
        else:
            inside = (e0 <= 1e-4) & (e1 <= 1e-4) & (e2 <= 1e-4)

        mask[ymin : ymax + 1, xmin : xmax + 1] |= inside

    if not np.any(mask):
        return 0

    for _ in range(max(0, int(bleed_px))):
        dilated = mask.copy()
        if h > 1:
            dilated[1:, :] |= mask[:-1, :]
            dilated[:-1, :] |= mask[1:, :]
        if w > 1:
            dilated[:, 1:] |= mask[:, :-1]
            dilated[:, :-1] |= mask[:, 1:]
        mask = dilated

    pixels = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(pixels)
    pixels = pixels.reshape((h, w, 4))
    val = float(max(0.0, min(1.0, fill_value)))
    pixels[mask, 0] = val
    pixels[mask, 1] = val
    pixels[mask, 2] = val
    pixels[mask, 3] = 1.0
    img.pixels.foreach_set(pixels.ravel())
    return int(np.count_nonzero(mask))


class PAINT_OT_atlas_polygon_fill_flip(bpy.types.Operator):
    """Flip Polygon Fill value between White (1.0) and Black (0.0)."""

    bl_idname = "paint.atlas_polygon_fill_flip"
    bl_label = "Flip Polygon Fill Value"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        new_val = 0.0 if float(getattr(scene, "atlas_polygon_fill_value", 1.0)) >= 0.5 else 1.0
        scene.atlas_polygon_fill_value = new_val
        if _open_painter_runtime_ready() and getattr(scene, "open_painter", None) is not None:
            try:
                if getattr(scene.open_painter, "paint_mask", False):
                    scene.open_painter.paint_value = new_val
            except Exception:
                pass
        self.report({"INFO"}, f"Polygon Fill value: {new_val:.2f}")
        return {"FINISHED"}


class PAINT_OT_atlas_polygon_fill_click(bpy.types.Operator):
    """Substance Painter-style Polygon Fill (Triangle / Polygon / Mesh / UV Chunk)."""

    bl_idname = "paint.atlas_polygon_fill_click"
    bl_label = "Atlas Polygon Fill"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        obj = getattr(context, "active_object", None)
        area = getattr(context, "area", None)
        return bool(
            scene is not None
            and getattr(scene, "substance_painter_mode", False)
            and getattr(scene, "atlas_polygon_fill_active", False)
            and obj is not None
            and obj.type == "MESH"
            and area is not None
            and area.type in {"VIEW_3D", "IMAGE_EDITOR"}
        )

    def _fill_at_event(self, context, event):
        scene = context.scene
        obj = context.active_object
        area = context.area
        region = context.region
        if obj is None or obj.type != "MESH" or region is None:
            return False

        mode = getattr(scene, "atlas_polygon_fill_mode", "POLYGON")
        hit_face_idx = -1
        hit_point_local = None
        hit_uv = None

        if area.type == "VIEW_3D":
            from bpy_extras import view3d_utils

            rv3d = getattr(area.spaces.active, "region_3d", None)
            if rv3d is None:
                return False
            coord = (event.mouse_region_x, event.mouse_region_y)
            ray_origin_w = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
            ray_dir_w = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
            inv_mat = obj.matrix_world.inverted()
            ray_origin_l = inv_mat @ ray_origin_w
            ray_dir_l = (inv_mat.to_3x3() @ ray_dir_w).normalized()
            hit, loc, _norm, face_idx = obj.ray_cast(ray_origin_l, ray_dir_l)
            if not hit or face_idx < 0:
                return False
            hit_face_idx = face_idx
            hit_point_local = loc
        elif area.type == "IMAGE_EDITOR":
            uv_layer = getattr(obj.data.uv_layers, "active", None)
            if uv_layer is None:
                return False
            u, v = region.view2d.region_to_view(event.mouse_region_x, event.mouse_region_y)
            uv_data = uv_layer.data
            for poly in obj.data.polygons:
                loops = poly.loop_indices
                if len(loops) < 3:
                    continue
                uv0 = uv_data[loops[0]].uv
                for i in range(1, len(loops) - 1):
                    if _atlas_point_in_tri_2d(
                        u, v, uv0, uv_data[loops[i]].uv, uv_data[loops[i + 1]].uv
                    ):
                        hit_face_idx = poly.index
                        hit_uv = (u, v)
                        break
                if hit_face_idx >= 0:
                    break
            if hit_face_idx < 0:
                return False

        uv_tris, stroke_key = _atlas_collect_fill_uv_triangles(
            obj.data, hit_face_idx, mode, hit_point_local=hit_point_local, hit_uv=hit_uv
        )
        if not uv_tris or stroke_key in self._visited_keys:
            return False
        self._visited_keys.add(stroke_key)

        img, target_kind, texture_set = _atlas_polygon_fill_resolve_target(context)
        if img is None:
            self.report({"WARNING"}, "Polygon Fill 대상 마스크/페인트 이미지를 찾지 못했습니다.")
            return False

        fill_val = float(getattr(scene, "atlas_polygon_fill_value", 1.0))
        if target_kind == "OPEN_PAINTER":
            project = getattr(scene, "open_painter", None)
            if project is not None and getattr(project, "paint_mask", False):
                fill_val = float(getattr(project, "paint_value", fill_val))
        bleed_px = int(getattr(scene, "atlas_polygon_fill_bleed", 2))
        filled_px = _atlas_rasterize_uv_triangles(img, uv_tris, fill_val, bleed_px=bleed_px)
        if filled_px > 0:
            _atlas_polygon_fill_commit(context, img, target_kind, texture_set)
            self._total_filled += filled_px
            return True
        return False

    def invoke(self, context, event):
        self._visited_keys = set()
        self._total_filled = 0
        self._fill_at_event(context, event)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            self._fill_at_event(context, event)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"FINISHED"} if self._total_filled > 0 else {"CANCELLED"}
        if event.type in {"RIGHTMOUSE", "ESC"}:
            return {"FINISHED"} if self._total_filled > 0 else {"CANCELLED"}
        return {"RUNNING_MODAL"}


def _set_polygon_fill_wireframe_overlay(context, enabled: bool) -> None:
    """Auto-show mesh wireframe outlines in 3D View during Polygon Fill (4) without Edit Mode."""
    screen = getattr(context, "screen", None)
    scene = getattr(context, "scene", None)
    if screen is None or scene is None:
        return
    if enabled:
        if "sp_prev_wireframe_map" not in scene:
            prev_map = {}
            for idx, area in enumerate(screen.areas):
                if area.type == "VIEW_3D":
                    sp = getattr(area.spaces, "active", None)
                    ov = getattr(sp, "overlay", None)
                    if ov is not None and hasattr(ov, "show_wireframes"):
                        prev_map[str(idx)] = bool(ov.show_wireframes)
            scene["sp_prev_wireframe_map"] = json.dumps(prev_map)
        for area in screen.areas:
            if area.type == "VIEW_3D":
                sp = getattr(area.spaces, "active", None)
                ov = getattr(sp, "overlay", None)
                if ov is not None and hasattr(ov, "show_wireframes"):
                    ov.show_wireframes = True
                    if hasattr(ov, "wireframe_opacity"):
                        ov.wireframe_opacity = 0.65
                area.tag_redraw()
    else:
        raw = scene.pop("sp_prev_wireframe_map", None)
        if raw is None:
            return
        try:
            prev_map = json.loads(raw)
        except Exception:
            prev_map = {}
        for idx, area in enumerate(screen.areas):
            if area.type == "VIEW_3D":
                sp = getattr(area.spaces, "active", None)
                ov = getattr(sp, "overlay", None)
                if ov is not None and hasattr(ov, "show_wireframes"):
                    ov.show_wireframes = bool(prev_map.get(str(idx), False))
                area.tag_redraw()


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


def _ensure_open_painter_2d_image(window=None, screen=None):
    """Ensure every mounted Open Painter 2D view displays the active channel snapshot."""
    target_window = window or getattr(bpy.context, "window", None)
    target_screen = screen or (target_window.screen if target_window is not None else getattr(bpy.context, "screen", None))
    scene = target_window.scene if target_window is not None else getattr(bpy.context, "scene", None)
    if target_screen is None or scene is None:
        return False
    if not getattr(scene, "substance_painter_mode", False):
        return False
    op_scene = getattr(scene, "open_painter", None)
    if op_scene is None or getattr(op_scene, "paint_image", None):
        return False
    repaired = False
    for area in tuple(target_screen.areas):
        if area.type != "IMAGE_EDITOR" or not _open_painter_area_registered(area):
            continue
        space = getattr(getattr(area, "spaces", None), "active", None)
        if space is None or getattr(space, "image", None) is not None:
            continue
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        override = {"screen": target_screen, "area": area}
        if target_window is not None:
            override["window"] = target_window
        if region is not None:
            override["region"] = region
        try:
            with bpy.context.temp_override(**override):
                import importlib
                project_manager = importlib.import_module("bl_ext.user_default.open_painter.core.project_manager")
                ts = project_manager.active_set(bpy.context)
                if ts is not None:
                    res = bpy.ops.open_painter.native_snapshot()
                    if "FINISHED" in res and getattr(space, "image", None) is not None:
                        repaired = True
                    else:
                        composite_snapshot = importlib.import_module("bl_ext.user_default.open_painter.evaluation.composite_snapshot")
                        img = composite_snapshot.request(scene, ts, op_scene.display_channel)
                        if img is not None:
                            space.image = img
                            space.ui_mode = "VIEW"
                            repaired = True
                if getattr(space, "image", None) is not None:
                    try:
                        bpy.ops.image.view_all(fit_view=True)
                    except Exception:
                        pass
        except Exception:
            pass
        area.tag_redraw()
    return repaired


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
                _ensure_open_painter_2d_image(window, screen)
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
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and getattr(area, "type", None) == "VIEW_3D"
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


class PAINT_OT_open_painter_2d_nav(bpy.types.Operator):
    """Substance Painter-style Alt+MMB pan and Alt+RMB zoom inside the 2D UV view."""

    bl_idname = "paint.open_painter_2d_nav"
    bl_label = "Open Painter 2D Navigation"
    bl_options = {"INTERNAL"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        area = getattr(context, "area", None)
        return (
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and getattr(area, "type", None) == "IMAGE_EDITOR"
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
                if self.action == "PAN_2D":
                    return bpy.ops.image.view_pan("INVOKE_DEFAULT")
                if self.action == "ZOOM_2D":
                    return bpy.ops.image.view_zoom("INVOKE_DEFAULT")
        except Exception as exc:
            self.report({"WARNING"}, f"Open Painter 2D navigation failed: {exc}")
            return {"CANCELLED"}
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
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and getattr(area, "type", None) == "VIEW_3D"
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
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and getattr(area, "type", None) == "VIEW_3D"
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
        return (
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and _open_painter_area_registered(getattr(context, "area", None))
        )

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
        return (
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and _open_painter_area_registered(getattr(context, "area", None))
        )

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
        return (
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and _open_painter_area_registered(getattr(context, "area", None))
        )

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
        return (
            bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))
            and _open_painter_area_registered(getattr(context, "area", None))
        )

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
            if hasattr(scene, "atlas_polygon_fill_active"):
                scene.atlas_polygon_fill_active = False
            _set_polygon_fill_wireframe_overlay(context, False)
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
                if hasattr(scene, "atlas_polygon_fill_value"):
                    scene.atlas_polygon_fill_value = float(project.paint_value)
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
                if hasattr(scene, "atlas_polygon_fill_active"):
                    scene.atlas_polygon_fill_active = (self.action == "TOOL_FILL")
                _set_polygon_fill_wireframe_overlay(context, self.action == "TOOL_FILL")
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

        if self.action in {"VIEW_PERSP", "VIEW_ORTHO"}:
            target_area = next(
                (
                    candidate for candidate in [area] + list(getattr(context.screen, "areas", ()))
                    if getattr(candidate, "type", None) == "VIEW_3D"
                    and _open_painter_area_registered(candidate)
                ),
                None,
            )
            space = getattr(getattr(target_area, "spaces", None), "active", None) if target_area is not None else None
            rv3d = getattr(space, "region_3d", None) if space is not None else None
            if rv3d is None:
                return {"CANCELLED"}
            rv3d.view_perspective = "PERSP" if self.action == "VIEW_PERSP" else "ORTHO"
            target_area.tag_redraw()
            self.report({"INFO"}, f"Viewport: {rv3d.view_perspective}")
            return {"FINISHED"}

        if self.action == "VIEW_RENDERED":
            target_area = next(
                (
                    candidate for candidate in [area] + list(getattr(context.screen, "areas", ()))
                    if getattr(candidate, "type", None) == "VIEW_3D"
                    and _open_painter_area_registered(candidate)
                ),
                None,
            )
            space = getattr(getattr(target_area, "spaces", None), "active", None) if target_area is not None else None
            shading = getattr(space, "shading", None) if space is not None else None
            if shading is None:
                return {"CANCELLED"}
            shading.type = "MATERIAL" if shading.type == "RENDERED" else "RENDERED"
            target_area.tag_redraw()
            self.report({"INFO"}, f"Shading: {shading.type}")
            return {"FINISHED"}

        if self.action == "TOGGLE_FULLSCREEN_UI":
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            override = {"area": area, "screen": context.screen}
            if getattr(context, "window", None) is not None:
                override["window"] = context.window
            if region is not None:
                override["region"] = region
            try:
                with bpy.context.temp_override(**override):
                    if bpy.ops.screen.screen_full_area.poll():
                        return bpy.ops.screen.screen_full_area("EXEC_DEFAULT", use_hide_panels=True)
            except Exception:
                pass
            return {"FINISHED"}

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
                try:
                    import importlib
                    project_manager = importlib.import_module(
                        "bl_ext.user_default.open_painter.core.project_manager"
                    )
                    if project_manager.active_set(bpy.context) is None:
                        obj = getattr(window.view_layer.objects, "active", None)
                        if obj is not None and obj.type == "MESH":
                            if not obj.data.uv_layers:
                                try:
                                    bpy.ops.object.mode_set(mode="EDIT")
                                    bpy.ops.mesh.select_all(action="SELECT")
                                    bpy.ops.uv.smart_project(angle_limit=1.15192)
                                    bpy.ops.object.mode_set(mode="OBJECT")
                                except Exception:
                                    pass
                            bpy.ops.open_painter.texture_set(action="ADD")
                            ts_new = project_manager.active_set(bpy.context)
                            if ts_new is not None and len(ts_new.layers) == 0:
                                bpy.ops.open_painter.layer(action="FILL")
                except Exception:
                    pass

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
                if getattr(getattr(image.spaces, "active", None), "image", None) is not None:
                    try:
                        bpy.ops.image.view_all(fit_view=True)
                    except Exception:
                        pass
            screen["atlas_open_painter_dual_view"] = True
            screen.pop("atlas_open_painter_dual_view_error", None)
            _show_substance_painter_sidebar(screen, window)
            _hide_substance_2d_sidebar(screen, window)
            bpy.app.timers.register(
                lambda: (
                    _ensure_open_painter_2d_image(window, screen),
                    _hide_substance_2d_sidebar(screen, window),
                    None,
                )[-1],
                first_interval=1.5,
            )
            if hide_asset_shelf:
                _schedule_substance_asset_shelf_hide(window=window, retries=6)
            return None
        except Exception as exc:
            try:
                screen["atlas_open_painter_dual_view_error"] = str(exc)
            except Exception:
                pass
            return 0.15 if attempts["count"] < 4 else None

    bpy.app.timers.register(_mount, first_interval=0.05)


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
        box.label(text="레이어 · 블랙 마스크 (섭페 1클릭)", icon="RENDERLAYERS")
        if hasattr(scene, "atlas_quick_layer_color"):
            row_add = box.row(align=True)
            row_add.prop(scene, "atlas_quick_layer_color", text="")
            op_add_bm = row_add.operator(
                PAINT_OT_atlas_ucupaint_add_masked_layer.bl_idname,
                text="+ Fill Layer + Black Mask",
                icon="ADD",
            )
            op_add_bm.mask_color = "BLACK"
        row_masks = box.row(align=True)
        op_bm = row_masks.operator(PAINT_OT_atlas_quick_mask_add.bl_idname, text="+ Black Mask", icon="MOD_MASK")
        op_bm.mask_mode = "BLACK"
        op_wm = row_masks.operator(PAINT_OT_atlas_quick_mask_add.bl_idname, text="+ White Mask")
        op_wm.mask_mode = "WHITE"
        row_masks.operator(PAINT_OT_atlas_pack_all_masks.bl_idname, text="Save", icon="PACKAGE")

        # Live Ucupaint Layer Stack preview in N-panel
        active_obj = getattr(context, "active_object", None)
        active_mat = active_obj.active_material if active_obj and active_obj.type == "MESH" else None
        if active_mat is not None and "ucupaint" in sys.modules:
            try:
                import importlib
                yp_node = importlib.import_module("ucupaint.common").get_active_ypaint_node(obj=active_obj, mat=active_mat)
                if yp_node is not None:
                    yp = yp_node.node_tree.yp
                    for idx, lyr in enumerate(yp.layers):
                        lrow = box.row(align=True)
                        is_act = idx == yp.active_layer_index
                        sel_op = lrow.operator(
                            PAINT_OT_atlas_select_ucupaint_layer.bl_idname,
                            text=lyr.name,
                            icon="LAYER_ACTIVE" if is_act else "LAYER_USED",
                            depress=is_act,
                        )
                        sel_op.index = idx
                        lrow.prop(lyr, "enable", text="", icon="HIDE_OFF" if lyr.enable else "HIDE_ON")
            except Exception:
                pass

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

        pf_box = layout.box()
        pf_active = bool(getattr(scene, "atlas_polygon_fill_active", False))
        pf_hdr = pf_box.row(align=True)
        pf_hdr.label(text="Polygon Fill (4 · 섭페식 면 채우기)", icon="FACESEL")
        pf_btn = pf_hdr.operator(
            PAINT_OT_painter_shortcut.bl_idname,
            text="ON" if pf_active else "OFF",
            depress=pf_active,
        )
        pf_btn.action = "TOOL_PAINT" if pf_active else "TOOL_FILL"
        if hasattr(scene, "atlas_polygon_fill_mode"):
            pf_modes = pf_box.row(align=True)
            pf_modes.prop(scene, "atlas_polygon_fill_mode", expand=True)
            pf_vals = pf_box.row(align=True)
            pf_vals.prop(scene, "atlas_polygon_fill_value", text="Value")
            pf_vals.operator(PAINT_OT_atlas_polygon_fill_flip.bl_idname, text="X", icon="ARROW_LEFTRIGHT")
            pf_vals.prop(scene, "atlas_polygon_fill_bleed", text="Bleed")

        box2 = layout.box()
        box2.label(text="Smart Layer UV Mask · 선택 면", icon="UV_FACESEL")
        op_mask_row = box2.row(align=True)
        op_mask_row.operator(
            PAINT_OT_open_painter_mask_from_faces.bl_idname,
            text="Selected Faces",
            icon="FACESEL",
        )
        op_mask_row.operator(
            PAINT_OT_open_painter_mask_from_uv_islands.bl_idname,
            text="UV Island",
            icon="UV_ISLANDSEL",
        )
        box2.label(text="Paint Mode(면 마스크) 또는 Edit Mode에서 선택 후 실행", icon="INFO")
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

        box6 = layout.box()
        box6.label(text="Stylized Painterly (UE5 / Roblox)", icon="SHADING_RENDERED")
        if hasattr(scene, "atlas_stylized_bake_res"):
            box6.prop(scene, "atlas_stylized_bake_res", text="Bake Res")
        if hasattr(scene, "atlas_stylized_ue_mode"):
            box6.prop(scene, "atlas_stylized_ue_mode", text="UE5 Mode")
        if hasattr(scene, "atlas_stylized_export_dir"):
            box6.prop(scene, "atlas_stylized_export_dir", text="Export Dir")
        col_st = box6.column(align=True)
        col_st.operator(
            "paint.atlas_build_stylized_painterly_shader",
            text="1. Build Stylized Shader (Eevee)",
            icon="NODETREE",
        )
        col_st.operator(
            "paint.atlas_bake_stylized_painterly",
            text="2. Bake Lightweight Maps (_BC/_N/_M)",
            icon="RENDER_STILL",
        )
        col_st.operator(
            "paint.atlas_export_stylized_bundle",
            text="3. Export UE5 + Roblox Bundle",
            icon="EXPORT",
        )


def _atlas_stylized_default_export_dir():
    return os.path.join(os.path.expanduser("~"), "Documents", "UEAssetAtlas", "StylizedExports")


def _atlas_ensure_uv_for_bake(obj):
    if obj is None or obj.type != "MESH":
        return False
    if not obj.data.uv_layers:
        prev_mode = obj.mode
        try:
            if prev_mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=1.15192)
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
    return bool(obj.data.uv_layers)


def _atlas_get_stylized_nodes(mat):
    if mat is None or not getattr(mat, "use_nodes", False) or mat.node_tree is None:
        return {}
    nt = mat.node_tree
    return {
        n.name: n
        for n in nt.nodes
        if n.name.startswith("ATLAS_SP_")
    }


def _atlas_extract_stylized_manifest(obj, mat, baked_paths, res):
    nodes = _atlas_get_stylized_nodes(mat)
    ramp_node = nodes.get("ATLAS_SP_COLOR_RAMP")
    stops = []
    if ramp_node is not None and hasattr(ramp_node, "color_ramp"):
        for el in ramp_node.color_ramp.elements:
            stops.append(
                {
                    "position": round(float(el.position), 4),
                    "color": [round(float(c), 4) for c in el.color[:4]],
                }
            )
    if not stops:
        stops = [
            {"position": 0.0, "color": [0.16, 0.14, 0.24, 1.0]},
            {"position": 0.52, "color": [0.46, 0.56, 0.72, 1.0]},
            {"position": 0.92, "color": [0.95, 0.88, 0.76, 1.0]},
        ]
    edge_ramp = nodes.get("ATLAS_SP_EDGE_RAMP")
    edge_thresh = 0.55
    if edge_ramp is not None and hasattr(edge_ramp, "color_ramp") and len(edge_ramp.color_ramp.elements) >= 1:
        edge_thresh = round(float(edge_ramp.color_ramp.elements[0].position), 4)
    vor_main = nodes.get("ATLAS_SP_VORONOI_MAIN")
    vor_scale = round(float(vor_main.inputs["Scale"].default_value), 3) if vor_main else 14.0
    warp_scale = nodes.get("ATLAS_SP_WARP_STRENGTH")
    warp_val = round(float(warp_scale.inputs["Scale"].default_value), 3) if warp_scale else 0.18
    norm_mix = nodes.get("ATLAS_SP_NORMAL_MIX")
    norm_fac = round(float(norm_mix.inputs[0].default_value), 3) if norm_mix else 0.35
    ue_mode = str(getattr(bpy.context.scene, "atlas_stylized_ue_mode", "LIT"))

    return {
        "schema": "atlas.stylized.painterly.v1",
        "source_video": "https://www.youtube.com/watch?v=mNlL77U0IL8",
        "asset_name": obj.name,
        "material_name": mat.name if mat else f"{obj.name}_Stylized",
        "bake_resolution": int(res),
        "textures": {
            "base_color": baked_paths.get("BC", ""),
            "normal": baked_paths.get("N", ""),
            "packed_mask": baked_paths.get("M", ""),
        },
        "unreal_material": {
            "master_material": (
                "/Game/AtlasStylized/M_Atlas_StylizedPainterly_Unlit"
                if ue_mode == "UNLIT"
                else "/Game/AtlasStylized/M_Atlas_StylizedPainterly"
            ),
            "lighting_mode": ue_mode,
            "blend_mode": "MASKED",
            "shading_model": "UNLIT" if ue_mode == "UNLIT" else "DEFAULT_LIT",
            "normal_strength": norm_fac,
            "edge_breakup_threshold": edge_thresh,
            "edge_fresnel_exponent": 3.2,
            "voronoi_scale": vor_scale,
            "warp_strength": warp_val,
            "color_ramp_stops": stops,
        },
        "roblox_surface_appearance": {
            "alpha_mode": "Transparency",
            "color_map": baked_paths.get("ROBLOX_BC", baked_paths.get("BC", "")),
            "normal_map": baked_paths.get("ROBLOX_N", baked_paths.get("N", "")),
            "roughness_map": baked_paths.get("ROBLOX_R", ""),
            "metalness_value": 0.0,
        },
    }


class PAINT_OT_atlas_build_stylized_painterly_shader(bpy.types.Operator):
    """Build lassylaa-style procedural painterly shader (Noise-warped Voronoi + Normal mix + ShaderToRGB + Fresnel Edge Breakup)."""

    bl_idname = "paint.atlas_build_stylized_painterly_shader"
    bl_label = "Build Stylized Painterly Shader"
    bl_options = {"REGISTER", "UNDO"}

    voronoi_scale: bpy.props.FloatProperty(name="Brush Voronoi Scale", default=14.0, min=0.5, max=200.0)
    warp_strength: bpy.props.FloatProperty(name="Coord Warp Strength", default=0.18, min=0.0, max=2.0)
    normal_mix_fac: bpy.props.FloatProperty(name="Normal Perturbation", default=0.35, min=0.0, max=1.0)
    edge_threshold: bpy.props.FloatProperty(name="Edge Breakup Threshold", default=0.55, min=0.05, max=0.95)

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        mat = _ensure_material(obj)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()

        # 1. Coordinates + Perlin Noise Coordinate Warping
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        tex_coord.name = "ATLAS_SP_TEXCOORD"
        tex_coord.location = (-1350, 120)

        warp_noise = nt.nodes.new("ShaderNodeTexNoise")
        warp_noise.name = "ATLAS_SP_WARP_NOISE"
        warp_noise.location = (-1100, -80)
        warp_noise.inputs["Scale"].default_value = 6.5
        warp_noise.inputs["Detail"].default_value = 4.0
        warp_noise.inputs["Roughness"].default_value = 0.6

        warp_remap = nt.nodes.new("ShaderNodeVectorMath")
        warp_remap.name = "ATLAS_SP_WARP_REMAP"
        warp_remap.operation = "ADD"
        warp_remap.location = (-900, -80)
        warp_remap.inputs[1].default_value = (-0.5, -0.5, -0.5)

        warp_scale = nt.nodes.new("ShaderNodeVectorMath")
        warp_scale.name = "ATLAS_SP_WARP_STRENGTH"
        warp_scale.operation = "SCALE"
        warp_scale.location = (-720, -80)
        warp_scale.inputs["Scale"].default_value = self.warp_strength

        coord_add = nt.nodes.new("ShaderNodeVectorMath")
        coord_add.name = "ATLAS_SP_COORD_WARPED"
        coord_add.operation = "ADD"
        coord_add.location = (-540, 100)

        nt.links.new(tex_coord.outputs["Object"], warp_noise.inputs["Vector"])
        nt.links.new(warp_noise.outputs["Color"], warp_remap.inputs[0])
        nt.links.new(warp_remap.outputs["Vector"], warp_scale.inputs[0])
        nt.links.new(tex_coord.outputs["Object"], coord_add.inputs[0])
        nt.links.new(warp_scale.outputs["Vector"], coord_add.inputs[1])

        # 2. Primary Manhattan Voronoi + Secondary Blurry Voronoi
        vor_main = nt.nodes.new("ShaderNodeTexVoronoi")
        vor_main.name = "ATLAS_SP_VORONOI_MAIN"
        vor_main.feature = "F1"
        vor_main.distance = "MANHATTAN"
        vor_main.location = (-340, 220)
        vor_main.inputs["Scale"].default_value = self.voronoi_scale

        vor_detail = nt.nodes.new("ShaderNodeTexVoronoi")
        vor_detail.name = "ATLAS_SP_VORONOI_DETAIL"
        vor_detail.feature = "F1"
        vor_detail.distance = "EUCLIDEAN"
        vor_detail.location = (-340, -60)
        vor_detail.inputs["Scale"].default_value = self.voronoi_scale * 0.45

        nt.links.new(coord_add.outputs["Vector"], vor_main.inputs["Vector"])
        nt.links.new(coord_add.outputs["Vector"], vor_detail.inputs["Vector"])

        # 3. Normal Perturbation -> Diffuse BSDF -> Shader to RGB -> ColorRamp
        geom = nt.nodes.new("ShaderNodeNewGeometry")
        geom.name = "ATLAS_SP_GEOMETRY"
        geom.location = (-340, 420)

        norm_mix = nt.nodes.new("ShaderNodeMix")
        norm_mix.name = "ATLAS_SP_NORMAL_MIX"
        norm_mix.data_type = "VECTOR"
        norm_mix.location = (-120, 320)
        norm_mix.inputs[0].default_value = self.normal_mix_fac

        nt.links.new(geom.outputs["Normal"], norm_mix.inputs["A"])
        nt.links.new(vor_main.outputs["Position"], norm_mix.inputs["B"])

        diffuse = nt.nodes.new("ShaderNodeBsdfDiffuse")
        diffuse.name = "ATLAS_SP_DIFFUSE"
        diffuse.location = (80, 280)
        nt.links.new(norm_mix.outputs["Result"], diffuse.inputs["Normal"])

        shader_to_rgb = nt.nodes.new("ShaderNodeShaderToRGB")
        shader_to_rgb.name = "ATLAS_SP_SHADER_TO_RGB"
        shader_to_rgb.location = (270, 280)
        nt.links.new(diffuse.outputs["BSDF"], shader_to_rgb.inputs["Shader"])

        var_mix = nt.nodes.new("ShaderNodeMix")
        var_mix.name = "ATLAS_SP_VARIATION_MIX"
        var_mix.data_type = "FLOAT"
        var_mix.location = (470, 240)
        var_mix.inputs[0].default_value = 0.22
        nt.links.new(shader_to_rgb.outputs["Color"], var_mix.inputs["A"])
        nt.links.new(vor_detail.outputs["Distance"], var_mix.inputs["B"])

        color_ramp = nt.nodes.new("ShaderNodeValToRGB")
        color_ramp.name = "ATLAS_SP_COLOR_RAMP"
        color_ramp.location = (660, 240)
        elts = color_ramp.color_ramp.elements
        elts[0].position = 0.08
        elts[0].color = (0.16, 0.14, 0.24, 1.0)
        elts[1].position = 0.88
        elts[1].color = (0.95, 0.88, 0.76, 1.0)
        mid = elts.new(0.48)
        mid.color = (0.46, 0.56, 0.72, 1.0)
        nt.links.new(var_mix.outputs["Result"], color_ramp.inputs["Fac"])

        # 4. Edge Breakup (Fresnel * Noise -> ColorRamp -> Transparent Mix)
        fresnel = nt.nodes.new("ShaderNodeFresnel")
        fresnel.name = "ATLAS_SP_EDGE_FRESNEL"
        fresnel.location = (100, -180)
        fresnel.inputs["IOR"].default_value = 1.28

        fresnel_ramp = nt.nodes.new("ShaderNodeValToRGB")
        fresnel_ramp.name = "ATLAS_SP_FRESNEL_RAMP"
        fresnel_ramp.location = (280, -180)
        fresnel_ramp.color_ramp.elements[0].position = 0.35
        fresnel_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        fresnel_ramp.color_ramp.elements[1].position = 0.85
        fresnel_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        nt.links.new(fresnel.outputs["Fac"], fresnel_ramp.inputs["Fac"])

        edge_noise = nt.nodes.new("ShaderNodeTexNoise")
        edge_noise.name = "ATLAS_SP_EDGE_NOISE"
        edge_noise.location = (100, -400)
        edge_noise.inputs["Scale"].default_value = 24.0
        edge_noise.inputs["Detail"].default_value = 6.0
        nt.links.new(tex_coord.outputs["Object"], edge_noise.inputs["Vector"])

        edge_mult = nt.nodes.new("ShaderNodeMath")
        edge_mult.name = "ATLAS_SP_EDGE_MULT"
        edge_mult.operation = "MULTIPLY"
        edge_mult.location = (520, -240)
        nt.links.new(fresnel_ramp.outputs["Color"], edge_mult.inputs[0])
        nt.links.new(edge_noise.outputs["Fac"], edge_mult.inputs[1])

        edge_ramp = nt.nodes.new("ShaderNodeValToRGB")
        edge_ramp.name = "ATLAS_SP_EDGE_RAMP"
        edge_ramp.location = (690, -240)
        edge_ramp.color_ramp.elements[0].position = self.edge_threshold
        edge_ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
        edge_ramp.color_ramp.elements[1].position = min(0.99, self.edge_threshold + 0.08)
        edge_ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
        nt.links.new(edge_mult.outputs["Value"], edge_ramp.inputs["Fac"])

        base_emit = nt.nodes.new("ShaderNodeEmission")
        base_emit.name = "ATLAS_SP_BASE_EMIT"
        base_emit.location = (930, 180)
        nt.links.new(color_ramp.outputs["Color"], base_emit.inputs["Color"])

        transp = nt.nodes.new("ShaderNodeBsdfTransparent")
        transp.name = "ATLAS_SP_TRANSPARENT"
        transp.location = (930, -40)

        mix_shader = nt.nodes.new("ShaderNodeMixShader")
        mix_shader.name = "ATLAS_SP_EDGE_MIX"
        mix_shader.location = (1140, 80)
        nt.links.new(edge_ramp.outputs["Color"], mix_shader.inputs[0])
        nt.links.new(transp.outputs["BSDF"], mix_shader.inputs[1])
        nt.links.new(base_emit.outputs["Emission"], mix_shader.inputs[2])

        output = nt.nodes.new("ShaderNodeOutputMaterial")
        output.name = "ATLAS_SP_OUTPUT"
        output.location = (1350, 80)
        nt.links.new(mix_shader.outputs["Shader"], output.inputs["Surface"])

        if hasattr(mat, "blend_method"):
            mat.blend_method = "CLIP"
        self.report({"INFO"}, f"Stylized Painterly Shader built on '{obj.name}' ({mat.name})")
        return {"FINISHED"}


class PAINT_OT_atlas_bake_stylized_painterly(bpy.types.Operator):
    """Bake lassylaa Stylized Painterly Shader into lightweight _BC, _N (Painterly Normal), and _M (Edge/Cell/AO) maps."""

    bl_idname = "paint.atlas_bake_stylized_painterly"
    bl_label = "Bake Stylized Painterly Maps"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        scene = context.scene
        obj = context.active_object
        if not _atlas_ensure_uv_for_bake(obj):
            self.report({"ERROR"}, "Active mesh needs UVs for baking.")
            return {"CANCELLED"}

        mat = obj.active_material or (obj.data.materials[0] if obj.data.materials else None)
        nodes = _atlas_get_stylized_nodes(mat)
        if not nodes:
            bpy.ops.paint.atlas_build_stylized_painterly_shader("EXEC_DEFAULT")
            mat = obj.active_material or obj.data.materials[0]
            nodes = _atlas_get_stylized_nodes(mat)

        res = int(getattr(scene, "atlas_stylized_bake_res", "1024"))
        out_dir = getattr(scene, "atlas_stylized_export_dir", "") or _atlas_stylized_default_export_dir()
        asset_dir = os.path.join(out_dir, obj.name)
        os.makedirs(asset_dir, exist_ok=True)

        nt = mat.node_tree
        output = nodes.get("ATLAS_SP_OUTPUT") or next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial"), None)
        orig_surface_link = output.inputs["Surface"].links[0].from_socket if output and output.inputs["Surface"].links else None

        prev_engine = scene.render.engine
        prev_samples = getattr(scene.cycles, "samples", 16)
        prev_selected = [o for o in context.selected_objects]
        prev_active = context.view_layer.objects.active
        prev_mode = obj.mode
        if prev_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        context.view_layer.objects.active = obj

        baked_paths = {}
        temp_nodes = []
        try:
            scene.render.engine = "CYCLES"
            scene.cycles.device = "CPU"
            scene.cycles.samples = 8
            if hasattr(scene.cycles, "use_denoising"):
                scene.cycles.use_denoising = False

            img_node = nt.nodes.new("ShaderNodeTexImage")
            img_node.name = "__ATLAS_SP_BAKE_TARGET"
            temp_nodes.append(img_node)

            def _make_bake_image(suffix, colorspace="sRGB"):
                img_name = f"{obj.name}_{suffix}"
                existing = bpy.data.images.get(img_name)
                if existing is not None:
                    bpy.data.images.remove(existing)
                img = bpy.data.images.new(img_name, width=res, height=res, alpha=False)
                img.colorspace_settings.name = colorspace
                img_node.image = img
                nt.nodes.active = img_node
                return img, os.path.join(asset_dir, f"{obj.name}_{suffix}.png")

            # 1. Bake Base Color (_BC) replicating Diffuse->ShaderToRGB->ColorRamp using virtual key light + perturbed normal
            norm_mix = nodes.get("ATLAS_SP_NORMAL_MIX")
            vor_main = nodes.get("ATLAS_SP_VORONOI_MAIN")
            vor_detail = nodes.get("ATLAS_SP_VORONOI_DETAIL")
            color_ramp = nodes.get("ATLAS_SP_COLOR_RAMP")
            bake_dot = nt.nodes.new("ShaderNodeVectorMath")
            bake_dot.operation = "DOT_PRODUCT"
            bake_dot.inputs[1].default_value = (0.55, -0.45, 0.70)
            temp_nodes.append(bake_dot)
            bake_remap = nt.nodes.new("ShaderNodeMapRange")
            bake_remap.inputs["From Min"].default_value = -1.0
            bake_remap.inputs["From Max"].default_value = 1.0
            bake_remap.inputs["To Min"].default_value = 0.0
            bake_remap.inputs["To Max"].default_value = 1.0
            temp_nodes.append(bake_remap)
            bake_mix = nt.nodes.new("ShaderNodeMix")
            bake_mix.data_type = "FLOAT"
            bake_mix.inputs[0].default_value = 0.22
            temp_nodes.append(bake_mix)
            bake_emit = nt.nodes.new("ShaderNodeEmission")
            temp_nodes.append(bake_emit)
            if norm_mix and vor_detail and color_ramp:
                nt.links.new(norm_mix.outputs["Result"], bake_dot.inputs[0])
                nt.links.new(bake_dot.outputs["Value"], bake_remap.inputs["Value"])
                nt.links.new(bake_remap.outputs["Result"], bake_mix.inputs["A"])
                nt.links.new(vor_detail.outputs["Distance"], bake_mix.inputs["B"])
                orig_ramp_link = color_ramp.inputs["Fac"].links[0].from_socket if color_ramp.inputs["Fac"].links else None
                nt.links.new(bake_mix.outputs["Result"], color_ramp.inputs["Fac"])
                nt.links.new(color_ramp.outputs["Color"], bake_emit.inputs["Color"])
            else:
                orig_ramp_link = None
                bake_emit.inputs["Color"].default_value = (0.5, 0.6, 0.7, 1.0)

            nt.links.new(bake_emit.outputs["Emission"], output.inputs["Surface"])
            img_bc, path_bc = _make_bake_image("BC", "sRGB")
            bpy.ops.object.bake(type="EMIT", use_clear=True, margin=4)
            img_bc.filepath_raw = path_bc
            img_bc.file_format = "PNG"
            img_bc.save()
            baked_paths["BC"] = path_bc
            if orig_ramp_link is not None and color_ramp is not None:
                nt.links.new(orig_ramp_link, color_ramp.inputs["Fac"])

            # 2. Bake Painterly Normal (_N) from perturbed Voronoi normal
            norm_mix = nodes.get("ATLAS_SP_NORMAL_MIX")
            bake_bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            temp_nodes.append(bake_bsdf)
            if norm_mix is not None:
                nt.links.new(norm_mix.outputs["Result"], bake_bsdf.inputs["Normal"])
            nt.links.new(bake_bsdf.outputs["BSDF"], output.inputs["Surface"])
            img_n, path_n = _make_bake_image("N", "Non-Color")
            bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT", use_clear=True, margin=4)
            img_n.filepath_raw = path_n
            img_n.file_format = "PNG"
            img_n.save()
            baked_paths["N"] = path_n

            # 3. Bake Packed Stylized Mask (_M: R=Voronoi Cell, G=Edge Breakup Noise, B=AO)
            edge_noise = nodes.get("ATLAS_SP_EDGE_NOISE")
            ao_node = nt.nodes.new("ShaderNodeAmbientOcclusion")
            ao_node.samples = 8
            temp_nodes.append(ao_node)
            comb = nt.nodes.new("ShaderNodeCombineColor")
            comb.mode = "RGB"
            temp_nodes.append(comb)
            if vor_main is not None:
                nt.links.new(vor_main.outputs["Distance"], comb.inputs["Red"])
            if edge_noise is not None:
                nt.links.new(edge_noise.outputs["Fac"], comb.inputs["Green"])
            nt.links.new(ao_node.outputs["AO"], comb.inputs["Blue"])
            nt.links.new(comb.outputs["Color"], bake_emit.inputs["Color"])
            nt.links.new(bake_emit.outputs["Emission"], output.inputs["Surface"])
            img_m, path_m = _make_bake_image("M", "Non-Color")
            bpy.ops.object.bake(type="EMIT", use_clear=True, margin=4)
            img_m.filepath_raw = path_m
            img_m.file_format = "PNG"
            img_m.save()
            baked_paths["M"] = path_m

            manifest = _atlas_extract_stylized_manifest(obj, mat, baked_paths, res)
            manifest_path = os.path.join(asset_dir, "stylized_shader_manifest.json")
            with open(manifest_path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh, indent=2)
            scene["atlas_last_stylized_manifest"] = manifest_path
            self.report({"INFO"}, f"Baked Stylized _BC/_N/_M ({res}px) -> {asset_dir}")
            return {"FINISHED"}
        finally:
            if output is not None and orig_surface_link is not None:
                nt.links.new(orig_surface_link, output.inputs["Surface"])
            for tn in temp_nodes:
                if tn.name in nt.nodes:
                    nt.nodes.remove(tn)
            scene.render.engine = prev_engine
            if hasattr(scene.cycles, "samples"):
                scene.cycles.samples = prev_samples
            bpy.ops.object.select_all(action="DESELECT")
            for o in prev_selected:
                if o.name in bpy.data.objects:
                    o.select_set(True)
            context.view_layer.objects.active = prev_active
            if prev_mode != "OBJECT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass


class PAINT_OT_atlas_export_stylized_bundle(bpy.types.Operator):
    """Export baked Stylized Painterly FBX + GLB + UE5 shader manifest + Roblox SurfaceAppearance bundle."""

    bl_idname = "paint.atlas_export_stylized_bundle"
    bl_label = "Export UE5 + Roblox Stylized Bundle"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        scene = context.scene
        obj = context.active_object
        res = int(getattr(scene, "atlas_stylized_bake_res", "1024"))
        out_dir = getattr(scene, "atlas_stylized_export_dir", "") or _atlas_stylized_default_export_dir()
        asset_dir = os.path.join(out_dir, obj.name)
        os.makedirs(asset_dir, exist_ok=True)

        bc_path = os.path.join(asset_dir, f"{obj.name}_BC.png")
        n_path = os.path.join(asset_dir, f"{obj.name}_N.png")
        m_path = os.path.join(asset_dir, f"{obj.name}_M.png")
        if not (os.path.exists(bc_path) and os.path.exists(n_path) and os.path.exists(m_path)):
            res_bake = bpy.ops.paint.atlas_bake_stylized_painterly("EXEC_DEFAULT")
            if "FINISHED" not in res_bake:
                return {"CANCELLED"}

        # Generate Roblox SurfaceAppearance textures (ColorMap, NormalMap, RoughnessMap)
        import shutil
        import numpy as np

        rbx_bc = os.path.join(asset_dir, f"{obj.name}_roblox_ColorMap.png")
        rbx_n = os.path.join(asset_dir, f"{obj.name}_roblox_NormalMap.png")
        rbx_r = os.path.join(asset_dir, f"{obj.name}_roblox_RoughnessMap.png")
        shutil.copy2(bc_path, rbx_bc)
        shutil.copy2(n_path, rbx_n)
        r_img = bpy.data.images.new("__AtlasRobloxRoughness", width=64, height=64, alpha=False)
        try:
            r_px = np.full(64 * 64 * 4, 0.85, dtype=np.float32)
            r_px[3::4] = 1.0
            r_img.pixels.foreach_set(r_px)
            r_img.filepath_raw = rbx_r
            r_img.file_format = "PNG"
            r_img.save()
        finally:
            bpy.data.images.remove(r_img)

        prev_selected = [o for o in context.selected_objects]
        prev_active = context.view_layer.objects.active
        prev_mode = obj.mode
        if prev_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        context.view_layer.objects.active = obj

        fbx_path = os.path.join(asset_dir, f"{obj.name}.fbx")
        glb_path = os.path.join(asset_dir, f"{obj.name}.glb")
        try:
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                mesh_smooth_type="FACE",
                add_leaf_bones=False,
                path_mode="COPY",
                embed_textures=False,
            )
            bpy.ops.export_scene.gltf(
                filepath=glb_path,
                use_selection=True,
                export_format="GLB",
            )
        finally:
            bpy.ops.object.select_all(action="DESELECT")
            for o in prev_selected:
                if o.name in bpy.data.objects:
                    o.select_set(True)
            context.view_layer.objects.active = prev_active
            if prev_mode != "OBJECT" and obj.mode != prev_mode:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass

        mat = obj.active_material or (obj.data.materials[0] if obj.data.materials else None)
        manifest = _atlas_extract_stylized_manifest(
            obj,
            mat,
            {
                "BC": bc_path,
                "N": n_path,
                "M": m_path,
                "ROBLOX_BC": rbx_bc,
                "ROBLOX_N": rbx_n,
                "ROBLOX_R": rbx_r,
            },
            res,
        )
        manifest["fbx_path"] = fbx_path
        manifest["glb_path"] = glb_path
        manifest_path = os.path.join(asset_dir, "stylized_shader_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        rbx_manifest_path = os.path.join(asset_dir, "roblox_surface_appearance.json")
        with open(rbx_manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest["roblox_surface_appearance"], fh, indent=2)

        self.report({"INFO"}, f"Exported UE5 + Roblox Stylized Bundle -> {asset_dir}")
        return {"FINISHED"}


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


_atlas_bake_in_progress = False


def _open_painter_bake_settings(context):
    """Return the active Open Painter bake settings in its native editor."""
    if _atlas_bake_in_progress:
        return None
    # Do not echo temporary bake_manager overrides back onto ts.bake mid-queue.
    import sys
    frame = sys._getframe(1)
    for _ in range(6):
        if frame is None:
            break
        if frame.f_code.co_name in {"_atlas_extra_bake", "bake_steps", "bake_selected"}:
            return None
        frame = frame.f_back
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
    unified = getattr(ip, "unified_paint_settings", None) if ip is not None else None
    if brush is None:
        if unified is not None and hasattr(unified, "color"):
            row = self.layout.row(align=True)
            row.prop(unified, "color", text="")
            row.operator("paint.brush_colors_flip", text="", icon="ARROW_LEFTRIGHT")
            if hasattr(unified, "secondary_color"):
                row.prop(unified, "secondary_color", text="")
        return
    size_owner = unified if unified and getattr(unified, "use_unified_size", False) else brush
    str_owner = unified if unified and getattr(unified, "use_unified_strength", False) else brush
    color_owner = unified if unified and getattr(unified, "use_unified_color", False) else brush

    row = self.layout.row(align=True)
    if hasattr(color_owner, "color"):
        row.prop(color_owner, "color", text="")
        row.operator("paint.brush_colors_flip", text="", icon="ARROW_LEFTRIGHT")
        if hasattr(color_owner, "secondary_color"):
            row.prop(color_owner, "secondary_color", text="")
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

    op_scene = getattr(scene, "open_painter", None)
    active_tool = str(getattr(op_scene, "tool", "PAINT")) if op_scene is not None else "PAINT"
    tool_row = self.layout.row(align=True)
    for label, action, tool_id, icon_name in (
        ("1", "TOOL_PAINT", "PAINT", "BRUSH_DATA"),
        ("2", "TOOL_ERASER", "ERASE", "ERASER"),
        ("3", "TOOL_PROJECTION", "PROJECTION", "MOD_UVPROJECT"),
        ("4", "TOOL_FILL", "POLYGON_FILL", "FACESEL"),
        ("5", "TOOL_SMEAR", "SMUDGE", "MOD_SMOOTH"),
        ("6", "TOOL_CLONE", "CLONE", "COPYDOWN"),
        ("P", "TOOL_EYEDROPPER", "EYEDROPPER", "EYEDROPPER"),
    ):
        btn = tool_row.operator(
            PAINT_OT_open_painter_shortcut.bl_idname,
            text=label,
            icon=icon_name,
            depress=(
                bool(getattr(scene, "atlas_polygon_fill_active", False))
                if tool_id == "POLYGON_FILL"
                else (active_tool == tool_id and not getattr(scene, "atlas_polygon_fill_active", False))
            ),
        )
        btn.action = action
    if getattr(scene, "atlas_polygon_fill_active", False) and hasattr(scene, "atlas_polygon_fill_mode"):
        pf_row = self.layout.row(align=True)
        pf_row.prop(scene, "atlas_polygon_fill_mode", expand=True)
        pf_row.prop(scene, "atlas_polygon_fill_value", text="Val")
        pf_row.operator(PAINT_OT_atlas_polygon_fill_flip.bl_idname, text="X", icon="ARROW_LEFTRIGHT")

def _draw_view3d_header_substance_btn(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "substance_painter_mode"):
        return
    is_on = bool(getattr(scene, "substance_painter_mode", False))
    row = self.layout.row(align=True)
    row.operator(
        PAINT_OT_enter_substance_mode.bl_idname,
        text="Painter ON" if is_on else "Painter",
        icon="BRUSH_DATA",
        depress=is_on,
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


class PAINT_OT_apply_builtin_pbr_preset(bpy.types.Operator):
    """Apply a built-in PBR material preset in Blender 5.0 Substance Painter Mode."""

    bl_idname = "paint.apply_builtin_pbr_preset"
    bl_label = "Apply Built-in PBR Material"
    bl_options = {"REGISTER", "UNDO"}

    asset_name: bpy.props.StringProperty(default="Steel")
    base_color: bpy.props.FloatVectorProperty(size=3, default=(0.68, 0.70, 0.73), min=0.0, max=1.0)
    metallic: bpy.props.FloatProperty(default=1.0, min=0.0, max=1.0)
    roughness: bpy.props.FloatProperty(default=0.28, min=0.0, max=1.0)

    def execute(self, context):
        obj = getattr(context, "active_object", None)
        if obj is None or obj.type != "MESH":
            return {"CANCELLED"}
        mat = _ensure_material(obj)
        if mat.use_nodes and mat.node_tree:
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is not None:
                bsdf.inputs["Base Color"].default_value = (
                    self.base_color[0],
                    self.base_color[1],
                    self.base_color[2],
                    1.0,
                )
                bsdf.inputs["Metallic"].default_value = self.metallic
                bsdf.inputs["Roughness"].default_value = self.roughness
        self.report({"INFO"}, f"PBR Material '{self.asset_name}' 적용 완료")
        return {"FINISHED"}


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
    """Painter-style compact 3-column material shelf in the dedicated left column."""

    bl_idname = "VIEW3D_PT_substance_asset_browser"
    bl_label = "ASSETS"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Painter Assets"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        return bool(getattr(getattr(context, "scene", None), "substance_painter_mode", False))

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        if not hasattr(bpy.types.Scene, "open_painter"):
            layout.label(text="Materials & Smart Masks", icon="ASSET_MANAGER")
            preset_box = layout.box()
            preset_box.label(text="PBR Materials (1-Click)", icon="MATERIAL")
            grid_p = preset_box.grid_flow(row_major=True, columns=2, align=True, even_columns=True)
            for name_p, col_p, met_p, rgh_p in (
                ("Steel", (0.68, 0.70, 0.73), 1.0, 0.28),
                ("Copper", (0.85, 0.45, 0.30), 1.0, 0.25),
                ("Gold", (0.95, 0.76, 0.32), 1.0, 0.22),
                ("Wood", (0.36, 0.21, 0.11), 0.0, 0.65),
                ("Rubber", (0.08, 0.08, 0.09), 0.0, 0.82),
                ("Porcelain", (0.92, 0.91, 0.88), 0.0, 0.14),
            ):
                op_m = grid_p.operator(PAINT_OT_apply_builtin_pbr_preset.bl_idname, text=name_p, icon="SHADING_RENDERED")
                op_m.asset_name = name_p
                op_m.base_color = col_p
                op_m.metallic = met_p
                op_m.roughness = rgh_p

            mat_box = layout.box()
            mat_box.label(text="Quick Smart Masks", icon="MOD_MASK")
            for mask_id, label, ico in (
                ("EDGE_WEAR", "Edge Wear", "EDGESEL"),
                ("AO_DIRT", "AO / Dirt", "BRUSH_DATA"),
                ("DUST", "Top Dust", "PARTICLES"),
                ("RUST_GRUNGE", "Rust Grunge", "SHADERFX"),
                ("UV_ISLAND", "UV Island", "UV_ISLANDSEL"),
            ):
                op = mat_box.operator(PAINT_OT_apply_smart_mask.bl_idname, text=label, icon=ico)
                op.mask_type = mask_id
            pbr_box = layout.box()
            pbr_box.label(text="PBR Material / Folder", icon="FILE_FOLDER")
            pbr_box.operator(PAINT_OT_import_pbr_material_folder.bl_idname, text="Import PBR Folder", icon="IMPORT")
            pbr_box.operator(PAINT_OT_substance_bake_window.bl_idname, text="Bake Mesh Maps (F8)", icon="RENDER_STILL")
            return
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
        grid = layout.grid_flow(row_major=True, columns=3, align=True, even_columns=True)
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
                tile.template_icon(icon_value=icon_id, scale=3.2)
            else:
                tile.label(text="", icon="MATERIAL")
            short_name = (name[:10] + "..") if len(name) > 12 else name
            button = tile.operator(
                PAINT_OT_apply_substance_asset.bl_idname,
                text=short_name,
                emboss=True,
            )
            button.entry_key = native.categories.key(entry)
            shown += 1
        if not shown:
            layout.label(text="No matching materials", icon="INFO")


def _atlas_strip_role_suffix(name):
    for suffix in ("_low", "_high", "_Low", "_High", "_LP", "_HP"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _atlas_world_bbox_diagonal(obj):
    from mathutils import Vector
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    if not corners:
        return 1.0
    low = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
    high = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
    return max(0.05, float((high - low).length))


def _ensure_atlas_collection(scene, name):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def _duplicate_mesh_clean(context, src_obj, new_name, target_collection):
    dup = src_obj.copy()
    dup.data = src_obj.data.copy()
    dup.data.name = f"{new_name}_Mesh"
    dup.name = new_name
    dup.matrix_world = src_obj.matrix_world.copy()
    target_collection.objects.link(dup)
    for obj in list(context.selected_objects):
        obj.select_set(False)
    dup.select_set(True)
    context.view_layer.objects.active = dup
    return dup


def _find_low_high_pair(obj):
    if obj is None or obj.type != "MESH":
        return None, None
    base = _atlas_strip_role_suffix(obj.name)
    low = bpy.data.objects.get(f"{base}_low") or bpy.data.objects.get(f"{base}_LP")
    high = bpy.data.objects.get(f"{base}_high") or bpy.data.objects.get(f"{base}_HP")
    if low is None and not obj.name.lower().endswith(("_high", "_hp")):
        low = obj
    if high is None and obj.name.lower().endswith(("_high", "_hp")):
        high = obj
    return low, high


def _ensure_open_painter_set_for_object(context, low_obj):
    import importlib
    scene = context.scene
    project = getattr(scene, "open_painter", None)
    if project is None:
        return None
    ts = next(
        (
            item for item in project.texture_sets
            if any(ref.object == low_obj for ref in item.assignments)
        ),
        None,
    )
    if ts is None:
        prev_selected = list(context.selected_objects)
        prev_active = context.view_layer.objects.active
        try:
            for obj in prev_selected:
                obj.select_set(False)
            low_obj.select_set(True)
            context.view_layer.objects.active = low_obj
            if hasattr(bpy.ops, "open_painter") and hasattr(bpy.ops.open_painter, "texture_set"):
                bpy.ops.open_painter.texture_set(action="ADD")
        finally:
            for obj in list(context.selected_objects):
                obj.select_set(False)
            for obj in prev_selected:
                try:
                    obj.select_set(True)
                except Exception:
                    pass
            context.view_layer.objects.active = prev_active
        ts = next(
            (
                item for item in project.texture_sets
                if any(ref.object == low_obj for ref in item.assignments)
            ),
            None,
        )
        if ts is None and project.texture_sets:
            ts = project.texture_sets[project.active_texture_set]
    if ts is not None:
        idx = next((i for i, item in enumerate(project.texture_sets) if item == ts), 0)
        project.active_texture_set = idx
        try:
            importlib.import_module("bl_ext.user_default.open_painter.core.project_manager")
        except Exception:
            pass
    return ts


class PAINT_OT_atlas_make_highpoly_from_low(bpy.types.Operator):
    """Create a paired _high mesh from the active low-poly mesh with Bevel + Subsurf"""

    bl_idname = "paint.atlas_make_highpoly_from_low"
    bl_label = "Low -> High 생성"
    bl_description = "선택한 로우폴 메시로부터 베벨+서브디비전이 적용된 _high 하이폴 메시를 원클릭 생성합니다"
    bl_options = {"REGISTER", "UNDO"}

    bevel_width_ratio: bpy.props.FloatProperty(
        name="Bevel Ratio", default=0.008, min=0.0005, max=0.1,
    )
    bevel_segments: bpy.props.IntProperty(name="Bevel Segments", default=3, min=1, max=8)
    subdiv_levels: bpy.props.IntProperty(name="Subsurf Levels", default=2, min=0, max=4)
    apply_for_sculpt: bpy.props.BoolProperty(name="Apply Modifiers (Sculpt Ready)", default=False)

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        src = context.active_object
        base = _atlas_strip_role_suffix(src.name)
        if not src.name.endswith("_low"):
            src.name = f"{base}_low"
        high_name = f"{base}_high"
        old = bpy.data.objects.get(high_name)
        if old is not None and old != src:
            bpy.data.objects.remove(old, do_unlink=True)

        col = _ensure_atlas_collection(context.scene, "Atlas_HighPoly")
        high = _duplicate_mesh_clean(context, src, high_name, col)
        diag = _atlas_world_bbox_diagonal(high)

        bevel = high.modifiers.new(name="Atlas_Bevel", type="BEVEL")
        bevel.width = max(0.0005, diag * float(self.bevel_width_ratio))
        bevel.segments = int(self.bevel_segments)
        bevel.limit_method = "ANGLE"
        bevel.angle_limit = math.radians(30.0)
        bevel.harden_normals = False

        if self.subdiv_levels > 0:
            subsurf = high.modifiers.new(name="Atlas_Subsurf", type="SUBSURF")
            subsurf.levels = int(self.subdiv_levels)
            subsurf.render_levels = int(self.subdiv_levels)

        for poly in high.data.polygons:
            poly.use_smooth = True

        if self.apply_for_sculpt:
            for mod in list(high.modifiers):
                try:
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                except Exception:
                    pass

        src.select_set(True)
        context.view_layer.objects.active = src
        self.report({"INFO"}, f"High-poly '{high.name}' created cleanly for '{src.name}'.")
        return {"FINISHED"}


class PAINT_OT_atlas_make_lowpoly_from_high(bpy.types.Operator):
    """Create a paired, game-ready _low mesh with Auto UV from the active high-poly mesh"""

    bl_idname = "paint.atlas_make_lowpoly_from_high"
    bl_label = "High -> Low + UV 생성"
    bl_description = "하이폴 메시를 지정 트라이앵글 수로 데시메이트하고 자동 UV 언랩까지 한 번에 생성합니다"
    bl_options = {"REGISTER", "UNDO"}

    target_tris: bpy.props.IntProperty(name="Target Tris", default=5000, min=4, max=500000)
    use_voxel_remesh: bpy.props.BoolProperty(name="Voxel Remesh First", default=False)
    auto_uv: bpy.props.BoolProperty(name="Auto UV Unwrap", default=True)
    uv_margin: bpy.props.FloatProperty(name="UV Margin", default=0.02, min=0.001, max=0.2)

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        src = context.active_object
        base = _atlas_strip_role_suffix(src.name)
        if not src.name.endswith("_high"):
            src.name = f"{base}_high"
        low_name = f"{base}_low"
        old = bpy.data.objects.get(low_name)
        if old is not None and old != src:
            bpy.data.objects.remove(old, do_unlink=True)

        col = _ensure_atlas_collection(context.scene, "Atlas_LowPoly")
        low = _duplicate_mesh_clean(context, src, low_name, col)

        for mod in list(low.modifiers):
            try:
                bpy.ops.object.modifier_apply(modifier=mod.name)
            except Exception:
                pass

        if self.use_voxel_remesh and len(low.data.polygons) > 0:
            diag = _atlas_world_bbox_diagonal(low)
            low.data.remesh_voxel_size = max(0.005, diag / 80.0)
            try:
                bpy.ops.object.voxel_remesh()
            except Exception:
                pass

        current_tris = sum(max(1, len(p.vertices) - 2) for p in low.data.polygons)
        target_tris = int(self.target_tris or getattr(context.scene, "atlas_lowpoly_target_tris", 5000))
        if current_tris > target_tris and current_tris > 0:
            ratio = max(0.01, min(1.0, float(target_tris) / float(current_tris)))
            dec = low.modifiers.new(name="Atlas_Decimate", type="DECIMATE")
            dec.decimate_type = "COLLAPSE"
            dec.ratio = ratio
            try:
                bpy.ops.object.modifier_apply(modifier=dec.name)
            except Exception:
                pass

        tri = low.modifiers.new(name="Atlas_Triangulate", type="TRIANGULATE")
        tri.keep_custom_normals = True
        try:
            bpy.ops.object.modifier_apply(modifier=tri.name)
        except Exception:
            pass

        for poly in low.data.polygons:
            poly.use_smooth = True

        if self.auto_uv and len(low.data.polygons) > 0:
            if not low.data.uv_layers:
                low.data.uv_layers.new(name="UVMap")
            try:
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(
                    angle_limit=math.radians(66.0),
                    island_margin=float(self.uv_margin),
                )
            finally:
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except Exception:
                    pass

        self.report({"INFO"}, f"Low-poly '{low.name}' ready ({len(low.data.polygons)} tris).")
        return {"FINISHED"}


class PAINT_OT_atlas_auto_pair_and_cage(bpy.types.Operator):
    """Auto-pair _low / _high meshes and compute bounding-box-scaled cage distances"""

    bl_idname = "paint.atlas_auto_pair_and_cage"
    bl_label = "자동 페어링 & 케이지 설정"
    bl_description = "_low / _high 페어를 자동 매칭하고 메시 크기에 맞는 케이지 거리/마진을 계산합니다"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        low, high = _find_low_high_pair(context.active_object)
        if low is None:
            self.report({"ERROR"}, "Low-poly 대상 메시를 찾을 수 없습니다.")
            return {"CANCELLED"}
        ts = _ensure_open_painter_set_for_object(context, low)
        if ts is None:
            self.report({"ERROR"}, "Open Painter Texture Set을 생성하거나 찾을 수 없습니다.")
            return {"CANCELLED"}

        diag = _atlas_world_bbox_diagonal(low)
        extrusion = max(0.005, round(diag * 0.015, 4))
        ray_dist = max(0.02, round(diag * 0.05, 4))
        settings = ts.bake
        settings.source_mode = "MATCHED"
        settings.cage_mode = "AUTO"
        settings.cage_extrusion = extrusion
        settings.ray_distance = ray_dist
        settings.max_frontal_distance = extrusion
        settings.max_rear_distance = extrusion
        settings.margin = 16
        if high is not None:
            settings.selected_to_active = True
            existing = any(ref.object == high for ref in settings.high_objects)
            if not existing:
                ref = settings.high_objects.add()
                ref.object = high
                ref.name = high.name
                ref.target = low
            self.report({"INFO"}, f"Paired '{low.name}' <- '{high.name}' (cage={extrusion}, ray={ray_dist}).")
        else:
            settings.selected_to_active = False
            self.report({"INFO"}, f"Configured self-bake for '{low.name}' (no _high found).")
        return {"FINISHED"}


class PAINT_OT_atlas_easy_bake_all(bpy.types.Operator):
    """1-click auto-pair + configure preset maps + run Open Painter Cycles/Utility bake"""

    bl_idname = "paint.atlas_easy_bake_all"
    bl_label = "🔥 1-Click 전체 베이크"
    bl_description = "페어링·케이지·해상도·주요 베이크 맵(Normal/AO/Curvature/Height/Thickness/WorldNormal 등)을 한 번에 베이크합니다"
    bl_options = {"REGISTER", "UNDO"}

    preset: bpy.props.EnumProperty(
        name="Preset",
        items=[
            ("GAME_READY", "Game Ready (6 Maps)", "Normal, AO, Curvature, Height, Thickness, World Normal"),
            ("FULL", "Full Suite (12 Maps)", "Game Ready + Position, Object Normal, Material ID, Object ID, UV Island, Bent Normal"),
        ],
        default="GAME_READY",
    )
    resolution: bpy.props.EnumProperty(
        name="Resolution",
        items=[("512", "512", ""), ("1024", "1024", ""), ("2048", "2048", ""), ("4096", "4096", "")],
        default="2048",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        if bpy.ops.paint.atlas_auto_pair_and_cage.poll():
            res = bpy.ops.paint.atlas_auto_pair_and_cage("EXEC_DEFAULT")
            if "FINISHED" not in res:
                return {"CANCELLED"}

        low, high = _find_low_high_pair(context.active_object)
        if low is None:
            return {"CANCELLED"}
        ts = _ensure_open_painter_set_for_object(context, low)
        if ts is None:
            self.report({"ERROR"}, "Open Painter Texture Set을 찾을 수 없습니다.")
            return {"CANCELLED"}

        ts.resolution = str(self.resolution)
        b = ts.bake
        b.device = "AUTO"
        b.samples = 16
        b.normal = True
        b.ao = True
        b.curvature = True
        b.height = True
        b.atlas_height_source = "HIGH_POLY" if high is not None and b.selected_to_active else "MATERIAL"
        b.thickness = True
        b.world_normal = True
        full = self.preset == "FULL"
        b.position = full
        b.object_normal = full
        b.material_id = full
        b.object_id = full
        b.uv_island = full
        b.bent_normal = full

        global _atlas_bake_in_progress
        try:
            import importlib
            bake_manager = importlib.import_module("bl_ext.user_default.open_painter.baking.bake_manager")
            _atlas_bake_in_progress = True
            bake_manager.bake_selected(context, ts)
        except Exception as exc:
            self.report({"ERROR"}, f"1-Click Easy Bake failed: {exc}")
            return {"CANCELLED"}
        finally:
            _atlas_bake_in_progress = False

        baked_count = sum(1 for prop in ts.baked_maps if getattr(prop, "image", None) is not None)
        self.report({"INFO"}, f"1-Click Bake complete for '{ts.name}': {baked_count} map(s) ready at {self.resolution}px.")
        return {"FINISHED"}


class VIEW3D_PT_substance_low_high_bake(bpy.types.Panel):
    bl_label = "Low/High Bake & SP Bridge"
    bl_idname = "VIEW3D_PT_substance_low_high_bake"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Painter"
    bl_order = 2

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        box_lh = layout.box()
        box_lh.label(text="1. Low / High Poly 빠른 생성", icon="MOD_DECIM")
        row_h = box_lh.row(align=True)
        row_h.scale_y = 1.15
        row_h.operator(PAINT_OT_atlas_make_highpoly_from_low.bl_idname, text="Low → High 생성", icon="MOD_BEVEL")
        box_lh.prop(scene, "atlas_lowpoly_target_tris", text="Target Tris")
        row_l = box_lh.row(align=True)
        row_l.scale_y = 1.15
        op_low = row_l.operator(
            PAINT_OT_atlas_make_lowpoly_from_high.bl_idname,
            text="High → Low + Auto UV",
            icon="UV_DATA",
        )
        op_low.target_tris = int(getattr(scene, "atlas_lowpoly_target_tris", 5000))

        box_bk = layout.box()
        box_bk.label(text="2. 1-Click Mesh Maps 베이킹", icon="RENDER_STILL")
        box_bk.operator(PAINT_OT_atlas_auto_pair_and_cage.bl_idname, text="자동 페어링 & 케이지", icon="LINKED")
        row_cfg = box_bk.row(align=True)
        row_cfg.prop(scene, "atlas_easy_bake_preset", text="")
        row_cfg.prop(scene, "atlas_easy_bake_res", text="")
        row_go = box_bk.row(align=True)
        row_go.scale_y = 1.3
        op_bake = row_go.operator(
            PAINT_OT_atlas_easy_bake_all.bl_idname,
            text="🔥 1-Click 전체 베이크",
            icon="SHADERFX",
        )
        op_bake.preset = getattr(scene, "atlas_easy_bake_preset", "GAME_READY")
        op_bake.resolution = getattr(scene, "atlas_easy_bake_res", "2048")

        box_sp = layout.box()
        box_sp.label(text="3. Blender ↔ Substance Painter 무손실 연동", icon="UV_SYNC_SELECT")
        has_bridge = hasattr(bpy.ops, "export_scene") and hasattr(bpy.ops.export_scene, "substance_painter")
        if has_bridge:
            r1 = box_sp.row(align=True)
            r1.scale_y = 1.2
            r1.operator("export_scene.substance_painter", text="블렌더 → 섭페 내보내기", icon="EXPORT")
            bridge = context.preferences.addons.get("substance_painter_export")
            if bridge and hasattr(bridge.preferences, "export_dir"):
                box_sp.prop(bridge.preferences, "export_dir", text="저장 위치")
            r2 = box_sp.row(align=True)
            r2.scale_y = 1.2
            r2.operator("import_scene.substance_painter_live_pull", text="섭페 → 블렌더 가져오기", icon="IMPORT")
            box_sp.operator("import_scene.substance_painter_textures", text=".spp / Manifest / PBR 임포트", icon="FILE_IMAGE")
        else:
            box_sp.label(text="Enable 'substance_painter_export' add-on", icon="INFO")


class PROPERTIES_PT_substance_painter_dock(bpy.types.Panel):
    """Native Right Dock for Substance Painter Mode in Blender 5.0 when Open Painter is absent."""

    bl_idname = "PROPERTIES_PT_substance_painter_dock"
    bl_label = "Substance Painter Dock"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "physics"
    bl_options = {"HIDE_HEADER"}

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        return bool(
            scene is not None
            and getattr(scene, "substance_painter_mode", False)
            and not _open_painter_runtime_ready()
        )

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        obj = getattr(context, "active_object", None)

        mode_row = layout.row(align=True)
        mode_row.scale_y = 1.15
        mode_row.operator(PAINT_OT_enter_substance_mode.bl_idname, text="SP Mode ON", icon="BRUSH_DATA", depress=True)
        mode_row.operator(PAINT_OT_substance_bake_window.bl_idname, text="Bake (F8)", icon="RENDER_STILL")
        mode_row.operator(PAINT_OT_import_pbr_material_folder.bl_idname, text="Import PBR", icon="FILE_FOLDER")
        layout.separator(factor=0.45)

        ts_box = layout.box()
        ts_box.label(text="TEXTURE SET LIST", icon="MATERIAL")
        if obj is not None and obj.type == "MESH":
            ts_box.template_list(
                "MATERIAL_UL_matslots", "", obj, "material_slots", obj, "active_material_index", rows=2, maxrows=4
            )
        else:
            ts_box.label(text="Select a Mesh object", icon="INFO")

        layer_box = layout.box()
        layer_box.label(text="LAYERS (Ucupaint / Masks)", icon="RENDERLAYERS")
        l_row = layer_box.row(align=True)
        l_row.operator(PAINT_OT_open_ucupaint_layer_stack.bl_idname, text="Layer Stack (Alt+L)", icon="RENDERLAYERS")
        if hasattr(bpy.ops.wm, "y_new_layer"):
            l_row.operator("wm.y_new_layer", text="+ Paint", icon="BRUSH_DATA").type = "IMAGE"
        mat = obj.active_material if obj is not None else None
        yp = getattr(getattr(mat, "node_tree", None), "yp", None) if mat is not None else None
        if yp is not None and hasattr(yp, "layers"):
            for idx, ylayer in enumerate(yp.layers):
                row_l = layer_box.row(align=True)
                if hasattr(ylayer, "enable"):
                    row_l.prop(ylayer, "enable", text="", icon="HIDE_OFF" if ylayer.enable else "HIDE_ON", emboss=False)
                row_l.prop(ylayer, "name", text="", emboss=(idx == getattr(yp, "active_layer_index", -1)))
                if hasattr(ylayer, "blend_type"):
                    row_l.prop(ylayer, "blend_type", text="")
                elif hasattr(ylayer, "channels") and len(ylayer.channels) > 0:
                    active_ch = next((c for c in ylayer.channels if getattr(c, "enable", False) and hasattr(c, "blend_type")), None) or ylayer.channels[0]
                    if hasattr(active_ch, "blend_type"):
                        row_l.prop(active_ch, "blend_type", text="")
                    if hasattr(active_ch, "intensity_value"):
                        row_l.prop(active_ch, "intensity_value", text="")
        m_row = layer_box.row(align=True)
        for mask_id, label, ico in (
            ("EDGE_WEAR", "Edge Wear", "EDGESEL"),
            ("AO_DIRT", "Dirt", "BRUSH_DATA"),
            ("DUST", "Dust", "PARTICLES"),
            ("UV_ISLAND", "UV Island", "UV_ISLANDSEL"),
        ):
            op = m_row.operator(PAINT_OT_apply_smart_mask.bl_idname, text=label, icon=ico)
            op.mask_type = mask_id

        ip = getattr(getattr(scene, "tool_settings", None), "image_paint", None)
        brush = getattr(ip, "brush", None) if ip is not None else None
        if brush is not None:
            b_box = layout.box()
            b_box.label(text="PROPERTIES - BRUSH", icon="BRUSH_DATA")
            r1 = b_box.row(align=True)
            r1.prop(brush, "size", text="Size")
            r1.prop(brush, "strength", text="Opacity")
            r2 = b_box.row(align=True)
            if hasattr(brush, "flow"):
                r2.prop(brush, "flow", text="Flow")
            r2.prop(brush, "spacing", text="Spacing")
            b_box.prop(brush, "color", text="Color")
            b_box.prop(brush, "blend", text="Blend")

        env_box = layout.box()
        env_box.label(text="DISPLAY & ENVIRONMENT", icon="WORLD")
        env_box.prop(scene, "substance_view_mode", text="View Channel")
        screen = getattr(context, "screen", None)
        v3d = max(
            (a for a in screen.areas if a.type == "VIEW_3D"),
            key=lambda a: a.width * a.height,
            default=None,
        ) if screen is not None else None
        v3d_space = next((s for s in v3d.spaces if s.type == "VIEW_3D"), None) if v3d is not None else None
        if v3d_space is not None:
            ov = getattr(v3d_space, "overlay", None)
            if ov is not None and hasattr(ov, "show_wireframes"):
                env_box.prop(ov, "show_wireframes", text="Show Mesh Wireframe")

        lh_box = layout.box()
        lh_box.label(text="LOW/HIGH BAKE & ENGINE EXPORT", icon="SHADERFX")
        lh_row = lh_box.row(align=True)
        lh_row.operator("paint.atlas_make_highpoly_from_low", text="Low -> High", icon="MOD_BEVEL")
        lh_row.operator("paint.atlas_make_lowpoly_from_high", text="High -> Low", icon="UV_DATA")
        lh_box.operator("paint.atlas_easy_bake_all", text="1-Click Easy Bake", icon="RENDER_STILL")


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
    PAINT_OT_apply_builtin_pbr_preset,
    PAINT_OT_apply_substance_asset,
    VIEW3D_PT_substance_asset_browser,
    PAINT_OT_open_painter_view_layout,
    PAINT_OT_open_painter_shortcut,
    PAINT_OT_open_painter_symmetry_axis,
    PAINT_OT_open_painter_camera_control,
    PAINT_OT_open_painter_2d_nav,
    PAINT_OT_open_painter_camera_snap,
    PAINT_OT_open_painter_environment_rotate,
    PAINT_OT_open_painter_brush_adjust,
    PAINT_OT_open_painter_stencil_bypass,
    PAINT_OT_swap_mask_color,
    PAINT_OT_toggle_eraser_brush,
    PAINT_OT_open_painter_mask_from_faces,
    PAINT_OT_open_painter_mask_from_uv_islands,
    PAINT_OT_atlas_polygon_fill_flip,
    PAINT_OT_atlas_polygon_fill_click,
    PAINT_OT_atlas_quick_mask_add,
    PAINT_OT_atlas_ucupaint_add_masked_layer,
    PAINT_OT_atlas_select_ucupaint_layer,
    PAINT_OT_atlas_pack_all_masks,
    PAINT_OT_atlas_drop_image_as_layer,
    PAINT_OT_open_painter_mask_from_color_id,
    PAINT_OT_atlas_create_smart_material,
    PAINT_OT_atlas_load_smart_material,
    PAINT_OT_atlas_toggle_triplanar,
    PAINT_OT_atlas_add_anchor_point,
    PAINT_OT_atlas_add_filter_effect,
    PAINT_OT_atlas_add_decal_layer,
    PAINT_OT_atlas_quick_export_preset,
    PAINT_OT_smart_uv_mask_from_selection,
    PAINT_OT_enter_substance_mode,
    PAINT_OT_apply_smart_mask,
    PAINT_OT_substance_bake_run,
    PAINT_OT_substance_bake_window,
    PAINT_OT_launch_open_painter_52,
    PAINT_OT_substance_auto_uv_unwrap,
    PAINT_OT_atlas_make_highpoly_from_low,
    PAINT_OT_atlas_make_lowpoly_from_high,
    PAINT_OT_atlas_auto_pair_and_cage,
    PAINT_OT_atlas_easy_bake_all,
    PAINT_OT_atlas_build_stylized_painterly_shader,
    PAINT_OT_atlas_bake_stylized_painterly,
    PAINT_OT_atlas_export_stylized_bundle,
    VIEW3D_PT_substance_low_high_bake,
    VIEW3D_PT_substance_painter_mode,
    PROPERTIES_PT_substance_painter_dock,
)


_ORIG_PHYSICS_POLL = None


def _gate_physics_panels_for_painter():
    """Hide Blender's Physics add-buttons on the right dock while Substance Painter Mode is active."""
    global _ORIG_PHYSICS_POLL
    phys_cls = getattr(bpy.types, "PHYSICS_PT_add", None)
    if phys_cls is None or _ORIG_PHYSICS_POLL is not None:
        return
    orig_poll = getattr(phys_cls, "poll", None)
    if not callable(orig_poll):
        return
    _ORIG_PHYSICS_POLL = orig_poll

    @classmethod
    def _gated_physics_poll(cls, context):
        scene = getattr(context, "scene", None)
        if bool(getattr(scene, "substance_painter_mode", False)):
            return False
        return orig_poll(context)

    try:
        phys_cls.poll = _gated_physics_poll
    except Exception:
        _ORIG_PHYSICS_POLL = None


def _restore_physics_panels_for_painter():
    global _ORIG_PHYSICS_POLL
    if _ORIG_PHYSICS_POLL is None:
        return
    phys_cls = getattr(bpy.types, "PHYSICS_PT_add", None)
    if phys_cls is not None:
        try:
            phys_cls.poll = _ORIG_PHYSICS_POLL
        except Exception:
            pass
    _ORIG_PHYSICS_POLL = None


def register():
    bpy.app.driver_namespace["ATLAS_OPEN_PAINTER_MAP_BAKER"] = _atlas_open_painter_map_baker
    _gate_physics_panels_for_painter()
    _register_painter_brush_curve_controls()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    if IMAGE_FH_atlas_drop_layer is not None:
        bpy.utils.register_class(IMAGE_FH_atlas_drop_layer)
    bpy.types.Scene.substance_painter_mode = BoolProperty(
        name="Substance Painter Mode",
        default=False,
        description="Activate all Substance Painter-style tools, layers, smart masks, and PBR Texture Paint view",
        update=_update_substance_painter_mode,
    )
    bpy.types.Scene.atlas_lowpoly_target_tris = bpy.props.IntProperty(
        name="Low-Poly Target Tris",
        default=5000,
        min=4,
        max=500000,
    )
    bpy.types.Scene.atlas_easy_bake_res = bpy.props.EnumProperty(
        name="Easy Bake Resolution",
        items=[("512", "512", ""), ("1024", "1024", ""), ("2048", "2048", ""), ("4096", "4096", "")],
        default="2048",
    )
    bpy.types.Scene.atlas_easy_bake_preset = bpy.props.EnumProperty(
        name="Easy Bake Preset",
        items=[
            ("GAME_READY", "Game Ready (6)", "Normal, AO, Curvature, Height, Thickness, World Normal"),
            ("FULL", "Full Suite (12)", "All primary + utility + Atlas maps"),
        ],
        default="GAME_READY",
    )
    bpy.types.Scene.atlas_stylized_bake_res = bpy.props.EnumProperty(
        name="Stylized Bake Resolution",
        items=[("512", "512", ""), ("1024", "1024", ""), ("2048", "2048", "")],
        default="1024",
    )
    bpy.types.Scene.atlas_stylized_ue_mode = bpy.props.EnumProperty(
        name="Stylized UE5 Mode",
        items=[
            ("LIT", "Lit (Real-time Lights)", "UE5 Default Lit + Painterly Normal + Fresnel Edge Breakup"),
            ("UNLIT", "Unlit (Baked Look)", "UE5 Unlit + Baked ColorRamp + Fresnel Edge Breakup"),
        ],
        default="LIT",
    )
    bpy.types.Scene.atlas_stylized_export_dir = bpy.props.StringProperty(
        name="Stylized Export Dir",
        subtype="DIR_PATH",
        default=_atlas_stylized_default_export_dir(),
    )
    bpy.types.Scene.atlas_quick_layer_color = FloatVectorProperty(
        name="Layer Base Color",
        subtype="COLOR",
        size=3,
        min=0.0,
        max=1.0,
        default=(0.85, 0.35, 0.18),
    )
    bpy.types.Scene.atlas_uv_drop_as_layer = BoolProperty(
        name="UV Drop as Layer/Mask",
        default=True,
        description="Intercept PNG/JPG drag-and-drop in UV/Image Editor and add as a Photoshop-style Layer or Alpha Mask",
    )
    bpy.types.Scene.atlas_uv_drop_mode = EnumProperty(
        name="UV Drop Mode",
        items=[
            ("LAYER", "Layer", "Drop as Image/Stain Layer on top"),
            ("MASK", "Alpha Mask", "Drop as Alpha/Stain Mask on active layer"),
        ],
        default="LAYER",
    )
    bpy.types.Scene.atlas_uv_drop_blend = EnumProperty(
        name="UV Drop Blend",
        items=_ATLAS_LAYER_BLEND_ITEMS,
        default="MIX",
    )
    bpy.types.Scene.atlas_polygon_fill_active = BoolProperty(
        name="Polygon Fill Active",
        default=False,
        description="Enable Substance Painter-style click/drag Polygon Fill in 3D/2D viewports",
    )
    bpy.types.Scene.atlas_polygon_fill_mode = EnumProperty(
        name="Polygon Fill Mode",
        items=[
            ("TRIANGLE", "Tri", "Fill individual triangles", "MESH_DATA", 0),
            ("POLYGON", "Poly", "Fill quad/n-gon polygons", "FACESEL", 1),
            ("MESH", "Mesh", "Fill connected mesh elements", "OBJECT_DATA", 2),
            ("UV_CHUNK", "UV", "Fill connected UV islands", "UV_ISLANDSEL", 3),
        ],
        default="POLYGON",
    )
    bpy.types.Scene.atlas_polygon_fill_value = bpy.props.FloatProperty(
        name="Polygon Fill Value",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        description="Mask fill grayscale value (1.0 = White/Reveal, 0.0 = Black/Hide)",
    )
    bpy.types.Scene.atlas_polygon_fill_bleed = bpy.props.IntProperty(
        name="UV Bleed (px)",
        default=2,
        min=0,
        max=8,
        description="UV island edge dilation in pixels to prevent seam artifacts",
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
    bpy.types.VIEW3D_HT_header.prepend(_draw_open_painter_3d_channel_selector)
    bpy.types.VIEW3D_HT_header.prepend(_draw_view3d_header_substance_btn)
    bpy.types.IMAGE_HT_header.prepend(_draw_open_painter_channel_selector)
    bpy.types.IMAGE_HT_header.prepend(_draw_image_editor_drop_bar)
    bpy.types.VIEW3D_HT_tool_header.prepend(_draw_open_painter_brush_bar)
    bpy.types.IMAGE_HT_tool_header.prepend(_draw_open_painter_brush_bar)
    _subscribe_open_painter_channel_refresh()

    def _track_sp_kmi(keymap, item, mode_gated=True):
        _addon_keymaps.append((keymap, item))
        if mode_gated:
            _substance_mode_keymaps.append((keymap, item))
        return item

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new(
            PAINT_OT_enter_substance_mode.bl_idname,
            type="P",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        _track_sp_kmi(km, kmi, mode_gated=False)

        kmi_b = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="B",
            value="PRESS",
            ctrl=True,
            shift=True,
        )
        _track_sp_kmi(km, kmi_b)
        kmi_f8 = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="F8",
            value="PRESS",
        )
        _track_sp_kmi(km, kmi_f8)
        # Painter mappings are scoped to these Blender editor keymaps and every
        # operator is deactivated cleanly when Substance Mode is OFF.
        km_tp = kc.keymaps.new(name="Image Paint", space_type="EMPTY")
        for key in ("Y", "U", "I"):
            kmi_quick = km.keymap_items.new(
                PAINT_OT_quick_mask_shortcut.bl_idname, type=key, value="PRESS"
            )
            kmi_quick.properties.action = key
            _track_sp_kmi(km, kmi_quick)
        kmi_x = km_tp.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type="X", value="PRESS")
        kmi_x.properties.action = "INVERT_COLOR"
        _track_sp_kmi(km_tp, kmi_x)
        kmi_pf_3d = km_tp.keymap_items.new(
            PAINT_OT_atlas_polygon_fill_click.bl_idname, type="LEFTMOUSE", value="PRESS", head=True
        )
        _track_sp_kmi(km_tp, kmi_pf_3d)
        kmi_pf_v3d = km.keymap_items.new(
            PAINT_OT_atlas_polygon_fill_click.bl_idname, type="LEFTMOUSE", value="PRESS", head=True
        )
        _track_sp_kmi(km, kmi_pf_v3d)
        for key, action in (("LEFT_BRACKET", "BRUSH_SMALLER"), ("RIGHT_BRACKET", "BRUSH_LARGER")):
            kmi_size = km_tp.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type=key, value="PRESS")
            kmi_size.properties.action = action
            _track_sp_kmi(km_tp, kmi_size)

        for key, action in (
            ("ONE", "TOOL_PAINT"),
            ("TWO", "TOOL_ERASER"),
            ("FOUR", "TOOL_FILL"),
            ("FIVE", "TOOL_SMEAR"),
            ("SIX", "TOOL_CLONE"),
        ):
            kmi_tool = km.keymap_items.new(PAINT_OT_painter_shortcut.bl_idname, type=key, value="PRESS")
            kmi_tool.properties.action = action
            _track_sp_kmi(km, kmi_tool)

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
            _track_sp_kmi(km, kmi_shortcut)

        # Open Painter native-view bindings are isolated to registered Open Painter areas.
        # Painter 3 is Open Painter's view-planar vector projection brush.
        kmi_projection = km.keymap_items.new(
            PAINT_OT_open_painter_shortcut.bl_idname, type="THREE", value="PRESS"
        )
        kmi_projection.properties.action = "TOOL_PROJECTION"
        _track_sp_kmi(km, kmi_projection)

        for key, action in (
            ("F5", "VIEW_PERSP"),
            ("F6", "VIEW_ORTHO"),
            ("F10", "VIEW_RENDERED"),
        ):
            kmi_view3d_fn = km.keymap_items.new(
                PAINT_OT_open_painter_shortcut.bl_idname, type=key, value="PRESS"
            )
            kmi_view3d_fn.properties.action = action
            _track_sp_kmi(km, kmi_view3d_fn)

        km_image = kc.keymaps.new(name="Image", space_type="IMAGE_EDITOR")
        kmi_pf_2d = km_image.keymap_items.new(
            PAINT_OT_atlas_polygon_fill_click.bl_idname, type="LEFTMOUSE", value="PRESS"
        )
        _track_sp_kmi(km_image, kmi_pf_2d)
        for key in ("Y", "U", "I"):
            kmi_quick = km_image.keymap_items.new(
                PAINT_OT_quick_mask_shortcut.bl_idname, type=key, value="PRESS"
            )
            kmi_quick.properties.action = key
            _track_sp_kmi(km_image, kmi_quick)
        open_painter_shortcuts = (
            ("F", False, False, False, "FOCUS_VIEW"),
            ("ONE", False, False, False, "TOOL_PAINT"),
            ("TWO", False, False, False, "TOOL_ERASER"),
            ("FOUR", False, False, False, "TOOL_FILL"),
            ("FIVE", False, False, False, "TOOL_SMEAR"),
            ("SIX", False, False, False, "TOOL_CLONE"),
            ("SEVEN", False, False, False, "TOOL_EYEDROPPER"),
            ("P", False, False, False, "TOOL_EYEDROPPER"),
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
            ("TAB", False, False, False, "TOGGLE_FULLSCREEN_UI"),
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
                _track_sp_kmi(keymap, kmi_open)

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
                _track_sp_kmi(keymap, kmi_stencil)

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
            _track_sp_kmi(km, kmi_camera)

        # Painter 2D UV view: Alt+MMB pan and Alt+RMB zoom.
        for mouse_button, action in (
            ("MIDDLEMOUSE", "PAN_2D"),
            ("RIGHTMOUSE", "ZOOM_2D"),
        ):
            kmi_2d_nav = km_image.keymap_items.new(
                PAINT_OT_open_painter_2d_nav.bl_idname,
                type=mouse_button,
                value="PRESS",
                alt=True,
            )
            kmi_2d_nav.properties.action = action
            _track_sp_kmi(km_image, kmi_2d_nav)

        # Painter Alt+Shift+LMB snaps 3D camera orbit to 90-degree increments.
        kmi_camera_snap = km.keymap_items.new(
            PAINT_OT_open_painter_camera_snap.bl_idname,
            type="LEFTMOUSE",
            value="PRESS",
            alt=True,
            shift=True,
        )
        _track_sp_kmi(km, kmi_camera_snap)

        # Substance Painter Shift+RMB rotates the viewport lighting environment.
        kmi_environment = km.keymap_items.new(
            PAINT_OT_open_painter_environment_rotate.bl_idname,
            type="RIGHTMOUSE",
            value="PRESS",
            shift=True,
        )
        _track_sp_kmi(km, kmi_environment)

        # Painter L toggles the last selected symmetry axis in Open Painter views.
        for keymap in (km, km_image):
            kmi_symmetry = keymap.keymap_items.new(
                PAINT_OT_open_painter_symmetry_axis.bl_idname,
                type="L",
                value="PRESS",
            )
            kmi_symmetry.properties.action = "TOGGLE_ACTIVE"
            _track_sp_kmi(keymap, kmi_symmetry)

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
                _track_sp_kmi(keymap, kmi_adjust)

        # Painter N temporarily ignores the active stencil only in Open Painter views.
        for keymap in (km, km_image):
            kmi_bypass = keymap.keymap_items.new(
                PAINT_OT_open_painter_stencil_bypass.bl_idname,
                type="N",
                value="PRESS",
            )
            _track_sp_kmi(keymap, kmi_bypass)

        active_scene = getattr(bpy.context, "scene", None)
        _sync_substance_keymaps(bool(getattr(active_scene, "substance_painter_mode", False)))
    if _on_substance_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_substance_load_post)


@bpy.app.handlers.persistent
def _on_substance_load_post(_dummy):
    if bpy.app.background:
        return

    def _resume_painter_on_load():
        try:
            wm = getattr(bpy.context, "window_manager", None)
            win = wm.windows[0] if wm and wm.windows else None
            scene = getattr(win, "scene", None)
            if win is None or scene is None:
                return None
            if not getattr(scene, "substance_painter_mode", False):
                return None
            ws_name = win.workspace.name if getattr(win, "workspace", None) else ""
            if ws_name != "Substance Painter":
                scene.substance_painter_mode = False
                _sync_substance_keymaps(False)
                return None
            _sync_substance_keymaps(True)
            if bpy.app.version >= (5, 2, 0) and _open_painter_runtime_ready():
                has_mounted_2d = any(
                    a.type == "IMAGE_EDITOR" and _open_painter_area_registered(a)
                    for a in win.screen.areas
                )
                if not has_mounted_2d:
                    _subscribe_open_painter_channel_refresh()
                    _schedule_open_painter_dual_view(hide_asset_shelf=False)
        except Exception:
            pass
        return None

    bpy.app.timers.register(_resume_painter_on_load, first_interval=0.6)


def unregister():
    if _on_substance_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_substance_load_post)
    _restore_physics_panels_for_painter()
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
    _substance_mode_keymaps.clear()
    bpy.types.VIEW3D_HT_header.remove(_draw_view3d_header_substance_btn)
    bpy.types.VIEW3D_HT_header.remove(_draw_open_painter_3d_channel_selector)
    bpy.types.IMAGE_HT_header.remove(_draw_open_painter_channel_selector)
    bpy.types.IMAGE_HT_header.remove(_draw_image_editor_drop_bar)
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
    for prop_name in (
        "atlas_lowpoly_target_tris",
        "atlas_easy_bake_res",
        "atlas_easy_bake_preset",
        "atlas_stylized_bake_res",
        "atlas_stylized_ue_mode",
        "atlas_stylized_export_dir",
        "atlas_quick_layer_color",
        "atlas_uv_drop_as_layer",
        "atlas_uv_drop_mode",
        "atlas_uv_drop_blend",
        "atlas_polygon_fill_active",
        "atlas_polygon_fill_mode",
        "atlas_polygon_fill_value",
        "atlas_polygon_fill_bleed",
    ):
        if hasattr(bpy.types.Scene, prop_name):
            delattr(bpy.types.Scene, prop_name)
    _unregister_painter_brush_curve_controls()
    if IMAGE_FH_atlas_drop_layer is not None:
        try:
            bpy.utils.unregister_class(IMAGE_FH_atlas_drop_layer)
        except Exception:
            pass
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

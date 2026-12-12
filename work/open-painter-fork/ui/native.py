"""Painter arrangement using Blender panels, RNA widgets and its native asset shelf."""

from pathlib import Path

import bpy
"""Painter arrangement using Blender panels, RNA widgets and its native asset shelf."""

from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from bpy.utils import previews as bpy_previews
from bpy_extras.io_utils import ImportHelper

from ..constants import BLEND_ITEMS
from ..core import layer_stack
from ..core.layer_stack import active, channel_for, visible_rows
from ..core.project_manager import active_set, require_set
from ..core import layer_store
from ..evaluation import structure_memo
from . import editor, selection
from .dock import assets, state
from .operators import SafeOperator
from ..utils.logging import logger
from . import library_categories as categories

ASSET_KEY = "open_painter_catalog_entry"


def catalog(local=True):
    """Every shelf entry; ``local=False`` leaves out the open file's textures (and never reads ``bpy.data``)."""
    from ..smart_masks.library import PRESETS
    from ..smart_materials.catalog import CATALOG
    from ..smart_materials.portable import entries as installed_materials

    return assets.MATERIALS + [
        (name, "SMART_RECIPE", name, data["layers"][0]["color"], data["layers"][0]["roughness"], "")
        for name, data in CATALOG.items()
    ] + [
        (p[0], "SMART_MASK", p[0], (0.5, 0.5, 0.5), 0.5, "") for p in PRESETS
    ] + categories.extras(local) + (installed_materials() if local else [])


def handles():
    return [image for image in bpy.data.images if ASSET_KEY in image]


_LAYER_PREVIEW_PENDING = set()
_LAYER_PREVIEW_TIMER_ACTIVE = False
_LAYER_PREVIEW_SIZE = 32
_LAYER_PREVIEW_NAME_PREFIX = ".OP Layer Preview "
try:
    bpy_previews.remove(_LAYER_PREVIEW_COLLECTION)
except Exception:
    pass
_LAYER_PREVIEW_COLLECTION = bpy_previews.new()
_LAYER_PREVIEW_SIGNATURES = {}


def _layer_preview_image(layer, texture_set=None, seen=None):
    """Resolve this layer's texture or a representative descendant of a folder."""
    seen = set() if seen is None else seen
    layer_id = str(getattr(layer, "id", "") or "")
    if layer_id in seen:
        return None
    seen.add(layer_id)

    asset_key = str(layer.get("open_painter_asset_key", "") or "")
    if asset_key:
        image = next(
            (item for item in bpy.data.images if item.get(ASSET_KEY) == asset_key),
            None,
        )
        if image is not None:
            return image

    for channel_name in ("BASE_COLOR", "NORMAL", "ROUGHNESS", "METALLIC"):
        channel = channel_for(layer, channel_name)
        image = getattr(channel, "image", None) if channel is not None else None
        if image is not None:
            return image

    if getattr(layer, "type", "") == "FOLDER" and texture_set is not None:
        for child in texture_set.layers:
            if child.parent_id == layer_id:
                image = _layer_preview_image(child, texture_set, seen)
                if image is not None:
                    return image
    return None


def _layer_preview_color(layer, texture_set=None, seen=None):
    """Return a representative Base Color for image-free fill and folder layers."""
    seen = set() if seen is None else seen
    layer_id = str(getattr(layer, "id", "") or "")
    if layer_id in seen:
        return None
    seen.add(layer_id)

    channel = channel_for(layer, "BASE_COLOR")
    image = getattr(channel, "image", None) if channel is not None else None
    if channel is not None and image is None:
        try:
            return tuple(float(value) for value in channel.color)
        except Exception:
            pass

    if getattr(layer, "type", "") == "FOLDER" and texture_set is not None:
        for child in texture_set.layers:
            if child.parent_id == layer_id:
                color = _layer_preview_color(child, texture_set, seen)
                if color is not None:
                    return color
    return None


def _layer_preview_signature(layer, source, color):
    return repr((
        source.name_full if source is not None else "",
        tuple(source.size) if source is not None else (),
        bool(source.is_dirty) if source is not None else False,
        bool(getattr(layer, "dirty", False)),
        color,
    ))


def _layer_preview_pixels(image, color=None, size=_LAYER_PREVIEW_SIZE):
    """Build a compact independent preview buffer; never modify source/shelf images."""
    from array import array

    pixels = array("f")
    if image is not None and image.size[0] > 0 and image.size[1] > 0 and image.has_data:
        width, height = int(image.size[0]), int(image.size[1])
        source = image.pixels
        for y in range(size):
            source_y = min(height - 1, int((y + 0.5) * height / size))
            for x in range(size):
                source_x = min(width - 1, int((x + 0.5) * width / size))
                offset = (source_y * width + source_x) * 4
                pixels.extend(source[offset:offset + 4])
        return pixels

    rgba = tuple(color or (0.45, 0.45, 0.45, 1.0))
    if len(rgba) == 3:
        rgba += (1.0,)
    for _ in range(size * size):
        pixels.extend(rgba[:4])
    return pixels


def _create_layer_preview(layer, texture_set=None):
    """Create an independent custom UI icon; never add images to the artist's .blend."""
    source = _layer_preview_image(layer, texture_set)
    color = _layer_preview_color(layer, texture_set) if source is None else None
    if source is None and color is None:
        return 0

    layer_id = str(getattr(layer, "id", "") or layer.as_pointer())
    preview_name = _LAYER_PREVIEW_NAME_PREFIX + layer_id
    signature = _layer_preview_signature(layer, source, color)
    try:
        preview = _LAYER_PREVIEW_COLLECTION.get(preview_name)
        if (
            preview is not None
            and _LAYER_PREVIEW_SIGNATURES.get(preview_name) == signature
            and preview.icon_id
        ):
            return int(preview.icon_id)

        if preview is not None:
            del _LAYER_PREVIEW_COLLECTION[preview_name]
        preview = _LAYER_PREVIEW_COLLECTION.new(preview_name)
        pixels = _layer_preview_pixels(source, color)
        preview.image_size = (_LAYER_PREVIEW_SIZE, _LAYER_PREVIEW_SIZE)
        preview.image_pixels_float = pixels
        _LAYER_PREVIEW_SIGNATURES[preview_name] = signature
        return int(preview.icon_id)
    except Exception:
        return 0


def _flush_layer_preview_queue():
    global _LAYER_PREVIEW_TIMER_ACTIVE
    _LAYER_PREVIEW_TIMER_ACTIVE = False
    pending = set(_LAYER_PREVIEW_PENDING)
    _LAYER_PREVIEW_PENDING.clear()
    texture_set = active_set(bpy.context)
    if texture_set is not None:
        wanted = {str(layer_id) for layer_id in pending}
        for layer in texture_set.layers:
            if str(layer.id) in wanted:
                _create_layer_preview(layer, texture_set)
    manager = getattr(bpy.context, "window_manager", None)
    if manager is not None:
        for window in manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    return None


def _queue_layer_preview(layer):
    global _LAYER_PREVIEW_TIMER_ACTIVE
    layer_id = str(getattr(layer, "id", "") or "")
    if not layer_id:
        return
    _LAYER_PREVIEW_PENDING.add(layer_id)
    if _LAYER_PREVIEW_TIMER_ACTIVE:
        return
    try:
        bpy.app.timers.register(_flush_layer_preview_queue, first_interval=0.1)
        _LAYER_PREVIEW_TIMER_ACTIVE = True
    except Exception:
        pass


def _layer_preview_icon(layer, texture_set=None, create=False):
    """Read a cached icon; generate missing entries outside Blender's UI draw callback."""
    source = _layer_preview_image(layer, texture_set)
    color = _layer_preview_color(layer, texture_set) if source is None else None
    if source is None and color is None:
        return 0
    signature = _layer_preview_signature(layer, source, color)
    preview_name = _LAYER_PREVIEW_NAME_PREFIX + str(
        getattr(layer, "id", "") or layer.as_pointer()
    )
    preview = _LAYER_PREVIEW_COLLECTION.get(preview_name)
    if (
        preview is not None
        and _LAYER_PREVIEW_SIGNATURES.get(preview_name) == signature
        and preview.icon_id
    ):
        return int(preview.icon_id)
    if create:
        return _create_layer_preview(layer, texture_set)
    _queue_layer_preview(layer)
    return 0


@persistent
def unmark_handles(_):
    """Shelf handles are runtime UI state rebuilt on load: never write them
    into the artist's .blend. Without a fake user or asset mark they have no
    users, so the file writer skips them while they stay usable in session."""
    for image in handles():
        if image.asset_data:
            image.asset_clear()
        image.use_fake_user = False


@persistent
def remark_handles(_):
    if handles() and not bpy.app.background:
        prepare_assets()


def description_of(entry, CATALOG):
    if entry[1] == 'LIBRARY_SMART':
        return 'Installed smart material: editable master controls and mesh-aware effects'
    return (
        "Smart mask: apply to the selected layer or folder"
        if entry[1] == "SMART_MASK"
        else CATALOG[entry[0]]["description"] if entry[1] == "SMART_RECIPE"
        else "Apply to the selected channel or mask" if entry[1] in {"FILTER", "PROCEDURAL", "TEXTURE"}
        else "Texture painting brush" if entry[1] == "BRUSH"
        else "Brush alpha" if entry[1] == "ALPHA"
        else "Geometry effect: adds pieces to the selected object" if entry[1] == "GEOMETRY"
        else "Open Painter material"
    )


def prepare_assets(*, refresh_sources=False):
    # Images are asset handles only; activation always routes through Painter.
    # Only entries that point at data of the open file (imported textures and
    # alphas) get a local handle: the built-in catalog is read from the shelf
    # library (shelf_library.py), so it never crowds the file's image lists.
    from ..smart_materials.catalog import CATALOG
    from ..constants import VERSION
    from . import shelf_library
    shelf_library.forget_facts()   # a loaded file lists its assets anew
    handles = {image.get(ASSET_KEY): image for image in bpy.data.images if ASSET_KEY in image}
    entries = catalog()
    for entry in entries:
        entry_key = categories.key(entry)
        category = categories.KIND_CATEGORY[entry[1]]
        if shelf_library.is_builtin(entry):
            stale = handles.pop(entry_key, None)
            if stale is not None:
                # A handle a previous version wrote into this file (or made in
                # this session): the library carries the entry now.
                if stale.asset_data:
                    stale.asset_clear()
                stale.use_fake_user = False
                if not stale.users:
                    bpy.data.images.remove(stale)
            continue
        path = (
            Path(__file__).resolve().parents[1]
            / "assets/previews"
            / (entry[0].replace(" ", "_") + ".png")
        )
        if entry[1] == 'LIBRARY_SMART':
            path = Path(entry[2]).with_suffix('.png')
        if category not in {"MATERIALS", "SMART_MATERIALS", "MASKS"}:
            path = Path("/__open_painter_no_preview__")
        preview_version = (f'{VERSION}:{path.stat().st_mtime_ns}'
                           if entry[1] == 'LIBRARY_SMART' and path.exists() else VERSION)
        source = (bpy.data.images.get(entry[2]) if entry[1] == "TEXTURE" else
                  bpy.data.textures.get(entry[2]) if entry[1] == "ALPHA" and entry[2] else None)
        image = (assets.preview(entry[0]) if path.exists() and entry[1] != 'LIBRARY_SMART'
                 else handles.get(entry_key))
        if image is None and source:
            image = next((handle for handle in handles.values()
                          if handle.get(categories.SOURCE_KEY) == source
                          and handle.get(categories.ASSET_CATEGORY_KEY) == category), None)
        if not image:
            # Library entries remain usable while a rendered preview is absent.
            # This is explicitly a color swatch, never a claimed material render.
            image = bpy.data.images.new(entry[0], width=32, height=32)
            image.generated_color = (*entry[3], 1)
            image.use_fake_user = True
            image["open_painter_preview_kind"] = "COLOR_SWATCH"
        image[ASSET_KEY] = entry_key
        image[categories.ASSET_CATEGORY_KEY] = category
        if image.asset_data and image.asset_data.catalog_id != categories.CATALOG_IDS[category]:
            image.asset_data.catalog_id = categories.CATALOG_IDS[category]   # the shelf's category tab
        if source:
            image[categories.SOURCE_KEY] = source
        old_handle = handles.get(entry_key)
        if old_handle and old_handle != image and old_handle.asset_data:
            old_handle.asset_clear()
            del old_handle[ASSET_KEY]
        image.name = entry[0] if source is None else entry[0] + " · Painter Asset"
        if not image.asset_data:
            image.asset_mark()
        image.asset_data.catalog_id = categories.CATALOG_IDS[category]
        description = description_of(entry, CATALOG)
        if (path.exists() or category not in {"MATERIALS", "SMART_MATERIALS", "MASKS"}) and "open_painter_preview_kind" in image:
            del image["open_painter_preview_kind"]
        image.asset_data.description = description + (
            " (Color swatch preview)" if image.get("open_painter_preview_kind") == "COLOR_SWATCH" else ""
        )
        if not path.exists() and ((source and refresh_sources) or image.get("open_painter_preview_version") != preview_version or image.preview is None or not image.preview.image_size[0]):
            import numpy as np
            source_image = source.image if isinstance(source, bpy.types.Texture) else source
            if source_image:
                source_path = bpy.path.abspath(source_image.filepath)
                if source_path and not source_image.is_dirty and Path(source_path).is_file():
                    # Use Blender's native thumbnail loader for file textures;
                    # avoid copying their full raster into Python just to browse.
                    with bpy.context.temp_override(id=image):
                        bpy.ops.ed.lib_id_load_custom_preview(filepath=source_path)
                    image["open_painter_preview_version"] = preview_version
                    continue
                from ..core.image_manager import pixels
                rgba = pixels(source_image)
                ys = np.linspace(0, rgba.shape[0] - 1, 48).astype(int)
                xs = np.linspace(0, rgba.shape[1] - 1, 48).astype(int)
                rgba = rgba[ys[:, None], xs]
            else:
                rgba = categories.make_preview(entry)
            preview = image.preview_ensure()
            preview.image_size = (rgba.shape[1], rgba.shape[0])
            preview.image_pixels_float = rgba.ravel()
            image["open_painter_preview_version"] = preview_version
        if path.exists() and (image.get("open_painter_preview_version") != preview_version or image.preview is None or not image.preview.image_size[0]):
            with bpy.context.temp_override(id=image):
                bpy.ops.ed.lib_id_load_custom_preview(filepath=str(path))
            image["open_painter_preview_version"] = preview_version
    valid = {categories.key(entry) for entry in entries if not shelf_library.is_builtin(entry)}
    for handle in handles.values():
        if handle.get(ASSET_KEY) not in valid and handle.asset_data:
            handle.asset_clear()


def resolve_entry(context, *, entry_key="", asset=None, library_type="LOCAL", library_identifier="",
                  relative_identifier=""):
    """(entry, source image or texture, key) for a shelf activation or an explicit key."""
    from . import shelf_library
    handle, source = None, None
    if not entry_key:
        asset = asset if asset is not None else getattr(context, "asset", None)
        handle = asset.local_id if asset else None
        if asset is not None and handle is None and shelf_library.is_library_asset(asset):
            entry_key = shelf_library.key_of(asset)
        elif handle is None and library_type == "LOCAL" and relative_identifier:
            handle = bpy.data.images.get(relative_identifier.split("/", 1)[-1])
        elif handle is None and library_identifier == shelf_library.LIBRARY_NAME:
            # Activation without an asset in context (scripts, tests): the
            # identifier ends in the library image's name.
            entry_key = shelf_library.key_for_name(relative_identifier.rsplit("/", 1)[-1])
    if handle is not None:
        if ASSET_KEY not in handle:
            raise ValueError("Select an Open Painter asset.")
        entry_key, source = handle[ASSET_KEY], handle.get(categories.SOURCE_KEY)
    elif entry_key:
        local = next((image for image in bpy.data.images if image.get(ASSET_KEY) == entry_key), None)
        if local is not None:
            source = local.get(categories.SOURCE_KEY)
    if not entry_key:
        raise ValueError("Select an Open Painter asset.")
    entry = next((e for e in catalog() if categories.key(e) == entry_key), None)
    if entry is None:
        raise ValueError("This asset is no longer available. Refresh the library.")
    return entry, source, entry_key


def entry_for_key(entry_key):
    return next((e for e in catalog() if categories.key(e) == entry_key), None)


def application_target(context, entry):
    """What applying ``entry`` would change, in words, or why it cannot be applied."""
    from ..core.project_manager import active_set
    from . import selection
    kind = entry[1]
    if kind == "GEOMETRY":
        obj = context.active_object
        return (f"Adds pieces to {obj.name}" if obj is not None else "Select an object first"), obj is not None
    if kind in {"BRUSH", "ALPHA"}:
        return "Sets the brush; the paint destination stays as it is", True
    ts = active_set(context)
    if ts is None:
        return "Create a texture set first", False
    target = selection.resolve(context, ts)
    layer = target.layer
    if kind in {"FILL", "SMART", "SMART_RECIPE", "LIBRARY_SMART"}:
        return f"Adds an editable group to {ts.name}", True
    if kind == "SMART_MASK":
        if layer is None:
            return "Select a layer or folder for the mask", False
        return f"Adds to the mask stack of {layer.name}", True
    if kind in {"FILTER", "PROCEDURAL", "TEXTURE"}:
        if layer is None:
            return "Select a layer first", False
        if selection.ui_state(context).selection_kind == selection.MASK:
            return f"Applies to the mask stack of {layer.name}", True
        if layer.type != "FILL":
            return f"{layer.name} is not a fill layer: select its mask or a fill layer", kind == "FILTER" and layer.type == "PAINT"
        channel = context.scene.open_painter.properties_channel.replace("_", " ").title()
        return f"Applies to {layer.name} › {channel}", True
    return "Applies to the active texture set", True


def missing_requirements(context, entry):
    """Mesh maps the asset reads that the active set has not baked."""
    from ..core.project_manager import active_set
    ts = active_set(context)
    if ts is None:
        return []
    required = set()
    if entry[1] == "SMART_RECIPE":
        from ..smart_materials.composer import requirements
        required = requirements(entry[0])
    elif entry[1] == 'LIBRARY_SMART':
        from ..smart_materials import portable
        required = portable.requirements(portable.header(entry[2]))
    elif entry[1] == "SMART_MASK":
        from ..smart_masks.library import PRESETS
        from ..generators.base import required_maps
        preset = next((p for p in PRESETS if p[0] == entry[0]), None)
        required = required_maps(preset[1]) if preset else set()
    available = {entry.kind for entry in ts.baked_maps if entry.image and all(entry.image.size)}
    return sorted(required - available)


class OP_OT_native_asset(SafeOperator, bpy.types.Operator):
    """Apply an asset immediately when it is clicked in the shelf, as in Painter.

    The Assets panel retains an explicit Apply action for the currently shown asset."""
    bl_idname = "open_painter.native_asset"
    bl_label = "Apply Painter Asset"
    bl_options = {"UNDO"}
    asset_library_type: bpy.props.EnumProperty(
        items=[
            ("LOCAL", "Local", "", 1),
            ("ALL", "All", "", 2),
            ("CUSTOM", "Custom", "", 100),
            ("ESSENTIALS", "Essentials", "", 3),
        ],
        default="LOCAL",
    )
    asset_library_identifier: bpy.props.StringProperty()
    relative_asset_identifier: bpy.props.StringProperty()
    # SKIP_SAVE: a Replace click must not turn later plain clicks into replacements, and a key
    # given by the Assets panel must not stick to the next shelf activation.
    entry_key: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    replace: bpy.props.BoolProperty(name="Replace Masks", default=False, options={"SKIP_SAVE"},
                                    description="Smart masks only: remove the layer's masks before adding this one")
    replace_masks: bpy.props.BoolProperty(options={"HIDDEN", "SKIP_SAVE"})   # older scripts
    apply_now: bpy.props.BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"},
                                      description="Apply from an explicit Assets-panel action")

    @classmethod
    def description(cls, context, properties):
        if properties.replace or properties.replace_masks:
            return "Replace the selected layer's masks with this smart mask"
        return "Apply this asset to the target shown in the Assets panel"

    def invoke(self, context, event):
        # Native shelf activation can fire on both press and release.
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return {"CANCELLED"}
        if self.apply_now or self.entry_key:
            return self.execute(context)
        try:
            entry, _source, key = resolve_entry(context, asset=getattr(context, "asset", None),
                                                library_type=self.asset_library_type,
                                                library_identifier=self.asset_library_identifier,
                                                relative_identifier=self.relative_asset_identifier)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        # Painter applies a clicked material from the shelf immediately. Keep the
        # Blender press/release guard above so one physical click creates only one layer.
        return self.execute(context)

    # Blender's shelf invokes this with the active AssetRepresentation in context.
    def run(self, context):
        entry, source, key = resolve_entry(context, entry_key=self.entry_key, asset=getattr(context, "asset", None),
                                           library_type=self.asset_library_type,
                                           library_identifier=self.asset_library_identifier,
                                           relative_identifier=self.relative_asset_identifier)
        area = context.area
        region = next((r for r in area.regions if r.type == "WINDOW"), None) if area is not None else None
        if region is not None:
            with context.temp_override(region=region):
                self.apply_entry(context, entry, source)
        else:
            self.apply_entry(context, entry, source)
        selection.ui_state(context).pending_asset = key
        if area is not None:
            area.tag_redraw()

    def apply_entry(self, context, entry, source):
        if categories.activate(context, entry, source):
            return
        if entry[1] == 'LIBRARY_SMART':
            from .assets_panel import apply_document
            apply_document(context, require_set(context), entry[2])
        elif entry[1] == "SMART_MASK":
            from ..smart_masks.library import apply, PRESETS
            from ..generators.base import required_maps
            from ..baking.bake_manager import refresh_stale_curvature
            ts = require_set(context)
            preset = next((p for p in PRESETS if p[0] == entry[0]), None)
            refreshed = preset and refresh_stale_curvature(ts, required_maps(preset[1]), context)
            if refreshed:
                self.report({"INFO"}, "Rebaking the edge map in the background; the mask updates when it lands"
                            if refreshed == 'QUEUED' else "Edge map rebaked with smooth curvature before adding the mask")
            apply(ts, entry[0], replace=self.replace or self.replace_masks)
        elif entry[1] == "SMART_RECIPE":
            from ..smart_materials.composer import apply, requirements
            from ..baking.bake_manager import refresh_stale_curvature
            ts = require_set(context)
            refreshed = refresh_stale_curvature(ts, requirements(entry[0]), context)
            if refreshed:
                self.report({"INFO"}, "Rebaking the edge map in the background; the material updates when it lands"
                            if refreshed == 'QUEUED' else "Edge map rebaked with smooth curvature before adding the material")
            apply(ts, entry[0])
        else:
            assets.apply(context, entry)
        ts = require_set(context)
        layer = active(ts)
        if layer is None:
            if context.area is not None:
                context.area.tag_redraw()
            return
        if entry[1] in {"FILL", "SMART", "SMART_RECIPE", "LIBRARY_SMART", "FILE"}:
            try:
                layer["open_painter_asset_key"] = categories.key(entry)
            except Exception:
                pass
        if entry[1] in {"BRUSH", "ALPHA"}:
            # Brushes and alphas change the tool, not the stack: the selected
            # mask stays the paint target.
            kind = selection.ui_state(context).selection_kind
        else:
            kind = selection.MASK if entry[1] == "SMART_MASK" else selection.CONTENT
        selection.select(context, layer.id, kind, ts=ts, synchronize=False)
        if kind == selection.CONTENT:
            _layer_preview_icon(layer, texture_set=ts, create=True)


def _native_asset_drop_target(context, event):
    """Ray-cast the Object Mode viewport under the pointer; selection is irrelevant."""
    from bpy_extras import view3d_utils

    area, region = context.area, context.region
    if area is None or area.type != "VIEW_3D" or region is None or region.type != "WINDOW":
        raise ValueError("Drop the material on a visible mesh in a 3D View.")
    if getattr(context, "mode", "OBJECT") != "OBJECT":
        raise ValueError("Switch to Object Mode before dropping a material.")
    region_3d = getattr(context, "region_data", None)
    if region_3d is None:
        raise ValueError("The target 3D View has no active camera region.")
    coord = (event.mouse_region_x, event.mouse_region_y)
    if not (0 <= coord[0] < region.width and 0 <= coord[1] < region.height):
        raise ValueError("Drop inside the 3D View over the target object.")
    origin = view3d_utils.region_2d_to_origin_3d(region, region_3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, region_3d, coord)
    hit, _location, _normal, face_index, evaluated_obj, _matrix = context.scene.ray_cast(
        context.evaluated_depsgraph_get(), origin, direction
    )
    if not hit or evaluated_obj is None:
        raise ValueError("Drop the material directly on a visible mesh object.")
    obj = getattr(evaluated_obj, "original", None) or evaluated_obj
    if obj.type != "MESH":
        raise ValueError("Painter materials can be dropped only on mesh objects.")
    slot_index = int(getattr(obj, "active_material_index", 0))
    mesh = getattr(evaluated_obj, "data", None)
    if mesh is not None and 0 <= face_index < len(mesh.polygons):
        slot_index = int(mesh.polygons[face_index].material_index)
    if obj.material_slots:
        slot_index = min(max(0, slot_index), len(obj.material_slots) - 1)
    else:
        slot_index = 0
    return obj, slot_index


def _ensure_asset_drop_texture_set(scene, obj, slot_index):
    """Use the matching Painter set, or make a new set for this mesh material slot."""
    project = getattr(scene, "open_painter", None)
    if project is None:
        raise ValueError("Enable Open Painter before dropping a material.")
    for index, texture_set in enumerate(project.texture_sets):
        if any(ref.object == obj and int(ref.slot_index) == int(slot_index)
               for ref in texture_set.assignments):
            project.active_texture_set = index
            return texture_set

    if obj.type != "MESH":
        raise ValueError("Painter materials can be dropped only on mesh objects.")
    if not obj.data.uv_layers:
        raise ValueError(f"{obj.name} has no UV map. Unwrap it before texturing.")
    if obj.library is not None or obj.data.library is not None:
        raise ValueError("This linked mesh is read-only; make it local before texturing.")
    if slot_index < 0 or (obj.material_slots and slot_index >= len(obj.material_slots)):
        raise ValueError("The dropped-on material slot no longer exists.")

    original_mesh = obj.data
    copied_mesh = None
    if original_mesh.users > 1:
        copied_mesh = original_mesh.copy()
        copied_mesh.name = original_mesh.name + " · Painter"
        obj.data = copied_mesh
    from ..core import texture_set_manager
    existing_set_ids = {item.id for item in project.texture_sets}
    try:
        texture_set = texture_set_manager.create(scene, f"{obj.name} · Texture Set")
        texture_set_manager.assign(scene, texture_set, obj, slot_index)
    except Exception:
        try:
            for index in range(len(project.texture_sets) - 1, -1, -1):
                if project.texture_sets[index].id not in existing_set_ids:
                    texture_set_manager.remove(scene, index)
        finally:
            if copied_mesh is not None:
                obj.data = original_mesh
                if copied_mesh.users == 0:
                    bpy.data.meshes.remove(copied_mesh)
        raise
    project.active_texture_set = next(
        i for i, item in enumerate(project.texture_sets) if item.id == texture_set.id
    )
    return texture_set


def _native_asset_drop_preview_layers(entry):
    """Resolve bundled detail maps for an Open Painter material."""
    name, kind, value, _color, _roughness, pattern = entry
    if kind == "SMART_RECIPE":
        from ..smart_materials.catalog import CATALOG
        return list(CATALOG.get(name, {}).get("layers", ()))
    if kind == "LIBRARY_SMART":
        try:
            from ..smart_materials import portable
            return list(portable.header(value).get("layers", ()))
        except (OSError, ValueError, KeyError, TypeError):
            return []
    pattern_sources = {
        "wood": "fine_wood", "steel": "brushed_relief_v2",
        "dirt": "surface_smudges", "concrete": "concrete_pores",
        "fabric": "fabric_weave", "leather": "leather_relief_v2",
        "stone": "granite_minerals", "rubber": "rubber_cracks_v2",
        "brass": "brass_tarnish", "paint": "paint_loss_v2",
        "metal": "machined_scratches", "rust": "rust_relief_v2",
    }
    source_id = pattern_sources.get(str(pattern or "").strip().lower())
    if source_id and kind in {"FILL", "SMART"}:
        return [{
            "name": name,
            "color": tuple(value[:3]) if isinstance(value, (tuple, list)) and len(value) >= 3 else _color,
            "roughness": value[3] if isinstance(value, (tuple, list)) and len(value) >= 4 else _roughness,
            "metallic": value[4] if isinstance(value, (tuple, list)) and len(value) >= 5 else 0.0,
            "generated_source": {"id": source_id, "scale": (1.0, 1.0),
                                 "color": 0.12, "roughness": 0.10, "height": 0.025},
        }]
    return []


def _find_baked_mesh_map_image(obj, map_kind):
    """Return an existing baked Open Painter mesh-map image for obj and map_kind."""
    if obj is None or not map_kind:
        return None
    kind_upper = str(map_kind).strip().upper()
    try:
        from ..core.project_manager import active_project, active_set
        ts = active_set(bpy.context)
        sets = []
        if ts is not None and any(ref.object == obj for ref in getattr(ts, "assignments", ())):
            sets.append(ts)
        project = active_project(bpy.context)
        if project is not None:
            for item in getattr(project, "texture_sets", ()):
                if item not in sets and any(ref.object == obj for ref in getattr(item, "assignments", ())):
                    sets.append(item)
        for item in sets:
            for entry in getattr(item, "baked_maps", ()):
                img = getattr(entry, "image", None)
                if getattr(entry, "kind", None) == kind_upper and img is not None and all(getattr(img, "size", (0, 0))):
                    return img
    except Exception:
        pass
    suffix = f"_{kind_upper}"
    obj_name = getattr(obj, "name", "")
    fallback = None
    for img in bpy.data.images:
        name = getattr(img, "name", "")
        if not name.startswith("__OP_Bake_") or not name.endswith(suffix):
            continue
        if not all(getattr(img, "size", (0, 0))):
            continue
        if obj_name and obj_name in name:
            return img
        if fallback is None:
            fallback = img
    return fallback


def _native_asset_drop_preview_material(entry, obj=None):
    """Build a temporary layered PBR preview from the same Open Painter recipe."""
    name, kind, value, color, roughness, _pattern = entry
    if kind == "FILL" and isinstance(value, (tuple, list)) and len(value) >= 5:
        color, roughness, metallic = value[:3], value[3], value[4]
    else:
        metallic = 0.0
    rgba = tuple(float(component) for component in color[:3]) + (1.0,)
    images_before = {image.as_pointer() for image in bpy.data.images}
    material = bpy.data.materials.new(f".Open Painter Drag Preview {name}")
    material.diffuse_color = rgba
    material.use_nodes = True
    try:
        nodes = material.node_tree.nodes
        links = material.node_tree.links
        shader = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
        if shader is not None:
            shader.inputs["Base Color"].default_value = rgba
            shader.inputs["Roughness"].default_value = float(roughness)
            shader.inputs["Metallic"].default_value = float(metallic)

            from ..smart_materials import generated_sources
            recipe_layers = _native_asset_drop_preview_layers(entry)[:8]
            use_uv = bool(
                obj is not None and getattr(obj, "type", None) == "MESH"
                and getattr(getattr(obj.data, "uv_layers", None), "active", None) is not None
            )
            texcoord = nodes.new("ShaderNodeTexCoord") if recipe_layers else None
            image_nodes = {}

            def image_for(source, label, index, projection="UV"):
                if not isinstance(source, dict) or not source.get("id"):
                    return None
                scale = source.get("scale", (1.0, 1.0))
                if not isinstance(scale, (tuple, list)):
                    scale = (scale, scale)
                if len(scale) < 2:
                    scale = (1.0, 1.0)
                scale = (
                    min(512.0, max(0.001, float(scale[0]))),
                    min(512.0, max(0.001, float(scale[1]))),
                )
                key = (source["id"], scale, projection)
                if key in image_nodes:
                    return image_nodes[key]
                image = generated_sources.load(source["id"])
                mapping = nodes.new("ShaderNodeMapping")
                mapping.location = (-980, 300 - index * 190)
                mapping.inputs["Scale"].default_value = (scale[0], scale[1], 1.0)
                coord_name = "UV" if projection == "UV" and use_uv else "Generated"
                links.new(texcoord.outputs[coord_name], mapping.inputs["Vector"])
                texture = nodes.new("ShaderNodeTexImage")
                texture.label = str(label or source["id"]).replace("_", " ").title()
                texture.image = image
                texture.interpolation = "Linear"
                texture.extension = "REPEAT"
                texture.location = (-760, 300 - index * 190)
                links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
                image_nodes[key] = texture
                return texture

            def baked_node_for(map_kind, index):
                baked_img = _find_baked_mesh_map_image(obj, map_kind)
                if baked_img is None:
                    return None
                key = ("__baked__", map_kind, baked_img.as_pointer())
                if key in image_nodes:
                    return image_nodes[key]
                texture = nodes.new("ShaderNodeTexImage")
                texture.label = f"Baked {map_kind}"
                texture.image = baked_img
                texture.interpolation = "Linear"
                texture.extension = "EXTEND"
                texture.location = (-760, -520 - index * 120)
                if texcoord is not None:
                    links.new(texcoord.outputs["UV" if use_uv else "Generated"], texture.inputs["Vector"])
                image_nodes[key] = texture
                return texture

            def factor_for(mask, layer_spec, index):
                opacity = min(1.0, max(0.0, float(layer_spec.get("opacity", 1.0))))
                if not mask:
                    return None, opacity
                mask_source = mask.get("generated_source")
                projection = mask.get("projection", layer_spec.get("projection", "UV"))
                texture = image_for(mask_source, mask.get("kind", "Mask"), index, projection)
                if texture is None and mask.get("procedural"):
                    procedural_id = str(mask["procedural"]).lower()
                    if procedural_id in generated_sources.SOURCE_IDS:
                        texture = image_for(
                            {"id": procedural_id, "scale": mask.get("uv_scale", (1.0, 1.0))},
                            mask["procedural"], index, projection,
                        )
                mask_kind = str(mask.get("kind", "")).upper()
                baked_mask_node = None
                if texture is None:
                    baked_kind = {
                        "CAVITY_DIRT": "AO",
                        "AO": "AO",
                        "EDGE_WEAR": "CURVATURE",
                        "CURVATURE": "CURVATURE",
                        "THICKNESS": "THICKNESS",
                        "WORLD_NORMAL": "WS_NORMAL",
                    }.get(mask_kind)
                    baked_mask_node = baked_node_for(baked_kind, index) if baked_kind else None
                if texture is not None:
                    mask_input = (texture.outputs["Color"])

                elif baked_mask_node is not None and mask_kind == "WORLD_NORMAL":
                    separate = nodes.new("ShaderNodeSeparateColor")
                    separate.location = (-480, -520 - index * 120)
                    links.new(baked_mask_node.outputs["Color"], separate.inputs["Color"])
                    mask_input = separate.outputs["Blue"]
                elif baked_mask_node is not None:
                    mask_input = baked_mask_node.outputs["Color"]

                elif mask_kind == "CAVITY_DIRT":
                    ao = nodes.new("ShaderNodeAmbientOcclusion")
                    ao.inputs["Distance"].default_value = max(0.01, float(mask.get("scale", 1.0)) / 100.0)
                    ao.location = (-720, -520 - index * 120)
                    mask_input = ao.outputs["Color"]
                elif mask_kind == "EDGE_WEAR" and bpy.context.scene.render.engine == "CYCLES":
                    geometry = nodes.new("ShaderNodeNewGeometry")
                    geometry.location = (-720, -520 - index * 120)
                    mask_input = geometry.outputs["Pointiness"]
                elif mask_kind == "WORLD_NORMAL":
                    geometry = nodes.new("ShaderNodeNewGeometry")
                    separate = nodes.new("ShaderNodeSeparateXYZ")
                    geometry.location = (-980, -520 - index * 120)
                    separate.location = (-760, -520 - index * 120)
                    links.new(geometry.outputs["Normal"], separate.inputs["Vector"])
                    mask_input = separate.outputs["Z"]
                else:
                    noise = nodes.new("ShaderNodeTexNoise")
                    noise.inputs["Scale"].default_value = max(0.1, float(mask.get("scale", 24.0)) / 8.0)
                    noise.inputs["Detail"].default_value = 3.0
                    noise.location = (-720, -520 - index * 120)
                    if texcoord is not None:
                        links.new(texcoord.outputs["UV" if use_uv else "Generated"], noise.inputs["Vector"])
                    mask_input = noise.outputs["Fac"]

                ramp = nodes.new("ShaderNodeValToRGB")
                black = min(0.999, max(0.0, float(mask.get("black", 0.0))))
                white = min(1.0, max(black + 0.001, float(mask.get("white", 1.0))))
                ramp.color_ramp.elements[0].position = black
                ramp.color_ramp.elements[1].position = white
                if mask.get("invert"):
                    ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
                    ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
                ramp.location = (-480, -520 - index * 120)
                links.new(mask_input, ramp.inputs["Fac"])
                amount = min(1.0, max(0.0, float(mask.get("amount", 1.0))))
                attenuate = nodes.new("ShaderNodeMath")
                attenuate.operation = "MULTIPLY"
                attenuate.inputs[1].default_value = amount * opacity
                links.new(ramp.outputs["Color"], attenuate.inputs[0])
                attenuate.location = (-240, -520 - index * 120)
                return attenuate.outputs[0], None

            def scalar_mix(previous, value, factor, index):
                if factor is None:
                    return value
                inverse = nodes.new("ShaderNodeMath")
                inverse.operation = "SUBTRACT"
                inverse.inputs[0].default_value = 1.0
                links.new(factor, inverse.inputs[1])
                keep = nodes.new("ShaderNodeMath")
                keep.operation = "MULTIPLY"
                if hasattr(previous, "node"):
                    links.new(previous, keep.inputs[0])
                else:
                    keep.inputs[0].default_value = float(previous)
                links.new(inverse.outputs[0], keep.inputs[1])
                apply_value = nodes.new("ShaderNodeMath")
                apply_value.operation = "MULTIPLY"
                if hasattr(value, "node"):
                    links.new(value, apply_value.inputs[0])
                else:
                    apply_value.inputs[0].default_value = float(value)
                links.new(factor, apply_value.inputs[1])
                combine = nodes.new("ShaderNodeMath")
                combine.operation = "ADD"
                links.new(keep.outputs[0], combine.inputs[0])
                links.new(apply_value.outputs[0], combine.inputs[1])
                combine.location = (-20, 260 - index * 150)
                return combine.outputs[0]

            color_value = rgba
            roughness_value = float(roughness)
            metallic_value = float(metallic)
            normal_output = None
            color_changed = roughness_changed = metallic_changed = False

            for index, layer_spec in enumerate(recipe_layers):
                if not isinstance(layer_spec, dict):
                    continue
                channels = set(layer_spec.get(
                    "channels", ("BASE_COLOR", "ROUGHNESS", "METALLIC", "HEIGHT")
                ))
                detail = layer_spec.get("generated_source")
                detail_node = image_for(
                    detail, layer_spec.get("name", name), index,
                    layer_spec.get("projection", "UV"),
                ) if detail else None
                mask = layer_spec.get("mask") or {}
                factor, fixed_factor = factor_for(mask, layer_spec, index)
                if factor is None and fixed_factor is None:
                    factor = nodes.new("ShaderNodeValue").outputs[0]
                    factor.node.outputs[0].default_value = 1.0
                elif factor is None and fixed_factor < 0.999:
                    constant = nodes.new("ShaderNodeValue")
                    constant.outputs[0].default_value = fixed_factor
                    factor = constant.outputs[0]

                layer_color = tuple(float(c) for c in layer_spec.get("color", color)[:3]) + (1.0,)
                if detail_node is not None:
                    color_amplitude = min(1.0, max(0.0, float((detail or {}).get("color", 0.0))))
                    if color_amplitude > 0.001 and "BASE_COLOR" in channels:
                        variation = nodes.new("ShaderNodeMixRGB")
                        variation.blend_type = "MULTIPLY"
                        variation.inputs["Fac"].default_value = min(0.55, max(0.08, color_amplitude))
                        variation.inputs["Color1"].default_value = layer_color
                        links.new(detail_node.outputs["Color"], variation.inputs["Color2"])
                        layer_color_value = variation.outputs["Color"]
                    else:
                        layer_color_value = layer_color
                else:
                    layer_color_value = layer_color

                layer_opacity = min(1.0, max(0.0, float(layer_spec.get("opacity", 1.0))))
                if "BASE_COLOR" in channels:
                    color_blend = nodes.new("ShaderNodeMixRGB")
                    color_blend.blend_type = "MIX"
                    if hasattr(color_value, "node"):
                        links.new(color_value, color_blend.inputs["Color1"])
                    else:
                        color_blend.inputs["Color1"].default_value = color_value
                    if hasattr(layer_color_value, "node"):
                        links.new(layer_color_value, color_blend.inputs["Color2"])
                    else:
                        color_blend.inputs["Color2"].default_value = layer_color_value
                    if factor is not None:
                        links.new(factor, color_blend.inputs["Fac"])
                    else:
                        color_blend.inputs["Fac"].default_value = layer_opacity
                    color_value = color_blend.outputs["Color"]
                    color_changed = True

                if "ROUGHNESS" in channels:
                    layer_roughness = min(1.0, max(0.0, float(layer_spec.get("roughness", roughness))))
                    if detail_node is not None:
                        amplitude = min(0.45, max(0.0, float((detail or {}).get("roughness", 0.0))))
                        if amplitude > 0.001:
                            remap = nodes.new("ShaderNodeMapRange")
                            remap.clamp = True
                            remap.inputs["From Min"].default_value = 0.0
                            remap.inputs["From Max"].default_value = 1.0
                            remap.inputs["To Min"].default_value = max(0.02, layer_roughness - amplitude)
                            remap.inputs["To Max"].default_value = min(0.98, layer_roughness + amplitude)
                            links.new(detail_node.outputs["Color"], remap.inputs["Value"])
                            layer_roughness = remap.outputs["Result"]
                    roughness_value = scalar_mix(roughness_value, layer_roughness, factor, index)
                    if factor is None and fixed_factor is None:
                        roughness_value = layer_roughness
                    roughness_changed = True

                if "METALLIC" in channels:
                    layer_metallic = min(1.0, max(0.0, float(layer_spec.get("metallic", metallic))))
                    metallic_value = scalar_mix(metallic_value, layer_metallic, factor, index)
                    if factor is None and fixed_factor is None:
                        metallic_value = layer_metallic
                    metallic_changed = True

                height = min(0.2, max(0.0, abs(float(
                    (detail or {}).get("height", layer_spec.get("height", 0.0))
                ))))
                if height > 0.001 and detail_node is not None and "HEIGHT" in channels:
                    bump = nodes.new("ShaderNodeBump")
                    bump.inputs["Strength"].default_value = 0.25
                    bump.inputs["Distance"].default_value = min(0.12, max(0.003, height * 2.0))
                    if factor is not None:
                        links.new(factor, bump.inputs["Strength"])
                    if normal_output is not None:
                        links.new(normal_output, bump.inputs["Normal"])
                    links.new(detail_node.outputs["Color"], bump.inputs["Height"])
                    normal_output = bump.outputs["Normal"]

            if color_changed:
                links.new(color_value, shader.inputs["Base Color"])
            if roughness_changed:
                if hasattr(roughness_value, "node"):
                    links.new(roughness_value, shader.inputs["Roughness"])
                else:
                    shader.inputs["Roughness"].default_value = float(roughness_value)
            if metallic_changed:
                if hasattr(metallic_value, "node"):
                    links.new(metallic_value, shader.inputs["Metallic"])
                else:
                    shader.inputs["Metallic"].default_value = float(metallic_value)
            if normal_output is not None:
                links.new(normal_output, shader.inputs["Normal"])
    except Exception as exc:
        logger.debug("Could not build full Painter material hover preview: %s", exc)
    preview_images = [
        image for image in bpy.data.images
        if image.as_pointer() not in images_before
    ]
    return material, preview_images

def _show_native_asset_drop_preview(obj, slot_index, entry):
    """Temporarily show a material swatch on one mesh without creating Painter data."""
    if obj is None or obj.type != "MESH" or obj.library is not None or obj.data.library is not None:
        return None
    preview, preview_images = _native_asset_drop_preview_material(entry, obj)
    original_mesh = obj.data
    isolated_mesh = None
    slot_index = max(0, int(slot_index))
    if original_mesh.users > 1:
        isolated_mesh = original_mesh.copy()
        isolated_mesh.name = original_mesh.name + " · Drag Preview"
        obj.data = isolated_mesh
    try:
        materials = obj.data.materials
        appended = slot_index >= len(materials)
        previous = None
        if appended:
            slot_index = len(materials)
            materials.append(preview)
        else:
            previous = materials[slot_index]
            materials[slot_index] = preview
        return {
            "object": obj,
            "slot_index": slot_index,
            "material": preview,
            "preview_images": preview_images,
            "previous_material": previous,
            "appended": appended,
            "original_mesh": original_mesh if isolated_mesh is not None else None,
            "isolated_mesh": isolated_mesh,
        }
    except Exception:
        if isolated_mesh is not None:
            obj.data = original_mesh
            if isolated_mesh.users == 0:
                bpy.data.meshes.remove(isolated_mesh)
        if preview.users == 0:
            bpy.data.materials.remove(preview)
        for image in preview_images:
            if image.users == 0:
                bpy.data.images.remove(image)
        raise


def _clear_native_asset_drop_preview(state):
    """Restore the exact material slot and mesh datablock after leave/cancel/drop."""
    if not state:
        return
    obj = state.get("object")
    preview = state.get("material")
    isolated_mesh = state.get("isolated_mesh")
    original_mesh = state.get("original_mesh")
    try:
        if obj is not None and isolated_mesh is not None and obj.data == isolated_mesh:
            obj.data = original_mesh
        elif obj is not None and obj.type == "MESH" and obj.data is not None:
            materials = obj.data.materials
            slot_index = state["slot_index"]
            if slot_index < len(materials) and materials[slot_index] == preview:
                if state["appended"]:
                    materials.pop(index=slot_index)
                else:
                    materials[slot_index] = state["previous_material"]
    except (ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    finally:
        if isolated_mesh is not None and isolated_mesh.users == 0:
            bpy.data.meshes.remove(isolated_mesh)
        if preview is not None and preview.users == 0:
            bpy.data.materials.remove(preview)
        for image in state.get("preview_images", ()):
            if image.users == 0:
                bpy.data.images.remove(image)


def _native_asset_drop_to_top(texture_set):
    """Make a dropped asset the uppermost layer regardless of the current selection."""
    if texture_set is not None and len(texture_set.layers):
        texture_set.active_layer = len(texture_set.layers) - 1


class OP_OT_native_asset_drag(bpy.types.Operator):
    """Drop a Painter material on a Painter canvas to add it as a new layer."""
    bl_idname = "open_painter.native_asset_drag"
    bl_label = "Drop Painter Material as Layer"
    bl_options = {"INTERNAL"}
    asset_library_type: bpy.props.EnumProperty(
        items=[
            ("LOCAL", "Local", "", 1),
            ("ALL", "All", "", 2),
            ("CUSTOM", "Custom", "", 100),
            ("ESSENTIALS", "Essentials", "", 3),
        ],
        default="LOCAL",
    )
    asset_library_identifier: bpy.props.StringProperty()
    relative_asset_identifier: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        area = getattr(context, "area", None)
        scene = getattr(context, "scene", None)
        return bool(
            editor.is_area(area)
            or (
                area is not None
                and area.type == "VIEW_3D"
                and bool(getattr(scene, "substance_painter_mode", False))
            )
        )

    def invoke(self, context, event):
        try:
            entry, _source, self._entry_key = resolve_entry(
                context,
                asset=getattr(context, "asset", None),
                library_type=self.asset_library_type,
                library_identifier=self.asset_library_identifier,
                relative_identifier=self.relative_asset_identifier,
            )
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        if entry[1] not in {"FILL", "SMART", "SMART_RECIPE", "LIBRARY_SMART", "FILE"}:
            self.report({"INFO"}, "Drag material assets onto the Painter canvas to add a layer.")
            return {"CANCELLED"}
        self._preview_state = None
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _clear_preview(self, context):
        state = getattr(self, "_preview_state", None)
        self._preview_state = None
        if state is not None:
            _clear_native_asset_drop_preview(state)
            if context.area is not None:
                context.area.tag_redraw()
        try:
            context.workspace.status_text_set(None)
        except (AttributeError, RuntimeError):
            pass

    def _update_preview(self, context, event):
        area, region = context.area, context.region
        target = None
        if area is not None and area.type == "VIEW_3D" and region is not None and region.type == "WINDOW":
            try:
                target = _native_asset_drop_target(context, event)
            except (RuntimeError, TypeError, ValueError):
                target = None
        current = self._preview_state
        if target is not None and current is not None:
            obj, slot_index = target
            if (current["object"] == obj and current["slot_index"] == slot_index):
                return
        self._clear_preview(context)
        if target is None:
            return
        try:
            entry = entry_for_key(self._entry_key)
            if entry is None:
                return
            self._preview_state = _show_native_asset_drop_preview(target[0], target[1], entry)
            if self._preview_state is not None:
                context.workspace.status_text_set(
                    f"Preview {entry[0]} · release to add on top · move away to hide"
                )
                area.tag_redraw()
        except (RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Could not preview dragged Painter material: %s", exc)

    def modal(self, context, event):
        if event.type == "ESC" or (event.type == "RIGHTMOUSE" and event.value == "PRESS"):
            self._clear_preview(context)
            return {"CANCELLED"}
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self._update_preview(context, event)
            return {"RUNNING_MODAL"}
        if event.type != "LEFTMOUSE" or event.value != "RELEASE":
            return {"RUNNING_MODAL"}

        area = context.area
        region = context.region
        scene = getattr(context, "scene", None)
        if area is None or region is None or region.type in {"ASSET_SHELF", "ASSET_SHELF_FOOTER"}:
            self._clear_preview(context)
            return {"CANCELLED"}
        supported_canvas = (
            (area.type == "IMAGE_EDITOR" and editor.is_area(area))
            or (
                area.type == "VIEW_3D"
                and (
                    editor.is_area(area)
                    or bool(getattr(scene, "substance_painter_mode", False))
                )
            )
        )
        supported_dock = (
            area.type == "PROPERTIES"
            and bool(getattr(scene, "substance_painter_mode", False))
            and _painter_properties_dock_available(context.screen)
        )
        if not (supported_canvas or supported_dock):
            self._clear_preview(context)
            return {"CANCELLED"}

        result = {"CANCELLED"}
        try:
            entry, _source, key = resolve_entry(context, entry_key=self._entry_key)
            if entry[1] not in {"FILL", "SMART", "SMART_RECIPE", "LIBRARY_SMART", "FILE"}:
                return {"CANCELLED"}
            # The hover material is temporary: restore the user's slot before
            # the real Texture Set assignment and layer operation.
            self._clear_preview(context)
            if area.type == "VIEW_3D":
                obj, slot_index = _native_asset_drop_target(context, event)
                texture_set = _ensure_asset_drop_texture_set(scene, obj, slot_index)
                _native_asset_drop_to_top(texture_set)
                with context.temp_override(
                    area=area,
                    region=region,
                    object=obj,
                    active_object=obj,
                ):
                    result = bpy.ops.open_painter.native_asset(
                        "EXEC_DEFAULT", entry_key=key, apply_now=True
                    )
                if "FINISHED" in result:
                    self.report({"INFO"}, f"Added {entry[0]} to the top of {obj.name}'s Painter stack.")
            else:
                from ..core.project_manager import active_set
                _native_asset_drop_to_top(active_set(context))
                result = bpy.ops.open_painter.native_asset(
                    "EXEC_DEFAULT", entry_key=key, apply_now=True
                )
        except (RuntimeError, TypeError, ValueError) as exc:
            self.report({"WARNING"}, f"Could not add the material layer: {exc}")
            result = {"CANCELLED"}
        finally:
            self._clear_preview(context)
        return {"FINISHED"} if "FINISHED" in result else {"CANCELLED"}

    def cancel(self, context):
        self._clear_preview(context)


_NATIVE_ASSET_PAGE_SIZE = 24


def _native_asset_entries(project):
    return [
        item for item in catalog()
        if project.asset_category == "ALL"
        or categories.KIND_CATEGORY.get(item[1]) == project.asset_category
    ]


class OP_OT_native_asset_page(bpy.types.Operator):
    bl_idname = "open_painter.native_asset_page"
    bl_label = "Change Asset Page"
    bl_options = {"INTERNAL"}

    direction: bpy.props.IntProperty(default=0, options={"HIDDEN"})

    def execute(self, context):
        scene = context.scene
        entries = _native_asset_entries(scene.open_painter)
        page_count = max(1, (len(entries) + _NATIVE_ASSET_PAGE_SIZE - 1) // _NATIVE_ASSET_PAGE_SIZE)
        current = int(scene.get("_open_painter_asset_page", 0))
        scene["_open_painter_asset_page"] = max(0, min(current + self.direction, page_count - 1))
        return {"FINISHED"}


def draw_asset_context_menu(context, asset, layout):
    """Right-click on a shelf asset: the same actions as the Assets panel."""
    try:
        entry, _source, key = resolve_entry(context, asset=asset)
    except ValueError:
        layout.label(text="Not an Open Painter asset", icon="INFO")
        return
    target, possible = application_target(context, entry)
    layout.label(text=entry[0], icon="ASSET_MANAGER")
    layout.label(text=target, icon="INFO" if possible else "ERROR")
    op = layout.operator("open_painter.native_asset", text="Apply", icon="CHECKMARK")
    op.entry_key, op.apply_now = key, True
    if entry[1] == "SMART_MASK":
        op = layout.operator("open_painter.native_asset", text="Replace Masks with This", icon="TRASH")
        op.entry_key, op.apply_now, op.replace = key, True, True
    if entry[1] in {"TEXTURE", "ALPHA"} and entry[2]:
        layout.separator()
        layout.operator("open_painter.refresh_assets", text="Refresh Library", icon="FILE_REFRESH")


class VIEW3D_AST_open_painter(bpy.types.AssetShelf):
    bl_space_type = "VIEW_3D"
    # Catalog tabs (one per Painter category) are enabled by the artist in the shelf's own
    # catalog menu — Blender exposes no API for that — and persist in the preferences.
    # Keep drag enabled so materials can target the mesh under the Object Mode cursor.
    bl_options = {"DEFAULT_VISIBLE", "STORE_ENABLED_CATALOGS_IN_PREFERENCES"}
    bl_default_preview_size = 80
    bl_activate_operator = "open_painter.native_asset"
    bl_drag_operator = "open_painter.native_asset_drag"

    @classmethod
    def poll(cls, context):
        return editor.is_area(context.area)

    @classmethod
    def asset_poll(cls, asset):
        from . import shelf_library
        category = bpy.context.scene.open_painter.asset_category
        handle = asset.local_id
        if handle is None:
            # The built-in catalog comes from the shelf library; every other
            # library the artist registered stays out of the Painter shelf.
            library, asset_category = shelf_library.library_facts(asset)
            if not library:
                return False
            return category == "ALL" or asset_category == category
        if ASSET_KEY not in handle:
            return False
        return category == "ALL" or handle.get(categories.ASSET_CATEGORY_KEY) == category

    @classmethod
    def draw_context_menu(cls, context, asset, layout):
        draw_asset_context_menu(context, asset, layout)


def asset_type_buttons(self, context):
    """The shelf's category tabs and search sit in the shelf itself; the tool header keeps
    one menu for the library actions (import, refresh, save)."""
    if not editor.is_area(context.area):
        return
    row = self.layout.row(align=True)
    row.menu("OP_MT_native_assets", text="Assets", icon="ASSET_MANAGER")
    from . import shelf_library
    if shelf_library.error_message():
        row.operator("open_painter.refresh_assets", text="Retry Library", icon="ERROR")
    # One type filter button; the shelf's own catalog tabs do the same once enabled there.
    row.prop(context.scene.open_painter, "asset_category", text="")
    ui = selection.ui_state(context)
    if ui.pending_asset:
        entry = entry_for_key(ui.pending_asset)
        if entry is not None:
            op = row.operator("open_painter.native_asset", text=f"Apply {entry[0]}", icon="CHECKMARK")
            op.entry_key, op.apply_now = ui.pending_asset, True
    self.layout.separator()


class OP_MT_native_assets(bpy.types.Menu):
    bl_label = "Assets"

    def draw(self, context):
        layout = self.layout
        layout.operator("open_painter.import_material", text="Import Smart Material…", icon="IMPORT")
        layout.operator("paint.import_pbr_material_folder", text="Import PBR Material Folder…", icon="FILE_FOLDER")
        layout.operator("open_painter.import_texture", text="Import Texture…", icon="IMPORT")
        layout.operator("open_painter.import_alpha", text="Import Alpha…", icon="IMPORT")
        layout.separator()
        layout.operator("open_painter.save_material", text="Save Set as Smart Material…", icon="FILE_TICK")
        layout.operator("open_painter.module_save", text="Save Folder as Module…", icon="PACKAGE")
        layout.operator("open_painter.library", text="Delete Local Material…", icon="TRASH").action = "DELETE"
        layout.separator()
        layout.operator("open_painter.refresh_assets", text="Refresh Library", icon="FILE_REFRESH")
        layout.prop_menu_enum(context.scene.open_painter, "asset_category", text="Show Type")


class OP_OT_refresh_assets(SafeOperator, bpy.types.Operator):
    bl_idname = "open_painter.refresh_assets"
    bl_label = "Refresh Painter Assets"

    def run(self, context):
        from . import shelf_library
        shelf_library.ensure(force=True)
        categories.refresh(None, context, refresh_sources=True)
        shelf_library.refresh_shelves()


class OP_OT_import_texture(SafeOperator, bpy.types.Operator, ImportHelper):
    bl_idname = "open_painter.import_texture"
    bl_label = "Import Texture to Painter Library"
    bl_options = {"UNDO"}
    filter_glob: bpy.props.StringProperty(default="*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.exr;*.bmp", options={"HIDDEN"})

    def run(self, context):
        image = bpy.data.images.load(self.filepath, check_existing=False)
        try:
            if not image.size[0]:
                raise ValueError("The texture image could not be read.")
            image.pack()
            image.use_fake_user = True
            image["open_painter_library_texture"] = True
        except Exception:
            bpy.data.images.remove(image)
            raise
        context.scene.open_painter.asset_category = "TEXTURES"
        self.report({"INFO"}, "Texture imported. Click its thumbnail to assign it to the selected fill or mask.")


class OP_OT_native_view(SafeOperator, bpy.types.Operator):
    bl_idname = "open_painter.native_view"
    bl_label = "Painter View"
    view: bpy.props.EnumProperty(items=[("VIEW_3D", "3D", ""), ("IMAGE_EDITOR", "2D", "")])

    def run(self, context):
        area = context.area
        editor.set_view(area, self.view)
        area.type = self.view
        space = area.spaces.active
        if self.view == "IMAGE_EDITOR":
            ts = active_set(context)
            project = context.scene.open_painter
            space.ui_mode = "PAINT" if project.paint_image else "VIEW"
            from ..evaluation.composite_snapshot import for_view
            space.image = for_view(context.scene, ts, project.display_channel)
        else:
            space.shading.type = "MATERIAL"
        painter_mode = bool(getattr(context.scene, "substance_painter_mode", False))
        shared_dock = painter_mode and _painter_properties_dock_available(context.screen)
        for prop in (
            "show_region_ui",
            "show_region_toolbar",
            "show_region_tool_header",
            "show_region_asset_shelf",
        ):
            if hasattr(space, prop):
                if prop == "show_region_ui":
                    # Atlas already presents Painter controls in the shared Properties dock.
                    value = self.view == "VIEW_3D" and not shared_dock
                elif prop == "show_region_asset_shelf":
                    # Avoid a second, generic Blender shelf below the integrated Painter dock.
                    value = should_show_native_asset_shelf(context.scene, context.screen) and (
                        not painter_mode or self.view == "VIEW_3D"
                    )
                else:
                    value = True
                setattr(space, prop, value)
        if self.view == "VIEW_3D" and context.mode == "OBJECT":
            space.show_region_toolbar = False
        request_focus(area)
        editor.persist(context.screen)
        area.tag_redraw()


class OP_OT_native_snapshot(SafeOperator, bpy.types.Operator):
    bl_idname = 'open_painter.native_snapshot'
    bl_label = 'Refresh 2D Composite Snapshot'
    bl_description = 'Evaluate the selected channel once for the 2D view; shader edits do not refresh this snapshot'

    @classmethod
    def poll(cls, context):
        return (context.area and context.area.type == 'IMAGE_EDITOR' and active_set(context)
                and not context.scene.open_painter.paint_image)

    def run(self, context):
        project = context.scene.open_painter
        if project.paint_image:
            raise ValueError('Finish painting before viewing a composite snapshot')
        from ..evaluation.composite_snapshot import request
        context.space_data.image = request(context.scene, require_set(context), project.display_channel)
        context.space_data.ui_mode = 'VIEW'
        context.area.tag_redraw()


class OP_OT_native_select(SafeOperator, bpy.types.Operator):
    bl_idname = "open_painter.native_select"
    bl_label = "Select Layer Content or Mask"
    bl_description = "Select this layer's content, its mask stack or one of its masks as the editing target"
    layer_id: bpy.props.StringProperty()
    mask: bpy.props.BoolProperty()
    # SKIP_SAVE: buttons that leave these unset must not inherit a mask or filter from an earlier click.
    mask_id: bpy.props.StringProperty(options={"SKIP_SAVE"})
    channel: bpy.props.StringProperty(options={"SKIP_SAVE"})
    effect_id: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def run(self, context):
        kind = selection.MASK if (self.mask or self.mask_id) else selection.CONTENT
        selection.select(context, self.layer_id, kind, mask_id=self.mask_id or None,
                         channel=self.channel or None, effect_id=self.effect_id or None,
                         ts=require_set(context))


_drag = {"active": False}


def layer_row_pressed(ts, context):
    """Start the modal reorder when a Painter layer row is pressed.

    Blender applies a list row on mouse press, before any drag can be seen;
    ``active_layer``'s update is that press. Python assignments arrive here
    too, but with another event state or no list under the mouse, and the
    operator declines them.
    """
    if context.area is not None and not _drag["active"]:
        # Whatever moved the index selected that layer: Delete, Duplicate,
        # keyboard navigation and the legacy list never press a native row,
        # and Group and Bypass Selected act on the selection.
        layer = active(ts)
        ui = state.get(context.area)
        if layer is None:
            ui.selected_layers = set()
        elif layer.id not in ui.selected_layers:
            ui.selected_layers = {layer.id}
    if _drag["active"] or context.window is None:
        return
    ui_list = getattr(context, "ui_list", None)
    if ui_list is None or ui_list.bl_idname != "OP_UL_native_layers":
        return
    try:
        bpy.ops.open_painter.native_layer_drag("INVOKE_DEFAULT")
    except RuntimeError:
        pass


def placement_text(ts, target):
    """Words for a drop candidate: before, after or inside which layer."""
    _depth, parent_id, kind, anchor_id = target
    names = {item.id: item.name for item in ts.layers}
    if kind == "FIRST_CHILD":
        return f"Into {names.get(anchor_id, 'folder')} (first)"
    if kind == "END":
        return "Bottom of the stack"
    where = "Above" if kind == "ABOVE" else "Below"
    inside = f" in {names[parent_id]}" if parent_id in names else ""
    return f"{where} {names.get(anchor_id, 'layer')}{inside}"


class OP_OT_native_layer_drag(bpy.types.Operator):
    """Drag a layer up or down the stack; move sideways to change its folder"""

    bl_idname = "open_painter.native_layer_drag"
    bl_label = "Move Layer"
    bl_options = {"UNDO", "INTERNAL"}

    @classmethod
    def poll(cls, context):
        return active_set(context) is not None

    def invoke(self, context, event):
        ts = active_set(context)
        layer = active(ts)
        if layer is None or event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"CANCELLED"}
        # The press selects the layer content, as the name button used to.
        selection.select(context, layer.id, selection.CONTENT, ts=ts)
        system = context.preferences.system
        # A list row is one widget unit tall; folder levels step sideways by one.
        self.unit = int(round(18 * system.ui_scale) + 2 * system.pixel_size)
        self.threshold = context.preferences.inputs.drag_threshold_mouse * system.ui_scale
        self.layer_id = layer.id
        self.origin = (event.mouse_x, event.mouse_y)
        self.targets = layer_stack.drop_targets(ts, layer.id)
        self.gap, self.depth = layer_stack.slot(ts, layer.id)
        self.saved = layer_stack.arrangement(ts)
        self.current = None
        self.dragging = False
        # Every row crossed is a placement, and the timer keeps running under a
        # modal: hold the shader session so the material rebuilds once, on the drop.
        from ..evaluation import shader_preview
        self.hold = shader_preview.hold(context.scene, ts)
        _drag["active"] = True
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        try:
            return self.track(context, event)
        except Exception:
            # A region that vanished mid-drag must not leave the stack held.
            logger.debug("Layer drag ended", exc_info=True)
            return self.finish(context, "CANCELLED")

    def track(self, context, event):
        ts = active_set(context)
        if ts is None or not any(item.id == self.layer_id for item in ts.layers):
            return self.finish(context, "CANCELLED")
        # Every event the modal still receives proves the gesture is alive; a
        # hold nobody renews expires (shader_preview.HOLD_SECONDS) so a modal
        # cancelled underneath us can never freeze the session for good.
        from ..evaluation import shader_preview
        shader_preview.renew_hold(self.hold)
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            dx, dy = event.mouse_x - self.origin[0], event.mouse_y - self.origin[1]
            if not self.dragging:
                if abs(dx) < self.threshold and abs(dy) < self.threshold:
                    return {"PASS_THROUGH"}
                self.dragging = True
                context.window.cursor_modal_set("HAND_CLOSED")
                context.workspace.status_text_set(
                    "Drag up or down to reorder, sideways to change folder, Esc to cancel")
            gap = min(len(self.targets) - 1, max(0, self.gap - round(dy / self.unit)))
            wanted = self.depth + round(dx / self.unit)
            target = min(self.targets[gap], key=lambda item: abs(item[0] - wanted))
            if target != self.current:
                layer_stack.place(ts, self.layer_id, target)
                self.current = target
                # The row already sits where it would drop; the status bar says it in words.
                context.workspace.status_text_set(placement_text(ts, target) + " · Esc cancels")
                context.region.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return self.finish(context, "FINISHED" if self.dragging else "CANCELLED")
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS" and self.dragging:
            layer_stack.restore_arrangement(ts, self.saved)
            ts.active_layer = layer_stack.index_of(ts, self.layer_id)
            return self.finish(context, "CANCELLED")
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            # The release was lost to another window; do not hold the stack.
            return self.finish(context, "FINISHED" if self.dragging else "CANCELLED")
        return {"RUNNING_MODAL"} if self.dragging else {"PASS_THROUGH"}

    def finish(self, context, result):
        self.release(context)
        if self.dragging:
            if context.area is not None:
                context.area.tag_redraw()
            return {result}
        # A plain click: leave the release to the widgets underneath.
        return {result, "PASS_THROUGH"}

    def cancel(self, context):
        # The window manager ends a modal without a final event (its window
        # closed, a file loaded, the handler stack was cleared): ``modal`` never
        # runs again, so the drop the user never made is undone here and the
        # hold and the drag flag are released exactly as ``finish`` does them.
        try:
            ts = active_set(context)
            if self.dragging and ts is not None and any(item.id == self.layer_id for item in ts.layers):
                layer_stack.restore_arrangement(ts, self.saved)
                ts.active_layer = layer_stack.index_of(ts, self.layer_id)
        except Exception:
            logger.debug("Layer drag cancelled without its texture set", exc_info=True)
        self.release(context)

    def release(self, context):
        """Let go of everything the drag took: the flag, the shader hold, the cursor and the status text."""
        _drag["active"] = False
        from ..evaluation import shader_preview
        shader_preview.release_hold(self.hold)
        if self.dragging:
            try:
                context.window.cursor_modal_restore()
                context.workspace.status_text_set(None)
            except (AttributeError, RuntimeError):
                # A cancel arrives without the window that showed them.
                pass


class PainterPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Painter"

    @classmethod
    def poll(cls, context):
        return editor.is_area(context.area)


def draw_2d_view(layout, context, ts):
    """What the 2D editor shows, named truthfully: the paint source, a mask snapshot, a
    composite snapshot (with its out-of-date state) or a plain source image."""
    from ..evaluation.composite_snapshot import MARKER, stale
    from . import mask_view
    project = context.scene.open_painter
    image = context.space_data.image
    box = layout.box()
    box.label(text="2D View", icon="IMAGE_DATA")
    view = mask_view.active(ts)
    if project.paint_image:
        box.label(text="Paint Source · the authored canvas, live", icon="BRUSH_DATA")
    elif view is not None and image is not None and image.name == view["image"]:
        out_of_date = mask_view.stale(ts, view)
        box.label(text="Mask Snapshot" + (" · out of date" if out_of_date else " · current"),
                  icon="TIME" if out_of_date else "MOD_MASK")
        row = box.row(align=True)
        row.operator("open_painter.view_mask", text="Refresh", icon="FILE_REFRESH").action = "REFRESH"
        row.operator("open_painter.view_mask", text="Back to Material", icon="MATERIAL").action = "BACK"
        return
    elif image and image.get(MARKER):
        channel = image.get("channel", "").replace("_", " ").title()
        out_of_date = stale(ts, image)
        box.label(text=f"{channel} Composite Snapshot" + (" · out of date" if out_of_date else " · current"),
                  icon="TIME" if out_of_date else "IMAGE_DATA")
    elif image:
        box.label(text="Source Image · not a composite", icon="IMAGE_DATA")
    else:
        box.label(text="No image shown yet", icon="INFO")
    box.prop(project, "display_channel", text="Composite Channel")
    box.operator("open_painter.native_snapshot", text="Refresh Composite Snapshot", icon="FILE_REFRESH")


class OP_PT_native_sets(PainterPanel, bpy.types.Panel):
    bl_label = "Texture Set"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        project = context.scene.open_painter
        layout.template_list(
            "OP_UL_texture_sets",
            "native",
            project,
            "texture_sets",
            project,
            "active_texture_set",
            rows=1,
            maxrows=2,
            sort_lock=True,
        )
        row = layout.row(align=True)
        for action, icon in [("ADD", "ADD"), ("ASSIGN", "LINKED"), ("DUPLICATE", "DUPLICATE")]:
            row.operator("open_painter.texture_set", text="", icon=icon).action = action
        layout.operator("open_painter.texture_set", text="Create UDIM Sets", icon="UV").action = "ADD_UDIM"
        ts = active_set(context)
        if not ts:
            return
        row.operator("open_painter.texture_set", text="", icon="TRASH").action = "DELETE"
        row.prop(ts, "resolution", text="")
        if ts.udim_tile:
            layout.label(text=f"UDIM {ts.udim_tile} · {ts.udim_name}", icon="UV")
        # The active target at a glance: what it is assigned to, then the settings behind one click.
        objects = sorted({ref.object.name for ref in ts.assignments if ref.object})
        compact = row_metrics(context)[1]
        shown = objects[:2 if compact else 3]
        summary = ", ".join(shown) + (f" +{len(objects) - len(shown)}" if len(objects) > len(shown) else "")
        layout.label(text=(f"Assigned to {summary}" if objects else "Not assigned to any object yet"),
                     icon="MESH_DATA" if objects else "ERROR")
        # One truthful status line (ui/status.py) instead of the backend's notices in every panel.
        from . import status
        status.draw(layout, context, ts, compact=compact)
        if context.area.type == 'IMAGE_EDITOR':
            draw_2d_view(layout, context, ts)
        if ts.preview_backend == 'CPU' and ts.preview_quality != 'FULL' and ts.dirty:
            layout.label(text=f'Preview {min(int(ts.preview_quality), int(ts.resolution))} · final {ts.resolution} pending', icon='TIME')
        head, body = layout.panel("painter_set_settings", default_closed=True)
        head.label(text="Texture Set Settings", icon="PREFERENCES")
        if body is None:
            return
        body.use_property_split = True
        body.use_property_decorate = False
        body.prop(ts, "name", text="Name")
        if ts.udim_tile:
            body.prop(ts, 'udim_name', text='Export Name')
            body.label(text=f'Source UV: {ts.udim_source_uv}')
            op = body.operator('open_painter.texture_set', text='Make Independent' if ts.shared_stack_id else 'Link Matching Tile Stacks',
                               icon='UNLINKED' if ts.shared_stack_id else 'LINKED')
            op.action = 'UNLINK_UDIM' if ts.shared_stack_id else 'LINK_UDIM'
        body.prop(ts, 'preview_backend', text="Evaluation")
        if ts.preview_backend == 'CPU':
            body.prop(ts, 'preview_quality')
        from .physical_scale import draw_set_scale
        draw_set_scale(body, context, ts)
        body.prop(ts, "preview_ao")
        body.prop(ts, "height_distance")
        objects_row = body.row(align=True)
        objects_row.operator("open_painter.texture_set", text="Assign Selected", icon="LINKED").action = "ASSIGN"
        objects_row.operator("open_painter.texture_set", text="Remove Slot", icon="UNLINKED").action = "UNASSIGN"
        body.template_list("OP_UL_assignments", "native", ts, "assignments", ts, "active_assignment", rows=2)
        from .strokes_panel import pending_resample
        pending = pending_resample(ts)
        if pending:
            body.label(text=f"{pending} paint image{'s' if pending != 1 else ''} at another size", icon="INFO")
            body.operator("open_painter.resample_paint_images", icon="IMAGE_DATA")
        actions = body.row(align=True)
        actions.operator("open_painter.texture_set", text="Repair Material").action = "REPAIR"
        actions.operator("open_painter.texture_set", text="Validate", icon="CHECKMARK").action = "VALIDATE"
        actions.operator("open_painter.texture_set", text="", icon="TRASH").action = "DELETE"


_row_depths = {}
LAYER_ICONS = {"PAINT": "BRUSH_DATA", "FILL": "MATERIAL", "FOLDER": "FILE_FOLDER"}
BLEND_LABELS = {key: label for key, label, _ in BLEND_ITEMS}
# Four-letter blend names for rows in a narrow sidebar.
BLEND_SHORT = {
    "NORMAL": "Norm", "MULTIPLY": "Mult", "ADD": "Add", "SUBTRACT": "Sub", "OVERLAY": "Ovly",
    "DIVIDE": "Div", "DARKEN": "Dark", "LIGHTEN": "Lght", "DIFFERENCE": "Diff", "EXCLUSION": "Excl",
    "SCREEN": "Scrn", "LINEAR_BURN": "LBrn", "COLOR_BURN": "CBrn", "COLOR_DODGE": "CDdg",
    "SOFT_LIGHT": "SftL", "HARD_LIGHT": "HrdL", "VIVID_LIGHT": "VivL", "LINEAR_LIGHT": "LinL",
    "PIN_LIGHT": "PinL", "DISABLE": "Off", "HUE": "Hue", "SATURATION": "Sat", "COLOR": "Col",
    "LUMINOSITY": "Lum", "NORMAL_COMBINE": "NCmb", "RNM": "RNM", "NORMAL_ADD": "NAdd",
    "NORMAL_REPLACE": "NRpl",
}
OPACITY_WIDTH = 52


def preferences(context):
    addon = context.preferences.addons.get(__package__.rsplit(".", 1)[0])
    return addon.preferences if addon else None


def dense_rows(context):
    """Whether layer rows carry their own blend menu and opacity field (Preferences)."""
    prefs = preferences(context)
    return bool(prefs and prefs.dense_layer_rows)


def row_metrics(context):
    """Unscaled row width, whether rows are compact, and the blend menu width.

    A row is the sidebar minus its tabs, panel and list margins. Below 300 px
    the blend menu shows short names so the layer name keeps its room.
    """
    scale = max(.5, context.preferences.system.ui_scale)
    region = getattr(context, "region", None)
    width = (region.width if region is not None else 400) / scale - 80
    compact = width < 300
    return width, compact, 50 if compact else 78


def draw_generator_controls(layout, ts, layer):
    """The controls an artist reaches for right after adding an effect: the
    generator mask's amount, edge width and contrast, without first selecting
    the mask. The full mask stack stays behind the Edit button."""
    generators = [mask for mask in layer.masks if mask.enabled and mask.source in {"GENERATOR", "NOISE"}]
    if not generators:
        return
    from ..baking.bake_manager import stale_curvature
    from ..baking.jobs import OP_OT_edge_map_refresh
    for mask in generators[:2]:
        box = layout.box()
        title = "Noise" if mask.source == "NOISE" else mask.generator.replace("_", " ").title()
        row = box.row(align=True)
        row.label(text=f"{title} Mask", icon="MOD_MASK")
        op = row.operator("open_painter.native_select", text="Edit Mask", icon="PREFERENCES")
        op.layer_id, op.mask = layer.id, True
        box.prop(mask, "amount", slider=True)
        if mask.source == "GENERATOR" and mask.generator in {"EDGE_WEAR", "CHIPS"}:
            from ..baking.maps.curvature import edge_map_set_complete
            radius = ts.bake.mean_curvature_distance
            box.prop(mask, "edge_source", text="Edges")
            if mask.edge_source == "LIVE":
                field = mask.influence
                box.prop(field, "distance", text="Edge Reach")
                box.prop(field, "resolution", text="Analysis")
                box.prop(mask, "edge_width", text="Edge Width", slider=True)
                if field.error:
                    box.label(text=field.error, icon="TIME" if field.error.startswith("Analysing") else "ERROR")
                else:
                    box.label(text="Follows the evaluated mesh: bevels and edits update live", icon="INFO")
            elif edge_map_set_complete(ts):
                box.prop(mask, "edge_size", text=f"Edge Size ({radius * 50:.1f}–{radius * 400:.1f} cm)", slider=True)
            if mask.edge_source != "LIVE":
                box.prop(mask, "edge_width", text="Edge Width", slider=True)
            if mask.edge_source == "LIVE":
                pass
            elif OP_OT_edge_map_refresh.running:
                box.label(text="Rebaking the edge map in the background…", icon="TIME")
            elif stale_curvature(ts) is not None:
                box.label(text="Edge maps need a rebake (smooth edges, live Edge Size)", icon="ERROR")
                box.operator("open_painter.edge_map_refresh", text="Rebake Edge Maps", icon="IMAGE_DATA").set_id = ts.id
            elif not any(m.kind == "CURVATURE" and m.image for m in ts.baked_maps):
                box.label(text="Bake a Curvature map for edge wear", icon="ERROR")
        box.prop(mask, "contrast", slider=True)


_profile_cache = {}   # (scene pointer, set id) -> (stamp, badge rows by id, total)
_cache_states = {}   # (scene pointer, set id) -> the shader session's cache states, read once per redraw


def _profile_rows(scene, ts):
    """(badge rows by id, total cost) of the set's recorded profile: empty until Profile
    Layers ran. Only the recorded costs feed a badge, so the rows follow the table and the
    stack's structure; a numeric drag leaves them alone."""
    from ..evaluation import profile
    from ..evaluation.structure_memo import token
    table = profile.table(scene, ts)
    if not table['cpu']:
        return {}, 0.0
    key = (scene.as_pointer(), ts.id)
    stamp = (token(ts), len(ts.layers), table['sampled_at'], id(table['compile']), len(table['compile']),
             sum(table['boundary'].values()))
    entry = _profile_cache.get(key)
    if entry is None or entry[0] != stamp:
        rows = {}
        for layer in ts.layers:
            cpu = table['cpu'].get(layer.id, {})
            row = rows[layer.id] = {'profiled': bool(cpu), 'boundary_ms': table['boundary'].get(layer.id, 0.0)}
            row['cost_ms'] = (table['compile'].get(layer.id, {}).get('compile_ms', 0.0) + row['boundary_ms']
                              + cpu.get('cpu_ms', 0.0))
        entry = _profile_cache[key] = (stamp, rows, sum(row['cost_ms'] for row in rows.values()))
    return entry[1], entry[2]


def _cache_state(scene, ts, layer):
    """A cached layer's state for its row icon; the cache states are read once per redraw."""
    from ..evaluation import profile, shader_preview
    key = (scene.as_pointer(), ts.id)
    states = _cache_states.get(key)
    if states is None:
        states = _cache_states[key] = (shader_preview.diagnostics(scene, ts).get('cache_states', {})
                                       if shader_preview.requested(ts) else {})
    return profile.state(scene, ts, layer, states)


_list_filters = structure_memo.store()   # (token, count, expansion) -> the list's filter
_list_folders = structure_memo.store()   # (layer count, folder positions)


def _list_filter(ts, bitflag):
    """(flags, order, depths) of the layer list, per structure and folder expansion (which
    has no callback). Every redraw filters, and a drag redraws the sidebar each frame."""
    from ..core.layer_stack import replaying
    layers = ts.layers
    count = len(layers)
    folders = structure_memo.memoised(_list_folders, ts, lambda: (len(ts.layers), tuple(
        index for index, layer in enumerate(ts.layers) if layer.type == "FOLDER")))
    expansion = (tuple(layers[index].expanded for index in folders[1]) if folders[0] == count
                 and all(index < count for index in folders[1]) else None)
    stamp = (structure_memo.token(ts), count, expansion)
    key = (ts.as_pointer(), ts.id)
    cached = _list_filters.get(key)
    if expansion is not None and cached is not None and cached[0] == stamp and not replaying():
        return cached[1]
    rows = visible_rows(ts)
    visible = {index for index, _ in rows}
    ordered = [index for index, _ in rows] + [index for index in range(count) if index not in visible]
    ranks = {index: rank for rank, index in enumerate(ordered)}
    result = ([bitflag if index in visible else 0 for index in range(count)],
              [ranks[index] for index in range(count)], dict(rows))
    if expansion is not None:
        _list_filters[key] = (stamp, result)
    return result


def _list_set(data):
    """The texture set a layer list shows: the template hands the list the set's layer store."""
    if getattr(getattr(data, 'bl_rna', None), 'identifier', '') == 'OP_LayerStore':
        return layer_store.owner(data.id_data)[1]
    return data


class OP_UL_native_layers(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        data = _list_set(data)
        if data is None:
            return [], []
        flags, order, depths = _list_filter(data, self.bitflag_filter_item)
        # filter_items runs once per redraw before the items draw; keep the
        # depths so draw_item does not walk the hierarchy again per row.
        _row_depths[data.as_pointer()] = depths
        # A cached layer's state can move without an edit (its bake finishing).
        _cache_states.pop((context.scene.as_pointer(), data.id), None)
        return list(flags), list(order)

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        data = active_data   # the set (the template's active data); ``data`` is its layer store
        layer = item
        channel = channel_for(layer, context.scene.open_painter.blend_channel)
        depths = _row_depths.get(data.as_pointer())
        if depths is None:
            depths = _row_depths[data.as_pointer()] = dict(visible_rows(data))
        depth = depths.get(index, 0)
        # Everything left of the controls is the row itself: press to select,
        # drag to reorder, double-click the name to rename. Dense rows keep a
        # blend menu and opacity field of readable width; otherwise the name
        # takes the whole row and the selected layer's blend sits above the list.
        width, compact, blend_width = row_metrics(context)
        dense = dense_rows(context)
        controls_width = blend_width + OPACITY_WIDTH
        layout.scale_y = 1.12
        if dense:
            split = layout.split(factor=1 - controls_width / max(2 * controls_width, width))
            row = split.row(align=True)
        else:
            row = layout.row(align=True)
        row.prop(
            layer, "visible", text="", icon="HIDE_OFF" if layer.visible else "HIDE_ON", emboss=False
        )
        from .performance import badge, CACHE_ICONS
        scene = context.scene
        profile_rows = _profile_rows(scene, data)
        mark = badge(scene, data, layer, profile_rows[0], profile_rows[1]) if profile_rows[0] else None
        if layer.bypass or not compact or mark:
            # Preview-only bypass, distinct from the artistic eye.
            row.prop(layer, "bypass", text="",
                     icon="RESTRICT_VIEW_ON" if layer.bypass else "RESTRICT_VIEW_OFF", emboss=False)
        row.active = not layer.bypass
        if depth:
            row.separator(factor=2.5 * depth)
        if layer.type == "FOLDER":
            row.prop(
                layer,
                "expanded",
                text="",
                icon="TRIA_DOWN" if layer.expanded else "TRIA_RIGHT",
                emboss=False,
            )
        selected = index == data.active_layer
        mask_selected = selected and selection.ui_state(context).selection_kind == selection.MASK
        content_selected = selected and not mask_selected
        preview_icon = _layer_preview_icon(layer, texture_set=data)
        if preview_icon:
            op_content = row.operator(
                "open_painter.native_select",
                text="",
                icon_value=preview_icon,
                depress=content_selected,
            )
        else:
            op_content = row.operator(
                "open_painter.native_select",
                text="",
                icon=LAYER_ICONS[layer.type],
                depress=content_selected,
            )
        op_content.layer_id, op_content.mask = layer.id, False
        base_color = channel_for(layer, "BASE_COLOR")
        if layer.type == "FILL" and base_color is not None and not preview_icon:
            row.prop(base_color, "color", text="", emboss=False)
        if layer.masks:
            # Content versus mask is shown by the pressed state and the icon, never by colour alone.
            op = row.operator(
                "open_painter.native_select",
                text="",
                icon="CLIPUV_HLT" if mask_selected else "MOD_MASK",
                depress=mask_selected,
            )
            op.layer_id, op.mask = layer.id, True
        row.prop(layer, "name", text="", emboss=False)
        if layer.type == "FOLDER" and layer.module_id:
            row.label(text="" if compact else f"v{layer.module_version}",
                      icon="UNLINKED" if layer.module_detached else "PACKAGE")
        if any(m.source == "ANCHOR" for m in layer.masks) or any(
                e.kind == "ANCHOR" for p in layer.channels for e in p.effects):
            row.label(text="", icon="ANCHOR_CENTER")
        # Only a cached row asks for its state; the session's cache states are
        # read once per redraw, not per row.
        icon = (CACHE_ICONS.get(_cache_state(scene, data, layer), "FILE_CACHE")
                if layer.cache_mode != "LIVE" else None)
        if icon:
            row.label(text="", icon=icon)
        if mark:
            row.label(text="" if compact else mark[0], icon=mark[1])
        if not dense:
            return
        controls = split.split(factor=blend_width / controls_width, align=True)
        if layer.type == "FOLDER" and layer.group_mode == "PASSTHROUGH":
            controls.prop_menu_enum(layer, "group_mode", text="Pass" if compact else "Pass Through")
        elif channel:
            blend = layer.blend_mode if channel.blend_mode == "INHERIT" else channel.blend_mode
            labels = BLEND_SHORT if compact else BLEND_LABELS
            controls.prop_menu_enum(channel, "blend_mode", text=labels.get(blend, blend.title()))
        else:
            controls.label(text="")
        if channel:
            controls.prop(channel, "opacity_percent", text="")
        else:
            controls.label(text="")


class OP_PT_native_layers(PainterPanel, bpy.types.Panel):
    bl_label = "Layers"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        ts = active_set(context)
        if not ts:
            layout.label(text="Create a texture set to start painting.")
            return
        width, compact, _ = row_metrics(context)
        # Painter-style layer toolbar: common layer types are one click away;
        # masks, effects and stack actions stay in a compact second row.
        toolbar = layout.column(align=True)
        first, second = toolbar.row(align=True), toolbar.row(align=True)
        label = "" if compact else None
        for action, title, icon in (
            ("PAINT", "Paint", "BRUSH_DATA"),
            ("FILL", "Fill", "MATERIAL"),
            ("FOLDER", "Group", "FILE_FOLDER"),
        ):
            op = first.operator("open_painter.layer", text=label if label is not None else title, icon=icon)
            op.action = action
        first.menu("OP_MT_native_masks", text="" if compact else "Mask", icon="MOD_MASK")
        second.menu("OP_MT_native_add_effect", text="" if compact else "Effect", icon="MODIFIER")
        second.menu("OP_MT_native_more", text="" if compact else "More", icon="DOWNARROW_HLT")
        second.operator("open_painter.layer", text="", icon="DUPLICATE").action = "DUPLICATE"
        second.operator("open_painter.layer", text="", icon="TRASH").action = "DELETE"
        draw_selected_row(layout, context, ts)
        stack = layer_store.rna_owner(ts)   # the stack lives in the set's layer store
        if stack is not None:
            layout.template_list(
                "OP_UL_native_layers",
                "stack",
                stack,
                "layers",
                ts,
                "active_layer",
                rows=6,
                maxrows=12,
                sort_lock=True,
            )
        # Keyboard-free alternatives to dragging: step through the visible hierarchy.
        footer = layout.row(align=True)
        footer.alignment = "LEFT"
        for action, icon in [
            ("UP", "TRIA_UP"),
            ("DOWN", "TRIA_DOWN"),
            ("PARENT", "FOLDER_REDIRECT"),
        ]:
            footer.operator("open_painter.layer", text="", icon=icon).action = action


def draw_selected_row(layout, context, ts):
    """Blend channel, blend mode and opacity of the selected layer, above the list.

    Layer opacity, channel opacity, an inherited blend and a folder's compositing are
    four different things; the row edits the selected layer's *channel* blend and
    channel opacity for the blend channel, as the dense rows do per layer.
    """
    from ..constants import CHANNEL_LABELS
    project = context.scene.open_painter
    layer = active(ts)
    width, compact, _ = row_metrics(context)
    column = layout.column(align=True)
    row = column.row(align=True)
    # The channel this row (and the dense rows) blend is named on the button itself, so it is
    # never mistaken for the composite, paint or inspector channel (0.12.2). A narrow sidebar
    # gives the name its own row rather than truncating it.
    row.prop_menu_enum(project, "blend_channel", text="Blend Channel: " + CHANNEL_LABELS[project.blend_channel])
    if compact:
        row = column.row(align=True)
    if layer is None:
        row.label(text="No layer selected")
        return
    if dense_rows(context):
        row.label(text=f"{layer.name}: blend per row", icon="INFO")
        return
    channel = channel_for(layer, project.blend_channel)
    if layer.type == "FOLDER" and layer.group_mode == "PASSTHROUGH":
        row.prop_menu_enum(layer, "group_mode", text="Pass Through")
    elif channel is not None:
        blend = layer.blend_mode if channel.blend_mode == "INHERIT" else channel.blend_mode
        row.prop_menu_enum(channel, "blend_mode", text=BLEND_LABELS.get(blend, blend.title())
                           + (" (layer)" if channel.blend_mode == "INHERIT" and not compact else ""))
    if channel is not None:
        row.prop(channel, "opacity_percent", text="")


class OP_MT_native_add_layer(bpy.types.Menu):
    bl_label = "Add Layer"

    def draw(self, context):
        layout = self.layout
        for action, label, icon in (("PAINT", "Paint Layer", LAYER_ICONS["PAINT"]),
                                    ("FILL", "Fill Layer", LAYER_ICONS["FILL"]),
                                    ("FOLDER", "Folder", "NEWFOLDER")):
            layout.operator("open_painter.layer", text=label, icon=icon).action = action
        layout.separator()
        layout.operator('open_painter.layer', text='Add Text', icon='FONT_DATA').action = 'TEXT'
        layout.operator("open_painter.decal", text="Decal Layer…", icon="OUTLINER_OB_IMAGE").action = "ADD"
        layout.operator("open_painter.catalog_material", text="Smart Material…", icon="ASSET_MANAGER")
        layout.operator("open_painter.module_insert", text="Module Instance…", icon="PACKAGE")
        layout.separator()
        layout.operator("open_painter.layer", text="Group Selected", icon="FILE_FOLDER").action = "GROUP"


class OP_MT_native_add_effect(bpy.types.Menu):
    bl_label = "Add Effect"

    def draw(self, context):
        layout = self.layout
        layout.operator("open_painter.catalog_effect", text="Surface Effect Layer…", icon="MATERIAL")
        op = layout.operator("open_painter.choose_filter", text="Channel Filter…", icon="MODIFIER")
        op.target, op.create = "CHANNEL", True
        op = layout.operator("open_painter.choose_filter", text="Mask Filter…", icon="MOD_MASK")
        op.target, op.create = "MASK", True
        layout.separator()
        layout.operator("open_painter.anchor", text="Anchor Point (channel)", icon="ANCHOR_CENTER").action = "ADD_CHANNEL"
        layout.separator()
        layout.menu("OP_MT_geometry_effect_add", text="Geometry Effect", icon="MOD_PARTICLES")


class OP_MT_native_more(bpy.types.Menu):
    bl_label = "More"

    def draw(self, context):
        layout = self.layout
        layout.operator("open_painter.layer", text="Move Up", icon="TRIA_UP").action = "UP"
        layout.operator("open_painter.layer", text="Move Down", icon="TRIA_DOWN").action = "DOWN"
        layout.operator("open_painter.layer", text="Move into Folder…", icon="FOLDER_REDIRECT").action = "PARENT"
        layout.operator("open_painter.layer", text="Ungroup Folder", icon="X").action = "UNGROUP"
        layout.separator()
        layout.operator("open_painter.open_graph", text="Edit Nodes", icon="NODETREE")
        layout.operator("open_painter.open_inspector", text="Open Inspector", icon="PROPERTIES")
        layout.separator()
        layout.operator("open_painter.save_material", text="Save Set as Smart Material…", icon="FILE_TICK")
        layout.operator("open_painter.module_save", text="Save Folder as Module…", icon="PACKAGE")
        layout.separator()
        layout.operator("open_painter.profile_layers", text="Profile Layers", icon="SORTTIME").action = "PROFILE"
        layout.menu("OP_MT_native_performance", text="Performance", icon="TIME")


class OP_MT_native_masks(bpy.types.Menu):
    bl_label = "Add Mask"

    def draw(self, context):
        for source, label in [
            ("BLACK", "Add Black Mask"),
            ("PAINT", "Add White Mask"),
        ]:
            op = self.layout.operator("open_painter.mask", text=label)
            op.action, op.source = "ADD", "PAINT"
            op.black = source == "BLACK"
        if hasattr(bpy.ops, "paint") and hasattr(bpy.ops.paint, "open_painter_mask_from_color_id"):
            self.layout.operator("paint.open_painter_mask_from_color_id", text="Add Mask with Color Selection", icon="COLOR")
        if hasattr(bpy.ops, "paint") and hasattr(bpy.ops.paint, "apply_smart_mask"):
            op_uv = self.layout.operator("paint.apply_smart_mask", text="Add Mask with UV Island", icon="UV_ISLANDSEL")
            op_uv.mask_type = "UV_ISLAND"
        self.layout.separator()
        for source, label in [
            ("FILL", "Add Fill Mask"),
            ("GENERATOR", "Add Generator"),
            ("BAKED", "Add Mesh Map Mask"),
            ('SCENE', 'Add Scene Field'),
            ('MESH', 'Add Mesh Mask'),
            ('GROUP', 'Add Mask Group'),
            ('GRAPH', 'Add Custom Graph'),
            ('REFERENCE', 'Add Published Input'),
        ]:
            op = self.layout.operator("open_painter.mask", text=label)
            op.action, op.source = "ADD", source
            op.black = False
        self.layout.separator()
        op = self.layout.operator("open_painter.choose_procedural", text="Add Procedural Fill", icon="TEXTURE")
        op.target, op.create = "MASK", True
        op = self.layout.operator("open_painter.choose_filter", text="Add Filter", icon="MODIFIER")
        op.target, op.create = "MASK", True
        self.layout.operator("open_painter.anchor", text="Add Anchor Point", icon="ANCHOR_CENTER").action = "ADD_MASK"
        self.layout.separator()
        self.layout.prop(context.scene.open_painter, "asset_category", text="Library")


class OP_PT_native_properties(PainterPanel, bpy.types.Panel):
    bl_label = "Inspector"
    bl_order = 2

    def draw_header(self, context):
        # The header names the selected thing, not just "Properties".
        target = selection.resolve(context)
        if target.layer is not None:
            self.layout.label(text=target.label, icon=target.icon)

    def draw(self, context):
        layout = self.layout
        target = selection.resolve(context)
        compact = row_metrics(context)[1]
        selection.draw_breadcrumb(layout, target, compact=compact)
        if target.layer is not None:
            row = layout.row(align=True)
            row.use_property_split = False
            row.prop(target.layer, "name", text="")
        from . import inspector
        inspector.draw(layout, context, target, compact=compact)


class OP_PT_native_library(PainterPanel, bpy.types.Panel):
    """The selected shelf asset: what it is, what Apply will change."""
    bl_label = "Assets"
    bl_order = -1

    @classmethod
    def poll(cls, context):
        # In Atlas Painter mode, keep the thumbnail grid in the 3D Painter dock.
        # The Asset Shelf remains useful for browsing, while these buttons apply
        # a material in one click, as artists expect from Painter's Assets panel.
        scene = getattr(context, "scene", None)
        if getattr(scene, "substance_painter_mode", False):
            return getattr(context, "area", None) is not None and context.area.type == "VIEW_3D"
        return super().poll(context)

    def draw(self, context):
        layout = self.layout
        project = context.scene.open_painter
        layout.prop(project, "asset_category", text="Library")
        entries = _native_asset_entries(project)
        if entries:
            page_count = max(1, (len(entries) + _NATIVE_ASSET_PAGE_SIZE - 1) // _NATIVE_ASSET_PAGE_SIZE)
            page = max(0, min(int(context.scene.get("_open_painter_asset_page", 0)), page_count - 1))
            row = layout.row(align=True)
            row.label(text="Click: active set · Drag: target mesh", icon="ASSET_MANAGER")
            if page_count > 1:
                previous = row.operator("open_painter.native_asset_page", text="", icon="TRIA_LEFT")
                previous.direction = -1
                row.label(text=f"{page + 1} / {page_count}")
                following = row.operator("open_painter.native_asset_page", text="", icon="TRIA_RIGHT")
                following.direction = 1
            grid = layout.grid_flow(row_major=True, columns=3, even_columns=True,
                                    even_rows=True, align=True)
            first = page * _NATIVE_ASSET_PAGE_SIZE
            for asset_entry in entries[first:first + _NATIVE_ASSET_PAGE_SIZE]:
                try:
                    if asset_entry[1] not in {"FILL", "SMART", "SMART_RECIPE", "SMART_MASK", "LIBRARY_SMART"}:
                        raise ValueError("This asset uses a type icon")
                    icon_value = assets.preview(asset_entry[0]).preview_ensure().icon_id
                except Exception:
                    icon_value = 0
                if icon_value:
                    op = grid.operator("open_painter.native_asset", text=asset_entry[0],
                                       icon_value=icon_value)
                else:
                    op = grid.operator("open_painter.native_asset", text=asset_entry[0],
                                       icon="ASSET_MANAGER")
                op.entry_key = categories.key(asset_entry)
                op.apply_now = True
        else:
            layout.label(text="No assets in this category", icon="INFO")
        ui = selection.ui_state(context)
        entry = entry_for_key(ui.pending_asset) if ui.pending_asset else None
        box = layout.box()
        if entry is None:
            box.label(text="Materials add Fill layers; brushes and alphas switch the paint tool", icon="INFO")
        else:
            row = box.row(align=True)
            row.label(text=entry[0], icon="ASSET_MANAGER")
            row.label(text=categories.KIND_LABELS.get(entry[1], entry[1].title()))
            missing = missing_requirements(context, entry)
            if missing:
                box.label(text="Needs baked " + ", ".join(m.replace("_", " ").title() for m in missing),
                          icon="ERROR")
                box.popover(panel="OP_PT_native_bake", text="Bake Mesh Maps", icon="RENDER_STILL")
            target, possible = application_target(context, entry)
            box.label(text=target, icon="FORWARD" if possible else "ERROR")
            row = box.row(align=True)
            row.enabled = possible and not missing
            op = row.operator("open_painter.native_asset", text="Apply", icon="CHECKMARK")
            op.entry_key, op.apply_now = ui.pending_asset, True
            if entry[1] == "SMART_MASK":
                op = row.operator("open_painter.native_asset", text="Replace Masks", icon="TRASH")
                op.entry_key, op.apply_now, op.replace = ui.pending_asset, True, True
        head, body = layout.panel("painter_library_actions", default_closed=True)
        head.label(text="Library", icon="FILE_FOLDER")
        if body is not None:
            body.operator("open_painter.library", text="Apply Saved Material…", icon="ASSET_MANAGER").action = "APPLY"
            body.operator("open_painter.import_material", text="Import Smart Material…", icon="IMPORT")
            body.operator("open_painter.save_material", text="Save Set as Smart Material…", icon="FILE_TICK")
            body.operator("open_painter.module_save", text="Save Folder as Module…", icon="PACKAGE")
            body.operator("open_painter.library", text="Delete Local Material…", icon="TRASH").action = "DELETE"
            row = body.row(align=True)
            row.operator("open_painter.import_texture", text="Import Texture…", icon="IMPORT")
            row.operator("open_painter.import_alpha", text="Import Alpha…", icon="IMPORT")
            body.operator("open_painter.refresh_assets", text="Refresh Library", icon="FILE_REFRESH")
            body.prop(context.scene.open_painter, "asset_category", text="Show Type")


def layer_context_menu(self, context):
    """Right-click on a layer row: selection, library and stack actions for that layer."""
    ui_list = getattr(context, "ui_list", None)
    if ui_list is None or ui_list.bl_idname != "OP_UL_native_layers":
        return
    ts = active_set(context)
    layer = active(ts) if ts else None
    if layer is None:
        return
    layout = self.layout
    layout.separator()
    layout.label(text=layer.name, icon=LAYER_ICONS[layer.type])
    op = layout.operator("open_painter.native_select", text="Select Content", icon="MATERIAL")
    op.layer_id = layer.id
    if layer.masks:
        op = layout.operator("open_painter.native_select", text="Select Mask", icon="MOD_MASK")
        op.layer_id, op.mask = layer.id, True
    layout.separator()
    if layer.type == "FOLDER":
        layout.operator("open_painter.module_save", text="Save Folder as Module…", icon="PACKAGE")
    layout.operator("open_painter.save_material", text="Save Set as Smart Material…", icon="FILE_TICK")
    layout.separator()
    layout.operator("open_painter.layer", text="Duplicate", icon="DUPLICATE").action = "DUPLICATE"
    layout.operator("open_painter.layer", text="Delete", icon="TRASH").action = "DELETE"
    layout.operator("open_painter.open_graph", text="Edit Nodes", icon="NODETREE")


def toolbar(self, context):
    if not editor.is_area(context.area):
        return
    row = self.layout.row(align=True)
    row.operator("open_painter.paint", text="Paint", icon="BRUSH_DATA")
    row.operator("open_painter.paint", text="Finish").stop = True
    sidebar = next((r for r in context.area.regions if r.type == "UI"), None)
    category = getattr(sidebar, "active_panel_category", "") if sidebar is not None else ""
    from .bake_view import CATEGORY as BAKE_TAB
    row.operator("open_painter.show_task", text="Bake Mesh Maps", icon="RENDER_STILL",
                 depress=category == BAKE_TAB).task = "BAKE"
    from .export_view import CATEGORY as EXPORT_TAB
    row.operator("open_painter.show_task", text="Export", icon="EXPORT",
                 depress=category == EXPORT_TAB).task = "EXPORT"
    project = context.scene.open_painter
    row = self.layout.row(align=True)
    row.prop(project, "target", text="")
    row.prop(project, "engine_preview", text="", icon="SHADING_RENDERED", toggle=True)
    if context.area.type == "VIEW_3D":
        from . import clean_view
        row.operator("open_painter.clean_view", text="", icon="SHADING_SOLID", depress=clean_view.active(context))
    # The current operation, in the header the plan asks for: one state, not a notice.
    from . import status
    current = status.of(context)
    compact = row_metrics(context)[1]
    self.layout.label(text=current.state if compact else current.text[:60], icon=current.icon)
    # A running Material Assistant instruction stays in view whichever sidebar tab is open.
    from ..ai import session as director
    from ..ai.progress import clock
    if director.progress.running:
        doing = director.progress.activity()[0]
        text = "Assistant · " + clock(director.progress.elapsed())
        if not compact and doing:
            text += " · " + (doing if len(doing) <= 36 else doing[:35] + "…")
        self.layout.operator("open_painter.show_task", text=text, icon="SORTTIME").task = "ASSISTANT"


class OP_PT_native_bake(PainterPanel, bpy.types.Panel):
    """The compact bake view: reached from popovers (aging, assets) and kept collapsed in the sidebar."""
    bl_label = "Bake Mesh Maps"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 3

    def draw(self, context):
        ts = active_set(context)
        if not ts:
            self.layout.label(text="Create a texture set first.")
            return
        row = self.layout.row(align=True)
        row.operator("open_painter.show_task", text="Open the Bake Tab", icon="RENDER_STILL").task = "BAKE"
        from .bake_view import draw_compact
        draw_compact(self.layout, context, ts)


class OP_PT_native_export(PainterPanel, bpy.types.Panel):
    """The compact export view, kept collapsed in the Painter sidebar."""
    bl_label = "Export"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 4

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator("open_painter.show_task", text="Open the Export Tab", icon="EXPORT").task = "EXPORT"
        from .export_view import draw_view
        draw_view(self.layout, context, compact=True)


class OP_OT_native_tutorial_step(SafeOperator, bpy.types.Operator):
    """Move through the short in-app Painter lessons."""
    bl_idname = "open_painter.tutorial_step"
    bl_label = "Painter Tutorial Step"
    bl_options = {"INTERNAL"}
    direction: bpy.props.IntProperty(default=1, min=-1, max=1)

    def execute(self, context):
        key = "open_painter_tutorial_step"
        current = int(context.window_manager.get(key, 0))
        context.window_manager[key] = max(0, min(len(OP_PT_native_tutorial._LESSONS) - 1, current + self.direction))
        for area in context.screen.areas if context.screen else ():
            area.tag_redraw()
        return {"FINISHED"}


class OP_PT_native_tutorial(PainterPanel, bpy.types.Panel):
    """A one-step-at-a-time Korean onboarding guide for Painter workflows."""
    bl_label = "초보자 가이드"
    bl_category = "Assistant"
    bl_order = 0

    _LESSONS = (
        ("1. Painter 모드 시작", ("칠할 Mesh를 선택하세요.", "Painter 모드를 누르면", "3D·2D 작업공간이 열립니다.")),
        ("2. UV 펼치기", ("UV는 표면을 펼친 2D 지도입니다.", "펼친 뒤 텍스처를 칠합니다.")),
        ("3. 재질과 레이어", ("Assets 선반에서 재질을 고른 뒤 상단 Apply를 누르세요.", "레이어 이름과 썸네일이 Layers에 표시됩니다.", "순서와 마스크도 Layers에서 관리합니다.")),
        ("4. 3D와 2D에서 칠하기", ("3D 모델이나 2D UV에서 칠하세요.", "크기와 불투명도는 위쪽에서 조절합니다.", "F1 3D+2D · F2 3D · F3 2D 보기")),
        ("5. UV 섬 하나만 칠하기", ("Edit Mode에서 원하는 면을 고르세요.", "선택 면 마스크로 UV 섬만 엽니다.")),
        ("6. 스마트 마스크 준비", ("Edge Wear 전에 Mesh Maps를 굽습니다.", "스마트 마스크가 그 맵을 참고합니다.")),
        ("7. 텍스처 맵 확인", ("3D·2D 맵 선택기로 결과를 확인하세요.", "Base Color·Roughness·Normal·Height")),
        ("8. 내보내기와 PSD", ("Export에서 텍스처 맵을 저장합니다.", "PSD Bridge에서 PSD를 만들고 Photoshop에서 저장하세요.", "PSD는 합성 이미지로 왕복하며 Photoshop 레이어는 돌아오지 않습니다.", "Photoshop Wins가 켜져 있으면 PSD 저장이 Blender 이미지에 적용됩니다.")),
        ("9. 스텐실 조작", ("S + 왼쪽 드래그: 회전 · Shift+S: 90도 스냅", "S + 가운데 드래그: 이동", "S + 오른쪽 드래그: 크기 조절 · N: 잠시 무시")),
    )

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        index = max(0, min(len(self._LESSONS) - 1, int(wm.get("open_painter_tutorial_step", 0))))
        title, instructions = self._LESSONS[index]
        row = layout.row(align=True)
        previous_row = row.row(align=True)
        previous_row.enabled = index > 0
        previous = previous_row.operator("open_painter.tutorial_step", text="이전", icon="BACK")
        previous.direction = -1
        row.label(text=f"{index + 1} / {len(self._LESSONS)}")
        next_row = row.row(align=True)
        next_row.enabled = index < len(self._LESSONS) - 1
        following = next_row.operator("open_painter.tutorial_step", text="다음", icon="FORWARD")
        following.direction = 1

        card = layout.box()
        card.label(text=title, icon="INFO")
        for instruction in instructions:
            card.label(text=instruction)
        scene = context.scene
        if index == 0 and hasattr(bpy.ops.paint, "enter_substance_mode"):
            card.operator("paint.enter_substance_mode", text="Painter 모드 켜기", icon="BRUSH_DATA")
        elif index == 1 and hasattr(bpy.ops.paint, "substance_auto_uv_unwrap"):
            row = card.row()
            row.enabled = bool(getattr(scene, "substance_painter_mode", False))
            row.operator("paint.substance_auto_uv_unwrap", text="선택 모델 UV 자동 펼치기", icon="MOD_UVPROJECT")
        elif index == 3 and hasattr(bpy.ops.paint, "open_painter_view_layout"):
            row = card.row(align=True)
            for label, mode in (("3D+2D", "SPLIT_3D_2D"), ("3D", "ONLY_3D"), ("2D", "ONLY_2D")):
                op = row.operator("paint.open_painter_view_layout", text=label)
                op.mode = mode
        elif index == 4 and hasattr(bpy.ops.paint, "smart_uv_mask_from_selection"):
            op = card.operator("paint.smart_uv_mask_from_selection", text="선택 면만 보이게 마스크", icon="MOD_MASK")
            op.action = "REPLACE_WHITE"
        elif index == 5 and hasattr(bpy.ops.paint, "substance_bake_window"):
            card.operator("paint.substance_bake_window", text="Bake Mesh Maps 열기", icon="RENDER_STILL")
        elif index == 6:
            if hasattr(scene, "substance_view_mode"):
                card.prop(scene, "substance_view_mode", text="3D 표시")
            if hasattr(scene, "substance_2d_channel"):
                card.prop(scene, "substance_2d_channel", text="2D 맵")
        elif index == 7 and hasattr(bpy.ops.open_painter, "show_task"):
            op = card.operator("open_painter.show_task", text="Export 탭 열기", icon="EXPORT")
            op.task = "EXPORT"

CLASSES = (
    OP_UL_native_layers,
    OP_OT_native_view,
    OP_OT_native_snapshot,
    OP_OT_native_asset,
    OP_OT_native_asset_drag,
    OP_OT_native_asset_page,
    OP_OT_refresh_assets,
    OP_OT_import_texture,
    VIEW3D_AST_open_painter,
    OP_OT_native_select,
    OP_OT_native_layer_drag,
    OP_OT_native_tutorial_step,
    OP_PT_native_tutorial,
    OP_PT_native_sets,
    OP_PT_native_layers,
    OP_MT_native_masks,
    OP_MT_native_add_layer,
    OP_MT_native_add_effect,
    OP_MT_native_more,
    OP_MT_native_assets,
    OP_PT_native_properties,
    OP_PT_native_library,
    OP_PT_native_bake,
    OP_PT_native_export,
)


_focus_pending = set()


def request_focus(area):
    _focus_pending.add(area.as_pointer())


def _painter_properties_dock_available(screen):
    if screen is None or getattr(bpy.types, "OP_PT_properties_painter_dock", None) is None:
        return False
    return any(
        area.type == "PROPERTIES"
        and any(
            space.type == "PROPERTIES" and space.context == "PHYSICS"
            for space in area.spaces
        )
        for area in screen.areas
    )


def should_show_native_asset_shelf(scene, screen=None):
    """Use the native shelf as the material browser beside the integrated layer dock."""
    if not bool(getattr(scene, "substance_painter_mode", False)):
        return True
    target_screen = screen if screen is not None else getattr(bpy.context, "screen", None)
    return _painter_properties_dock_available(target_screen)


def focus_area(window, area):
    if area.as_pointer() not in _focus_pending:
        return
    region = next((r for r in area.regions if r.type == "UI" and r.width > 10), None)
    if not region:
        return
    mode_to_restore = None
    active_object = None
    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            # Categories are writable only after Blender has built this region.
            region.active_panel_category = "Painter"
        painter_mode = bool(getattr(window.scene, "substance_painter_mode", False))
        show_shelf = should_show_native_asset_shelf(window.scene, window.screen) and (
            not painter_mode or area.type == "VIEW_3D"
        )
        if hasattr(area.spaces.active, "show_region_asset_shelf"):
            if (
                window is not None
                and getattr(window, "screen", None) is not None
                and bool(area.spaces.active.show_region_asset_shelf) != bool(show_shelf)
            ):
                with bpy.context.temp_override(window=window, screen=window.screen, area=area):
                    area.spaces.active.show_region_asset_shelf = show_shelf
        if show_shelf:
            # Blender 5.2 exposes one active shelf per editor. Temporarily leaving
            # Texture Paint makes its brush shelf unavailable, selecting Painter's
            # rich material shelf; restore painting immediately after configuration.
            if painter_mode and area.type == "VIEW_3D":
                active_object = getattr(window.view_layer.objects, "active", None)
                if active_object is not None and active_object.mode != "OBJECT":
                    mode_to_restore = active_object.mode
                    window_region = next(
                        (r for r in area.regions if r.type == "WINDOW"), region
                    )
                    with bpy.context.temp_override(
                        window=window, area=area, region=window_region
                    ):
                        bpy.ops.object.mode_set(mode="OBJECT")
            shelf_region = next((r for r in area.regions if r.type == "ASSET_SHELF"), region)
            with bpy.context.temp_override(
                window=window, screen=window.screen, area=area, region=shelf_region
            ):
                shelf = bpy.context.asset_shelf
                if painter_mode and area.type == "VIEW_3D" and shelf is not None:
                    if shelf.bl_idname != "VIEW3D_AST_open_painter":
                        if (
                            window is not None
                            and getattr(window, "screen", None) is not None
                            and bool(area.spaces.active.show_region_asset_shelf)
                        ):
                            with bpy.context.temp_override(window=window, screen=window.screen, area=area):
                                area.spaces.active.show_region_asset_shelf = False
                        raise ValueError("Open Painter material shelf did not become active")
                if shelf:
                    shelf.asset_library_reference = "ALL"
                    shelf.show_names = True
                    if hasattr(shelf, "preview_size"):
                        shelf.preview_size = 72
        region.tag_redraw()
        area.tag_redraw()
        _focus_pending.discard(area.as_pointer())
    except (AttributeError, TypeError, ValueError, RuntimeError):
        pass
    finally:
        if mode_to_restore and active_object is not None and active_object.mode != mode_to_restore:
            window_region = next(
                (r for r in area.regions if r.type == "WINDOW"), region
            )
            try:
                with bpy.context.temp_override(
                    window=window, area=area, region=window_region
                ):
                    bpy.ops.object.mode_set(mode=mode_to_restore)
            except (RuntimeError, TypeError, ValueError):
                pass

# The same native controls also serve the 2D painting editor.
IMAGE_CLASSES = tuple(
    type(
        cls.__name__.replace("native_", "image_"),
        (PainterPanel, bpy.types.Panel),
        {
            "__module__": __name__,
            "bl_space_type": "IMAGE_EDITOR",
            "bl_label": cls.bl_label,
            "bl_order": cls.bl_order,
            "bl_idname": cls.__name__.replace("native_", "image_"),
            "draw": cls.draw,
            **({"draw_header": cls.draw_header} if "draw_header" in cls.__dict__ else {}),
        },
    )
    for cls in (
        OP_PT_native_sets,
        OP_PT_native_layers,
        OP_PT_native_properties,
        OP_PT_native_bake,
        OP_PT_native_export,
        OP_PT_native_library,
    )
)


class IMAGE_AST_open_painter(bpy.types.AssetShelf):
    bl_space_type = "IMAGE_EDITOR"
    bl_options = {"DEFAULT_VISIBLE", "NO_ASSET_DRAG", "STORE_ENABLED_CATALOGS_IN_PREFERENCES"}
    bl_default_preview_size = 80
    bl_activate_operator = "open_painter.native_asset"
    bl_drag_operator = "open_painter.native_asset_drag"
    bl_activate_operator = "open_painter.native_asset"

    @classmethod
    def poll(cls, context):
        return editor.is_area(context.area)

    @classmethod
    def asset_poll(cls, asset):
        return VIEW3D_AST_open_painter.asset_poll(asset)

    @classmethod
    def draw_context_menu(cls, context, asset, layout):
        draw_asset_context_menu(context, asset, layout)


# In Atlas Painter mode, consolidate the native stack into one right-hand dock.
# Blender has no user-defined Properties context, so use the otherwise sparse Physics
# context and give the only visible panel a clear Painter label.
def _painter_properties_poll(cls, context):
    scene = getattr(context, "scene", None)
    return bool(
        scene
        and getattr(scene, "substance_painter_mode", False)
        and getattr(scene, "open_painter", None)
    )


def _draw_painter_properties(self, context):
    layout = self.layout
    if bool(getattr(context.scene, "substance_painter_mode", False)):
        guide_header, guide_body = layout.panel("OPEN_PAINTER_BEGINNER_GUIDE", default_closed=True)
        guide_header.label(text="초보자 가이드", icon="HELP")
        if guide_body is not None:
            guide_proxy = type("_PainterGuideLayoutProxy", (), {})()
            guide_proxy.layout = guide_body
            OP_PT_native_tutorial.draw(guide_proxy, context)
        layout.separator(factor=0.65)

        brush_header, brush_body = layout.panel(
            "OPEN_PAINTER_BRUSH_SETTINGS", default_closed=False
        )
        brush_header.label(text="Brush", icon="BRUSH_DATA")
        if brush_body is not None:
            from ..painting.brush_bridge import draw as draw_brush

            draw_brush(brush_body, context)
        layout.separator(factor=0.65)

    sections = [
        (OP_PT_native_sets, "Texture Set", "MATERIAL"),
        (OP_PT_native_library, "Assets", "ASSET_MANAGER"),
        (OP_PT_native_layers, "Layers", "RENDERLAYERS"),
        (OP_PT_native_properties, "Inspector", "PROPERTIES"),
    ]
    # In Atlas mode the 3D Asset Shelf is the single, larger material browser.
    # Reserve the Properties dock for the live Texture Set, layer stack and Inspector.
    if bool(getattr(context.scene, "substance_painter_mode", False)):
        sections = [section for section in sections if section[0] is not OP_PT_native_library]
    for index, (source, label, icon) in enumerate(sections):
        if index:
            layout.separator(factor=0.65)
        layout.label(text=label, icon=icon)
        proxy = type("_PainterLayoutProxy", (), {})()
        proxy.layout = layout.box()
        source.draw(proxy, context)

def _draw_painter_properties_atlas(self, context):
    layout = self.layout
    painter_mode = bool(getattr(context.scene, "substance_painter_mode", False))

    if painter_mode:
        active_task = str(context.scene.get("atlas_painter_active_task", "PAINTER"))
        mode_row = layout.row(align=True)
        mode_row.scale_y = 1.15
        op_p = mode_row.operator("open_painter.show_task", text="Paint", icon="BRUSH_DATA", depress=(active_task == "PAINTER"))
        op_p.task = "PAINTER"
        op_b = mode_row.operator("open_painter.show_task", text="Bake", icon="RENDER_STILL", depress=(active_task == "BAKE"))
        op_b.task = "BAKE"
        op_e = mode_row.operator("open_painter.show_task", text="Export", icon="EXPORT", depress=(active_task == "EXPORT"))
        op_e.task = "EXPORT"
        layout.separator(factor=0.45)

        if active_task == "BAKE":
            from . import bake_view
            ts = active_set(context)
            if ts is not None:
                if hasattr(bpy.ops, "paint") and hasattr(bpy.ops.paint, "atlas_make_highpoly_from_low"):
                    prep_box = layout.box()
                    prep_box.label(text="Low / High Quick Prep", icon="MOD_BEVEL")
                    prep_row = prep_box.row(align=True)
                    prep_row.operator("paint.atlas_make_highpoly_from_low", text="Low -> High", icon="MOD_BEVEL")
                    prep_row.operator("paint.atlas_make_lowpoly_from_high", text="High -> Low", icon="UV_DATA")
                    prep_box.operator("paint.atlas_easy_bake_all", text="1-Click Easy Bake", icon="SHADERFX")
                bake_view.draw_compact(layout, context, ts)
            else:
                layout.label(text="Select a Texture Set to bake.", icon="INFO")
            return

        if active_task == "EXPORT":
            from . import export_view
            export_view.draw_view(layout, context, compact=True)
            if hasattr(bpy.ops, "export_scene") and hasattr(bpy.ops.export_scene, "substance_painter"):
                sp_box = layout.box()
                sp_box.label(text="Substance 3D Painter Round-Trip", icon="UV_SYNC_SELECT")
                sp_row = sp_box.row(align=True)
                sp_row.operator("export_scene.substance_painter", text="Send to SP", icon="EXPORT")
                sp_row.operator("import_scene.substance_painter_live_pull", text="Pull from SP", icon="IMPORT")
                sp_box.operator("import_scene.substance_painter_textures", text=".spp / PBR Import", icon="FILE_IMAGE")
            return

        ordered_sections = [
            ("OPEN_PAINTER_DOCK_SETS", "TEXTURE SET LIST", "MATERIAL", OP_PT_native_sets, False),
            ("OPEN_PAINTER_DOCK_LAYERS", "LAYERS", "RENDERLAYERS", OP_PT_native_layers, False),
            ("OPEN_PAINTER_DOCK_INSPECTOR", "PROPERTIES - INSPECTOR", "PROPERTIES", OP_PT_native_properties, False),
        ]
        for panel_id, label, icon, source, closed in ordered_sections:
            header, body = layout.panel(panel_id, default_closed=closed)
            header.label(text=label, icon=icon)
            if body is not None:
                proxy = type("_PainterLayoutProxy", (), {})()
                proxy.layout = body.box()
                source.draw(proxy, context)
            layout.separator(factor=0.45)

        brush_header, brush_body = layout.panel(
            "OPEN_PAINTER_BRUSH_SETTINGS", default_closed=False
        )
        brush_header.label(text="PROPERTIES - BRUSH", icon="BRUSH_DATA")
        if brush_body is not None:
            from ..painting.brush_bridge import draw as draw_brush

            draw_brush(brush_body, context)
        layout.separator(factor=0.45)

        disp_header, disp_body = layout.panel(
            "OPEN_PAINTER_DISPLAY_SETTINGS", default_closed=True
        )
        disp_header.label(text="DISPLAY & ENVIRONMENT", icon="WORLD")
        if disp_body is not None:
            screen = getattr(context, "screen", None)
            v3d = max(
                (a for a in screen.areas if a.type == "VIEW_3D"),
                key=lambda a: a.width * a.height,
                default=None,
            ) if screen is not None else None
            v3d_space = next((s for s in v3d.spaces if s.type == "VIEW_3D"), None) if v3d is not None else None
            if v3d_space is not None:
                env_box = disp_body.box()
                env_box.label(text="Environment & Shader", icon="LIGHT_SUN")
                shading = v3d_space.shading
                if hasattr(shading, "studio_light"):
                    env_box.prop(shading, "studio_light", text="Env Map")
                if hasattr(shading, "studiolight_rotate_z"):
                    env_box.prop(shading, "studiolight_rotate_z", text="Env Rotation (Shift+RMB)")
                if hasattr(shading, "studiolight_intensity"):
                    env_box.prop(shading, "studiolight_intensity", text="Env Exposure")
                if hasattr(shading, "studiolight_background_alpha"):
                    env_box.prop(shading, "studiolight_background_alpha", text="Env Opacity")
                cam_row = env_box.row(align=True)
                if hasattr(bpy.ops, "paint") and hasattr(bpy.ops.paint, "open_painter_shortcut"):
                    op_p = cam_row.operator("paint.open_painter_shortcut", text="Persp (F5)")
                    op_p.action = "VIEW_PERSP"
                    op_o = cam_row.operator("paint.open_painter_shortcut", text="Ortho (F6)")
                    op_o.action = "VIEW_ORTHO"
                    op_r = cam_row.operator("paint.open_painter_shortcut", text="Render (F10)")
                    op_r.action = "VIEW_RENDERED"
                overlay = getattr(v3d_space, "overlay", None)
                if overlay is not None and hasattr(overlay, "show_wireframes"):
                    env_box.prop(overlay, "show_wireframes", text="Show Mesh Wireframe")
        layout.separator(factor=0.45)

        top10_header, top10_body = layout.panel(
            "OPEN_PAINTER_TOP10_TOOLS", default_closed=False
        )
        top10_header.label(text="TOP 10 PAINTER TOOLS", icon="TOOL_SETTINGS")
        if top10_body is not None:
            m_row = top10_body.row(align=True)
            op = m_row.operator("paint.atlas_quick_mask_add", text="Black Mask", icon="MOD_MASK")
            op.mask_mode = "BLACK"
            op = m_row.operator("paint.atlas_quick_mask_add", text="White", icon="IMAGE_ALPHA")
            op.mask_mode = "WHITE"
            m_row.operator("paint.open_painter_mask_from_color_id", text="Color ID", icon="COLOR")

            s_row = top10_body.row(align=True)
            op = s_row.operator("paint.apply_smart_mask", text="Edge Wear", icon="EDGESEL")
            op.mask_type = "EDGE_WEAR"
            op = s_row.operator("paint.apply_smart_mask", text="Dirt", icon="BRUSH_DATA")
            op.mask_type = "AO_DIRT"
            op = s_row.operator("paint.apply_smart_mask", text="Top Dust", icon="PARTICLES")
            op.mask_type = "DUST"
            op = s_row.operator("paint.apply_smart_mask", text="UV Island", icon="UV_ISLANDSEL")
            op.mask_type = "UV_ISLAND"

            p_row = top10_body.row(align=True)
            p_row.operator("paint.atlas_toggle_triplanar", text="Tri-Planar", icon="MOD_UVPROJECT").mode = "TOGGLE"
            p_row.operator("paint.atlas_add_anchor_point", text="Anchor", icon="ANCHOR_CENTER").target = "MASK"
            p_row.operator("paint.atlas_add_decal_layer", text="Decal", icon="EMPTY_DATA")

            f_row = top10_body.row(align=True)
            op = f_row.operator("paint.atlas_add_filter_effect", text="Slope Blur", icon="FILTER")
            op.filter_kind = "SLOPE_BLUR"
            op.on_mask = True
            op = f_row.operator("paint.atlas_add_filter_effect", text="Levels", icon="RNDCURVE")
            op.filter_kind = "LEVELS"
            op.on_mask = True
            op = f_row.operator("paint.atlas_add_filter_effect", text="HSL", icon="COLORSET_03_VEC")
            op.filter_kind = "HSL"
            op.on_mask = False

            e_row = top10_body.row(align=True)
            e_row.operator("paint.atlas_create_smart_material", text="Save SmartMat", icon="ASSET_MANAGER")
            e_row.operator("paint.atlas_load_smart_material", text="Load", icon="IMPORT")
            op = e_row.operator("paint.atlas_quick_export_preset", text="UE5 Export", icon="EXPORT")
            op.preset = "UNREAL"
        layout.separator(factor=0.45)

        bridge_header, bridge_body = layout.panel(
            "OPEN_PAINTER_ATLAS_BRIDGE", default_closed=True
        )
        bridge_header.label(text="LOW/HIGH BAKE & SP BRIDGE", icon="SHADERFX")
        if bridge_body is not None:
            col_b = bridge_body.column(align=True)
            if hasattr(bpy.ops, "paint") and hasattr(bpy.ops.paint, "atlas_make_highpoly_from_low"):
                row_lh = col_b.row(align=True)
                row_lh.operator("paint.atlas_make_highpoly_from_low", text="Low -> High", icon="MOD_BEVEL")
                row_lh.operator("paint.atlas_make_lowpoly_from_high", text="High -> Low + UV", icon="UV_DATA")
                col_b.operator("paint.atlas_easy_bake_all", text="1-Click Easy Bake", icon="RENDER_STILL")
            if hasattr(bpy.ops, "export_scene") and hasattr(bpy.ops.export_scene, "substance_painter"):
                row_sp = col_b.row(align=True)
                row_sp.operator("export_scene.substance_painter", text="Send to SP", icon="EXPORT")
                row_sp.operator("import_scene.substance_painter_live_pull", text="Pull from SP", icon="IMPORT")
        layout.separator(factor=0.45)

        guide_header, guide_body = layout.panel("OPEN_PAINTER_BEGINNER_GUIDE", default_closed=True)
        guide_header.label(text="초보자 가이드", icon="HELP")
        if guide_body is not None:
            guide_proxy = type("_PainterGuideLayoutProxy", (), {})()
            guide_proxy.layout = guide_body
            OP_PT_native_tutorial.draw(guide_proxy, context)
        return

    _draw_painter_properties(self, context)


def _painter_properties_classes():
    attrs = {
        "__module__": __name__,
        "bl_space_type": "PROPERTIES",
        "bl_region_type": "WINDOW",
        "bl_context": "physics",
        "bl_label": "Painter",
        "bl_order": -1000,
        "bl_idname": "OP_PT_properties_painter_dock",
        "poll": classmethod(_painter_properties_poll),
        "draw": _draw_painter_properties_atlas,
    }
    panel = type("OP_PT_properties_painter_dock", (bpy.types.Panel,), attrs)
    return (panel,)


PROPERTIES_CLASSES = _painter_properties_classes()

CLASSES += IMAGE_CLASSES + (IMAGE_AST_open_painter,) + PROPERTIES_CLASSES

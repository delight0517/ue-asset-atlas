"""The Painter screen's look and its top (contextual) toolbar.

Painter's layout: tools and ASSETS on the left, 3D and 2D views in the middle, texture set
list, layers and properties on the right, a tool option bar above the views. This module
strips Blender's own chrome from the Painter screen, draws that option bar in the tool
headers, switches the view layout (F1-F4, Tab), loads stencil / projection images and
exports the textures. Registered by atlas_painter_layers.
"""

import os
import re

import bpy
from bpy.props import EnumProperty, StringProperty

import atlas_material_studio as ams
import atlas_painter_layers as apl

LOCAL_BRUSH = "Atlas Painter"  # editable copy of an essentials brush, for stencil textures
_HEADERS = ("VIEW3D_HT_tool_header", "IMAGE_HT_tool_header")
_DOCK_PANEL = "PROPERTIES_PT_substance_painter_dock"
_swapped = []
_wrapped = []
_fitted = {}
_shelves = set()  # areas whose brush shelf was closed once (it appears with paint mode)


# ---------------------------------------------------------------- helpers

def views(screen, *kinds):
    """The 3D and 2D views of a screen, left to right."""
    kinds = kinds or ("VIEW_3D", "IMAGE_EDITOR")
    return sorted((a for a in screen.areas if a.type in kinds), key=lambda a: a.x)


def area_override(window, area):
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    override = {"window": window, "screen": window.screen, "area": area}
    if region is not None:
        override["region"] = region
    return bpy.context.temp_override(**override)


def current_tool(context):
    """Which button of the left tool bar is on."""
    scene = context.scene
    if getattr(scene, "atlas_polygon_fill_active", False):
        return "TOOL_FILL"
    brush = context.tool_settings.image_paint.brush
    if brush is None:
        return ""
    if brush.texture is not None and brush.texture_slot.map_mode == "STENCIL":
        return "PROJECTION"
    kind = getattr(brush, "image_brush_type", "DRAW")
    if kind == "DRAW":
        return "TOOL_ERASER" if brush.blend == "ERASE_ALPHA" else "TOOL_PAINT"
    return {"SMEAR": "TOOL_SMEAR", "CLONE": "TOOL_CLONE"}.get(kind, "")


# ---------------------------------------------------------------- the look

def _hide_regions(space):
    for name in ("show_region_header", "show_region_toolbar", "show_region_ui",
                 "show_region_hud"):
        if hasattr(space, name):
            setattr(space, name, False)


def _close_asset_shelf(window, area):
    """The brush shelf has no writable space property, only the region toggle."""
    shelf = next((r for r in area.regions if r.type == "ASSET_SHELF"), None)
    if shelf is None or shelf.height <= 1:
        return
    try:
        with area_override(window, area):
            bpy.ops.screen.region_toggle(region_type="ASSET_SHELF")
    except RuntimeError as exc:
        print("PAINTER_SHELF_ERR:", repr(exc))


def _style_3d(space):
    _hide_regions(space)
    space.show_region_tool_header = True
    space.shading.type = "MATERIAL"
    overlay = space.overlay
    for name in ("show_floor", "show_ortho_grid", "show_axis_x", "show_axis_y", "show_axis_z", "show_cursor",
                 "show_object_origins", "show_extras", "show_relationship_lines",
                 "show_outline_selected", "show_text", "show_stats"):
        if hasattr(overlay, name):
            setattr(overlay, name, False)


def _style_2d(space):
    _hide_regions(space)
    space.show_region_tool_header = True
    if space.image is None or space.image.type not in {"RENDER_RESULT", "COMPOSITING"}:
        space.ui_mode = "PAINT"
    if hasattr(space.uv_editor, "show_texpaint"):
        space.uv_editor.show_texpaint = True


def style(window, frame=False):
    """Hide Blender's chrome; `frame` also centres the model and the UVs."""
    for area in window.screen.areas:
        space = area.spaces.active
        if area.type == "VIEW_3D":
            _style_3d(space)
            _close_asset_shelf(window, area)
        elif area.type == "IMAGE_EDITOR":
            _style_2d(space)
            _close_asset_shelf(window, area)
        elif area.type == "PROPERTIES":
            space.show_region_header = False
        area.tag_redraw()
    _fitted.clear()
    _shelves.clear()
    if frame:
        bpy.app.timers.register(lambda: _frame_model(window), first_interval=0.3)


def _frame_model(window):
    try:
        obj = bpy.context.view_layer.objects.active
        for area in views(window.screen, "VIEW_3D"):
            if obj is not None and obj.type == "MESH":
                with area_override(window, area):
                    bpy.ops.view3d.view_selected()
    except (RuntimeError, ReferenceError) as exc:
        print("PAINTER_FRAME_ERR:", repr(exc))
    return None


def _watch_shelves(window):
    for area in views(window.screen):
        shelf = next((r for r in area.regions if r.type == "ASSET_SHELF"), None)
        if shelf is not None and shelf.height > 1 and area.as_pointer() not in _shelves:
            _shelves.add(area.as_pointer())
            _close_asset_shelf(window, area)


def _fit_flat_views():
    """Fit the 2D view when it first appears, changes size or gets an image of another size."""
    try:
        wm = bpy.context.window_manager
        for window in wm.windows if wm else ():
            if not apl.is_dock(window.screen):
                continue
            _watch_shelves(window)
            for area in views(window.screen, "IMAGE_EDITOR"):
                image = area.spaces.active.image
                key = (area.width, area.height, tuple(image.size) if image else (0, 0))
                if area.width < 50 or _fitted.get(area.as_pointer()) == key:
                    continue
                with area_override(window, area):
                    if bpy.ops.image.view_all.poll():
                        bpy.ops.image.view_all(fit_view=True)
                        _fitted[area.as_pointer()] = key
    except (RuntimeError, ReferenceError, AttributeError) as exc:
        print("PAINTER_FIT_ERR:", repr(exc))
    return 0.6


# ---------------------------------------------------------------- the option bar

def _view_buttons(row):
    for text, mode in (("3D|2D", "SPLIT"), ("3D", "ONLY_3D"), ("2D", "ONLY_2D")):
        row.operator("ams.painter_view", text=text).mode = mode
    row.operator("ams.painter_view", text="", icon="ARROW_LEFTRIGHT").mode = "SWAP"


def _paint_options(layout, context):
    scene = context.scene
    paint = context.tool_settings.image_paint
    brush = paint.brush
    if getattr(scene, "atlas_polygon_fill_active", False):
        row = layout.row(align=True)
        row.ui_units_x = 9
        row.prop(scene, "atlas_polygon_fill_value", text="Color", slider=True)
        layout.prop(scene, "atlas_polygon_fill_mode", text="")
        return
    if brush is None:
        layout.label(text="칠하기를 시작하면 브러시 옵션이 나옵니다")
        return
    unified = paint.unified_paint_settings
    for owner, prop, text in (
            (unified if unified.use_unified_size else brush, "size", "Size"),
            (unified if unified.use_unified_strength else brush, "strength", "Flow"),
            (brush, "hardness", "경도"), (brush, "spacing", "간격")):
        row = layout.row()
        row.ui_units_x = 4.6
        row.prop(owner, prop, text=text, slider=True)


def _tool_options(layout, context):
    paint = context.tool_settings.image_paint
    brush = paint.brush
    row = layout.row(align=True)
    row.label(text="대칭")
    for axis in "xyz":
        row.prop(paint, f"use_symmetry_{axis}", text=axis.upper(), toggle=True)
    if brush is not None:
        layout.prop(brush, "use_smooth_stroke", text="Lazy", toggle=True)
        row = layout.row(align=True)
        row.operator("ams.painter_stencil", text="Stencil", icon="IMAGE_ALPHA").slot = "MASK"
        if brush.mask_texture is not None:
            row.operator("ams.painter_stencil_clear", text="", icon="X").slot = "MASK"


def _display_options(layout, context):
    row = layout.row(align=True)
    _view_buttons(row)
    area = next(iter(views(context.screen, "VIEW_3D")), None)
    if area is not None:
        space = area.spaces.active
        perspective = space.region_3d.view_perspective
        layout.operator("ams.painter_camera", text="Ortho" if perspective == "ORTHO" else "Persp"
                        ).action = "PERSP" if perspective == "ORTHO" else "ORTHO"
        row = layout.row()
        row.ui_units_x = 6
        row.prop(space.shading, "studiolight_rotate_z", text="환경", slider=True)
    layout.operator("ams.painter_export", text="Export", icon="EXPORT")


def draw_bar(self, context):
    layout = self.layout
    screen = context.screen
    flat = context.area.type == "IMAGE_EDITOR"
    split = bool(views(screen, "VIEW_3D")) and bool(views(screen, "IMAGE_EDITOR"))
    if not split or not flat:
        if next((a for a in screen.areas if a.type == "TEXT_EDITOR" and a.spaces.active.text), None) is None:
            layout.operator("ams.assets_panel", text="ASSETS", icon="MATERIAL")
        _paint_options(layout, context)
        yp = ams._active_yp(context)
        if yp is not None:
            shown = apl.viewed_channel(yp)
            name = "Material" if shown < 0 else apl.CHANNEL_LABELS.get(
                yp.channels[shown].name, yp.channels[shown].name)
            layout.menu("AMS_MT_view_channel", text=name)
    if not split:
        _tool_options(layout, context)
        _display_options(layout, context)
    elif flat:  # as in Painter: tool options first, viewport display after them
        _tool_options(layout, context)
        _display_options(layout, context)


def _swap_headers():
    for name in _HEADERS:
        cls = getattr(bpy.types, name, None)
        if cls is None:
            continue
        funcs = cls._dyn_ui_initialize()
        index = next((i for i, f in enumerate(funcs) if f.__module__.startswith("bl_ui")), None)
        if index is None:
            continue

        def draw(self, context, _original=funcs[index]):
            if apl.is_dock(context.screen):
                draw_bar(self, context)
            else:
                _original(self, context)

        _swapped.append((funcs, draw, funcs[index]))
        funcs[index] = draw


def _hide_addon_dock():
    """The separate painter add-on's properties dock would duplicate ours on this screen."""
    cls = getattr(bpy.types, _DOCK_PANEL, None)
    if cls is None or _wrapped:
        return
    original = cls.__dict__.get("poll")
    if original is None:
        return

    def poll(owner, context):
        return not apl.is_dock(context.screen) and original.__get__(None, owner)(context)

    cls.poll = classmethod(poll)
    _wrapped.append((cls, original))


# ---------------------------------------------------------------- view layout

def set_layout(window, mode):
    """F1 3D|2D, F2 3D only, F3 2D only, F4 swap. The side panels stay where they are."""
    screen = window.screen
    found = views(screen)
    if not found:
        return False
    if mode == "SWAP":
        kinds = [a.type for a in found]
        for area, kind in zip(found, reversed(kinds) if len(kinds) > 1 else
                              ["IMAGE_EDITOR" if kinds[0] == "VIEW_3D" else "VIEW_3D"]):
            area.type = kind
    elif mode == "SPLIT":
        if len(found) > 1:
            return True
        found[0].type = "VIEW_3D"
        halves = [a.as_pointer() for a in apl._split(window, found[0], "VERTICAL", 0.5)]

        def right_is_2d():  # which half is on the right is only known on the next tick
            pair = sorted((a for a in screen.areas if a.as_pointer() in halves),
                          key=lambda a: a.x)
            if len(pair) == 2:
                pair[0].type, pair[1].type = "VIEW_3D", "IMAGE_EDITOR"
            return None

        bpy.app.timers.register(right_is_2d, first_interval=0.1)
    else:
        kind = "VIEW_3D" if mode == "ONLY_3D" else "IMAGE_EDITOR"
        if len(found) > 1:
            # The right view borders the left one over its whole height, so it closes into it.
            keep, extra = found[0], found[-1]
            apl._close(window, extra)
            found = [keep]
        found[0].type = kind
    # A closed or split area only settles on the next tick.
    bpy.app.timers.register(lambda: style(window), first_interval=0.3)
    return True


class AMS_OT_painter_view(bpy.types.Operator):
    """F1 3D|2D, F2 3D만, F3 2D만, F4 두 화면 바꾸기"""
    bl_idname = "ams.painter_view"
    bl_label = "Painter 화면 배치"

    mode: StringProperty(default="SPLIT")

    @classmethod
    def poll(cls, context):
        return apl.is_dock(context.screen) and not context.screen.show_fullscreen

    def execute(self, context):
        window, mode = context.window, self.mode

        def change():
            # Outside the event handler: closing an area under it crashes Blender.
            try:
                set_layout(window, mode)
            except (RuntimeError, ReferenceError, StopIteration) as exc:
                print("PAINTER_LAYOUT_ERR:", repr(exc))

        bpy.app.timers.register(change, first_interval=0.05)
        return {"FINISHED"}


class AMS_OT_painter_ui_toggle(bpy.types.Operator):
    """Tab: 패널을 숨기고 뷰만 크게 (다시 Tab 으로 복귀)"""
    bl_idname = "ams.painter_ui_toggle"
    bl_label = "Painter UI 숨기기"

    @classmethod
    def poll(cls, context):
        return apl.is_dock(context.screen)

    def execute(self, context):
        window = context.window
        under = context.area.as_pointer() if context.area else 0

        def toggle():
            # Outside the key event: changing the screen inside it can crash Blender 5.3
            # (area_actionzone_refresh_xy).
            if window.screen.show_fullscreen:
                area = window.screen.areas[0]
                with area_override(window, area):
                    bpy.ops.screen.back_to_previous()
                return None
            found = [a for a in window.screen.areas if a.type in {"VIEW_3D", "IMAGE_EDITOR"}]
            area = next((a for a in found if a.as_pointer() == under), None) or \
                next(iter(views(window.screen)), None)
            if area is not None:
                with area_override(window, area):
                    # Not use_hide_panels: its fading "back" corner is the same crash.
                    bpy.ops.screen.screen_full_area(use_hide_panels=False)
                window.screen[apl.DOCK_TAG] = True  # keep the Painter keys (and Tab) working
            return None

        bpy.app.timers.register(toggle, first_interval=0.05)
        return {"FINISHED"}


# ---------------------------------------------------------------- stencil and projection

def ensure_local_brush(context):
    """Essentials brushes are linked, so they can not hold a texture of this file."""
    paint = context.tool_settings.image_paint
    brush = paint.brush
    if brush is None or brush.library is None:
        return brush
    local = next((b for b in bpy.data.brushes
                  if b.library is None and b.name == LOCAL_BRUSH), None)
    if local is None:
        local = brush.copy()
        local.name = LOCAL_BRUSH
        local.asset_mark()
    screen = context.window.screen
    area = next(iter(views(screen, "VIEW_3D")), None) or next(iter(views(screen)), None)
    with area_override(context.window, area):
        bpy.ops.brush.asset_activate(
            asset_library_type="LOCAL", relative_asset_identifier="Brush/" + local.name)
    return paint.brush


def clear_stencil(context, slot):
    brush = context.tool_settings.image_paint.brush
    if brush is None or brush.library is not None:
        return
    if slot == "MASK":
        brush.mask_texture = None
    elif brush.texture is not None:
        brush.texture = None
        if "atlas_color" in brush:
            brush.color = tuple(brush["atlas_color"])
            del brush["atlas_color"]


def set_stencil(context, slot, image):
    """slot MASK: grayscale stencil (S). slot COLOR: projection tool (3)."""
    brush = ensure_local_brush(context)
    name = f"Atlas {slot.title()} Stencil"
    texture = bpy.data.textures.get(name) or bpy.data.textures.new(name, "IMAGE")
    texture.image = image
    width, height = image.size
    size = 512.0
    dimension = (size / 2, size / 2 * (height / width if width else 1.0))
    area = next(iter(views(context.window.screen)), None)
    region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
    center = (region.width / 2, region.height / 2) if region else (size / 2, size / 2)
    if slot == "MASK":
        brush.mask_texture = texture
        brush.mask_texture_slot.mask_map_mode = "STENCIL"
        brush.mask_stencil_pos, brush.mask_stencil_dimension = center, dimension
    else:
        if "atlas_color" not in brush:
            brush["atlas_color"] = tuple(brush.color)
        brush.color = (1.0, 1.0, 1.0)  # the texture is multiplied by the brush colour
        brush.texture = texture
        brush.texture_slot.map_mode = "STENCIL"
        brush.stencil_pos, brush.stencil_dimension = center, dimension
    return brush


class AMS_OT_painter_stencil(bpy.types.Operator):
    """이미지를 골라 스텐실(S) 또는 투영(3)으로 씁니다. S + 왼쪽/가운데/오른쪽 드래그: 회전/이동/크기"""
    bl_idname = "ams.painter_stencil"
    bl_label = "Painter 스텐실 · 투영"
    bl_options = {"REGISTER", "UNDO"}

    slot: StringProperty(default="MASK")
    filepath: StringProperty(subtype="FILE_PATH")
    filter_image: bpy.props.BoolProperty(default=True, options={"HIDDEN"})
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.mode == "TEXTURE_PAINT" and apl.is_dock(context.screen))

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not os.path.isfile(bpy.path.abspath(self.filepath)):
            self.report({"ERROR"}, "이미지 파일을 골라 주세요")
            return {"CANCELLED"}
        image = bpy.data.images.load(self.filepath, check_existing=True)
        set_stencil(context, self.slot, image)
        self.report({"INFO"}, "S + 왼쪽/가운데/오른쪽 드래그로 회전/이동/크기")
        return {"FINISHED"}


class AMS_OT_painter_stencil_clear(bpy.types.Operator):
    """스텐실 / 투영 이미지 빼기"""
    bl_idname = "ams.painter_stencil_clear"
    bl_label = "Painter 스텐실 빼기"
    bl_options = {"REGISTER", "UNDO"}

    slot: StringProperty(default="MASK")

    def execute(self, context):
        clear_stencil(context, self.slot)
        return {"FINISHED"}


# ---------------------------------------------------------------- export

def _safe(name):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "Texture"


def bake_channels(context, obj, side, folder):
    """One PNG per layer stack channel, baked with Cycles from what the layers show.

    Ucupaint's own channel baker is no longer registered, so each channel is shown alone
    (its preview) and baked as emission; the normal channel is baked from the material.
    """
    scene = context.scene
    material = obj.active_material
    yp = ams._active_yp(context)
    before = (scene.render.engine, yp.preview_mode, yp.preview_mode_type,
              yp.preview_mode_channel_index, yp.active_channel_index)
    nodes, written = {}, []
    spare = bpy.data.images.new("atlas export spare", 4, 4)
    scene.render.engine = "CYCLES"
    samples, device = scene.cycles.samples, scene.cycles.device
    scene.cycles.samples, scene.cycles.device = 1, "CPU"
    try:
        for slot in obj.material_slots:
            other = slot.material
            if other is None or not other.use_nodes or other in nodes:
                continue
            node = other.node_tree.nodes.new("ShaderNodeTexImage")
            node.image = spare
            nodes[other] = (node, other.node_tree.nodes.active)
            node.select = True
            other.node_tree.nodes.active = node
        for index in range(len(yp.channels)):
            channel = ams._active_yp(context).channels[index]
            name = channel.name
            image = bpy.data.images.new("atlas export", side, side, alpha=True)
            if channel.colorspace != "SRGB":
                image.colorspace_settings.name = "Non-Color"
            nodes[material][0].image = image
            yp = ams._active_yp(context)
            if name == "Normal":
                yp.preview_mode = False
            else:
                yp.active_channel_index = index
                yp.preview_mode_channel_index = index
                yp.preview_mode_type = "CHANNEL"
                yp.preview_mode = True
            bpy.ops.object.bake(type="NORMAL" if name == "Normal" else "EMIT",
                                margin=8, use_clear=True)
            path = os.path.join(folder, f"{_safe(material.name)}_{_safe(name)}.png")
            image.save(filepath=path)
            written.append(path)
            nodes[material][0].image = spare
            bpy.data.images.remove(image)
    finally:
        for other, (node, active) in nodes.items():
            other.node_tree.nodes.remove(node)
            other.node_tree.nodes.active = active
        bpy.data.images.remove(spare)
        yp = ams._active_yp(context)
        engine, preview, kind, channel_index, active_index = before
        yp.preview_mode_channel_index = channel_index
        yp.preview_mode_type = kind
        yp.preview_mode = preview
        yp.active_channel_index = active_index
        scene.cycles.samples, scene.cycles.device = samples, device
        scene.render.engine = engine
    return written


class AMS_OT_painter_export(bpy.types.Operator):
    """Ctrl+Shift+E: 모든 채널을 베이크해서 PNG 로 내보냅니다"""
    bl_idname = "ams.painter_export"
    bl_label = "텍스처 내보내기"
    bl_options = {"REGISTER"}

    directory: StringProperty(subtype="DIR_PATH")
    size: EnumProperty(name="해상도", default="1024",
                       items=[(s, s, "") for s in ("512", "1024", "2048", "4096")])
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        yp = ams._active_yp(context)
        return bool(yp and yp.layers and context.active_object
                    and context.active_object.type == "MESH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        folder = bpy.path.abspath(self.directory)
        if not folder:
            self.report({"ERROR"}, "내보낼 폴더를 골라 주세요")
            return {"CANCELLED"}
        os.makedirs(folder, exist_ok=True)
        obj = context.active_object
        mode = obj.mode
        side = int(self.size)
        area = next(iter(views(context.window.screen, "VIEW_3D")), None) \
            or next(iter(views(context.window.screen)), None)
        try:
            with area_override(context.window, area):
                if mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                for other in context.selected_objects:
                    other.select_set(other == obj)
                obj.select_set(True)
                written = bake_channels(bpy.context, obj, side, folder)
        except (RuntimeError, OSError) as exc:
            self.report({"ERROR"}, f"내보내기에 실패했습니다: {exc}")
            return {"CANCELLED"}
        finally:
            if obj.mode != mode:
                with area_override(context.window, area):
                    bpy.ops.object.mode_set(mode=mode)
        ams._show_shading(context)
        self.report({"INFO"}, f"{len(written)}개 텍스처를 저장했습니다: {folder}")
        return {"FINISHED"}


# ---------------------------------------------------------------- registration

@bpy.app.handlers.persistent
def _on_load(_dummy):
    """The painter add-on switches its keys off on load outside its own workspace."""
    def restore():
        wm = bpy.context.window_manager
        for window in wm.windows if wm else ():
            scene = window.scene
            if apl.is_dock(window.screen) and hasattr(scene, "substance_painter_mode"):
                scene.substance_painter_mode = True
        _fitted.clear()
        return None

    if not bpy.app.background:
        bpy.app.timers.register(restore, first_interval=1.2)


CLASSES = (AMS_OT_painter_view, AMS_OT_painter_ui_toggle, AMS_OT_painter_stencil,
           AMS_OT_painter_stencil_clear, AMS_OT_painter_export)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.background:
        _swap_headers()
        _hide_addon_dock()
        bpy.app.timers.register(_fit_flat_views, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_fit_flat_views):
        bpy.app.timers.unregister(_fit_flat_views)
    for funcs, draw, original in _swapped:
        if draw in funcs:
            funcs[funcs.index(draw)] = original
    _swapped.clear()
    for cls, original in _wrapped:
        cls.poll = original
    _wrapped.clear()
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

"""Painter style ASSETS panel: round material previews you drag onto the model or the stack.

Like atlas_painter_layers it lives in a Text Editor area (the one showing the
`PANEL_TEXT` text block) and is drawn with the GPU, because Blender's own UI can
not drag a thumbnail from one editor into a custom layer list. Registered by
atlas_painter_layers; all materials and textures below are generated here.
"""

import time

import bpy
import numpy
from bpy.props import StringProperty

import atlas_material_studio as ams
import atlas_painter_layers as apl

PANEL_TEXT = "Atlas ASSETS"  # text block that marks the assets area
THUMB = 128
TILE_W, TILE_H = 92, 108
BAR_W = 34  # Painter's tool bar, the strip at the far left
# action of ams.painter_tool, glyph, key shown in the hint
TOOL_BAR = (
    ("TOOL_PAINT", "brush", "붓 (1)"), ("TOOL_ERASER", "eraser", "지우개 (2)"),
    ("PROJECTION", "projection", "투영 (3)"), ("TOOL_FILL", "polyfill", "폴리곤 필 (4)"),
    ("TOOL_SMEAR", "smudge", "문지르기 (5)"), ("TOOL_CLONE", "clone", "복제 (6)"),
    ("PICK", "dropper", "색 집기 (P)"),
)
CATEGORIES = (("ALL", "All"), ("LIBRARY", "기본 재질"), ("FILE", "이 파일"))

_state = {"category": "ALL", "scroll": 0, "selected": None, "drag": None}
_textures = {}
_keymaps = []
_handles = []


# ---------------------------------------------------------------- built-in materials

def _noise(size, cells, seed):
    """Tileable value noise in 0..1."""
    grid = numpy.random.default_rng(seed).random((cells, cells))
    t = numpy.arange(size) * cells / size
    i = t.astype(int)
    f = t - i
    f = f * f * (3 - 2 * f)
    j = (i + 1) % cells
    top = grid[i][:, i] * (1 - f) + grid[i][:, j] * f
    bottom = grid[j][:, i] * (1 - f) + grid[j][:, j] * f
    return top * (1 - f[:, None]) + bottom * f[:, None]


def _mix(a, b, factor):
    factor = factor[:, :, None]
    return numpy.array(a) * (1 - factor) + numpy.array(b) * factor


def _wood(size):
    y, x = numpy.mgrid[0:size, 0:size] / size
    rings = numpy.sin((x * 9 + _noise(size, 4, 3) * 2.2 + y * 0.3) * numpy.pi * 2) * 0.5 + 0.5
    grain = _noise(size, 64, 5)
    return _mix((0.30, 0.16, 0.07), (0.60, 0.39, 0.20), numpy.clip(rings * 0.8 + grain * 0.2, 0, 1))


def _carbon(size):
    y, x = numpy.mgrid[0:size, 0:size]
    cell = size // 16
    cx, cy = x // cell, y // cell
    across = ((cx + cy) % 4) < 2
    wave = numpy.where(across, numpy.sin((x % cell) / cell * numpy.pi),
                       numpy.sin((y % cell) / cell * numpy.pi))
    return _mix((0.03, 0.03, 0.035), (0.22, 0.23, 0.25), wave * numpy.where(across, 1.0, 0.55))


def _rust(size):
    broad, fine = _noise(size, 6, 11), _noise(size, 40, 12)
    spots = numpy.clip((broad * 0.7 + fine * 0.3 - 0.45) * 4, 0, 1)
    base = _mix((0.33, 0.31, 0.30), (0.42, 0.40, 0.38), fine)
    rust = _mix((0.30, 0.10, 0.03), (0.66, 0.31, 0.08), _noise(size, 24, 13))
    return base * (1 - spots[:, :, None]) + rust * spots[:, :, None]


def _leather(size):
    grain = numpy.abs(_noise(size, 28, 21) - 0.5) * 2
    return _mix((0.17, 0.08, 0.05), (0.40, 0.20, 0.11),
                numpy.clip(grain * 0.8 + _noise(size, 90, 22) * 0.35, 0, 1))


def _brushed(size):
    streaks = numpy.repeat(_noise(size, size // 4, 31)[:, :1], size, axis=1)
    return _mix((0.55, 0.57, 0.60), (0.80, 0.82, 0.85), streaks * 0.8 + _noise(size, 8, 32) * 0.2)


# key, name, sRGB color or texture function, metallic, roughness
LIBRARY = (
    ("steel", "Brushed Steel", _brushed, 1.0, 0.34),
    ("copper", "Copper", (0.93, 0.62, 0.50), 1.0, 0.26),
    ("gold", "Gold", (0.98, 0.83, 0.45), 1.0, 0.22),
    ("rust", "Rusty Iron", _rust, 0.55, 0.68),
    ("wood", "Walnut Wood", _wood, 0.0, 0.55),
    ("leather", "Leather", _leather, 0.0, 0.58),
    ("carbon", "Carbon Weave", _carbon, 0.2, 0.3),
    ("plastic", "Red Plastic", (0.78, 0.09, 0.07), 0.0, 0.22),
    ("porcelain", "Porcelain", (0.93, 0.92, 0.89), 0.0, 0.1),
    ("clay", "Clay", (0.70, 0.45, 0.31), 0.0, 0.85),
    ("rubber", "Black Rubber", (0.11, 0.11, 0.12), 0.0, 0.82),
)


def preset(key):
    return next(item for item in LIBRARY if item[0] == key)


def preset_pixels(key, size):
    """sRGB (size, size, 3) array of a library material."""
    source = preset(key)[2]
    if callable(source):
        return source(size)
    return numpy.broadcast_to(numpy.array(source), (size, size, 3))


def _linear(color):
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color)


def sphere(color, metallic, roughness, size=THUMB):
    """RGBA preview ball (bottom row first) of an sRGB color map."""
    y, x = (numpy.mgrid[0:size, 0:size] + 0.5) / size * 2 - 1
    radius = numpy.sqrt(x * x + y * y)
    z = numpy.sqrt(numpy.clip(0.94 ** 2 - x * x - y * y, 0, None))
    normal = numpy.stack([x, y, z], axis=-1) / 0.94
    height, width = color.shape[:2]
    u = (numpy.arctan2(normal[..., 0], normal[..., 2] + 1e-6) / numpy.pi + 0.5) % 1
    v = (numpy.arcsin(numpy.clip(normal[..., 1], -1, 1)) / numpy.pi + 0.5) % 1
    base = color[(v * (height - 1)).astype(int), (u * (width - 1)).astype(int)]
    light = numpy.array((-0.45, 0.55, 0.70))
    light = light / numpy.linalg.norm(light)
    lambert = numpy.clip(normal @ light, 0, 1)[..., None]
    half = light + (0, 0, 1)
    half = half / numpy.linalg.norm(half)
    shine = numpy.clip(normal @ half, 0, 1)[..., None] ** (4 + (1 - roughness) ** 2 * 220)
    mirror_y = 2 * normal[..., 2] * normal[..., 1]
    sky = numpy.clip(0.55 + 0.55 * mirror_y + 0.25 * numpy.sin(mirror_y * 7) * (1 - roughness), 0, 1.2)
    diffuse = base * (0.22 + 0.82 * lambert) * (1 - metallic)
    metal = base * (sky[..., None] * 0.75 + 0.25 * lambert + 0.08) * metallic
    specular = (base * metallic + (1 - metallic)) * shine * (1 - roughness * 0.75)
    out = numpy.zeros((size, size, 4), dtype=numpy.float32)
    out[..., :3] = numpy.clip(diffuse + metal + specular, 0, 1)
    out[..., 3] = numpy.clip((0.94 - radius) * size / 2, 0, 1)
    return out


# ---------------------------------------------------------------- thumbnails

def _bsdf_values(material):
    tree = material.node_tree
    node = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if tree else None
    if node is None:
        return tuple(material.diffuse_color[:3]), material.metallic, material.roughness
    return (tuple(node.inputs["Base Color"].default_value[:3]),
            node.inputs["Metallic"].default_value, node.inputs["Roughness"].default_value)


def _preview_pixels(material):
    """Blender's own material ball, or None while it is still being rendered."""
    preview = material.preview_ensure()
    width, height = preview.image_size
    if not width or not height:
        return None
    pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
    preview.image_pixels_float.foreach_get(pixels)
    if not pixels[3::4].any():
        return None
    return pixels.reshape(height, width, 4)


def thumb_pixels(kind, key):
    if kind == "LIB":
        _, _, _, metallic, roughness = preset(key)
        return sphere(preset_pixels(key, 256), metallic, roughness)
    material = bpy.data.materials.get(key)
    if material is None:
        return None
    pixels = _preview_pixels(material)
    if pixels is not None:
        return pixels
    color, metallic, roughness = _bsdf_values(material)
    srgb = numpy.array([apl._srgb(c) for c in color])
    return sphere(numpy.broadcast_to(srgb, (4, 4, 3)), metallic, roughness)


def _texture(kind, key):
    import gpu

    entry = _textures.get((kind, key))
    now = time.monotonic()
    # Material balls change when the material is edited; look again now and then.
    if entry is None or (kind == "MAT" and now - entry[1] > 3.0 and _state["drag"] is None):
        pixels = thumb_pixels(kind, key)
        if pixels is None:
            return None
        height, width = pixels.shape[:2]
        buffer = gpu.types.Buffer("FLOAT", width * height * 4, pixels.ravel())
        entry = (gpu.types.GPUTexture((width, height), format="RGBA16F", data=buffer), now)
        _textures[(kind, key)] = entry
    return entry[0]


def request_previews():
    """Ask Blender to render material balls that do not exist yet."""
    for material in bpy.data.materials:
        if not material.is_grease_pencil and _preview_pixels(material) is None:
            material.asset_generate_preview()


# ---------------------------------------------------------------- layout

def panel_area(screen):
    return next((a for a in screen.areas if a.type == "TEXT_EDITOR" and a.spaces.active.text
                 and a.spaces.active.text.name == PANEL_TEXT), None)


def is_panel(space):
    return bool(space and space.type == "TEXT_EDITOR" and space.text
                and space.text.name == PANEL_TEXT)


def assets():
    """(kind, key, label) of the tiles shown in the current category."""
    shown = []
    if _state["category"] in {"ALL", "LIBRARY"}:
        shown += [("LIB", item[0], item[1]) for item in LIBRARY]
    if _state["category"] in {"ALL", "FILE"}:
        shown += [("MAT", m.name, m.name) for m in bpy.data.materials
                  if not m.is_grease_pencil]
    return shown


def build(context, width, height, scale=1.0):
    s = scale
    Widget = apl.Widget
    items = [Widget(0, 0, width, height, "rect", color=apl.BG)]
    bar = BAR_W * s
    width -= bar  # the tiles are laid out as if the area started right of the tool bar
    top = height - 26 * s
    body = top - 30 * s
    columns = max(1, int(width // (TILE_W * s)))
    tile_w = width / columns
    shown = assets()
    rows = -(-len(shown) // columns)
    visible = max(1, int(body // (TILE_H * s)))
    _state["scroll"] = max(0, min(_state["scroll"], rows - visible))
    for index, (kind, key, label) in enumerate(shown):
        row, column = divmod(index, columns)
        row -= _state["scroll"]
        y = body - (row + 1) * TILE_H * s
        if row < 0 or y + TILE_H * s <= 0:
            continue
        x = column * tile_w
        on = _state["selected"] == (kind, key)
        items.append(Widget(x + 2 * s, y + 2 * s, tile_w - 4 * s, TILE_H * s - 4 * s, "row",
                            ("asset", kind, key), on=on, outline=on, tip=label))
        ball = min(tile_w - 14 * s, 78 * s)
        items.append(Widget(x + (tile_w - ball) / 2, y + 24 * s, ball, ball, "ball",
                            asset=(kind, key)))
        items.append(Widget(x + 4 * s, y + 6 * s, tile_w - 8 * s, 14 * s, "label", text=label))
    # Header and category bar last: scrolled tiles must not cover them.
    items.append(Widget(0, top, width, 26 * s, "rect", color=apl.LINE))
    items.append(Widget(10 * s, top + 5 * s, width - 20 * s, 16 * s, "text", text="ASSETS"))
    items.append(Widget(0, body, width, 30 * s, "rect", color=apl.PANEL))
    part = width / len(CATEGORIES)
    for index, (key, label) in enumerate(CATEGORIES):
        items.append(Widget(index * part, body + 2 * s, part - 1, 26 * s, "tab",
                            ("category", key), text=label, on=_state["category"] == key))
    for widget in items[1:]:
        widget.x += bar
    items.append(Widget(0, 0, bar - s, height, "rect", color=apl.PANEL))
    used = _current_tool(context)
    y = height - 4 * s
    for action, glyph, tip in TOOL_BAR:
        y -= 30 * s
        if used == action:
            items.append(Widget(2 * s, y, bar - 5 * s, 28 * s, "rect", color=apl.BLUE))
        items.append(Widget(3 * s, y + 2 * s, bar - 7 * s, 24 * s, "icon",
                            ("painter_tool", action), glyph=glyph, tip=tip))
    return items


def _current_tool(context):
    import atlas_painter_toolbar as toolbar

    return toolbar.current_tool(context)


def _run_tool(context, action):
    """A click on the tool bar does what the key does, in the 3D or 2D view."""
    import atlas_painter_toolbar as toolbar

    obj = context.active_object
    found = toolbar.views(context.screen, "VIEW_3D") or toolbar.views(context.screen)
    if obj is None or obj.type != "MESH" or not found:
        raise RuntimeError("메시 오브젝트를 먼저 선택해 주세요")
    with toolbar.area_override(context.window, found[0]):
        if obj.mode != "TEXTURE_PAINT":
            bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
        if action == "PICK":
            bpy.ops.ams.painter_pick("INVOKE_DEFAULT")
        else:
            bpy.ops.ams.painter_tool(action=action)


class _Painter(apl.Painter):
    def widget(self, context, w):
        if w.kind == "ball":
            texture = _texture(*w.data["asset"])
            if texture is not None:
                self.image(texture, w.x, w.y, w.w, w.h)
        elif w.kind == "label":
            self.text(w.data["text"], w.x, w.y + 2 * self.s, w.w, size=10, center=True)
        else:
            super().widget(context, w)


def _draw_ghost(context):
    drag = _state["drag"]
    if not drag or not drag["moved"] or context.window.as_pointer() != drag["window"]:
        return
    region = context.region
    x, y = drag["at"][0] - region.x, drag["at"][1] - region.y
    if not (0 <= x < region.width and 0 <= y < region.height):
        return
    import gpu

    painter = _Painter(context.preferences.system.ui_scale)
    size = 56 * painter.s
    texture = _texture(*drag["asset"])
    gpu.state.blend_set("ALPHA")
    if texture is not None:
        painter.image(texture, x - size / 2, y - size / 2, size, size)
    painter.text(drag["label"], x + size / 2, y - 6 * painter.s, 160 * painter.s)
    gpu.state.blend_set("NONE")


def _draw_panel():
    context = bpy.context
    try:
        if is_panel(context.space_data):
            import gpu

            scale = context.preferences.system.ui_scale
            painter = _Painter(scale)
            gpu.state.blend_set("ALPHA")
            for widget in build(context, context.region.width, context.region.height, scale):
                painter.widget(context, widget)
            gpu.state.blend_set("NONE")
        _draw_ghost(context)
    except (RuntimeError, ReferenceError, AttributeError, IndexError, StopIteration) as exc:
        print("PAINTER_ASSETS_DRAW_ERR:", repr(exc))


def _draw_view_ghost():
    try:
        _draw_ghost(bpy.context)
    except (RuntimeError, ReferenceError, AttributeError) as exc:
        print("PAINTER_ASSETS_DRAW_ERR:", repr(exc))


def redraw(window):
    for area in window.screen.areas:
        area.tag_redraw()


# ---------------------------------------------------------------- applying an asset

def _set_value(layer, yp, metallic, roughness):
    for index, root in enumerate(yp.channels):
        value = {"Metallic": metallic, "Roughness": roughness}.get(root.name)
        if value is not None:
            channel = layer.channels[index]
            channel.enable = True
            channel.override = True
            channel.override_value = value


def _add_library_layer(context, key):
    _, label, source, metallic, roughness = preset(key)
    yp = ams._active_yp(context)
    uv = ams.ensure_uv(context, context.active_object)
    name = apl._numbered(yp, label)
    if yp.layers:
        yp.active_layer_index = 0
    if callable(source):
        bpy.ops.wm.y_new_layer(type="IMAGE", name=name, uv_map=uv, add_mask=False)
    else:
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=name, solid_color=_linear(source), uv_map=uv, add_mask=False)
    yp = ams._active_yp(context)
    layer = yp.layers[apl._index(yp, name)]
    if callable(source):
        image = ams._uc("common").get_layer_source(layer).image
        width, height = image.size
        pixels = numpy.ones((height, width, 4), dtype=numpy.float32)
        pixels[..., :3] = source(width)[:height]
        image.pixels.foreach_set(pixels.ravel())
        image.pack()
        ams._clear_thumbs()
    _set_value(layer, yp, metallic, roughness)
    return [name]


def _add_material_layers(context, key):
    source = bpy.data.materials.get(key)
    if source is None:
        raise RuntimeError("머티리얼이 없습니다: " + key)
    if source == context.active_object.active_material:
        raise RuntimeError("이미 이 오브젝트의 머티리얼입니다")
    added = ams._stack_onto(context, source, mask=False)
    if ams.yp_node_of(source) is None and not ams._has_images(source):
        yp = ams._active_yp(context)
        _, metallic, roughness = _bsdf_values(source)
        _set_value(yp.layers[apl._index(yp, added[0])], yp, metallic, roughness)
    return added


def apply_asset(context, kind, key, obj, place=None):
    """Put the asset on `obj` as new layer(s); `place` is a (dest, parent) stack position."""
    current = context.active_object
    if current is not None and current != obj and current.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    ams._activate(context, obj)
    painting = obj.mode == "TEXTURE_PAINT"
    apl.ensure_stack(context)
    yp = ams._active_yp(context)
    anchor = parent = None
    if place is not None:
        dest, parent_index = place
        anchor = yp.layers[dest].name if dest < len(yp.layers) else ""
        parent = yp.layers[parent_index].name if parent_index >= 0 else None
    added = _add_library_layer(context, key) if kind == "LIB" \
        else _add_material_layers(context, key)
    if anchor is not None:
        for name in added:
            yp = ams._active_yp(context)
            apl.move_layer(context, apl._index(yp, name),
                           apl._index(yp, anchor) if anchor else len(yp.layers),
                           apl._index(yp, parent) if parent else -1)
    yp = ams._active_yp(context)
    apl.select_layer(context, apl._index(yp, added[0]))
    context.tool_settings.image_paint.canvas = None
    if painting and obj.mode != "TEXTURE_PAINT":
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    ams._show_shading(context)
    apl.redraw_docks()
    return added


# ---------------------------------------------------------------- drop targets

def area_at(window, x, y):
    for area in window.screen.areas:
        if area.x <= x < area.x + area.width and area.y <= y < area.y + area.height:
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is not None and region.x <= x < region.x + region.width \
                    and region.y <= y < region.y + region.height:
                return area, region
    return None, None


def stack_place(context, region, y):
    """(dest, parent, line) of a drop on the layer list: between rows, top or bottom."""
    target = apl.drop_target(context, y - region.y)
    if target is not None:
        return target[0], target[1], target[2:]
    yp = ams._active_yp(context)
    rows = apl._state.get("rows", ())
    if yp is None or not rows or apl._state["tab"] != "LAYERS":
        return None
    s = context.preferences.system.ui_scale
    if y - region.y >= rows[0][1] + rows[0][2]:
        return 0, -1, (rows[0][1] + rows[0][2], 30 * s)
    return len(yp.layers), -1, (rows[-1][1], 30 * s)


def object_at(context, area, region, x, y):
    from bpy_extras import view3d_utils

    view = area.spaces.active.region_3d
    at = (x - region.x, y - region.y)
    origin = view3d_utils.region_2d_to_origin_3d(region, view, at)
    direction = view3d_utils.region_2d_to_vector_3d(region, view, at)
    hit, _, _, _, obj, _ = context.scene.ray_cast(
        context.evaluated_depsgraph_get(), origin, direction)
    return obj.original if hit and obj.type == "MESH" else None


def drop(context, window, kind, key, x, y):
    """Release the dragged asset at window position (x, y). Returns the added layer names."""
    area, region = area_at(window, x, y)
    active = context.active_object
    obj = active if active is not None and active.type == "MESH" else None
    place = None
    if area is None or is_panel(area.spaces.active):
        return []
    if area.type == "VIEW_3D":
        obj = object_at(context, area, region, x, y)
        if obj is None:
            raise RuntimeError("모델 위에 놓아 주세요")
    elif area.type == "TEXT_EDITOR" and apl.is_dock(window.screen):
        if obj is not None and ams.yp_node_of(obj.active_material) is not None:
            found = stack_place(context, region, y)
            place = found[:2] if found else None
    elif area.type != "IMAGE_EDITOR":
        raise RuntimeError("레이어 목록이나 모델 위에 놓아 주세요")
    if obj is None:
        raise RuntimeError("메시 오브젝트를 먼저 선택해 주세요")
    return apply_asset(context, kind, key, obj, place)


# ---------------------------------------------------------------- operators

class AMS_OT_assets_event(bpy.types.Operator):
    """재질을 레이어 목록이나 모델 위로 끌어다 놓으면 새 레이어가 됩니다"""
    bl_idname = "ams.assets_event"
    bl_label = "에셋 적용"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        region = context.region
        return bool(context.area and is_panel(context.space_data)
                    and region and region.type == "WINDOW")

    def invoke(self, context, event):
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            _state["scroll"] += -1 if event.type == "WHEELUPMOUSE" else 1
            context.area.tag_redraw()
            return {"CANCELLED"}
        scale = context.preferences.system.ui_scale
        items = build(context, context.region.width, context.region.height, scale)
        widget = apl.hit(items, event.mouse_region_x, event.mouse_region_y)
        if widget is None:
            return {"CANCELLED"}
        if widget.action[0] == "painter_tool":
            try:
                _run_tool(context, widget.action[1])
            except RuntimeError as exc:
                self.report({"WARNING"}, str(exc))
            redraw(context.window)
            return {"CANCELLED"}
        if widget.action[0] == "category":
            _state["category"], _state["scroll"] = widget.action[1], 0
            request_previews()
            context.area.tag_redraw()
            return {"CANCELLED"}
        _, kind, key = widget.action
        _state["selected"] = (kind, key)
        context.area.tag_redraw()
        if event.value == "DOUBLE_CLICK":
            obj = context.active_object
            if obj is None or obj.type != "MESH":
                return {"CANCELLED"}
            return self._finish(context, lambda: apply_asset(context, kind, key, obj))
        _state["drag"] = {
            "asset": (kind, key), "label": widget.data["tip"], "moved": False,
            "start": (event.mouse_x, event.mouse_y), "at": (event.mouse_x, event.mouse_y),
            "window": context.window.as_pointer()}
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _finish(self, context, action):
        try:
            added = action()
        except RuntimeError as exc:
            self.report({"WARNING"}, str(exc))
            return {"FINISHED"}  # the material may already have been converted: keep it undoable
        if not added:
            return {"CANCELLED"}
        self.report({"INFO"}, f"'{added[0]}' 레이어를 추가했습니다")
        return {"FINISHED"}

    def _end(self, context):
        _state["drag"] = None
        apl._state["drop"] = None
        context.window.cursor_modal_restore()
        redraw(context.window)

    def modal(self, context, event):
        drag = _state["drag"]
        if drag is None:
            return {"CANCELLED"}
        window = context.window
        if event.type == "MOUSEMOVE":
            drag["at"] = (event.mouse_x, event.mouse_y)
            if not drag["moved"] and max(abs(a - b) for a, b in zip(drag["at"], drag["start"])) > 8:
                drag["moved"] = True
                window.cursor_modal_set("HAND_CLOSED")
            if drag["moved"]:
                area, region = area_at(window, *drag["at"])
                found = None
                if area is not None and area.type == "TEXT_EDITOR" \
                        and not is_panel(area.spaces.active):
                    found = stack_place(context, region, event.mouse_y)
                apl._state["drop"] = found[2] if found else None
                redraw(window)
        elif event.type == "LEFTMOUSE" and event.value == "RELEASE":
            moved, (kind, key) = drag["moved"], drag["asset"]
            apl._state["drop"] = None
            if not moved:
                self._end(context)
                return {"CANCELLED"}
            result = self._finish(context, lambda: drop(
                context, window, kind, key, event.mouse_x, event.mouse_y))
            self._end(context)
            return result
        elif event.type in {"ESC", "RIGHTMOUSE"}:
            self._end(context)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


class AMS_OT_apply_asset(bpy.types.Operator):
    """ASSETS 재질을 활성 오브젝트에 새 레이어로 추가"""
    bl_idname = "ams.apply_asset"
    bl_label = "에셋을 레이어로 추가"
    bl_options = {"REGISTER", "UNDO"}

    kind: StringProperty(default="LIB")
    key: StringProperty()

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == "MESH")

    def execute(self, context):
        try:
            apply_asset(context, self.kind, self.key, context.active_object)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def add_panel(window, state):
    """Put the assets area left of the 3D view. Call once per UI tick until it returns True."""
    screen = window.screen
    scale = bpy.context.preferences.system.ui_scale
    if panel_area(screen) is not None:
        return True
    if "assets" in state:
        pointers = state.pop("assets")
        host = min((a for a in screen.areas if a.as_pointer() in pointers), key=lambda a: a.x)
        host.type = "TEXT_EDITOR"
        space = host.spaces.active
        space.text = bpy.data.texts.get(PANEL_TEXT) or bpy.data.texts.new(PANEL_TEXT)
        for name in ("show_region_header", "show_region_footer", "show_region_ui"):
            if hasattr(space, name):
                setattr(space, name, False)
        request_previews()
        host.tag_redraw()
        return True
    views = [a for a in screen.areas if a.type == "VIEW_3D"]
    if not views:
        return True
    left = min(views, key=lambda a: (a.x, -a.width * a.height))
    factor = min(0.35, max(0.12, (2 * TILE_W * 1.05 + BAR_W) * scale / left.width))
    state["assets"] = {a.as_pointer() for a in apl._split(window, left, "VERTICAL", factor)}
    return False


class AMS_OT_assets_panel(bpy.types.Operator):
    """왼쪽에 원형 재질 미리보기 패널 열기"""
    bl_idname = "ams.assets_panel"
    bl_label = "ASSETS 패널 열기"

    def execute(self, context):
        window = context.window
        if window is None:
            return {"CANCELLED"}
        state = {"tries": 0}

        def step():
            state["tries"] += 1
            return None if add_panel(window, state) or state["tries"] > 10 else 0.3

        bpy.app.timers.register(step, first_interval=0.1)
        return {"FINISHED"}


CLASSES = (AMS_OT_assets_event, AMS_OT_apply_asset, AMS_OT_assets_panel)


@bpy.app.handlers.persistent
def _on_load(_dummy):
    _textures.clear()
    _state.update(scroll=0, selected=None, drag=None)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.background:
        _handles.append((bpy.types.SpaceTextEditor, bpy.types.SpaceTextEditor.draw_handler_add(
            _draw_panel, (), "WINDOW", "POST_PIXEL")))
        _handles.append((bpy.types.SpaceView3D, bpy.types.SpaceView3D.draw_handler_add(
            _draw_view_ghost, (), "WINDOW", "POST_PIXEL")))
    config = bpy.context.window_manager.keyconfigs.addon
    if config is not None:
        keymap = config.keymaps.new(name="Text Generic", space_type="TEXT_EDITOR")
        for kind, value in apl.EVENTS:
            if kind != "RIGHTMOUSE":
                item = keymap.keymap_items.new("ams.assets_event", kind, value, any=True)
                _keymaps.append((keymap, item))


def unregister():
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    for space, handle in _handles:
        space.draw_handler_remove(handle, "WINDOW")
    _handles.clear()
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    _textures.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

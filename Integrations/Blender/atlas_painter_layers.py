"""Substance Painter style layer stack for Atlas Material Studio.

Blender's UI toolkit cannot draw large clickable thumbnails, an orange target
bar or a two line blend/opacity column, so the stack is drawn with GPU calls in
a dedicated (empty) Text Editor area of a marked screen. `build()` returns the
widgets for a region size; drawing and clicking both use that one list.
"""

import importlib
import sys

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty

import atlas_material_studio as ams

bl_info = {
    "name": "Atlas Painter Layers",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "Painter workspace (turned on by Atlas Material Studio)",
    "description": "Substance Painter style layer stack. Enabled automatically by Atlas Material Studio",
    "category": "Material",
}

DOCK_TAG = "ams_dock"  # custom property on a screen that hosts the layer stack
TABS = (("LAYERS", "LAYERS"), ("SETTINGS", "TEXTURE SET SETTINGS"))
SET_ROWS = 4  # material slots shown in TEXTURE SET LIST above the tabs
TOOLS = (
    ("EFFECT", "wand", "효과 추가"), ("MASK", "mask", "마스크 추가"), ("PAINT", "brush", "페인트 레이어"),
    ("FILL", "bucket", "필 레이어"), ("SMART", "smart", "스마트 머티리얼"), ("FOLDER", "folder", "폴더"),
    ("DELETE", "trash", "삭제"),
)
CHANNEL_LABELS = {
    "Color": "Base color", "Metallic": "Metallic", "Roughness": "Roughness", "Height": "Height",
    "Normal": "Normal", "Ambient Occlusion": "Ambient occlusion", "Alpha": "Opacity",
    "Emission": "Emissive",
}
CHANNEL_SHORT = {
    "Color": "color", "Metallic": "metal", "Roughness": "rough", "Height": "height",
    "Normal": "nrm", "Ambient Occlusion": "ao", "Alpha": "op", "Emission": "emiss",
}
BLEND_SHORT = {
    "MIX": "Norm", "ADD": "Add", "SUBTRACT": "Sub", "MULTIPLY": "Mul", "SCREEN": "Scrn",
    "OVERLAY": "Ovrl", "DIFFERENCE": "Diff", "DIVIDE": "Div", "DARKEN": "Dark", "LIGHTEN": "Lite",
    "HUE": "Hue", "SATURATION": "Sat", "VALUE": "Val", "COLOR": "Col", "SOFT_LIGHT": "SfLt",
    "LINEAR_LIGHT": "LnLt", "DODGE": "Ddge", "BURN": "Burn", "EXCLUSION": "Excl",
    "COMPARE": "Cmp", "OVERLAY_ONLY": "Ovrl",
}

BG, PANEL, LINE = (0.165, 0.165, 0.165, 1), (0.21, 0.21, 0.21, 1), (0.11, 0.11, 0.11, 1)
ROW, ROW_ON = (0.19, 0.19, 0.19, 1), (0.25, 0.25, 0.26, 1)
TEXT, DIM, FAINT = (0.86, 0.86, 0.86, 1), (0.55, 0.55, 0.55, 1), (0.36, 0.36, 0.36, 1)
BLUE, ORANGE = (0.18, 0.47, 0.84, 1), (0.91, 0.52, 0.13, 1)

_state = {"tab": "LAYERS", "scroll": 0, "drop": None}
_textures = {}
_keymaps = []
_handle = None
_registered = False


# ---------------------------------------------------------------- model

def is_dock(screen):
    return bool(screen is not None and screen.get(DOCK_TAG))


def redraw_docks():
    wm = bpy.context.window_manager
    for window in wm.windows if wm else ():
        if is_dock(window.screen):
            for area in window.screen.areas:
                if area.type in {"TEXT_EDITOR", "PROPERTIES", "VIEW_3D", "IMAGE_EDITOR"}:
                    area.tag_redraw()


def yp_of(context):
    return ams._active_yp(context)


def active_channel(yp):
    index = yp.active_channel_index
    return index if 0 <= index < len(yp.channels) else 0


def blend_prop(yp, channel_index):
    kind = getattr(yp.channels[channel_index], "special_type", "NONE")
    return {"NORMAL": "normal_blend_type", "HEIGHT": "height_blend_type"}.get(kind, "blend_type")


def depth_of(yp, layer):
    depth = 0
    while layer.parent_idx != -1 and depth < len(yp.layers):
        layer = yp.layers[layer.parent_idx]
        depth += 1
    return depth


def shown_rows(yp):
    """Layer indices that are not inside a collapsed folder, top first."""
    hidden, rows = set(), []
    for index, layer in enumerate(yp.layers):
        parent = layer.parent_idx
        if parent != -1 and (parent in hidden or not yp.layers[parent].expand_subitems):
            hidden.add(index)
            continue
        rows.append(index)
    return rows


def block_end(yp, index):
    """Index of the last row belonging to the layer (itself, or a folder's last child)."""
    last, members = index, {index}
    for i in range(index + 1, len(yp.layers)):
        if yp.layers[i].parent_idx not in members:
            break
        members.add(i)
        last = i
    return last


def active_mask_index(layer):
    return next((i for i, mask in enumerate(layer.masks) if mask.active_edit), -1)


def _short(name):
    return CHANNEL_SHORT.get(name, name[:5].lower())


# ---------------------------------------------------------------- layout

class Widget:
    __slots__ = ("x", "y", "w", "h", "kind", "action", "data")

    def __init__(self, x, y, w, h, kind, action=None, **data):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.kind, self.action, self.data = kind, action, data

    def contains(self, x, y):
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h


def build(context, width, height, scale=1.0):
    """Widgets for a region of this size, back to front, y measured from the bottom."""
    s = scale
    items = [Widget(0, 0, width, height, "rect", color=BG)]
    # Painter's right column: TEXTURE SET LIST on top, then the tabs and the layers.
    top = _build_sets(items, context, width, height, s) - 28 * s
    items.append(Widget(0, top, width, 26 * s, "rect", color=LINE))
    x = 0
    for index, (key, label) in enumerate(TABS):
        tab_width = min(width - x, (62 if index == 0 else width / s - 62) * s)
        on = _state["tab"] == key
        items.append(Widget(x, top, tab_width - 1, 26 * s, "tab", ("tab", key), text=label, on=on))
        x += tab_width
    body_top = top
    yp = yp_of(context)
    if yp is None:
        obj = context.active_object
        slots = obj.material_slots if obj and obj.type == "MESH" else ()
        if len(slots) > 1:
            items.append(Widget(8 * s, body_top - 30 * s, width - 16 * s, 20 * s, "text",
                                text="재질 슬롯은 면별 배정이라 서로 겹치지 않습니다"))
            items.append(Widget(8 * s, body_top - 56 * s, width - 16 * s, 20 * s, "text",
                                text="슬롯을 한 레이어 스택으로 바꿀 수 있어요", color=DIM))
            items.append(Widget(8 * s, body_top - 88 * s, width - 16 * s, 28 * s, "button",
                                ("tool", "CONVERT"), text="슬롯을 겹치는 레이어로 변환"))
        else:
            items.append(Widget(8 * s, body_top - 30 * s, width - 16 * s, 20 * s, "text",
                                text="활성 Ucupaint 레이어가 없습니다"))
            items.append(Widget(8 * s, body_top - 62 * s, width - 16 * s, 26 * s, "button",
                                ("tool", "FILL"), text="+ 필 레이어로 시작"))
    elif _state["tab"] == "SETTINGS":
        _build_settings(items, yp, width, body_top, s)
    else:
        if _side_by_side(context.active_object):
            # Only this slot has layers; the other slots still sit beside it.
            body_top -= 30 * s
            items.append(Widget(4 * s, body_top + 2 * s, width - 8 * s, 26 * s, "button",
                                ("tool", "CONVERT"), text="다른 슬롯까지 레이어로 합치기"))
        _build_layers(items, context, yp, width, body_top, s)
    return items


def _side_by_side(obj):
    """True when faces of the mesh show two or more different materials."""
    if obj is None or obj.type != "MESH" or can_restore(obj):
        return False
    return len({slot.material for slot in obj.material_slots if slot.material}) > 1


def _build_sets(items, context, width, top, s):
    """TEXTURE SET LIST: one row per material slot. Returns where the next panel starts."""
    obj = context.active_object
    slots = obj.material_slots if obj and obj.type == "MESH" else []
    y = top - 24 * s
    items.append(Widget(0, y, width, 24 * s, "rect", color=LINE))
    items.append(Widget(8 * s, y + 4 * s, width - 16 * s, 16 * s, "text",
                        text="TEXTURE SET LIST"))
    first = max(0, obj.active_material_index - SET_ROWS + 1) if slots else 0
    for index, slot in list(enumerate(slots))[first:first + SET_ROWS]:
        y -= 24 * s
        on = index == obj.active_material_index
        items.append(Widget(4 * s, y + s, width - 8 * s, 22 * s, "row", ("set", index), on=on))
        items.append(Widget(12 * s, y + 4 * s, width - 24 * s, 16 * s, "text",
                            text=slot.material.name if slot.material else "(빈 슬롯)"))
    if can_restore(obj):
        y -= 36 * s
        items.append(Widget(8 * s, y, width - 16 * s, 28 * s, "button",
                            ("tool", "RESTORE"), text="원래 슬롯으로 되돌리기"))
    return y


def _build_settings(items, yp, width, top, s):
    y = top - 24 * s
    items.append(Widget(8 * s, y, width - 16 * s, 18 * s, "text", text="CHANNELS", color=DIM))
    for index, channel in enumerate(yp.channels):
        y -= 28 * s
        on = index == active_channel(yp)
        items.append(Widget(4 * s, y, width - 8 * s, 26 * s, "row", ("channel", index), on=on))
        items.append(Widget(12 * s, y + 6 * s, width * 0.6, 16 * s, "text",
                            text=CHANNEL_LABELS.get(channel.name, channel.name)))
        items.append(Widget(width * 0.68, y + 6 * s, width * 0.3, 16 * s, "text",
                            text="sRGB" if channel.colorspace == "SRGB" else "Linear", color=DIM))


def _build_layers(items, context, yp, width, top, s):
    bar = top - 34 * s
    items.append(Widget(0, bar, width, 34 * s, "rect", color=PANEL))
    channel = active_channel(yp)
    name = yp.channels[channel].name
    icons = min(26 * s, (width - 100 * s) / len(TOOLS))
    items.append(Widget(6 * s, bar + 6 * s, width - icons * len(TOOLS) - 14 * s, 22 * s, "drop",
                        ("channel_menu",), text=CHANNEL_LABELS.get(name, name)))
    x = width - icons * len(TOOLS) - 4 * s
    for key, glyph, tip in TOOLS:
        items.append(Widget(x, bar + 6 * s, icons, 22 * s, "icon", ("tool", key), glyph=glyph, tip=tip))
        x += icons

    obj = context.active_object
    mode_paint = obj is not None and obj.mode == "TEXTURE_PAINT"
    picked = set(ams.picked_indices(yp))
    rows = shown_rows(yp)
    row_h, sub_h = 46 * s, 24 * s
    _state["scroll"] = max(0, min(_state["scroll"], max(0, len(rows) - 1)))
    y = bar
    drawn = []
    for index in rows[_state["scroll"]:]:
        layer = yp.layers[index]
        y -= row_h
        if y + row_h <= 0:
            break
        active = index == yp.active_layer_index
        items.append(Widget(2 * s, y + s, width - 4 * s, row_h - 2 * s, "row", ("row", index),
                            on=active or index in picked, outline=active))
        drawn.append((index, y, row_h))
        dim = not layer.enable
        items.append(Widget(6 * s, y + 13 * s, 22 * s, 20 * s, "icon", ("eye", index),
                            glyph="eye" if layer.enable else "eye_off"))
        x = 32 * s + depth_of(yp, layer) * 14 * s
        if layer.type == "GROUP":
            items.append(Widget(x - 2 * s, y + 16 * s, 12 * s, 14 * s, "icon", ("expand", index),
                                glyph="open" if layer.expand_subitems else "closed"))
            x += 11 * s
        mask_index = active_mask_index(layer)
        items.append(Widget(x, y + 10 * s, 30 * s, 30 * s, "thumb", ("thumb", index, -1),
                            layer=index, mask=-1))
        on_content = active and mask_index < 0
        items.append(Widget(x, y + 4 * s, 30 * s, 4 * s, "rect", color=ORANGE if on_content else FAINT))
        x += 34 * s
        if layer.masks:
            shown = mask_index if active and mask_index >= 0 else 0
            mask = layer.masks[shown]
            items.append(Widget(x, y + 10 * s, 30 * s, 30 * s, "thumb", ("thumb", index, shown),
                                layer=index, mask=shown, off=not mask.enable,
                                more=len(layer.masks) - 1))
            items.append(Widget(x, y + 4 * s, 30 * s, 4 * s, "rect",
                                color=ORANGE if active and mask_index == shown else FAINT))
            x += 34 * s
        right = width - 52 * s
        square = right - 24 * s
        items.append(Widget(x + 4 * s, y + 16 * s, max(10, square - x - 8 * s), 16 * s, "text",
                            ("name", index), text=layer.name, color=DIM if dim else TEXT))
        items.append(Widget(square, y + 16 * s, 18 * s, 18 * s, "dashed"))
        if channel < len(layer.channels):
            data = layer.channels[channel]
            if data.enable:
                blend = BLEND_SHORT.get(getattr(data, blend_prop(yp, channel)), "…")
                # What is really seen: channel opacity times the whole layer's opacity.
                opacity = str(round(ams.get_value(data, "intensity_value")
                                    * ams.get_value(layer, "intensity_value") * 100))
            else:
                blend, opacity = "—", "—"
            items.append(Widget(right, y + 24 * s, 50 * s, 18 * s, "drop", ("blend", index),
                                text=blend, flat=True))
            items.append(Widget(right, y + 5 * s, 50 * s, 18 * s, "drop", ("opacity", index),
                                text=opacity, flat=True))
        # The mask stack of the selected layer, like Painter's effect list under a mask.
        if active and mask_index >= 0 and len(layer.masks) > 1:
            for m, mask in enumerate(layer.masks):
                y -= sub_h
                items.append(Widget(40 * s, y + s, width - 42 * s, sub_h - 2 * s, "row",
                                    ("thumb", index, m), on=m == mask_index))
                items.append(Widget(44 * s, y + 3 * s, 20 * s, 18 * s, "icon", ("mask_eye", index, m),
                                    glyph="eye" if mask.enable else "eye_off"))
                items.append(Widget(70 * s, y + 5 * s, width - 102 * s, 16 * s, "text", text=mask.name))
                items.append(Widget(width - 28 * s, y + 3 * s, 20 * s, 18 * s, "icon",
                                    ("mask_remove", index, m), glyph="close"))
    _state["rows"] = drawn
    if _state["drop"] is not None:
        line_y, inset = _state["drop"]
        items.append(Widget(inset, line_y - s, width - inset - 4 * s, 2 * s, "rect", color=BLUE))
    hint = "Ctrl/Shift 여러 개 · 우클릭 메뉴" if mode_paint else "썸네일 클릭 = 칠하기"
    hint = _state.get("tip") or hint
    if y > 24 * s:
        items.append(Widget(8 * s, 6 * s, width - 16 * s, 14 * s, "text", text=hint, color=FAINT))


def hit(items, x, y):
    for widget in reversed(items):
        if widget.action is not None and widget.contains(x, y):
            return widget
    return None


# ---------------------------------------------------------------- thumbnails

def _srgb(value):
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def _drop_thumb(image=None):
    if image is None:
        _textures.clear()
    else:
        _textures.pop(image.name_full, None)
    redraw_docks()


def thumb_rgba(image):
    """64x64 display-space RGBA of an image, transparency shown as a checker."""
    import numpy

    size = ams.THUMB
    width, height = image.size
    pixels = numpy.empty(len(image.pixels), dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, image.channels)
    rows = numpy.arange(size) * height // size
    cols = numpy.arange(size) * width // size
    small = pixels[rows][:, cols]
    color = small[:, :, :3].copy()
    if image.is_float:
        color = numpy.where(color <= 0.0031308, color * 12.92,
                            1.055 * numpy.clip(color, 0, None) ** (1 / 2.4) - 0.055)
    out = numpy.ones((size, size, 4), dtype=numpy.float32)
    if image.channels == 4:
        ys, xs = numpy.mgrid[0:size, 0:size]
        checker = numpy.where(((ys // 8) + (xs // 8)) % 2, 0.72, 0.92)[:, :, None]
        alpha = small[:, :, 3:4]
        color = color * alpha + checker * (1 - alpha)
    out[:, :, :3] = color
    return out.ravel()


def _texture(image):
    import gpu

    if image is None or not image.size[0] or image.channels < 3:
        return None
    texture = _textures.get(image.name_full)
    if texture is None:
        data = gpu.types.Buffer("FLOAT", ams.THUMB * ams.THUMB * 4, thumb_rgba(image).tolist())
        texture = gpu.types.GPUTexture((ams.THUMB, ams.THUMB), format="RGBA8", data=data)
        _textures[image.name_full] = texture
    return texture


def thumb_source(yp, layer_index, mask_index):
    """What a thumbnail shows: ("image", image), ("color", rgb) or ("glyph", name)."""
    common = ams._uc("common")
    layer = yp.layers[layer_index]
    if mask_index >= 0:
        mask = layer.masks[mask_index]
        if mask.type == "IMAGE":
            source = common.get_mask_source(mask)
            if source and source.image:
                return "image", source.image
        return "glyph", "wand"
    if layer.type == "IMAGE":
        source = common.get_layer_source(layer)
        return ("image", source.image) if source and source.image else ("glyph", "brush")
    if layer.type == "COLOR":
        source = common.get_layer_source(layer)
        if source is not None:
            return "color", tuple(_srgb(v) for v in source.outputs[0].default_value[:3])
    return "glyph", "folder" if layer.type == "GROUP" else "wand"


# ---------------------------------------------------------------- drawing

# Icon strokes in a unit square.
GLYPHS = {
    "wand": [[(0.15, 0.15), (0.65, 0.65)], [(0.75, 0.62), (0.75, 0.92)], [(0.6, 0.77), (0.9, 0.77)],
             [(0.22, 0.62), (0.34, 0.74)], [(0.62, 0.22), (0.74, 0.34)]],
    "brush": [[(0.12, 0.12), (0.34, 0.2), (0.88, 0.74), (0.74, 0.88), (0.2, 0.34), (0.12, 0.12)],
              [(0.2, 0.34), (0.34, 0.2)]],
    "bucket": [[(0.18, 0.55), (0.48, 0.86), (0.78, 0.55), (0.48, 0.25), (0.18, 0.55), (0.78, 0.55)],
               [(0.82, 0.42), (0.9, 0.22), (0.76, 0.22), (0.82, 0.42)], [(0.1, 0.1), (0.9, 0.1)]],
    "smart": [[(0.5, 0.9), (0.14, 0.7), (0.14, 0.3), (0.5, 0.1), (0.86, 0.3), (0.86, 0.7), (0.5, 0.9)],
              [(0.14, 0.7), (0.5, 0.5), (0.86, 0.7)], [(0.5, 0.5), (0.5, 0.1)]],
    "folder": [[(0.1, 0.2), (0.1, 0.8), (0.4, 0.8), (0.5, 0.68), (0.9, 0.68), (0.9, 0.2), (0.1, 0.2)]],
    # The left tool bar (atlas_painter_assets).
    "eraser": [[(0.1, 0.34), (0.56, 0.84), (0.9, 0.56), (0.46, 0.1), (0.28, 0.1), (0.1, 0.34)],
               [(0.34, 0.6), (0.68, 0.32)], [(0.46, 0.1), (0.9, 0.1)]],
    "projection": [[(0.08, 0.34), (0.08, 0.92), (0.66, 0.92), (0.66, 0.34), (0.08, 0.34)],
                   [(0.4, 0.62), (0.9, 0.12)], [(0.9, 0.44), (0.9, 0.12), (0.58, 0.12)]],
    "polyfill": [[(0.1, 0.14), (0.9, 0.14), (0.62, 0.86), (0.1, 0.14)],
                 [(0.36, 0.5), (0.76, 0.5), (0.5, 0.14), (0.36, 0.5)]],
    "smudge": [[(0.5, 0.92), (0.24, 0.5), (0.28, 0.24), (0.5, 0.1), (0.72, 0.24), (0.76, 0.5),
                (0.5, 0.92)], [(0.38, 0.4), (0.44, 0.26)]],
    "clone": [[(0.36, 0.88), (0.64, 0.88), (0.6, 0.52), (0.82, 0.48), (0.82, 0.28),
               (0.18, 0.28), (0.18, 0.48), (0.4, 0.52), (0.36, 0.88)], [(0.14, 0.12), (0.86, 0.12)]],
    "dropper": [[(0.1, 0.1), (0.16, 0.3), (0.56, 0.7), (0.7, 0.56), (0.3, 0.16), (0.1, 0.1)],
                [(0.5, 0.78), (0.78, 0.5)], [(0.62, 0.68), (0.78, 0.9), (0.9, 0.78), (0.68, 0.62)]],
    "trash": [[(0.25, 0.72), (0.3, 0.1), (0.7, 0.1), (0.75, 0.72)], [(0.14, 0.74), (0.86, 0.74)],
              [(0.38, 0.76), (0.4, 0.9), (0.6, 0.9), (0.62, 0.76)], [(0.42, 0.24), (0.42, 0.6)],
              [(0.58, 0.24), (0.58, 0.6)]],
    "mask": [[(0.1, 0.15), (0.1, 0.85), (0.9, 0.85), (0.9, 0.15), (0.1, 0.15)],
             [(0.5, 0.7), (0.34, 0.62), (0.3, 0.5), (0.34, 0.38), (0.5, 0.3), (0.66, 0.38),
              (0.7, 0.5), (0.66, 0.62), (0.5, 0.7)]],
    "eye": [[(0.06, 0.5), (0.25, 0.7), (0.5, 0.78), (0.75, 0.7), (0.94, 0.5), (0.75, 0.3), (0.5, 0.22),
             (0.25, 0.3), (0.06, 0.5)],
            [(0.5, 0.62), (0.62, 0.5), (0.5, 0.38), (0.38, 0.5), (0.5, 0.62)]],
    "eye_off": [[(0.06, 0.5), (0.25, 0.3), (0.5, 0.22), (0.75, 0.3), (0.94, 0.5), (0.75, 0.7),
                 (0.5, 0.78), (0.25, 0.7), (0.06, 0.5)]],
    "open": [[(0.15, 0.65), (0.5, 0.3), (0.85, 0.65)]],
    "closed": [[(0.3, 0.85), (0.7, 0.5), (0.3, 0.15)]],
    "close": [[(0.25, 0.25), (0.75, 0.75)], [(0.25, 0.75), (0.75, 0.25)]],
    "down": [[(0.2, 0.62), (0.5, 0.35), (0.8, 0.62)]],
}


class Painter:
    def __init__(self, scale):
        import blf
        import gpu
        from gpu_extras.batch import batch_for_shader

        self.blf, self.gpu, self.batch = blf, gpu, batch_for_shader
        self.s = scale
        self.flat = gpu.shader.from_builtin("UNIFORM_COLOR")

    def _draw(self, shader, kind, attributes):
        self.batch(shader, kind, attributes).draw(shader)

    def rect(self, x, y, w, h, color):
        self.flat.bind()
        self.flat.uniform_float("color", color)
        self._draw(self.flat, "TRIS", {"pos": [(x, y), (x + w, y), (x + w, y + h),
                                              (x, y), (x + w, y + h), (x, y + h)]})

    def frame(self, x, y, w, h, color, t=1.0):
        t *= self.s
        self.rect(x, y, w, t, color)
        self.rect(x, y + h - t, w, t, color)
        self.rect(x, y, t, h, color)
        self.rect(x + w - t, y, t, h, color)

    def glyph(self, name, x, y, size, color):
        points = []
        for line in GLYPHS[name]:
            for a, b in zip(line, line[1:]):
                points += [(x + a[0] * size, y + a[1] * size), (x + b[0] * size, y + b[1] * size)]
        shader = self.gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        shader.bind()
        shader.uniform_float("color", color)
        shader.uniform_float("viewportSize", self.gpu.state.viewport_get()[2:])
        shader.uniform_float("lineWidth", 1.4 * self.s)
        self._draw(shader, "LINES", {"pos": [(px, py, 0) for px, py in points]})

    def text(self, value, x, y, w, color=TEXT, size=11, center=False):
        blf = self.blf
        blf.size(0, size * self.s)
        if blf.dimensions(0, value)[0] > w:
            while value and blf.dimensions(0, value + "…")[0] > w:
                value = value[:-1]
            value += "…"
        if center:
            x += (w - blf.dimensions(0, value)[0]) / 2
        blf.color(0, *color)
        blf.position(0, x, y, 0)
        blf.draw(0, value)

    def image(self, texture, x, y, w, h):
        shader = self.gpu.shader.from_builtin("IMAGE")
        shader.bind()
        shader.uniform_sampler("image", texture)
        self._draw(shader, "TRI_FAN", {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                                       "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)]})

    def checker(self, x, y, w, h):
        self.rect(x, y, w, h, (0.92, 0.92, 0.92, 1))
        cw, ch = w / 4, h / 4
        for i in range(4):
            for j in range(4):
                if (i + j) % 2:
                    self.rect(x + i * cw, y + j * ch, cw, ch, (0.72, 0.72, 0.72, 1))

    def widget(self, context, w):
        s, d = self.s, w.data
        if w.kind == "rect":
            self.rect(w.x, w.y, w.w, w.h, d["color"])
        elif w.kind == "tab":
            self.rect(w.x, w.y, w.w, w.h, BG if d["on"] else LINE)
            if d["on"]:
                self.rect(w.x, w.y + w.h - 2 * s, w.w, 2 * s, BLUE)
            self.text(d["text"], w.x + 6 * s, w.y + 8 * s, w.w - 10 * s,
                      TEXT if d["on"] else DIM)
        elif w.kind == "row":
            self.rect(w.x, w.y, w.w, w.h, ROW_ON if d["on"] else ROW)
            if d.get("outline"):
                self.frame(w.x, w.y, w.w, w.h, BLUE)
        elif w.kind == "text":
            self.text(d["text"], w.x, w.y + 3 * s, w.w, d.get("color", TEXT))
        elif w.kind == "button":
            self.rect(w.x, w.y, w.w, w.h, ROW_ON)
            self.text(d["text"], w.x, w.y + 8 * s, w.w, center=True)
        elif w.kind == "drop":
            if not d.get("flat"):
                self.rect(w.x, w.y, w.w, w.h, LINE)
            self.text(d["text"], w.x + 4 * s, w.y + 6 * s, w.w - 15 * s)
            self.glyph("down", w.x + w.w - 11 * s, w.y + w.h / 2 - 5 * s, 9 * s, DIM)
        elif w.kind == "icon":
            size = min(w.w, w.h) * 0.85
            color = DIM if d["glyph"] == "eye_off" else TEXT
            self.glyph(d["glyph"], w.x + (w.w - size) / 2, w.y + (w.h - size) / 2, size, color)
        elif w.kind == "dashed":
            step = w.w / 5
            for i in range(0, 5, 2):
                self.rect(w.x + i * step, w.y, step, s, FAINT)
                self.rect(w.x + i * step, w.y + w.h - s, step, s, FAINT)
                self.rect(w.x, w.y + i * step, s, step, FAINT)
                self.rect(w.x + w.w - s, w.y + i * step, s, step, FAINT)
        elif w.kind == "thumb":
            self.thumb(context, w)

    def thumb(self, context, w):
        s, d = self.s, w.data
        yp = yp_of(context)
        kind, value = thumb_source(yp, d["layer"], d["mask"])
        if kind == "image":
            texture = _texture(value)
            if texture is None:
                self.checker(w.x, w.y, w.w, w.h)
            else:
                self.image(texture, w.x, w.y, w.w, w.h)
        elif kind == "color":
            self.rect(w.x, w.y, w.w, w.h, (*value, 1))
            self.rect(w.x + w.w - 12 * s, w.y, 12 * s, 12 * s, LINE)
            self.glyph("bucket", w.x + w.w - 11 * s, w.y + s, 10 * s, TEXT)
        else:
            self.rect(w.x, w.y, w.w, w.h, PANEL)
            self.glyph(value, w.x + 5 * s, w.y + 5 * s, w.w - 10 * s, TEXT)
        self.frame(w.x, w.y, w.w, w.h, LINE)
        if d.get("off"):
            self.glyph("close", w.x, w.y, w.w, (0.9, 0.2, 0.2, 1))
        if d.get("more"):
            self.rect(w.x + w.w - 14 * s, w.y + w.h - 11 * s, 14 * s, 11 * s, LINE)
            self.text(f"+{d['more']}", w.x + w.w - 13 * s, w.y + w.h - 9 * s, 14 * s, size=9)


def _draw():
    context = bpy.context
    space = context.space_data
    if not is_dock(context.screen) or space is None or space.text is not None:
        return
    import gpu

    scale = context.preferences.system.ui_scale
    region = context.region
    try:
        items = build(context, region.width, region.height, scale)
        painter = Painter(scale)
        gpu.state.blend_set("ALPHA")
        for widget in items:
            painter.widget(context, widget)
        gpu.state.blend_set("NONE")
    except (RuntimeError, ReferenceError, AttributeError, IndexError) as exc:
        print("PAINTER_LAYERS_DRAW_ERR:", repr(exc))


# ---------------------------------------------------------------- layer actions

def ensure_stack(context):
    """The active object's layered material, made (keeping the original) if needed."""
    obj = context.active_object
    ams._activate(context, obj)
    if ams.yp_node_of(obj.active_material) is None:
        base = obj.active_material
        if base is None:
            base = bpy.data.materials.new(obj.name + "_Mat")
            base.use_nodes = True
            ams._put_material(obj, base)
            ams.ensure_uv(context, obj)
            ams._quick_setup(context, base)
        else:
            ams.ensure_mix(context, base.name + " 레이어")
    return ams._active_yp(context)


def _slot_groups(obj):
    used = sorted({poly.material_index for poly in obj.data.polygons})
    if not used:
        raise RuntimeError("면이 있는 메시를 선택해주세요")
    groups = []
    for index in used:
        if index >= len(obj.material_slots):
            raise RuntimeError(f"{index + 1}번 면 재질 슬롯이 없습니다")
        material = obj.material_slots[index].material
        if material is None:
            raise RuntimeError(f"면이 할당된 {index + 1}번 슬롯이 비어 있습니다")
        group = next((item for item in groups if item[0] is material), None)
        if group is None:
            group = [material, []]
            groups.append(group)
        group[1].append(index)
    if len(groups) < 2:
        raise RuntimeError("서로 다른 재질이 적용된 슬롯이 두 개 이상 필요합니다")
    return groups


def _copy_source_layers(context, source, uv):
    """Copy source material content into the active Ucupaint stack without a black reveal mask."""
    yp = yp_of(context)
    before = {layer.name for layer in yp.layers}
    source_node = ams.yp_node_of(source)
    if source_node is not None:
        ok, message = ams._uc("Layer").copy_layers(
            source_node.node_tree.yp, yp, "", packed_duplicate=True, paste_blank=False,
            ondisk_duplicate=False, set_new_decal_position=False, rebake_bakeds=False)
        if not ok:
            raise RuntimeError(message or f"{source.name} 레이어를 복사하지 못했습니다")
    elif ams._has_images(source):
        bpy.ops.wm.y_open_images_from_material_as_single_layer(
            mat_name=source.name, uv_map=uv, add_mask=False)
    yp = yp_of(context)
    added = [layer.name for layer in yp.layers if layer.name not in before]
    if not added:
        name = ams._unique(source.name, yp.layers)
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=name, solid_color=ams._flat_color(source),
            uv_map=uv, add_mask=False)
        yp = yp_of(context)
        added = [layer.name for layer in yp.layers if layer.name not in before]
    if not added:
        raise RuntimeError(f"{source.name}에서 레이어를 만들지 못했습니다")
    return added


MASK_SIZE = 2048
SLOT_STORE = "ams_slots"  # mesh property: the slot materials from before the conversion
SLOT_ATTR = "ams_slot"    # face attribute: the slot every face had


def _add_slot_mask(context, layer_index, slot_indices, label, uv):
    """A paintable image mask that is white on the faces of the given slots."""
    obj = context.active_object
    yp = yp_of(context)
    name = ams._unique(f"{label} 영역", yp.layers[layer_index].masks)
    _point_ucupaint(context, yp, layer_index)
    result = bpy.ops.wm.y_new_layer_mask(
        type="IMAGE", name=name, color_option="BLACK", uv_map=uv,
        width=MASK_SIZE, height=MASK_SIZE, use_image_atlas=False, use_udim=False)
    if "FINISHED" not in result:
        raise RuntimeError(f"{label} 마스크를 만들지 못했습니다")
    mask = next(m for m in yp_of(context).layers[layer_index].masks if m.name == name)
    slots = set(slot_indices)
    faces = {p.index for p in obj.data.polygons if p.material_index in slots}
    ams.fill_faces(obj.data, ams._uc("common").get_mask_source(mask).image,
                   uv, (1.0, 1.0, 1.0, 1.0), faces)
    mask.active_edit = False


def _apply_source_values(context, source, layer_names):
    """A plain material's metallic and roughness become the values of its layer."""
    if ams.yp_node_of(source) is not None:
        return  # its own layers already carry them
    bsdf = next((n for n in source.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) \
        if source.node_tree else None
    for channel_name in ("Metallic", "Roughness"):
        socket = bsdf.inputs[channel_name] if bsdf else None
        if socket is not None and socket.is_linked:
            continue  # driven by a texture, opened with the layer
        value = socket.default_value if socket else getattr(source, channel_name.lower())
        for name in layer_names:
            ams.override_channel(yp_of(context), name, channel_name, value)


def can_restore(obj):
    return bool(obj is not None and obj.type == "MESH" and SLOT_STORE in obj.data)


def _remember_slots(mesh, materials):
    mesh[SLOT_STORE] = {str(i): m for i, m in enumerate(materials) if m is not None}
    mesh[SLOT_STORE + "_count"] = len(materials)
    attribute = mesh.attributes.get(SLOT_ATTR) or mesh.attributes.new(SLOT_ATTR, "INT", "FACE")
    attribute.data.foreach_set("value", [p.material_index for p in mesh.polygons])
    for material in materials:
        if material is not None:
            material.use_fake_user = True  # the originals stay in the file


class AMS_OT_restore_material_slots(bpy.types.Operator):
    """변환 전의 머티리얼 슬롯과 면 배정으로 되돌립니다. 레이어 머티리얼은 파일에 남습니다"""
    bl_idname = "ams.restore_material_slots"
    bl_label = "원래 머티리얼 슬롯으로 되돌리기"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return can_restore(context.active_object)

    def execute(self, context):
        obj = context.active_object
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        mesh = obj.data
        store = mesh[SLOT_STORE]
        attribute = mesh.attributes.get(SLOT_ATTR)
        values = [0] * len(mesh.polygons)
        if attribute is not None:
            attribute.data.foreach_get("value", values)
        mesh.materials.clear()
        for index in range(mesh[SLOT_STORE + "_count"]):
            mesh.materials.append(store.get(str(index)))
        mesh.polygons.foreach_set("material_index", values)
        if attribute is not None:
            mesh.attributes.remove(mesh.attributes.get(SLOT_ATTR))
        del mesh[SLOT_STORE], mesh[SLOT_STORE + "_count"]
        mesh.update()
        obj.active_material_index = 0
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_convert_material_slots(bpy.types.Operator):
    """Convert face-assigned materials into masked layers on one material."""
    bl_idname = "ams.convert_material_slots"
    bl_label = "머티리얼 슬롯을 겹치는 레이어로 변환"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == "MESH" and ams._ucupaint_ready())

    def invoke(self, context, event):
        try:
            _slot_groups(context.active_object)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "메시 오브젝트를 선택해주세요")
            return {"CANCELLED"}
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if can_restore(obj):
            self.report({"ERROR"}, "먼저 '원래 머티리얼 슬롯으로 되돌리기'를 해주세요")
            return {"CANCELLED"}
        try:
            groups = _slot_groups(obj)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        original_mesh = obj.data
        original_active_index = obj.active_material_index
        original_slots = [slot.material for slot in obj.material_slots]
        original_mode = obj.mode
        working_mesh = original_mesh.copy() if original_mesh.users > 1 else original_mesh
        if working_mesh is not original_mesh:
            obj.data = working_mesh
        mix = None
        base = groups[0][0]
        try:
            _activate_if_needed(context, obj)
            obj.active_material_index = groups[0][1][0]
            uv = ams.ensure_uv(context, obj)
            if obj.mode == "EDIT":
                bpy.ops.object.mode_set(mode="OBJECT")
            if ams.is_mix(base):
                mix = base.copy()
                mix.name = ams.mix_name_for(base, "슬롯 레이어")
                ams._put_material(obj, mix)
                for layer_uv in ams._uv_names(base):
                    ams.ensure_uv(context, obj, layer_uv)
                ams._detach(mix, "KEEP", mix.name)
                mix[ams.MIX_TAG] = True
                mix.use_fake_user = True
            else:
                mix = ams.ensure_mix(context, ams.mix_name_for(base, "슬롯 레이어"))
            if obj.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            yp = yp_of(context)
            if yp is None:
                raise RuntimeError("Ucupaint 레이어 스택을 만들지 못했습니다")

            face_slot = [p.material_index for p in obj.data.polygons]
            group_of = {slot: g for g, (_, indices) in enumerate(groups) for slot in indices}
            paint_uv, uv_reason = ams.mask_uv(context, obj, [group_of[slot] for slot in face_slot])

            _apply_source_values(context, base, [layer.name for layer in yp_of(context).layers])
            converted = []
            for source, slot_indices in groups[1:]:
                layer_names = _copy_source_layers(context, source, uv)
                _apply_source_values(context, source, layer_names)
                for layer_name in layer_names:
                    yp = yp_of(context)
                    index = next(i for i, layer in enumerate(yp.layers) if layer.name == layer_name)
                    _add_slot_mask(context, index, slot_indices, source.name, paint_uv)
                    converted.append(layer_name)

            if not converted:
                raise RuntimeError("겹칠 다른 재질 레이어가 없습니다")
            _remember_slots(obj.data, original_slots)
            obj.data.materials.clear()
            obj.data.materials.append(mix)
            for polygon in obj.data.polygons:
                polygon.material_index = 0
            obj.active_material_index = 0
            mix["ams_material_slot_conversion_v1"] = "image masks from original face material indices"
            mix.use_fake_user = True
            yp_of(context).active_layer_index = 0
            ams._clear_thumbs()
            ams._show_shading(context)
            note = f"{len(groups)}개 재질을 한 스택으로 변환했습니다. 원본 재질은 보관했습니다."
            if uv_reason:
                note += f" · {uv_reason} → 마스크용 UV '{paint_uv}'를 새로 만들었습니다"
            self.report({"WARNING" if uv_reason else "INFO"}, note)
            redraw_docks()
            return {"FINISHED"}
        except Exception as exc:
            if obj.data is not original_mesh:
                obj.data = original_mesh
            else:
                for index, source in enumerate(original_slots):
                    if index < len(obj.material_slots):
                        obj.material_slots[index].material = source
            if mix is not None and mix not in original_slots:
                mix.use_fake_user = False
                if mix.users == 0:
                    bpy.data.materials.remove(mix)
            obj.active_material_index = min(original_active_index, max(0, len(obj.material_slots) - 1))
            if obj.mode != original_mode:
                try:
                    bpy.ops.object.mode_set(mode=original_mode)
                except RuntimeError:
                    pass
            self.report({"ERROR"}, f"슬롯 변환을 되돌렸습니다: {exc}")
            return {"CANCELLED"}


def _activate_if_needed(context, obj):
    if context.view_layer.objects.active != obj:
        ams._activate(context, obj)
    elif obj.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


VALUE_EFFECTS = {"INVERT", "BRIGHT_CONTRAST", "COLOR_RAMP"}


def _rewire_layer(layer):
    ams._uc("node_connections").reconnect_layer_nodes(layer)
    ams._uc("node_arrangements").rearrange_layer_nodes(layer)


class AMS_OT_add_layer_effect(bpy.types.Operator):
    """선택 레이어의 표시 중인 채널에 효과를 더합니다"""
    bl_idname = "ams.add_layer_effect"
    bl_label = "레이어 색 효과 추가"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=(
        ("HUE_SATURATION", "색조·채도·명도", ""),
        ("BRIGHT_CONTRAST", "밝기·대비", ""),
        ("COLOR_RAMP", "색상 램프", ""),
        ("RGB_CURVE", "RGB 커브", ""),
        ("INVERT", "색 반전", ""),
    ))

    @classmethod
    def poll(cls, context):
        yp = yp_of(context)
        return bool(yp and yp.layers and yp.layers[yp.active_layer_index].type != "GROUP")

    def execute(self, context):
        yp = yp_of(context)
        if yp is None or not yp.layers:
            self.report({"ERROR"}, "먼저 레이어를 선택해주세요")
            return {"CANCELLED"}
        index, channel_index = yp.active_layer_index, active_channel(yp)
        root = yp.channels[channel_index]
        if root.type == "NORMAL":
            self.report({"ERROR"}, "Normal 채널에는 색 효과를 넣을 수 없습니다. 채널을 Base color로 바꿔주세요")
            return {"CANCELLED"}
        if root.type == "VALUE" and self.kind not in VALUE_EFFECTS:
            self.report({"ERROR"}, f"{root.name} 채널에는 반전·밝기·램프만 넣을 수 있습니다")
            return {"CANCELLED"}
        try:
            # On the channel: a modifier on the layer itself does not reach a color layer.
            yp.layers[index].channels[channel_index].enable = True
            ams._uc("modifier_common").add_new_modifier(
                yp.layers[index].channels[channel_index], self.kind)
            _rewire_layer(yp_of(context).layers[index])
        except Exception as exc:
            self.report({"ERROR"}, f"효과를 만들지 못했습니다: {exc}")
            return {"CANCELLED"}
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_remove_layer_effect(bpy.types.Operator):
    """Remove an editable Ucupaint color modifier from the selected layer."""
    bl_idname = "ams.remove_layer_effect"
    bl_label = "레이어 효과 삭제"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(min=0)

    @classmethod
    def poll(cls, context):
        yp = yp_of(context)
        return bool(yp and yp.layers and len(
            yp.layers[yp.active_layer_index].channels[active_channel(yp)].modifiers) > 0)

    def execute(self, context):
        yp = yp_of(context)
        if yp is None or not yp.layers:
            return {"CANCELLED"}
        layer = yp.layers[yp.active_layer_index]
        channel = layer.channels[active_channel(yp)]
        if self.index >= len(channel.modifiers):
            return {"CANCELLED"}
        modifier = channel.modifiers[self.index]
        try:
            common = ams._uc("common")
            modifier_common = ams._uc("modifier_common")
            tree = ams._uc("subtree").get_mod_tree(channel)
            common.remove_entity_fcurves(modifier)
            common.shift_modifier_fcurves_up(channel, self.index)
            modifier_common.delete_modifier_nodes(tree, modifier)
            channel.modifiers.remove(self.index)
            modifier_common.check_modifiers_trees(channel)
            _rewire_layer(layer)
            context.window_manager.ypui.need_update = True
        except Exception as exc:
            self.report({"ERROR"}, f"효과를 삭제하지 못했습니다: {exc}")
            return {"CANCELLED"}
        redraw_docks()
        return {"FINISHED"}


def _numbered(yp, base):
    names = {layer.name for layer in yp.layers} | {image.name for image in bpy.data.images}
    index = 1
    while f"{base} {index}" in names:
        index += 1
    return f"{base} {index}"


def _index(yp, name):
    return next(i for i, layer in enumerate(yp.layers) if layer.name == name)


def select_layer(context, index, keep_picks=False):
    yp, layer = ams._select_target(context, index, -1)
    if not keep_picks:
        yp.id_data[ams.PICK_TAG] = []
    if layer.type != "IMAGE":
        # A fill layer or folder cannot be painted: do not leave the brush on the old target.
        context.tool_settings.image_paint.canvas = None
    return yp, layer


def new_layer(context, kind):
    """Painter's "add fill layer / paint layer / folder": above the selected layer."""
    painting = context.active_object.mode == "TEXTURE_PAINT"
    yp = ensure_stack(context)
    uv = ams.ensure_uv(context, context.active_object)
    base = {"FILL": "Fill layer", "PAINT": "Layer", "FOLDER": "Folder"}[kind]
    name = _numbered(yp, base)
    if kind == "FILL":
        bpy.ops.wm.y_new_layer(
            type="COLOR", name=name, solid_color=tuple(context.scene.ams_color),
            uv_map=uv, add_mask=False)
    elif kind == "PAINT":
        bpy.ops.wm.y_new_layer(type="IMAGE", name=name, uv_map=uv, add_mask=False)
    else:
        bpy.ops.wm.y_new_layer(type="GROUP", name=name, uv_map=uv, add_mask=False)
    yp = yp_of(context)
    index = _index(yp, name)
    select_layer(context, index)
    layer = yp.layers[index]
    if kind == "FILL":
        for channel_name, value in (("Metallic", 0.0), ("Roughness", 0.5)):
            ams.override_channel(yp, name, channel_name, value)
    elif kind == "PAINT":
        bpy.ops.ams.paint(layer_index=index, mask_index=-1)
        ams._brush_color(context, tuple(context.scene.ams_color))
    else:
        layer.expand_subitems = True
    if painting and context.active_object.mode != "TEXTURE_PAINT":
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    if kind != "PAINT":
        context.tool_settings.image_paint.canvas = None
    return index


def _point_ucupaint(context, yp, index):
    """Ucupaint's layer operators read its own UI list; point it at this layer."""
    ui = context.window_manager.ypui.layer_ui
    while len(ui.channels) < len(yp.channels):
        ui.channels.add()
    list_items = ams._uc("ListItem")
    ams.leave_mask_view(yp)
    yp.active_layer_index = index
    list_items.refresh_list_items(yp)
    list_items.set_active_entity_item(yp.layers[index])


def _object_mode(context):
    mode = context.active_object.mode
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    return mode


def delete_layers(context, indices):
    mode = _object_mode(context)
    names = [yp_of(context).layers[i].name for i in indices]
    for name in names:
        yp = yp_of(context)
        if not any(layer.name == name for layer in yp.layers):
            continue  # went away with its folder
        index = _index(yp, name)
        folder = yp.layers[index].type == "GROUP"
        _point_ucupaint(context, yp, index)
        bpy.ops.wm.y_remove_layer(remove_children=folder)
    yp = yp_of(context)
    yp.id_data[ams.PICK_TAG] = []
    ams._clear_thumbs()
    if mode != "OBJECT" and yp.layers:
        bpy.ops.object.mode_set(mode=mode)


def duplicate_layer(context, index):
    mode = _object_mode(context)
    yp = yp_of(context)
    _point_ucupaint(context, yp, index)
    bpy.ops.wm.y_duplicate_layer()
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode=mode)


def move_layer(context, source, dest, parent):
    """Move the layer (with its folder content) before row `dest`, inside folder `parent`.

    `dest` and `parent` are indices in the current list; parent -1 is the top level.
    """
    yp = yp_of(context)
    end = block_end(yp, source)
    if source <= parent <= end or source < dest <= end:
        return False  # into itself
    common = ams._uc("common")
    parents = common.get_parent_dict(yp)
    before = common.get_index_dict(yp)
    names = [layer.name for layer in yp.layers]
    block = names[source:end + 1]
    anchor = names[dest] if dest < len(names) else None
    rest = [n for n in names if n not in block]
    if anchor in block:
        at = source
    else:
        at = rest.index(anchor) if anchor is not None else len(rest)
    order = rest[:at] + block + rest[at:]
    moved, old_parent = names[source], parents[names[source]]
    new_parent = names[parent] if parent != -1 else None
    if order == names and old_parent == new_parent:
        return False
    for position, name in enumerate(order):
        current = next(i for i in range(position, len(yp.layers)) if yp.layers[i].name == name)
        if current != position:
            yp.layers.move(current, position)
    parents[moved] = new_parent
    for layer in yp.layers:
        layer.parent_idx = common.get_layer_index_by_name(yp, parents[layer.name])
    yp.active_layer_index = order.index(moved)
    _refresh_after_move(yp, before, {moved, old_parent, new_parent} - {None})
    return True


def _refresh_after_move(yp, index_dict, touched):
    """Same follow-up Ucupaint's own move operators run."""
    tree = yp.id_data
    common = ams._uc("common")
    io, subtree = ams._uc("input_outputs"), ams._uc("subtree")
    connections, arrangements = ams._uc("node_connections"), ams._uc("node_arrangements")
    common.remap_layer_fcurves(yp, index_dict)
    subtree.check_uv_nodes(yp)
    height = common.get_root_height_channel(yp)
    if height:
        common.update_displacement_height_ratio(height)
    for name in touched:
        layer = yp.layers[_index(yp, name)]
        if layer.type == "GROUP":
            layer.expand_subitems = True
        io.check_all_layer_channel_io_and_nodes(layer)
        connections.reconnect_layer_nodes(layer)
        arrangements.rearrange_layer_nodes(layer)
    io.recheck_background_layers_ios(yp, index_dict)
    connections.reconnect_yp_nodes(tree)
    arrangements.rearrange_yp_nodes(tree)
    ams._uc("ListItem").refresh_list_items(yp, repoint_active=True)
    ams._clear_thumbs()


def move_step(context, index, direction):
    """One step up or down among siblings; folders travel with their content."""
    yp = yp_of(context)
    parent = yp.layers[index].parent_idx
    siblings = [i for i, layer in enumerate(yp.layers) if layer.parent_idx == parent]
    position = siblings.index(index)
    if direction == "UP":
        if position == 0:
            return False
        return move_layer(context, index, siblings[position - 1], parent)
    if position == len(siblings) - 1:
        return False
    return move_layer(context, index, block_end(yp, siblings[position + 1]) + 1, parent)


def group_layers(context, indices):
    """Put the layers into a new folder placed where the topmost one is."""
    yp = yp_of(context)
    names = [yp.layers[i].name for i in sorted(indices)]
    select_layer(context, _index(yp, names[0]))
    new_layer(context, "FOLDER")
    folder = yp_of(context).layers[yp_of(context).active_layer_index].name
    for name in names:
        yp = yp_of(context)
        target = _index(yp, folder)
        move_layer(context, _index(yp, name), block_end(yp, target) + 1, target)
    select_layer(context, _index(yp_of(context), folder))


def view_channel(context, index):
    """3D view: the finished material (-1) or one channel only, like Painter's C key."""
    yp = yp_of(context)
    if index < 0:
        yp.preview_mode = False
    else:
        yp.active_channel_index = index
        yp.preview_mode_channel_index = index
        yp.preview_mode_type = "CHANNEL"
        yp.preview_mode = True
    ams._show_shading(context)


def viewed_channel(yp):
    if yp.preview_mode and yp.preview_mode_type == "CHANNEL":
        return yp.preview_mode_channel_index
    return -1


def perform(context, action, shift=False, ctrl=False, alt=False):
    """Run a widget's action. Returns True when the file changed."""
    kind = action[0]
    obj = context.active_object
    if kind == "tab":
        _state["tab"], _state["scroll"] = action[1], 0
        return False
    if obj is None or obj.type != "MESH":
        return False
    yp = yp_of(context)
    if kind == "set":
        obj.active_material_index = action[1]
        return True
    if kind == "channel_menu":
        bpy.ops.wm.call_menu(name="AMS_MT_channels")
        return False
    if kind == "tool":
        return _tool(context, action[1])
    if yp is None:
        return False
    if kind == "channel":
        yp.active_channel_index = action[1]
        return False

    index = action[1]
    layer = yp.layers[index]
    if kind == "eye":
        layer.enable = not layer.enable
    elif kind == "expand":
        layer.expand_subitems = not layer.expand_subitems
    elif kind in {"blend", "opacity"}:
        if index != yp.active_layer_index:  # keep the mask target of the selected layer
            select_layer(context, index, keep_picks=True)
        if active_channel(yp) < len(layer.channels) and layer.channels[active_channel(yp)].enable:
            if kind == "blend":
                bpy.ops.wm.call_menu(name="AMS_MT_blend")
            else:
                bpy.ops.wm.call_panel(name="AMS_PT_opacity", keep_open=True)
        else:
            channel = layer.channels[active_channel(yp)]
            channel.enable = True
    elif kind in {"row", "name"}:
        _pick(context, yp, index, shift, ctrl)
    elif kind == "mask_eye":
        layer.masks[action[2]].enable = not layer.masks[action[2]].enable
    elif kind == "mask_remove":
        bpy.ops.ams.remove_mask(layer_index=index, mask_index=action[2])
    elif kind == "thumb":
        mask = action[2]
        yp.id_data[ams.PICK_TAG] = []
        if mask >= 0 and shift:
            layer.masks[mask].enable = not layer.masks[mask].enable
        elif mask >= 0:
            # Read before painting starts: that already leaves the mask view.
            viewing = (yp.preview_mode and yp.preview_mode_type == "SPECIFIC_MASK"
                       and index == yp.active_layer_index and layer.masks[mask].active_edit)
            ams._activate(context, obj)
            bpy.ops.ams.paint(layer_index=index, mask_index=mask)
            if alt:
                bpy.ops.ams.mask_view(mask_only=not viewing)
        elif layer.type == "IMAGE":
            ams._activate(context, obj)
            bpy.ops.ams.paint(layer_index=index, mask_index=-1)
        else:
            select_layer(context, index)
    return True


def _pick(context, yp, index, shift, ctrl):
    """Plain click selects; Ctrl toggles; Shift selects the range from the active row."""
    picked = ams.picked_indices(yp) or [yp.active_layer_index]
    if ctrl:
        picked = sorted(set(picked) ^ {index}) or [index]
    elif shift:
        low, high = sorted((yp.active_layer_index, index))
        picked = list(range(low, high + 1))
    else:
        if not (yp.active_layer_index == index and not ams.picked_indices(yp)):
            select_layer(context, index)
        return
    yp.id_data[ams.PICK_TAG] = [yp.layers[i].name for i in picked]
    if index in picked and not shift:
        select_layer(context, index, keep_picks=True)


def _tool(context, key):
    if key == "EFFECT":
        bpy.ops.wm.call_menu(name="AMS_MT_effects")
    elif key == "CONVERT":
        bpy.ops.ams.convert_material_slots("INVOKE_DEFAULT")
    elif key == "RESTORE":
        bpy.ops.ams.restore_material_slots()
        return True
    elif key == "MASK":
        bpy.ops.wm.call_menu(name="AMS_MT_add_mask")
    elif key == "SMART":
        bpy.ops.ams.smart_picker("INVOKE_DEFAULT")
    elif key == "DELETE":
        yp = yp_of(context)
        if not yp or not yp.layers:
            return False
        delete_layers(context, ams.target_indices(yp))
        return True
    else:
        new_layer(context, key)
        return True
    return False


# ---------------------------------------------------------------- operators and menus

def drop_target(context, y):
    """(dest, parent, line_y, inset) for a cursor height over the drawn rows, or None."""
    yp = yp_of(context)
    if yp is None or _state["tab"] != "LAYERS":
        return None
    s = context.preferences.system.ui_scale
    for index, row_y, row_h in _state.get("rows", ()):
        if not row_y <= y < row_y + row_h or index >= len(yp.layers):
            continue
        layer = yp.layers[index]
        part = (y - row_y) / row_h
        inset = 30 * s + depth_of(yp, layer) * 14 * s
        if layer.type == "GROUP" and 0.3 <= part <= 0.7:
            return index + 1, index, row_y + row_h / 2, inset + 30 * s
        if part > 0.5:
            return index, layer.parent_idx, row_y + row_h, inset
        return block_end(yp, index) + 1, layer.parent_idx, row_y, inset
    return None


def opens_popup(action):
    """Menus open when the button is released; opened on press they close again at once."""
    return action[0] in {"blend", "opacity", "channel_menu"} or (
        action[0] == "tool" and action[1] in {"EFFECT", "MASK", "SMART", "CONVERT"})


class AMS_OT_dock_hover(bpy.types.Operator):
    """도구 이름 보여주기"""
    bl_idname = "ams.dock_hover"
    bl_label = "레이어 스택 도움말"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return AMS_OT_dock_event.poll(context)

    def invoke(self, context, event):
        scale = context.preferences.system.ui_scale
        items = build(context, context.region.width, context.region.height, scale)
        widget = hit(items, event.mouse_region_x, event.mouse_region_y)
        tip = widget.data.get("tip", "") if widget else ""
        if tip != _state.get("tip", ""):
            _state["tip"] = tip
            context.area.tag_redraw()
        return {"PASS_THROUGH"}


class AMS_OT_dock_event(bpy.types.Operator):
    """Painter 레이어 스택"""
    bl_idname = "ams.dock_event"
    bl_label = "레이어 스택"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        area, space, region = context.area, context.space_data, context.region
        return bool(
            area and area.type == "TEXT_EDITOR" and region and region.type == "WINDOW"
            and is_dock(context.screen) and space.text is None)

    def _items(self, context):
        scale = context.preferences.system.ui_scale
        return build(context, context.region.width, context.region.height, scale)

    def invoke(self, context, event):
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            _state["scroll"] += -1 if event.type == "WHEELUPMOUSE" else 1
            context.area.tag_redraw()
            return {"CANCELLED"}
        widget = hit(self._items(context), event.mouse_region_x, event.mouse_region_y)
        if widget is None:
            return {"CANCELLED"}
        action = widget.action
        self._popup = None
        try:
            if event.type == "LEFTMOUSE" and event.value == "PRESS" and opens_popup(action):
                self._popup, self._modifiers = action, (event.shift, event.ctrl, event.alt)
                context.window_manager.modal_handler_add(self)
                return {"RUNNING_MODAL"}
            if event.type == "RIGHTMOUSE":
                return self._context_menu(context, action)
            if event.value == "DOUBLE_CLICK":
                if action[0] == "name":
                    bpy.ops.ams.rename_layer("INVOKE_DEFAULT", layer_index=action[1])
                return {"CANCELLED"}
            changed = perform(context, action, event.shift, event.ctrl, event.alt)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            changed = True
        redraw_docks()
        if action[0] in {"row", "name"} and not (event.shift or event.ctrl):
            self._source = action[1]
            self._start = event.mouse_region_y
            self._dragging = False
            context.window_manager.modal_handler_add(self)
            return {"RUNNING_MODAL"}
        return {"FINISHED"} if changed else {"CANCELLED"}

    def _context_menu(self, context, action):
        yp = yp_of(context)
        if yp is None or len(action) < 2 or action[0] in {"tab", "tool", "set", "channel"}:
            return {"CANCELLED"}
        index = action[1]
        if index not in ams.picked_indices(yp):
            if action[0] == "thumb" and action[2] >= 0:
                perform(context, action)
            else:
                select_layer(context, index)
        bpy.ops.wm.call_menu(name="AMS_MT_layer")
        redraw_docks()
        return {"FINISHED"}

    def modal(self, context, event):
        if self._popup is not None:
            if event.type == "LEFTMOUSE" and event.value == "RELEASE":
                changed = perform(context, self._popup, *self._modifiers)
                redraw_docks()
                return {"FINISHED"} if changed else {"CANCELLED"}
            return {"RUNNING_MODAL"}
        if event.type == "MOUSEMOVE":
            if abs(event.mouse_region_y - self._start) > 8:
                self._dragging = True
            if self._dragging:
                target = drop_target(context, event.mouse_region_y)
                _state["drop"] = target[2:] if target else None
                context.area.tag_redraw()
        elif event.type == "LEFTMOUSE" and event.value == "RELEASE":
            _state["drop"] = None
            if self._dragging:
                target = drop_target(context, event.mouse_region_y)
                if target:
                    move_layer(context, self._source, target[0], target[1])
            redraw_docks()
            return {"FINISHED"}
        elif event.type in {"ESC", "RIGHTMOUSE"}:
            _state["drop"] = None
            context.area.tag_redraw()
            return {"FINISHED"}
        return {"RUNNING_MODAL"}


LAYER_ACTIONS = (
    ("RENAME", "이름 바꾸기", ""), ("DUPLICATE", "복제", ""), ("DELETE", "삭제", ""),
    ("GROUP", "폴더로 묶기", ""), ("UP", "위로", ""), ("DOWN", "아래로", ""),
)


class AMS_OT_layer_action(bpy.types.Operator):
    """선택한 레이어에 적용"""
    bl_idname = "ams.layer_action"
    bl_label = "레이어 작업"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(items=LAYER_ACTIONS)

    @classmethod
    def poll(cls, context):
        yp = ams._active_yp(context)
        return bool(yp and yp.layers)

    def execute(self, context):
        yp = yp_of(context)
        index = yp.active_layer_index
        if self.action == "RENAME":
            bpy.ops.ams.rename_layer("INVOKE_DEFAULT", layer_index=index)
        elif self.action == "DUPLICATE":
            duplicate_layer(context, index)
        elif self.action == "DELETE":
            delete_layers(context, ams.target_indices(yp))
        elif self.action == "GROUP":
            group_layers(context, ams.target_indices(yp))
        else:
            move_step(context, index, self.action)
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_rename_layer(bpy.types.Operator):
    """레이어 이름 바꾸기"""
    bl_idname = "ams.rename_layer"
    bl_label = "레이어 이름"
    bl_options = {"REGISTER", "UNDO"}

    layer_index: IntProperty()
    name: StringProperty(name="이름", options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.name = yp_of(context).layers[self.layer_index].name
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        if self.name.strip():
            yp_of(context).layers[self.layer_index].name = self.name.strip()
            redraw_docks()
        return {"FINISHED"}


class AMS_OT_set_blend(bpy.types.Operator):
    """선택 레이어의 블렌드 모드 (스택에 표시 중인 채널)"""
    bl_idname = "ams.set_blend"
    bl_label = "블렌드 모드"
    bl_options = {"REGISTER", "UNDO"}

    blend: StringProperty()

    def execute(self, context):
        yp = yp_of(context)
        channel = active_channel(yp)
        data = yp.layers[yp.active_layer_index].channels[channel]
        setattr(data, blend_prop(yp, channel), self.blend)
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_view_channel(bpy.types.Operator):
    """3D 뷰에서 완성 머티리얼 또는 채널 하나만 보기"""
    bl_idname = "ams.view_channel"
    bl_label = "채널 보기"
    bl_options = {"REGISTER", "UNDO"}

    channel: IntProperty(default=-1)

    def execute(self, context):
        view_channel(context, self.channel)
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_dock_stack(bpy.types.Operator):
    """이 머티리얼을 위에 레이어로 얹기 (원본은 그대로)"""
    bl_idname = "ams.dock_stack"
    bl_label = "머티리얼 얹기"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty()

    def execute(self, context):
        ensure_stack(context)
        try:
            ams.stack_material(context, bpy.data.materials.get(self.name))
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        redraw_docks()
        return {"FINISHED"}


class AMS_OT_leave_mask_view(bpy.types.Operator):
    """M: 마스크만 보기에서 재질 보기로"""
    bl_idname = "ams.leave_mask_view"
    bl_label = "재질 보기"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        area, screen = context.area, context.screen
        if not area or area.type not in {"VIEW_3D", "IMAGE_EDITOR", "TEXT_EDITOR"}:
            return False
        yp = yp_of(context) if screen and is_dock(screen) else None
        return bool(yp and yp.preview_mode and yp.preview_mode_type == "SPECIFIC_MASK")

    def invoke(self, context, event):
        ams.leave_mask_view(yp_of(context))
        redraw_docks()
        return {"PASS_THROUGH"}  # M keeps its own meaning (material channel view)


class AMS_MT_channels(bpy.types.Menu):
    bl_idname = "AMS_MT_channels"
    bl_label = "채널"

    def draw(self, context):
        yp = yp_of(context)
        for index, channel in enumerate(yp.channels if yp else ()):
            self.layout.operator(
                "ams.pick_channel", text=CHANNEL_LABELS.get(channel.name, channel.name),
                icon="CHECKMARK" if index == active_channel(yp) else "BLANK1").channel = index


class AMS_OT_pick_channel(bpy.types.Operator):
    """블렌드와 불투명도를 보여줄 채널"""
    bl_idname = "ams.pick_channel"
    bl_label = "채널 선택"
    bl_options = {"REGISTER", "UNDO"}

    channel: IntProperty()

    def execute(self, context):
        yp_of(context).active_channel_index = self.channel
        redraw_docks()
        return {"FINISHED"}


class AMS_MT_view_channel(bpy.types.Menu):
    bl_idname = "AMS_MT_view_channel"
    bl_label = "보기"

    def draw(self, context):
        yp = yp_of(context)
        shown = viewed_channel(yp)
        names = ["Material"] + [CHANNEL_LABELS.get(c.name, c.name) for c in yp.channels]
        for index, name in enumerate(names, -1):
            self.layout.operator(
                "ams.view_channel", text=name,
                icon="CHECKMARK" if index == shown else "BLANK1").channel = index


class AMS_MT_blend(bpy.types.Menu):
    bl_idname = "AMS_MT_blend"
    bl_label = "블렌드"

    def draw(self, context):
        yp = yp_of(context)
        channel = active_channel(yp)
        data = yp.layers[yp.active_layer_index].channels[channel]
        prop = blend_prop(yp, channel)
        current = getattr(data, prop)
        flow = self.layout.column_flow(columns=2)
        for item in data.bl_rna.properties[prop].enum_items:
            flow.operator(
                "ams.set_blend", text=item.name,
                icon="CHECKMARK" if item.identifier == current else "BLANK1").blend = item.identifier


class AMS_PT_opacity(bpy.types.Panel):
    bl_idname = "AMS_PT_opacity"
    bl_label = "불투명도"
    bl_space_type = "TEXT_EDITOR"
    bl_region_type = "WINDOW"
    bl_options = {"INSTANCED"}

    def draw(self, context):
        yp = yp_of(context)
        _draw_opacity(self.layout, yp, yp.layers[yp.active_layer_index])


class AMS_MT_add_mask(bpy.types.Menu):
    bl_idname = "AMS_MT_add_mask"
    bl_label = "마스크 추가"

    def draw(self, context):
        self.layout.operator("ams.add_mask", text="검정 마스크").kind = "BLACK"
        self.layout.operator("ams.add_mask", text="흰 마스크").kind = "WHITE"


class AMS_MT_effects(bpy.types.Menu):
    bl_idname = "AMS_MT_effects"
    bl_label = "효과"

    def draw(self, context):
        layout = self.layout
        layout.label(text="선택 레이어의 마스크에 효과")
        layout.operator_menu_enum(
            "ams.add_layer_effect", "kind", text="색 효과 추가", icon="COLOR")
        for kind, text in (("EDGE_DETECT", "모서리 마모"), ("AO", "틈새 때"),
                           ("NOISE", "얼룩 (노이즈)"), ("VORONOI", "셀 무늬")):
            layout.operator("ams.add_mask", text=text).kind = kind
        yp = yp_of(context)
        if yp and yp.layers:
            index = yp.active_layer_index
            mask = active_mask_index(yp.layers[index])
            if mask >= 0:
                layout.separator()
                button = layout.operator("ams.invert_mask", text="선택 마스크 반전")
                button.layer_index, button.mask_index = index, mask
        layout.separator()
        layout.operator_menu_enum("ams.effect_layer", "kind", text="효과 레이어 만들기")


class AMS_MT_smart(bpy.types.Menu):
    bl_idname = "AMS_MT_smart"
    bl_label = "스마트 머티리얼"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator("ams.smart_picker", text="스마트 머티리얼 (미리보기)…", icon="MATERIAL")
        layout.label(text="위에 얹기 (원본은 그대로)")
        for mat in bpy.data.materials:
            if obj and mat != obj.active_material and not mat.is_grease_pencil:
                icon = mat.preview.icon_id if mat.preview else 0
                args = {"icon_value": icon} if icon else {"icon": "MATERIAL"}
                layout.operator("ams.dock_stack", text=mat.name, **args).name = mat.name
        layout.separator()
        layout.operator_context = "INVOKE_DEFAULT"
        layout.operator("ams.texture_material", text="텍스처 폴더에서…", icon="TEXTURE").target = "ON_TOP"
        layout.menu("AMS_MT_mixed", text="믹스 머티리얼 바로 적용")


class AMS_MT_layer(bpy.types.Menu):
    bl_idname = "AMS_MT_layer"
    bl_label = "레이어"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"
        yp = yp_of(context)
        index = yp.active_layer_index
        for action, text, _ in LAYER_ACTIONS:
            layout.operator("ams.layer_action", text=text).action = action
        layout.separator()
        layout.operator("ams.add_mask", text="검정 마스크 추가").kind = "BLACK"
        layout.operator("ams.add_mask", text="흰 마스크 추가").kind = "WHITE"
        mask = active_mask_index(yp.layers[index])
        if mask >= 0:
            layout.prop(yp.layers[index].masks[mask], "enable", text="마스크 켜기")
            for idname, text in (("ams.invert_mask", "마스크 반전"), ("ams.remove_mask", "마스크 삭제")):
                button = layout.operator(idname, text=text)
                button.layer_index, button.mask_index = index, mask


# ---------------------------------------------------------------- Properties - Fill / Paint

def draw_properties(layout, context):
    if not ams._ucupaint_ready():
        layout.label(text="Ucupaint 애드온을 켜주세요", icon="ERROR")
        return
    yp = yp_of(context)
    if yp is None or not yp.layers:
        obj = context.active_object
        layout.label(text="활성 Ucupaint 레이어가 없습니다", icon="INFO")
        layout.label(text="슬롯은 서로 겹치지 않습니다")
        if obj is not None and obj.type == "MESH" and len(obj.material_slots) > 1:
            layout.label(text="레이어로 바꾸면 겹칠 수 있어요")
            layout.label(text="원래 슬롯으로 되돌릴 수 있습니다", icon="LOOP_BACK")
            layout.operator(
                "ams.convert_material_slots", text="슬롯을 겹치는 레이어로 변환",
                icon="NODE_MATERIAL")
        else:
            layout.label(text="필 레이어를 추가하면 겹쳐 칠할 수 있어요")
            button = layout.operator("ams.color_layer", text="레이어 스택 준비", icon="ADD")
            button.target = "NEW"
        return
    common = ams._uc("common")
    index = yp.active_layer_index
    layer = yp.layers[index]
    mask_index = active_mask_index(layer)
    brush = context.tool_settings.image_paint.brush
    if getattr(context.scene, "atlas_polygon_fill_active", False):
        _draw_polygon_fill(layout, context.scene)
    if mask_index >= 0:
        _draw_mask(layout, context, layer, mask_index, brush)
        return
    title = {"IMAGE": "PAINT", "COLOR": "FILL", "GROUP": "FOLDER"}.get(layer.type, layer.type)
    layout.label(text=f"PROPERTIES - {title}   ·   {layer.name}")
    ams.smart().draw_settings(layout, context, layer)
    _draw_opacity(layout.box(), yp, layer)
    _draw_effects(layout, context, yp, layer)
    box = layout.box()
    box.label(text="MATERIAL")
    flow = box.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
    for i, root in enumerate(yp.channels):
        flow.prop(layer.channels[i], "enable", text=_short(root.name), toggle=True)
    if layer.type == "COLOR":
        source = common.get_layer_source(layer)
        if source is not None:
            box.label(text="Base Color")
            box.prop(source.outputs[0], "default_value", text="")
        for i, root in enumerate(yp.channels):
            data = layer.channels[i]
            if root.name not in {"Metallic", "Roughness"} or not data.enable:
                continue
            if data.override:
                box.prop(*ams.value_target(data, "override_value"), text=root.name, slider=True)
            else:
                box.prop(data, "override", text=f"{root.name} 값 따로 지정", toggle=True)
    elif layer.type == "IMAGE":
        source = common.get_layer_source(layer)
        if source and ams._painted(source.image):
            _draw_brush(box, brush, color=True)
        else:
            ams.AMS_PT_layers._mapping(layout, layer)


def _draw_opacity(layout, yp, layer):
    """Whole layer opacity, then opacity and blend of the channel shown in the stack."""
    channel = active_channel(yp)
    name = CHANNEL_LABELS.get(yp.channels[channel].name, yp.channels[channel].name)
    layout.prop(*ams.value_target(layer, "intensity_value"), text="불투명도 (레이어 전체)", slider=True)
    data = layer.channels[channel]
    if not data.enable:
        layout.label(text=f"이 레이어는 {name}를 바꾸지 않습니다")
        return
    layout.prop(*ams.value_target(data, "intensity_value"), text=f"불투명도 ({name}만)", slider=True)
    layout.prop(data, blend_prop(yp, channel), text="블렌드")


def _draw_effects(layout, context, yp, layer):
    """Color adjustments of the shown channel, each with its values, on/off and delete."""
    root = yp.channels[active_channel(yp)]
    if root.type == "NORMAL":
        return
    channel = layer.channels[active_channel(yp)]
    box = layout.box()
    box.label(text=f"효과 · {CHANNEL_LABELS.get(root.name, root.name)}")
    box.operator_menu_enum("ams.add_layer_effect", "kind", text="+ 효과 추가", icon="ADD")
    for index, modifier in enumerate(channel.modifiers):
        item = box.box()
        row = item.row(align=True)
        row.prop(modifier, "enable", text=modifier.name, toggle=True)
        row.operator("ams.remove_layer_effect", text="", icon="X").index = index
        tree = ams._uc("subtree").get_mod_tree(modifier)
        if tree is not None:
            body = item.column()
            body.active = modifier.enable
            ams._uc("Modifier").draw_modifier_properties(
                context, root.type, tree.nodes, modifier, channel, body)


def _draw_polygon_fill(layout, scene):
    """Painter shows the fill mode and grayscale in Properties while 4 is on."""
    layout.label(text="PROPERTIES - POLYGON FILL")
    box = layout.box()
    box.column(align=True).prop(scene, "atlas_polygon_fill_mode", expand=True)
    box.prop(scene, "atlas_polygon_fill_value", text="Color", slider=True)
    row = box.row(align=True)
    row.operator("ams.brush_value", text="흰색").value = 1.0
    row.operator("ams.brush_value", text="검정").value = 0.0
    row.operator("paint.atlas_polygon_fill_flip", text="X", icon="ARROW_LEFTRIGHT")
    row = box.row(align=True)
    row.prop(scene, "atlas_polygon_fill_visible_only")
    row.prop(scene, "atlas_polygon_fill_bleed", text="Bleed")


def _draw_brush(layout, brush, color):
    if brush is None:
        layout.label(text="칠하기를 시작하면 브러시가 나옵니다", icon="INFO")
        return
    if color:
        layout.template_color_picker(brush, "color", value_slider=True)
        layout.prop(brush, "color", text="Color")
    column = layout.column(align=True)
    column.prop(brush, "size", text="Size")
    column.prop(brush, "strength", text="Flow")


def _draw_mask(layout, context, layer, mask_index, brush):
    mask = layer.masks[mask_index]
    layout.label(text=f"PROPERTIES - MASK   ·   {mask.name}")
    ams.smart().draw_settings(layout, context, layer)
    box = layout.box()
    row = box.row(align=True)
    row.prop(mask, "enable", text="마스크 켜기", toggle=True)
    button = row.operator("ams.invert_mask", text="반전")
    button.layer_index, button.mask_index = yp_of(context).active_layer_index, mask_index
    box.prop(*ams.value_target(mask, "intensity_value"), text="마스크 불투명도", slider=True)
    if mask.type != "IMAGE":
        box.label(text="자동 모양 마스크 (칠할 수 없음)", icon="INFO")
        return
    row = box.row(align=True)
    row.operator("ams.brush_value", text="흰 (보이기)").value = 1.0
    row.operator("ams.brush_value", text="검정 (숨기기)").value = 0.0
    _draw_brush(box, brush, color=False)
    row = box.row(align=True)
    row.label(text="전체")
    row.operator("ams.fill", text="보이기").value = 1.0
    row.operator("ams.fill", text="숨기기").value = 0.0
    row = box.row(align=True)
    row.label(text="선택 면")
    for text, value in (("보이기", 1.0), ("숨기기", 0.0)):
        button = row.operator("ams.fill", text=text)
        button.value, button.selected_only = value, True


class _Properties:
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_label = "Properties - Fill / Paint"
    # Header-less panels are drawn first, so this stays above the other dock panels.
    bl_options = {"HIDE_HEADER"}
    bl_order = -100

    def draw(self, context):
        draw_properties(self.layout, context)


class AMS_PT_properties_material(_Properties, bpy.types.Panel):
    bl_idname = "AMS_PT_properties_material"
    bl_context = "material"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.type == "MESH")


class AMS_PT_properties_dock(_Properties, bpy.types.Panel):
    bl_idname = "AMS_PT_properties_dock"
    bl_context = "physics"

    @classmethod
    def poll(cls, context):
        # The painter add-on's own dock is hidden on this screen (atlas_painter_toolbar).
        return is_dock(context.screen)


def _draw_view_header(self, context):
    if not is_dock(context.screen):
        return
    self.layout.operator("ams.assets_panel", text="ASSETS", icon="MATERIAL")
    yp = ams._active_yp(context)
    if yp is None:
        return
    shown = viewed_channel(yp)
    name = "Material" if shown < 0 else CHANNEL_LABELS.get(
        yp.channels[shown].name, yp.channels[shown].name)
    self.layout.menu("AMS_MT_view_channel", text=name, icon="SHADING_TEXTURE")


# ---------------------------------------------------------------- the Painter screen

def _area_context(window, area):
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    override = {"window": window, "screen": window.screen, "area": area}
    if region is not None:
        override["region"] = region
    return bpy.context.temp_override(**override)


def _split(window, area, direction, factor):
    """Split and return both halves. Their positions are only valid on the next tick."""
    screen = window.screen
    before = {a.as_pointer() for a in screen.areas}
    with _area_context(window, area):
        bpy.ops.screen.area_split(direction=direction, factor=factor)
    new = next(a for a in screen.areas if a.as_pointer() not in before)
    return area, new


def _close(window, area):
    with _area_context(window, area):
        bpy.ops.screen.area_close()


def dock_area(screen):
    if not is_dock(screen):
        return None
    return next((a for a in screen.areas
                 if a.type == "TEXT_EDITOR" and a.spaces.active.text is None), None)


def _as_dock(window, area, scale):
    area.type = "TEXT_EDITOR"
    space = area.spaces.active
    space.text = None
    for name in ("show_region_header", "show_region_footer", "show_region_ui"):
        if hasattr(space, name):
            setattr(space, name, False)
    window.screen[DOCK_TAG] = True
    area.tag_redraw()


def add_dock(window, state):
    """Give the window's screen a 3D view, a 2D view, properties and the layer stack.

    Call once per UI tick until it returns True (split areas get their position a tick late).
    """
    screen = window.screen
    scale = bpy.context.preferences.system.ui_scale
    if dock_area(screen) is not None:
        return True
    if "halves" in state:
        pointers, direction = state.pop("halves")
        halves = [a for a in screen.areas if a.as_pointer() in pointers]
        # The stack goes right of the properties, or above them when the column is narrow.
        host = max(halves, key=lambda a: a.x if direction == "VERTICAL" else a.y)
        _as_dock(window, host, scale)
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.type = "MATERIAL"
            area.tag_redraw()
        return True
    views = [a for a in screen.areas if a.type == "VIEW_3D"]
    if not views:
        return False
    main = max(views, key=lambda a: a.width * a.height)
    if not any(a.type == "IMAGE_EDITOR" for a in screen.areas) and main.width > 700 * scale:
        main, right = _split(window, main, "VERTICAL", 0.55)
        right.type = "IMAGE_EDITOR"
        right.spaces.active.show_region_ui = False
    panels = [a for a in screen.areas if a.type == "PROPERTIES"]
    if panels:
        side = max(panels, key=lambda a: a.x + a.width)
        # The physics tab is empty apart from our panel, so it reads like Painter's
        # Properties window. Material and the other tabs stay one click away.
        try:
            side.spaces.active.context = "PHYSICS"
        except TypeError:
            side.spaces.active.context = "MATERIAL"
        if side.width >= 620 * scale:
            direction, factor = "VERTICAL", 0.5
        else:
            direction, factor = "HORIZONTAL", 0.6
    else:
        side, direction, factor = main, "VERTICAL", 0.72
    state["halves"] = ({a.as_pointer() for a in _split(window, side, direction, factor)}, direction)
    return False


def _prepare_plain_screen(window):
    """Work on our own workspace named "Painter", copied from the default layout."""
    existing = bpy.data.workspaces.get("Painter")
    if existing is not None:
        window.workspace = existing
        return True
    layout = bpy.data.workspaces.get("Layout")
    if layout is not None and window.workspace != layout:
        window.workspace = layout
        return False  # copy it on the next tick, once it is on screen
    before = set(bpy.data.workspaces)
    with _area_context(window, window.screen.areas[0]):
        bpy.ops.workspace.duplicate()
    for workspace in set(bpy.data.workspaces) - before:
        workspace.name = "Painter"
        window.workspace = workspace
    return True


def open_painter_installed():
    """Entering painter mode with this extension swaps the object's material for its own,
    and it brings a second layer list, so its mode is not used when it is installed."""
    import addon_utils

    return any(module.__name__.rpartition(".")[2] == "open_painter"
               for module in addon_utils.modules(refresh=False))


class AMS_OT_painter_screen(bpy.types.Operator):
    """Painter 방식 화면: 3D·2D 뷰, 속성, 레이어 스택"""
    bl_idname = "ams.painter_screen"
    bl_label = "Painter 레이어 화면 열기"

    def execute(self, context):
        window = context.window
        if window is None:
            return {"CANCELLED"}
        painter = "enter_substance_mode" in dir(bpy.ops.paint) \
            and hasattr(context.scene, "substance_painter_mode") and not open_painter_installed()
        if painter and not context.scene.substance_painter_mode:
            bpy.ops.paint.enter_substance_mode()
        if not painter and hasattr(context.scene, "substance_painter_mode"):
            # Switches on that add-on's Painter keys only; the screen stays ours.
            context.scene.substance_painter_mode = True
        state = {"tries": 0, "areas": None, "plain": not painter}

        def step():
            state["tries"] += 1
            if state["plain"]:
                state["plain"] = not _prepare_plain_screen(window)
                return 0.4
            screen = window.screen
            # Wait until the painter add-on has stopped rearranging its panes.
            areas = tuple(sorted((a.type, a.width, a.height) for a in screen.areas))
            if areas != state["areas"] and state["tries"] < 20:
                state["areas"] = areas
                return 0.7
            try:
                if not painter:
                    for kind in ("DOPESHEET_EDITOR", "OUTLINER"):
                        extra = next((a for a in screen.areas if a.type == kind), None)
                        if extra is not None and dock_area(screen) is None:
                            _close(window, extra)
                            state["areas"] = None
                            return 0.3
                if not add_dock(window, state) and state["tries"] < 30:
                    return 0.3
                if not _sibling("atlas_painter_assets").add_panel(window, state) and state["tries"] < 40:
                    return 0.3
                _sibling("atlas_painter_toolbar").style(window, frame=True)
            except (RuntimeError, StopIteration) as exc:
                print("PAINTER_DOCK_ERR:", repr(exc))
            return None

        bpy.app.timers.register(step, first_interval=0.3)
        return {"FINISHED"}


CLASSES = (
    AMS_OT_dock_hover, AMS_OT_dock_event, AMS_OT_layer_action, AMS_OT_rename_layer, AMS_OT_set_blend,
    AMS_OT_view_channel, AMS_OT_dock_stack, AMS_OT_pick_channel, AMS_OT_painter_screen,
    AMS_MT_channels, AMS_MT_view_channel, AMS_MT_blend, AMS_MT_add_mask, AMS_MT_effects,
    AMS_MT_smart, AMS_MT_layer, AMS_PT_opacity, AMS_PT_properties_material,
    AMS_PT_properties_dock, AMS_OT_convert_material_slots,
    AMS_OT_add_layer_effect, AMS_OT_remove_layer_effect, AMS_OT_restore_material_slots,
    AMS_OT_leave_mask_view,
)

EVENTS = (
    ("LEFTMOUSE", "PRESS"), ("LEFTMOUSE", "DOUBLE_CLICK"), ("RIGHTMOUSE", "PRESS"),
    ("WHEELUPMOUSE", "PRESS"), ("WHEELDOWNMOUSE", "PRESS"),
)


_SIBLINGS = ("atlas_painter_toolbar", "atlas_painter_assets", "atlas_painter_keys")


def _sibling(name):
    """A part of this screen shipped next to this file (it imports this module)."""
    return importlib.import_module(name)


@bpy.app.handlers.persistent
def _on_change(*_args):
    wm = bpy.context.window_manager
    for window in wm.windows if wm else ():
        area = dock_area(window.screen)
        if area is not None:
            area.tag_redraw()


@bpy.app.handlers.persistent
def _on_load(_dummy):
    _textures.clear()
    _state["scroll"] = 0


def register():
    global _handle, _registered
    if _registered:
        return
    _registered = True
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_HT_header.append(_draw_view_header)
    ams.thumb_listeners.append(_drop_thumb)
    bpy.app.handlers.depsgraph_update_post.append(_on_change)
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.background:
        _handle = bpy.types.SpaceTextEditor.draw_handler_add(_draw, (), "WINDOW", "POST_PIXEL")
    config = bpy.context.window_manager.keyconfigs.addon
    if config is not None:
        keymap = config.keymaps.new(name="Text Generic", space_type="TEXT_EDITOR")
        for kind, value in EVENTS:
            item = keymap.keymap_items.new("ams.dock_event", kind, value, any=True)
            _keymaps.append((keymap, item))
        item = keymap.keymap_items.new("ams.dock_hover", "MOUSEMOVE", "ANY")
        _keymaps.append((keymap, item))
        for name, space in (("Image Paint", "EMPTY"), ("Object Mode", "EMPTY"),
                            ("3D View", "VIEW_3D"), ("Image", "IMAGE_EDITOR"),
                            ("Text Generic", "TEXT_EDITOR")):
            keymap = config.keymaps.new(name=name, space_type=space)
            item = keymap.keymap_items.new("ams.leave_mask_view", "M", "PRESS", head=True)
            _keymaps.append((keymap, item))
    # Imported under its add-on name too, like this module is by Material Studio.
    sys.modules.setdefault("atlas_painter_layers", sys.modules[__name__])
    for name in _SIBLINGS:
        module = _sibling(name)
        if module.apl is not sys.modules[__name__]:
            module = importlib.reload(module)  # an add-on update reloaded this module
        module.register()


def unregister():
    global _handle, _registered
    if not _registered:
        return
    _registered = False
    for name in _SIBLINGS:
        _sibling(name).unregister()
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    if _handle is not None:
        bpy.types.SpaceTextEditor.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    if _on_change in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_change)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if _drop_thumb in ams.thumb_listeners:
        ams.thumb_listeners.remove(_drop_thumb)
    bpy.types.VIEW3D_HT_header.remove(_draw_view_header)
    _textures.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

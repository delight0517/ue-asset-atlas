bl_info = {
    "name": "UE Asset Atlas Navigation Profiles",
    "author": "UE Asset Atlas contributors",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "Edit > Preferences > Add-ons",
    "description": "Optional Substance 3D Painter and ZBrush-style viewport gestures",
    "category": "3D View",
}

import bpy
from bpy.props import BoolProperty

_PACKAGE = __package__
_KEYMAP_ITEMS = []


def _prefs():
    addon = bpy.context.preferences.addons.get(_PACKAGE)
    return addon.preferences if addon else None


def _remove_keymaps():
    for keymap, item in reversed(_KEYMAP_ITEMS):
        try:
            keymap.keymap_items.remove(item)
        except (ReferenceError, RuntimeError):
            pass
    _KEYMAP_ITEMS.clear()


def _add_keymap_item(keymap, operator_id, mouse_button, *, alt=False):
    item = keymap.keymap_items.new(
        operator_id,
        type=mouse_button,
        value="PRESS",
        alt=alt,
    )
    _KEYMAP_ITEMS.append((keymap, item))


def _refresh_keymaps(_self=None, _context=None):
    _remove_keymaps()
    prefs = _prefs()
    if prefs is None or not (prefs.painter_texture_paint or prefs.zbrush_sculpt_pan):
        return

    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is None:
        return

    keymap = keyconfig.keymaps.new(
        name="3D View",
        space_type="VIEW_3D",
        region_type="WINDOW",
    )

    if prefs.painter_texture_paint:
        _add_keymap_item(keymap, "view3d.ua_painter_orbit", "LEFTMOUSE", alt=True)
        _add_keymap_item(keymap, "view3d.ua_painter_pan", "MIDDLEMOUSE", alt=True)
        _add_keymap_item(keymap, "view3d.ua_painter_zoom", "RIGHTMOUSE", alt=True)

    if prefs.zbrush_sculpt_pan:
        _add_keymap_item(keymap, "view3d.ua_zbrush_pan", "RIGHTMOUSE", alt=True)


class VIEW3D_OT_ua_painter_orbit(bpy.types.Operator):
    bl_idname = "view3d.ua_painter_orbit"
    bl_label = "Painter-style Orbit"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.mode == "PAINT_TEXTURE"

    def invoke(self, context, event):
        return bpy.ops.view3d.rotate("INVOKE_DEFAULT")


class VIEW3D_OT_ua_painter_pan(bpy.types.Operator):
    bl_idname = "view3d.ua_painter_pan"
    bl_label = "Painter-style Pan"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.mode == "PAINT_TEXTURE"

    def invoke(self, context, event):
        return bpy.ops.view3d.move("INVOKE_DEFAULT")


class VIEW3D_OT_ua_painter_zoom(bpy.types.Operator):
    bl_idname = "view3d.ua_painter_zoom"
    bl_label = "Painter-style Zoom"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.mode == "PAINT_TEXTURE"

    def invoke(self, context, event):
        return bpy.ops.view3d.zoom("INVOKE_DEFAULT")


class VIEW3D_OT_ua_zbrush_pan(bpy.types.Operator):
    bl_idname = "view3d.ua_zbrush_pan"
    bl_label = "ZBrush-style Sculpt Pan"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and context.mode == "SCULPT"

    def invoke(self, context, event):
        return bpy.ops.view3d.move("INVOKE_DEFAULT")


class UEASSETATLAS_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = _PACKAGE

    painter_texture_paint: BoolProperty(
        name="Substance 3D Painter navigation in Texture Paint",
        description="Alt + left/middle/right drag orbits, pans, and zooms in the 3D viewport",
        default=False,
        update=_refresh_keymaps,
    )
    zbrush_sculpt_pan: BoolProperty(
        name="ZBrush-style panning in Sculpt",
        description="Alt + right-drag pans the 3D viewport while in Sculpt mode",
        default=False,
        update=_refresh_keymaps,
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Optional viewport profiles (3D View only)")
        layout.prop(self, "painter_texture_paint")
        layout.prop(self, "zbrush_sculpt_pan")
        layout.separator()
        layout.label(text="Painter: Alt + LMB orbit, Alt + MMB pan, Alt + RMB zoom")
        layout.label(text="Sculpt: Alt + RMB pan, matching ZBrush Right-Click Navigation")


_CLASSES = (
    VIEW3D_OT_ua_painter_orbit,
    VIEW3D_OT_ua_painter_pan,
    VIEW3D_OT_ua_painter_zoom,
    VIEW3D_OT_ua_zbrush_pan,
    UEASSETATLAS_AddonPreferences,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    _refresh_keymaps()


def unregister():
    _remove_keymaps()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)

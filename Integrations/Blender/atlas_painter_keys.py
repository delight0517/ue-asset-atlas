"""Substance Painter controls that Blender lacks, only on the Painter (layer stack) screen.

The tool and channel keys (1 2 4 5 6 X [ ] C B M) come from substance_painter_mode,
which the Painter screen switches on. Here: Alt+mouse camera, F framing, Ctrl+right
drag brush size/hardness, Ctrl+Y redo and the layer stack keys. Registered by
atlas_painter_layers; every operator passes the event on anywhere else.
"""

import bpy
from bpy.props import StringProperty

import atlas_painter_layers as apl

_keymaps = []


def _on_painter_screen(context, *kinds):
    area = context.area
    return bool(area and area.type in kinds and context.screen and apl.is_dock(context.screen))


class AMS_OT_painter_nav(bpy.types.Operator):
    """Painter 카메라: Alt+왼쪽 회전, Alt+가운데 이동, Alt+오른쪽 확대, F 화면에 맞추기"""
    bl_idname = "ams.painter_nav"
    bl_label = "Painter 카메라"

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        return _on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")

    def invoke(self, context, event):
        flat = context.area.type == "IMAGE_EDITOR"
        if self.action == "FRAME":
            if flat:
                bpy.ops.image.view_all(fit_view=True)
            else:
                bpy.ops.view3d.view_selected("INVOKE_DEFAULT")
        elif self.action == "ROTATE":
            if flat:
                return {"PASS_THROUGH"}
            bpy.ops.view3d.rotate("INVOKE_DEFAULT")
        elif self.action == "PAN":
            (bpy.ops.image.view_pan if flat else bpy.ops.view3d.move)("INVOKE_DEFAULT")
        else:
            (bpy.ops.image.view_zoom if flat else bpy.ops.view3d.zoom)("INVOKE_DEFAULT")
        return {"FINISHED"}


class AMS_OT_painter_brush_size(bpy.types.Operator):
    """Ctrl+오른쪽 드래그: 좌우는 브러시 크기, 상하는 경도"""
    bl_idname = "ams.painter_brush_size"
    bl_label = "Painter 브러시 크기/경도"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(_on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")
                    and obj and obj.mode == "TEXTURE_PAINT"
                    and context.tool_settings.image_paint.brush)

    def invoke(self, context, event):
        paint = context.tool_settings.image_paint
        self.brush = paint.brush
        unified = getattr(paint, "unified_paint_settings", None)
        self.sized = unified if unified is not None and unified.use_unified_size else self.brush
        self.start = (event.mouse_x, event.mouse_y, self.sized.size, self.brush.hardness)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        x, y, size, hardness = self.start
        if event.type == "MOUSEMOVE":
            self.sized.size = max(1, min(5000, round(size * 2 ** ((event.mouse_x - x) / 240))))
            self.brush.hardness = max(0.0, min(1.0, hardness + (event.mouse_y - y) / 240))
            context.workspace.status_text_set(
                f"크기 {self.sized.size}px   경도 {self.brush.hardness:.2f}")
            return {"RUNNING_MODAL"}
        if event.type == "ESC":
            self.sized.size, self.brush.hardness = size, hardness
        elif not (event.type == "RIGHTMOUSE" and event.value == "RELEASE"):
            return {"RUNNING_MODAL"}
        context.workspace.status_text_set(None)
        context.area.tag_redraw()
        return {"FINISHED"}


class AMS_OT_painter_tool(bpy.types.Operator):
    """1 붓, 2 지우개 (마스크에서는 흰색/검정으로 칠하기)"""
    bl_idname = "ams.painter_tool"
    bl_label = "Painter 도구"
    bl_options = {"REGISTER", "UNDO"}

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(_on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")
                    and obj and obj.mode == "TEXTURE_PAINT"
                    and "painter_shortcut" in dir(bpy.ops.paint)
                    and context.scene.substance_painter_mode)

    def execute(self, context):
        yp = apl.yp_of(context)
        mask = bool(yp and yp.layers
                    and apl.active_mask_index(yp.layers[yp.active_layer_index]) >= 0)
        # On a mask the eraser is black paint: erasing alpha would break the mask image.
        result = bpy.ops.paint.painter_shortcut(
            action="TOOL_PAINT" if mask else self.action)
        if mask and "FINISHED" in result:
            apl.ams._brush_color(context, (0.0 if self.action == "TOOL_ERASER" else 1.0,) * 3)
        context.area.tag_redraw()
        return result


class AMS_OT_painter_layer_key(bpy.types.Operator):
    """레이어 스택 단축키: Delete 삭제, Ctrl+D 복제, Ctrl+G 폴더로 묶기"""
    bl_idname = "ams.painter_layer_key"
    bl_label = "Painter 레이어 단축키"

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return bool(_on_painter_screen(context, "TEXT_EDITOR") and space.text is None
                    and apl.yp_of(context) and apl.yp_of(context).layers)

    def execute(self, context):
        return bpy.ops.ams.layer_action("EXEC_DEFAULT", True, action=self.action)


class AMS_OT_painter_redo(bpy.types.Operator):
    """Ctrl+Y: 다시 실행"""
    bl_idname = "ams.painter_redo"
    bl_label = "Painter 다시 실행"

    @classmethod
    def poll(cls, context):
        return _on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR", "TEXT_EDITOR")

    def execute(self, context):
        return bpy.ops.ed.redo() if bpy.ops.ed.redo.poll() else {"CANCELLED"}


CLASSES = (AMS_OT_painter_nav, AMS_OT_painter_brush_size, AMS_OT_painter_tool,
           AMS_OT_painter_layer_key, AMS_OT_painter_redo)

# keymap name, space, operator, event, modifiers, action
_VIEW_MAPS = (("Image Paint", "EMPTY"), ("Object Mode", "EMPTY"), ("3D View", "VIEW_3D"),
              ("Image", "IMAGE_EDITOR"))
_BINDINGS = (
    ("ams.painter_nav", "LEFTMOUSE", {"alt": True}, "ROTATE"),
    ("ams.painter_nav", "MIDDLEMOUSE", {"alt": True}, "PAN"),
    ("ams.painter_nav", "RIGHTMOUSE", {"alt": True}, "ZOOM"),
    ("ams.painter_nav", "F", {}, "FRAME"),
    ("ams.painter_brush_size", "RIGHTMOUSE", {"ctrl": True}, None),
    ("ams.painter_redo", "Y", {"ctrl": True}, None),
    # Blender's own 1 and 2 toggle face/vertex masking in paint mode; Painter's win here.
    ("ams.painter_tool", "ONE", {}, "TOOL_PAINT"),
    ("ams.painter_tool", "TWO", {}, "TOOL_ERASER"),
)
_LAYER_BINDINGS = (("DEL", {}, "DELETE"), ("D", {"ctrl": True}, "DUPLICATE"),
                   ("G", {"ctrl": True}, "GROUP"))


def _bind(config, name, space, operator, kind, modifiers, action):
    keymap = config.keymaps.new(name=name, space_type=space)
    item = keymap.keymap_items.new(operator, kind, "PRESS", head=True, **modifiers)
    if action:
        item.properties.action = action
    _keymaps.append((keymap, item))


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    config = bpy.context.window_manager.keyconfigs.addon
    if config is None:
        return
    for name, space in _VIEW_MAPS:
        for binding in _BINDINGS:
            _bind(config, name, space, *binding)
    for kind, modifiers, action in _LAYER_BINDINGS:
        _bind(config, "Text Generic", "TEXT_EDITOR", "ams.painter_layer_key",
              kind, modifiers, action)
    _bind(config, "Text Generic", "TEXT_EDITOR", "ams.painter_redo", "Y", {"ctrl": True}, None)


def unregister():
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

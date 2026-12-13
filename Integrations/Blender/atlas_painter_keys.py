"""Substance Painter controls that Blender lacks, only on the Painter (layer stack) screen.

Some tool and channel keys (X [ ] C B M F8 F9 Y U I) come from substance_painter_mode,
which the Painter screen switches on. Here: the tools 1-6 and P, Alt+mouse camera, F
framing, Ctrl drags (size/hardness, flow/rotation), Shift lines, S stencil, L symmetry,
D lazy mouse, F1-F6/F10/Tab view keys, Ctrl+Shift+E export, Ctrl+Y redo and the layer
stack keys. Registered by atlas_painter_layers; every operator passes the event on
anywhere else.
"""

import math

import bpy
from bpy.props import StringProperty

import atlas_painter_assets as assets
import atlas_painter_layers as apl
import atlas_painter_toolbar as toolbar

try:  # Procreate style brush tips, installed next to these add-ons on some machines
    import atlas_procreate_brushes as apb
except ImportError:
    apb = None

_keymaps = []
_state = {"anchor": None, "axis": "x", "picking": False}


def _on_painter_screen(context, *kinds):
    area = context.area
    return bool(area and area.type in kinds and context.screen and apl.is_dock(context.screen))


def _painting(context):
    obj = context.active_object
    return bool(_on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")
                and obj and obj.mode == "TEXTURE_PAINT"
                and context.tool_settings.image_paint.brush)


def _unified(context, prop, use):
    paint = context.tool_settings.image_paint
    unified = getattr(paint, "unified_paint_settings", None)
    return unified if unified is not None and getattr(unified, use) else paint.brush


def _stencil_slots(brush):
    """(position, size, texture slot) attribute names of the stencils the brush shows."""
    slots = []
    if brush is None:
        return slots
    if brush.mask_texture is not None and brush.mask_texture_slot.mask_map_mode == "STENCIL":
        slots.append(("mask_stencil_pos", "mask_stencil_dimension", "mask_texture_slot"))
    if brush.texture is not None and brush.texture_slot.map_mode == "STENCIL":
        slots.append(("stencil_pos", "stencil_dimension", "texture_slot"))
    return slots


class _Drag:
    """Modal mouse drag: `begin`, `move(dx, dy)` until the button is released, Esc undoes."""

    def invoke(self, context, event):
        self.button = event.type
        self.origin = (event.mouse_x, event.mouse_y)
        if self.begin(context, event) is False:
            return {"PASS_THROUGH"}
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            self.move(context, event, event.mouse_x - self.origin[0],
                      event.mouse_y - self.origin[1])
            return {"RUNNING_MODAL"}
        if event.type == "ESC":
            self.restore()
        elif not (event.type == self.button and event.value == "RELEASE"):
            return {"RUNNING_MODAL"}
        context.workspace.status_text_set(None)
        context.area.tag_redraw()
        return {"FINISHED"}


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


class AMS_OT_painter_snap_rotate(_Drag, bpy.types.Operator):
    """Alt+Shift+왼쪽 드래그: 카메라를 90도씩 돌리기"""
    bl_idname = "ams.painter_snap_rotate"
    bl_label = "Painter 90도 회전"

    @classmethod
    def poll(cls, context):
        return _on_painter_screen(context, "VIEW_3D")

    def begin(self, context, event):
        self.view = context.space_data.region_3d
        self.start = self.view.view_rotation.copy()
        self.size = (context.region.width, context.region.height)

    def move(self, context, event, dx, dy):
        import substance_painter_mode as painter

        if self.view.view_perspective == "CAMERA":
            self.view.view_perspective = "PERSP"
        self.view.view_rotation = painter._painter_camera_snap_rotation(
            self.start, dx, dy, *self.size)
        context.area.tag_redraw()

    def restore(self):
        self.view.view_rotation = self.start


class AMS_OT_painter_environment(_Drag, bpy.types.Operator):
    """Ctrl+Shift+오른쪽 드래그: 환경(조명) 돌리기"""
    bl_idname = "ams.painter_environment"
    bl_label = "Painter 환경 회전"

    @classmethod
    def poll(cls, context):
        return _on_painter_screen(context, "VIEW_3D")

    def begin(self, context, event):
        self.shading = context.space_data.shading
        self.start = self.shading.studiolight_rotate_z

    def move(self, context, event, dx, dy):
        turn = 2 * math.pi
        self.shading.studiolight_rotate_z = (self.start + dx / 120 + math.pi) % turn - math.pi
        context.area.tag_redraw()

    def restore(self):
        self.shading.studiolight_rotate_z = self.start


class AMS_OT_painter_brush_size(_Drag, bpy.types.Operator):
    """Ctrl+오른쪽 드래그: 크기/경도. Ctrl+왼쪽 드래그: 흐름/회전"""
    bl_idname = "ams.painter_brush_size"
    bl_label = "Painter 브러시 조절"

    # "" size and hardness, "FLOW" flow and rotation. SKIP_SAVE: a key without a value must
    # not get the value of the previous drag.
    action: StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _painting(context)

    def begin(self, context, event):
        self.brush = context.tool_settings.image_paint.brush
        self.sized = _unified(context, "size", "use_unified_size")
        self.flow = _unified(context, "strength", "use_unified_strength")
        self.start = (self.sized.size, self.brush.hardness, self.flow.strength,
                      self.brush.texture_slot.angle, self.brush.mask_texture_slot.angle)

    def move(self, context, event, dx, dy):
        size, hardness, strength, angle, mask_angle = self.start
        if self.action == "FLOW":
            self.flow.strength = max(0.0, min(1.0, strength + dx / 300))
            turn = 2 * math.pi
            self.brush.texture_slot.angle = (angle + math.radians(dy)) % turn
            self.brush.mask_texture_slot.angle = (mask_angle + math.radians(dy)) % turn
            text = (f"흐름 {self.flow.strength:.2f}   "
                    f"회전 {math.degrees(self.brush.texture_slot.angle):.0f}°")
        else:
            self.sized.size = max(1, min(5000, round(size * 2 ** (dx / 240))))
            self.brush.hardness = max(0.0, min(1.0, hardness + dy / 240))
            text = f"크기 {self.sized.size}px   경도 {self.brush.hardness:.2f}"
        context.workspace.status_text_set(text)

    def restore(self):
        (self.sized.size, self.brush.hardness, self.flow.strength,
         self.brush.texture_slot.angle, self.brush.mask_texture_slot.angle) = self.start


class AMS_OT_painter_brush_alpha(_Drag, bpy.types.Operator):
    """Shift+오른쪽 드래그: 좌우는 브러시 알파(불투명도), 상하는 간격(Spacing)"""
    bl_idname = "ams.painter_brush_alpha"
    bl_label = "Painter 브러시 알파/간격"

    @classmethod
    def poll(cls, context):
        return _painting(context)

    def begin(self, context, event):
        self.brush = context.tool_settings.image_paint.brush
        self.target = _unified(context, "strength", "use_unified_strength")
        self.start = (self.target.strength, self.brush.spacing)

    def move(self, context, event, dx, dy):
        strength, spacing = self.start
        self.target.strength = max(0.01, min(1.0, strength + dx / 240))
        self.brush.spacing = max(1, min(200, round(spacing + dy / 4)))
        context.workspace.status_text_set(
            f"브러시 알파 {self.target.strength:.2f}   간격 {self.brush.spacing}%")

    def restore(self):
        self.target.strength, self.brush.spacing = self.start


class AMS_OT_painter_stencil_key(bpy.types.Operator):
    """S 를 누른 채 왼쪽/가운데/오른쪽 드래그: 스텐실 회전/이동/크기 (Shift: 90도씩)"""
    bl_idname = "ams.painter_stencil_key"
    bl_label = "Painter 스텐실 조절"

    ACTIONS = {"LEFTMOUSE": "ROTATE", "MIDDLEMOUSE": "PAN", "RIGHTMOUSE": "SCALE"}

    @classmethod
    def poll(cls, context):
        return _painting(context)

    def invoke(self, context, event):
        self.brush = context.tool_settings.image_paint.brush
        self.slots = _stencil_slots(self.brush)
        if not self.slots:
            return {"PASS_THROUGH"}  # Blender's own S (colour sampling)
        self.button, self.held = None, True
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "S":
            if event.value == "RELEASE":
                self.held = False
        elif self.button is None:
            if event.type in self.ACTIONS and event.value == "PRESS":
                self.begin(event)
            else:
                return {"PASS_THROUGH"}
        elif event.type == "MOUSEMOVE":
            self.move(context, event, event.mouse_x - self.origin[0],
                      event.mouse_y - self.origin[1])
        elif event.type == "ESC":
            self.restore()
            self.button, self.held = None, False
        elif event.type == self.button and event.value == "RELEASE":
            self.button = None
        if self.held or self.button is not None:
            return {"RUNNING_MODAL"}
        context.area.tag_redraw()
        return {"FINISHED"}

    def begin(self, event):
        self.button, self.action = event.type, self.ACTIONS[event.type]
        self.origin = (event.mouse_x, event.mouse_y)
        self.start = [(tuple(getattr(self.brush, pos)), tuple(getattr(self.brush, size)),
                       getattr(self.brush, slot).angle) for pos, size, slot in self.slots]
        self.mouse = (event.mouse_region_x, event.mouse_region_y)

    def move(self, context, event, dx, dy):
        for (pos, size, slot), (at, extent, angle) in zip(self.slots, self.start):
            if self.action == "PAN":
                setattr(self.brush, pos, (at[0] + dx, at[1] + dy))
            elif self.action == "SCALE":
                factor = 2 ** (dx / 200)
                setattr(self.brush, size, (extent[0] * factor, extent[1] * factor))
            else:
                before = math.atan2(self.mouse[1] - at[1], self.mouse[0] - at[0])
                now = math.atan2(self.mouse[1] + dy - at[1], self.mouse[0] + dx - at[0])
                turned = (angle + now - before) % (2 * math.pi)
                if event.shift:
                    turned = round(turned / (math.pi / 2)) * (math.pi / 2) % (2 * math.pi)
                getattr(self.brush, slot).angle = turned
        context.area.tag_redraw()

    def restore(self):
        for (pos, size, slot), (at, extent, angle) in zip(self.slots, self.start):
            setattr(self.brush, pos, at)
            setattr(self.brush, size, extent)
            getattr(self.brush, slot).angle = angle


class AMS_OT_painter_anchor(bpy.types.Operator):
    """붓질 시작 위치를 기억해 Shift+클릭 직선의 출발점으로 씁니다"""
    bl_idname = "ams.painter_anchor"
    bl_label = "Painter 직선 출발점"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return _painting(context)

    def invoke(self, context, event):
        _state["anchor"] = (context.area.as_pointer(), event.mouse_region_x, event.mouse_region_y)
        return {"PASS_THROUGH"}


class AMS_OT_painter_line(bpy.types.Operator):
    """Shift+클릭/드래그: 직선 칠하기 (Ctrl 함께: 15도 간격)"""
    bl_idname = "ams.painter_line"
    bl_label = "Painter 직선"

    @classmethod
    def poll(cls, context):
        return _painting(context) and not getattr(context.scene, "atlas_polygon_fill_active", False)

    def invoke(self, context, event):
        self.press = (event.mouse_region_x, event.mouse_region_y)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            return {"CANCELLED"}
        if not (event.type == "LEFTMOUSE" and event.value == "RELEASE"):
            return {"RUNNING_MODAL"}
        start, end = self.press, (event.mouse_region_x, event.mouse_region_y)
        anchor = _state["anchor"]
        if math.dist(start, end) < 6 and anchor and anchor[0] == context.area.as_pointer():
            start = anchor[1:]
        if event.ctrl:
            length = math.dist(start, end)
            step = math.radians(15)
            angle = round(math.atan2(end[1] - start[1], end[0] - start[0]) / step) * step
            end = (start[0] + math.cos(angle) * length, start[1] + math.sin(angle) * length)
        self.stroke(context, start, end)
        _state["anchor"] = (context.area.as_pointer(), *end)
        return {"FINISHED"}

    def stroke(self, context, start, end):
        brush = context.tool_settings.image_paint.brush
        size = _unified(context, "size", "use_unified_size").size
        gap = max(1.0, size * brush.spacing / 200)
        count = max(1, int(math.dist(start, end) / gap))
        points = []
        for i in range(count + 1):
            at = (start[0] + (end[0] - start[0]) * i / count,
                  start[1] + (end[1] - start[1]) * i / count)
            points.append({"name": "", "location": (0, 0, 0), "mouse": at, "mouse_event": at,
                           "pressure": 1.0, "size": size, "time": i * 0.01,
                           "is_start": i == 0, "x_tilt": 0.0, "y_tilt": 0.0})
        bpy.ops.paint.image_paint("EXEC_DEFAULT", stroke=points)


class AMS_OT_painter_tool(bpy.types.Operator):
    """1 붓, 2 지우개, 3 투영, 4 폴리곤 필, 5 문지르기, 6 복제 (마스크에서는 흰색/검정)"""
    bl_idname = "ams.painter_tool"
    bl_label = "Painter 도구"
    bl_options = {"REGISTER"}

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(_on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")
                    and obj and obj.mode == "TEXTURE_PAINT"
                    and "painter_shortcut" in dir(bpy.ops.paint)
                    and context.scene.substance_painter_mode)

    def execute(self, context):
        if self.action == "PROJECTION":
            return self.projection(context)
        toolbar.clear_stencil(context, "COLOR")  # leave the projection tool
        yp = apl.yp_of(context)
        mask = bool(yp and yp.layers
                    and apl.active_mask_index(yp.layers[yp.active_layer_index]) >= 0)
        # On a mask the eraser is black paint: erasing alpha would break the mask image.
        paint = self.action in {"TOOL_PAINT", "TOOL_ERASER"}
        result = bpy.ops.paint.painter_shortcut(
            action="TOOL_PAINT" if mask and paint else self.action)
        if mask and paint and "FINISHED" in result:
            apl.ams._brush_color(context, (0.0 if self.action == "TOOL_ERASER" else 1.0,) * 3)
        _redraw(context)
        return result

    def projection(self, context):
        bpy.ops.paint.painter_shortcut(action="TOOL_PAINT")
        texture = bpy.data.textures.get("Atlas Color Stencil")
        if texture is not None and texture.image is not None:
            toolbar.set_stencil(context, "COLOR", texture.image)
        else:
            bpy.ops.ams.painter_stencil("INVOKE_DEFAULT", slot="COLOR")
        _redraw(context)
        return {"FINISHED"}


def _redraw(context):
    for area in context.screen.areas:
        area.tag_redraw()


class AMS_OT_painter_pick(bpy.types.Operator):
    """P: 재질 피커 - 다음에 누른 곳의 색을 브러시 색으로"""
    bl_idname = "ams.painter_pick"
    bl_label = "Painter 색 집기"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(context.screen and apl.is_dock(context.screen)
                    and obj and obj.mode == "TEXTURE_PAINT")

    def invoke(self, context, event):
        if _state["picking"]:
            return {"CANCELLED"}
        _state["picking"] = True
        context.window.cursor_modal_set("EYEDROPPER")
        context.workspace.status_text_set("색을 집을 곳을 누르세요 (Esc 취소)")
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            area, region = assets.area_at(context.window, event.mouse_x, event.mouse_y)
            if area is not None and area.type in {"VIEW_3D", "IMAGE_EDITOR"}:
                at = (event.mouse_x - region.x, event.mouse_y - region.y)
                paint = context.tool_settings.image_paint
                brush, shared = paint.brush, getattr(paint, "unified_paint_settings", None)
                if shared is not None:
                    shared.color = brush.color
                with toolbar.area_override(context.window, area):
                    bpy.ops.paint.sample_color("EXEC_DEFAULT", location=at, merged=True)
                if shared is not None:  # Blender 5.3 samples into the shared colour
                    brush.color = shared.color
                _redraw(context)
        elif event.type not in {"ESC", "RIGHTMOUSE"}:
            return {"PASS_THROUGH"} if event.type == "MOUSEMOVE" else {"RUNNING_MODAL"}
        _state["picking"] = False
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)
        return {"FINISHED"}


class AMS_OT_painter_toggle(bpy.types.Operator):
    """L: 대칭 켜고 끄기, D: 부드러운 붓질(Lazy Mouse)"""
    bl_idname = "ams.painter_toggle"
    bl_label = "Painter 대칭 · Lazy"

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        return _painting(context)

    def execute(self, context):
        paint = context.tool_settings.image_paint
        if self.action == "LAZY":
            paint.brush.use_smooth_stroke = not paint.brush.use_smooth_stroke
            self.report({"INFO"}, "Lazy Mouse " + ("켬" if paint.brush.use_smooth_stroke else "끔"))
        else:
            used = next((a for a in "xyz" if getattr(paint, f"use_symmetry_{a}")), None)
            _state["axis"] = used or _state["axis"]
            setattr(paint, f"use_symmetry_{_state['axis']}", used is None)
            self.report({"INFO"}, f"대칭 {_state['axis'].upper()} " + ("켬" if used is None else "끔"))
        _redraw(context)
        return {"FINISHED"}


class AMS_OT_painter_camera(bpy.types.Operator):
    """F5 원근, F6 직교, F10 렌더 보기"""
    bl_idname = "ams.painter_camera"
    bl_label = "Painter 카메라 종류"

    action: StringProperty()

    @classmethod
    def poll(cls, context):
        return bool(context.screen and apl.is_dock(context.screen))

    def execute(self, context):
        for area in toolbar.views(context.screen, "VIEW_3D"):
            space = area.spaces.active
            if self.action == "RENDERED":
                space.shading.type = "MATERIAL" if space.shading.type == "RENDERED" else "RENDERED"
            else:
                space.region_3d.view_perspective = self.action
        _redraw(context)
        return {"FINISHED"}


class AMS_OT_painter_channel(bpy.types.Operator):
    """C / Shift+C: 다음/이전 채널 보기, M: 재질 보기"""
    bl_idname = "ams.painter_channel"
    bl_label = "Painter 채널 보기"

    action: StringProperty(options={"SKIP_SAVE"})  # NEXT, PREVIOUS, MATERIAL

    @classmethod
    def poll(cls, context):
        return bool(_on_painter_screen(context, "VIEW_3D", "IMAGE_EDITOR")
                    and apl.yp_of(context) and apl.yp_of(context).channels)

    def execute(self, context):
        scene, yp = context.scene, apl.yp_of(context)
        if getattr(scene, "substance_view_mode", "MATERIAL") != "MATERIAL":
            scene.substance_view_mode = "MATERIAL"  # leave a mesh map preview (B)
        count = len(yp.channels)
        shown = apl.viewed_channel(yp)
        if self.action == "NEXT":
            index = 0 if shown < 0 else (shown + 1) % count
        elif self.action == "PREVIOUS":
            index = count - 1 if shown < 0 else (shown - 1) % count
        else:
            index = -1
        apl.view_channel(context, index)
        _redraw(context)
        return {"FINISHED"}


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


CLASSES = (AMS_OT_painter_nav, AMS_OT_painter_snap_rotate, AMS_OT_painter_environment,
           AMS_OT_painter_brush_size, AMS_OT_painter_brush_alpha,
           AMS_OT_painter_stencil_key, AMS_OT_painter_anchor, AMS_OT_painter_line,
           AMS_OT_painter_tool, AMS_OT_painter_pick, AMS_OT_painter_toggle,
           AMS_OT_painter_camera, AMS_OT_painter_channel, AMS_OT_painter_layer_key,
           AMS_OT_painter_redo)

# keymap name, space
_VIEW_MAPS = (("Image Paint", "EMPTY"), ("Object Mode", "EMPTY"), ("3D View", "VIEW_3D"),
              ("Image", "IMAGE_EDITOR"))
# Keys that work anywhere on the Painter screen: views, export, camera.
_SCREEN_MAPS = _VIEW_MAPS + (("Text Generic", "TEXT_EDITOR"), ("Property Editor", "PROPERTIES"),
                             ("Object Non-modal", "EMPTY"))
# operator, event, modifiers, properties
_BINDINGS = (
    ("ams.painter_anchor", "LEFTMOUSE", {}, {}),
    ("ams.painter_nav", "LEFTMOUSE", {"alt": True}, {"action": "ROTATE"}),
    ("ams.painter_nav", "LEFTMOUSE", {"alt": True, "ctrl": True}, {"action": "PAN"}),
    ("ams.painter_snap_rotate", "LEFTMOUSE", {"alt": True, "shift": True}, {}),
    ("ams.painter_nav", "MIDDLEMOUSE", {"alt": True}, {"action": "PAN"}),
    ("ams.painter_nav", "RIGHTMOUSE", {"alt": True}, {"action": "ZOOM"}),
    ("ams.painter_nav", "F", {}, {"action": "FRAME"}),
    ("ams.painter_brush_size", "RIGHTMOUSE", {"ctrl": True}, {}),
    ("ams.painter_brush_size", "LEFTMOUSE", {"ctrl": True}, {"action": "FLOW"}),
    ("ams.painter_brush_alpha", "RIGHTMOUSE", {"shift": True}, {}),
    # Painter turns the environment with Shift+right drag, which is taken just above.
    ("ams.painter_environment", "RIGHTMOUSE", {"ctrl": True, "shift": True}, {}),
    ("ams.painter_line", "LEFTMOUSE", {"shift": True}, {}),
    ("ams.painter_line", "LEFTMOUSE", {"shift": True, "ctrl": True}, {}),
    ("ams.painter_stencil_key", "S", {}, {}),
    ("ams.painter_redo", "Y", {"ctrl": True}, {}),
    # Blender's own 1 and 2 toggle face/vertex masking in paint mode; Painter's win here.
    ("ams.painter_tool", "ONE", {}, {"action": "TOOL_PAINT"}),
    ("ams.painter_tool", "TWO", {}, {"action": "TOOL_ERASER"}),
    ("ams.painter_tool", "THREE", {}, {"action": "PROJECTION"}),
    ("ams.painter_tool", "FOUR", {}, {"action": "TOOL_FILL"}),
    ("ams.painter_tool", "FIVE", {}, {"action": "TOOL_SMEAR"}),
    ("ams.painter_tool", "SIX", {}, {"action": "TOOL_CLONE"}),
    ("ams.painter_pick", "P", {}, {}),
    ("ams.painter_channel", "C", {}, {"action": "NEXT"}),
    ("ams.painter_channel", "C", {"shift": True}, {"action": "PREVIOUS"}),
    ("ams.painter_channel", "M", {}, {"action": "MATERIAL"}),
    ("ams.painter_toggle", "L", {}, {"action": "SYMMETRY"}),
    ("ams.painter_toggle", "D", {}, {"action": "LAZY"}),
)
_SCREEN_BINDINGS = (
    ("ams.painter_view", "F1", {}, {"mode": "SPLIT"}),
    ("ams.painter_view", "F2", {}, {"mode": "ONLY_3D"}),
    ("ams.painter_view", "F3", {}, {"mode": "ONLY_2D"}),
    ("ams.painter_view", "F4", {}, {"mode": "SWAP"}),
    ("ams.painter_camera", "F5", {}, {"action": "PERSP"}),
    ("ams.painter_camera", "F6", {}, {"action": "ORTHO"}),
    ("ams.painter_camera", "F10", {}, {"action": "RENDERED"}),
    ("ams.painter_ui_toggle", "TAB", {}, {}),
    ("ams.painter_export", "E", {"ctrl": True, "shift": True}, {}),
)
_LAYER_BINDINGS = (("DEL", {}, "DELETE"), ("D", {"ctrl": True}, "DUPLICATE"),
                   ("G", {"ctrl": True}, "GROUP"))


def _bind(config, name, space, operator, kind, modifiers, properties):
    keymap = config.keymaps.new(name=name, space_type=space)
    item = keymap.keymap_items.new(operator, kind, "PRESS", head=True, **modifiers)
    for key, value in properties.items():
        setattr(item.properties, key, value)
    _keymaps.append((keymap, item))


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    if apb is not None:
        apb.register()
    config = bpy.context.window_manager.keyconfigs.addon
    if config is None:
        return
    for name, space in _VIEW_MAPS:
        for binding in _BINDINGS:
            _bind(config, name, space, *binding)
    for name, space in _SCREEN_MAPS:
        for binding in _SCREEN_BINDINGS:
            _bind(config, name, space, *binding)
    for kind, modifiers, action in _LAYER_BINDINGS:
        _bind(config, "Text Generic", "TEXT_EDITOR", "ams.painter_layer_key",
              kind, modifiers, {"action": action})
    _bind(config, "Text Generic", "TEXT_EDITOR", "ams.painter_redo", "Y", {"ctrl": True}, {})


def unregister():
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    if apb is not None:
        apb.unregister()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

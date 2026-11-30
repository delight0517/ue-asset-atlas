bl_info = {
    "name": "Texture Group Colored Outlines & Export",
    "author": "Open Source Bridge",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D Viewport > Sidebar (N) > Seam & Painter",
    "description": "Draws matching colored outlines for objects sharing the same texture so export groups are immediately clear",
    "category": "3D View",
}

import os
import time
import bpy
from bpy.props import BoolProperty, FloatProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Vector

GROUP_COLORS = (
    (0.83, 0.53, 0.31, 0.45),  # Spice Ochre (soft)
    (0.18, 0.83, 0.75, 0.45),  # Cyan (soft)
    (0.98, 0.44, 0.52, 0.45),  # Coral (soft)
    (0.64, 0.90, 0.21, 0.45),  # Lime (soft)
    (0.22, 0.74, 0.97, 0.45),  # Sky Blue (soft)
    (0.75, 0.52, 0.99, 0.45),  # Violet (soft)
    (0.98, 0.80, 0.08, 0.45),  # Gold (soft)
    (0.20, 0.83, 0.60, 0.45),  # Emerald (soft)
)

_BOX_EDGES = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)

_draw_handle = None
_cached_shader = None
_cached_batches = []
_last_rebuild_ts = 0.0
_last_rebuild_sig = None


def _get_object_texture_key(obj) -> tuple[str, ...] | None:
    if obj.type != "MESH" or not obj.data.materials:
        return None
    img_keys = set()
    mat_keys = set()
    for mat in obj.data.materials:
        if mat is None:
            continue
        mat_keys.add(mat.name)
        if mat.use_nodes and mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image is not None:
                    fp = bpy.path.abspath(node.image.filepath) if node.image.filepath else ""
                    key = os.path.normcase(os.path.normpath(fp)) if fp else node.image.name
                    img_keys.add(key)
    if img_keys:
        return tuple(sorted(img_keys))
    if mat_keys:
        return tuple(f"MAT:{m}" for m in sorted(mat_keys))
    return None


def _collect_texture_groups(context, shared_only: bool = False):
    groups: dict[tuple[str, ...], list] = {}
    for obj in context.view_layer.objects:
        if obj.type != "MESH" or obj.hide_viewport:
            continue
        key = _get_object_texture_key(obj)
        if key is None:
            continue
        groups.setdefault(key, []).append(obj)

    if shared_only:
        groups = {k: v for k, v in groups.items() if len(v) >= 2}

    ordered = sorted(groups.items(), key=lambda item: item[0])
    result = []
    for idx, (key, objs) in enumerate(ordered):
        color = GROUP_COLORS[idx % len(GROUP_COLORS)]
        label = os.path.basename(key[0]) if key else "Group"
        if label.startswith("MAT:"):
            label = label[4:]
        result.append((key, label, color, objs))
    return result


def _draw_texture_group_outlines():
    global _cached_shader, _cached_batches, _last_rebuild_ts, _last_rebuild_sig
    if bpy.app.background:
        return
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "tex_group_outline_settings"):
        return
    settings = scene.tex_group_outline_settings
    if not settings.enabled:
        return

    import gpu
    from gpu_extras.batch import batch_for_shader

    if _cached_shader is None:
        _cached_shader = gpu.shader.from_builtin("UNIFORM_COLOR")

    now = time.monotonic()
    sig = (len(context.view_layer.objects), settings.shared_only)
    if (now - _last_rebuild_ts) > 0.5 or sig != _last_rebuild_sig:
        _last_rebuild_ts = now
        _last_rebuild_sig = sig
        groups = _collect_texture_groups(context, shared_only=settings.shared_only)
        new_batches = []
        for _key, _label, color, objs in groups:
            coords = []
            for obj in objs:
                mw = obj.matrix_world
                corners = [mw @ Vector(corner) for corner in obj.bound_box]
                for i0, i1 in _BOX_EDGES:
                    coords.append(corners[i0])
                    coords.append(corners[i1])
            if coords:
                new_batches.append((color, batch_for_shader(_cached_shader, "LINES", {"pos": coords})))
        _cached_batches = new_batches

    if not _cached_batches:
        return

    gpu.state.blend_set("ALPHA")
    gpu.state.line_width_set(settings.line_width)
    _cached_shader.bind()

    try:
        for color, batch in _cached_batches:
            _cached_shader.uniform_float("color", color)
            batch.draw(_cached_shader)
    finally:
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set("NONE")


def _on_outline_toggled(self, context):
    global _cached_batches, _last_rebuild_sig
    if not self.enabled:
        _cached_batches.clear()
        _last_rebuild_sig = None
    wm = getattr(bpy.context, "window_manager", None)
    if wm:
        for win in wm.windows:
            if not win.screen:
                continue
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()


class TextureGroupOutlineSettings(PropertyGroup):
    enabled: BoolProperty(
        name="Show Texture Group Outlines",
        default=False,
        update=_on_outline_toggled,
        description="Highlight objects sharing the same texture with matching colored outlines",
    )
    shared_only: BoolProperty(
        name="Shared Groups Only (2+)",
        default=False,
        update=_on_outline_toggled,
        description="Only draw outlines when 2 or more objects share the same texture",
    )
    line_width: FloatProperty(
        name="Outline Thickness",
        default=1.5,
        min=1.0,
        max=4.0,
    )


class OBJECT_OT_select_same_texture_group(Operator):
    """Select all visible mesh objects sharing the same texture as the active object"""

    bl_idname = "object.select_same_texture_group"
    bl_label = "Select Same-Texture Group"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        active = context.active_object
        if active is None or active.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}

        target_key = _get_object_texture_key(active)
        if target_key is None:
            self.report({"WARNING"}, "Active object has no linked texture or material.")
            return {"CANCELLED"}

        bpy.ops.object.select_all(action="DESELECT")
        matched = []
        for obj in context.view_layer.objects:
            if obj.type == "MESH" and not obj.hide_viewport and _get_object_texture_key(obj) == target_key:
                obj.select_set(True)
                matched.append(obj)

        context.view_layer.objects.active = active
        self.report({"INFO"}, f"Selected {len(matched)} object(s) sharing the same texture.")
        return {"FINISHED"}


class EXPORT_OT_send_texture_group_painter(Operator):
    """Select all objects sharing the active object's texture and send them together to Substance Painter"""

    bl_idname = "export_scene.send_texture_group_painter"
    bl_label = "Send Texture Group to Painter"
    bl_options = {"REGISTER"}

    def execute(self, context):
        res = bpy.ops.object.select_same_texture_group()
        if "FINISHED" not in res:
            return {"CANCELLED"}
        if not hasattr(bpy.ops.export_scene, "substance_painter"):
            self.report({"ERROR"}, "Substance Painter Export addon is not enabled.")
            return {"CANCELLED"}
        return bpy.ops.export_scene.substance_painter()


class VIEW3D_PT_texture_group_outline(Panel):
    bl_label = "Texture Groups"
    bl_idname = "VIEW3D_PT_texture_group_outline"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.tex_group_outline_settings

        row = layout.row(align=True)
        row.prop(settings, "enabled", text="Outlines", toggle=True)
        row.prop(settings, "shared_only", text="Shared (2+)", toggle=True)

        col = layout.column(align=True)
        col.operator(OBJECT_OT_select_same_texture_group.bl_idname, text="Select Same Texture", icon="RESTRICT_SELECT_OFF")
        col.operator(EXPORT_OT_send_texture_group_painter.bl_idname, text="Send Group to Painter", icon="EXPORT")


class VIEW3D_PT_texture_group_list(Panel):
    bl_label = "Group List & Options"
    bl_idname = "VIEW3D_PT_texture_group_list"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_texture_group_outline"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.tex_group_outline_settings
        layout.prop(settings, "line_width", text="Thickness")

        groups = _collect_texture_groups(context, shared_only=settings.shared_only)
        if groups:
            box = layout.box()
            for idx, (_key, label, _color, objs) in enumerate(groups[:6], start=1):
                short = label[:14] + ".." if len(label) > 16 else label
                box.label(text=f"G{idx}: {short} ({len(objs)})")


classes = (
    TextureGroupOutlineSettings,
    OBJECT_OT_select_same_texture_group,
    EXPORT_OT_send_texture_group_painter,
    VIEW3D_PT_texture_group_outline,
    VIEW3D_PT_texture_group_list,
)


def register():
    global _draw_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tex_group_outline_settings = bpy.props.PointerProperty(type=TextureGroupOutlineSettings)
    if not bpy.app.background and _draw_handle is None:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_texture_group_outlines, (), "WINDOW", "POST_VIEW"
        )


def unregister():
    global _draw_handle
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    del bpy.types.Scene.tex_group_outline_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

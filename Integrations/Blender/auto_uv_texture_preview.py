bl_info = {
    "name": "Auto UV Texture Preview",
    "author": "UE Asset Atlas",
    "version": (1, 2, 0),
    "blender": (4, 0, 0),
    "location": "UV / Image Editor Header & Automatic on Object Select",
    "description": "Select Color/Normal/Roughness/Metallic mode in UV Editor, auto-switch textures, and sync/clean UV-selected vertices in 3D Mesh",
    "category": "UV",
}

import bpy
import bmesh
import gpu
from gpu_extras.batch import batch_for_shader
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty

_last_signature = None
_draw_handle = None
_highlight_timer_running = False

CHANNEL_KEYWORDS = {
    "BASE_COLOR": ("basecolor", "base_color", "albedo", "diffuse", "color", "col"),
    "NORMAL": ("normal", "norm", "nrm"),
    "ROUGHNESS": ("roughness", "rough"),
    "METALLIC": ("metallic", "metalness", "metal"),
    "EMISSIVE": ("emissive", "emission", "emit"),
}

BSDF_SOCKET_MAP = {
    "BASE_COLOR": "Base Color",
    "ROUGHNESS": "Roughness",
    "METALLIC": "Metallic",
    "EMISSIVE": "Emission Color",
}


def _trace_tex_image(socket, depth: int = 0):
    if socket is None or not socket.is_linked or depth > 4:
        return None
    node = socket.links[0].from_node
    if node.type == "TEX_IMAGE" and node.image is not None:
        return node.image
    for inp in node.inputs:
        if inp.is_linked:
            found = _trace_tex_image(inp, depth + 1)
            if found is not None:
                return found
    return None


def _pick_object_texture(obj, mode: str = "AUTO"):
    if obj is None or obj.type != "MESH":
        return None
    mats = []
    if obj.active_material is not None:
        mats.append(obj.active_material)
    for m in obj.data.materials:
        if m is not None and m not in mats:
            mats.append(m)

    target_mode = "BASE_COLOR" if mode == "AUTO" else mode
    fallback_img = None

    for mat in mats:
        if not mat.use_nodes or not mat.node_tree:
            continue
        nodes = mat.node_tree.nodes
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)

        # 1. Trace directly from Principled BSDF socket (handles Normal Map / Bump / ColorRamp chains)
        if bsdf is not None:
            if target_mode == "NORMAL" and "Normal" in bsdf.inputs:
                img = _trace_tex_image(bsdf.inputs["Normal"])
                if img is not None:
                    return img
            elif target_mode in BSDF_SOCKET_MAP:
                sock_name = BSDF_SOCKET_MAP[target_mode]
                if sock_name in bsdf.inputs:
                    img = _trace_tex_image(bsdf.inputs[sock_name])
                    if img is not None:
                        return img

        # 2. Match by image/node name keywords
        kws = CHANNEL_KEYWORDS.get(target_mode, ())
        for n in nodes:
            if n.type == "TEX_IMAGE" and n.image is not None:
                nm = n.image.name.lower()
                if any(k in nm for k in kws):
                    return n.image
                if fallback_img is None:
                    fallback_img = n.image

    return fallback_img if mode == "AUTO" else fallback_img


def sync_uv_editors_to_active(scene=None, force: bool = False):
    global _last_signature
    context = bpy.context
    if scene is None:
        scene = getattr(context, "scene", None)
    if scene is None or not getattr(scene, "auto_uv_texture_preview", True):
        return

    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH":
        return

    mode = getattr(scene, "auto_uv_channel_mode", "AUTO")
    mat_name = obj.active_material.name if obj.active_material else ""
    sig = (obj.name, mat_name, mode)
    if not force and sig == _last_signature:
        return

    wm = getattr(context, "window_manager", None)
    if wm is None:
        return
    uv_areas = [
        area
        for win in wm.windows
        if win.screen
        for area in win.screen.areas
        if area.type == "IMAGE_EDITOR"
    ]
    if not uv_areas:
        return

    _last_signature = sig
    img = _pick_object_texture(obj, mode)
    if img is None:
        return

    for area in uv_areas:
        for space in area.spaces:
            if space.type == "IMAGE_EDITOR" and space.image != img:
                space.image = img
        area.tag_redraw()


def _on_mode_changed(self, context):
    sync_uv_editors_to_active(self, force=True)


@persistent
def _on_depsgraph_update(scene, depsgraph=None):
    sync_uv_editors_to_active(scene)


@persistent
def _on_load_post(_dummy):
    global _last_signature
    _last_signature = None


def _is_loop_uv_selected(loop, uv_layer, uv_select_mode="VERTEX"):
    if hasattr(loop, "uv_select_vert"):
        if uv_select_mode == "EDGE":
            return bool(loop.uv_select_edge)
        if uv_select_mode == "VERTEX":
            return bool(loop.uv_select_vert)
        return bool(loop.uv_select_vert or loop.uv_select_edge)
    if uv_layer is not None and hasattr(loop[uv_layer], "select"):
        return bool(loop[uv_layer].select)
    return False


def _collect_uv_selected_verts_to_3d(context):
    """Transfer UV Editor selected vertices/loops to 3D Mesh Edit Mode selection."""
    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH" or obj.mode != "EDIT":
        return None, None, 0

    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    uv_layer = bm.loops.layers.uv.active
    sync_on = getattr(context.tool_settings, "use_uv_select_sync", False)
    uv_mode = getattr(context.tool_settings, "uv_select_mode", "VERTEX")

    target_verts = set()
    if sync_on:
        for v in bm.verts:
            if v.select and not v.hide:
                target_verts.add(v)
    else:
        for f in bm.faces:
            if f.hide or not f.select:
                continue
            for l in f.loops:
                if _is_loop_uv_selected(l, uv_layer, uv_mode):
                    target_verts.add(l.vert)

    if not target_verts:
        return obj, bm, 0

    for f in bm.faces:
        f.select_set(False)
    for e in bm.edges:
        e.select_set(False)
    for v in bm.verts:
        v.select_set(v in target_verts)

    bm.select_mode = {"VERT"}
    bm.select_flush_mode()
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    context.tool_settings.mesh_select_mode = (True, False, False)
    context.tool_settings.use_uv_select_sync = True
    return obj, bm, len(target_verts)


def _focus_3d_view_on_selected(context):
    wm = getattr(context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        if not win.screen:
            continue
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if region is not None:
                    try:
                        with context.temp_override(window=win, area=area, region=region):
                            bpy.ops.view3d.view_selected()
                    except Exception:
                        pass
                area.tag_redraw()


class UV_OT_select_3d_from_uv(bpy.types.Operator):
    bl_idname = "uv.select_3d_from_uv"
    bl_label = "3D 선택"
    bl_description = "UV Editor에서 선택한 점을 실제 3D 모델에서 선택하고 화면 중앙에 포커스합니다"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj, _bm, count = _collect_uv_selected_verts_to_3d(context)
        if obj is None or count == 0:
            self.report({"WARNING"}, "UV Editor에서 선택된 점이 없습니다.")
            return {"CANCELLED"}
        _focus_3d_view_on_selected(context)
        self.report({"INFO"}, f"실제 3D 모델에서 {count}개 버텍스를 선택하고 포커스했습니다.")
        return {"FINISHED"}


class UV_OT_dissolve_3d_from_uv(bpy.types.Operator):
    bl_idname = "uv.dissolve_3d_from_uv"
    bl_label = "점 녹이기"
    bl_description = "UV Editor에서 선택한 이상한 점을 실제 3D 모델링에서 녹여서(Dissolve) 제거합니다 (Ctrl+Z 실행취소 가능)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj, bm, count = _collect_uv_selected_verts_to_3d(context)
        if obj is None or bm is None or count == 0:
            self.report({"WARNING"}, "UV Editor에서 제거할 점을 먼저 선택하세요.")
            return {"CANCELLED"}

        loose = [v for v in bm.verts if v.select and len(v.link_edges) == 0]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
        rem = [v for v in bm.verts if v.select]
        if rem:
            bmesh.ops.dissolve_verts(bm, verts=rem, use_face_split=False, use_boundary_tear=False)
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        self.report({"INFO"}, f"실제 3D 모델에서 {count}개 이상한 점을 정리했습니다.")
        return {"FINISHED"}


class UV_OT_delete_3d_from_uv(bpy.types.Operator):
    bl_idname = "uv.delete_3d_from_uv"
    bl_label = "점 삭제"
    bl_description = "UV Editor에서 선택한 점을 실제 3D 모델링에서 완전히 삭제(Delete)합니다 (Ctrl+Z 실행취소 가능)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj, bm, count = _collect_uv_selected_verts_to_3d(context)
        if obj is None or bm is None or count == 0:
            self.report({"WARNING"}, "UV Editor에서 삭제할 점을 먼저 선택하세요.")
            return {"CANCELLED"}

        verts = [v for v in bm.verts if v.select]
        bmesh.ops.delete(bm, geom=verts, context="VERTS")
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        self.report({"INFO"}, f"실제 3D 모델에서 {count}개 점을 삭제했습니다.")
        return {"FINISHED"}


def _collect_uv_selected_face_tris(context):
    """Return world-space triangle coordinates for faces selected in UV Editor (or 3D Edit Mode)."""
    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH" or obj.mode != "EDIT":
        return []

    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    uv_layer = bm.loops.layers.uv.active
    sync_on = getattr(context.tool_settings, "use_uv_select_sync", False)
    uv_mode = getattr(context.tool_settings, "uv_select_mode", "VERTEX")

    selected_faces = []
    if sync_on:
        for f in bm.faces:
            if not f.hide and f.select:
                selected_faces.append(f)
    else:
        for f in bm.faces:
            if f.hide or not f.select:
                continue
            loops = f.loops
            if not loops:
                continue
            if uv_mode in ("FACE", "ISLAND"):
                hit = all(_is_loop_uv_selected(l, uv_layer, uv_mode) for l in loops)
            else:
                hit = any(_is_loop_uv_selected(l, uv_layer, uv_mode) for l in loops)
            if hit:
                selected_faces.append(f)

    if not selected_faces:
        return []

    mat = obj.matrix_world
    tris = []
    for f in selected_faces:
        verts = f.verts
        if len(verts) < 3:
            continue
        offset = f.normal * 0.0008
        v0 = mat @ (verts[0].co + offset)
        for i in range(1, len(verts) - 1):
            tris.append(v0)
            tris.append(mat @ (verts[i].co + offset))
            tris.append(mat @ (verts[i + 1].co + offset))
    return tris


def _draw_uv_3d_face_highlight():
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not getattr(scene, "uv_3d_face_highlight", False):
        return
    tris = _collect_uv_selected_face_tris(context)
    if not tris:
        return

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": tris})
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("LESS_EQUAL")
    shader.bind()
    shader.uniform_float("color", (0.10, 0.85, 1.0, 0.55))
    batch.draw(shader)
    gpu.state.depth_test_set("NONE")
    gpu.state.blend_set("NONE")


def _tag_view3d_redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        if not win.screen:
            continue
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _highlight_poll_timer():
    global _highlight_timer_running
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not getattr(scene, "uv_3d_face_highlight", False):
        _highlight_timer_running = False
        _tag_view3d_redraw()
        return None
    obj = getattr(context, "active_object", None)
    if obj is not None and obj.type == "MESH" and obj.mode == "EDIT":
        _tag_view3d_redraw()
    return 0.15


def _on_highlight_toggled(self, context):
    global _highlight_timer_running
    _tag_view3d_redraw()
    if getattr(self, "uv_3d_face_highlight", False) and not _highlight_timer_running:
        _highlight_timer_running = True
        bpy.app.timers.register(_highlight_poll_timer, first_interval=0.1)


def _draw_uv_header_toggle(self, context):
    scene = context.scene
    layout = self.layout
    if hasattr(scene, "auto_uv_texture_preview"):
        row = layout.row(align=True)
        row.prop(scene, "auto_uv_texture_preview", text="Auto Tex", icon="IMAGE_DATA", toggle=True)
        if scene.auto_uv_texture_preview and hasattr(scene, "auto_uv_channel_mode"):
            row.prop(scene, "auto_uv_channel_mode", text="")
        obj = getattr(context, "active_object", None)
        if obj and obj.type == "MESH" and obj.data.uv_layers:
            row.prop(obj.data.uv_layers, "active", text="")
        if obj and obj.type == "MESH" and obj.mode == "EDIT":
            act_row = layout.row(align=True)
            if hasattr(scene, "uv_3d_face_highlight"):
                act_row.prop(scene, "uv_3d_face_highlight", text="면 색상 강조", icon="SHADING_SOLID", toggle=True)
            act_row.operator("uv.select_3d_from_uv", text="3D 선택", icon="RESTRICT_SELECT_OFF")
            act_row.operator("uv.dissolve_3d_from_uv", text="점 녹이기", icon="MOD_DECIM")
            act_row.operator("uv.delete_3d_from_uv", text="점 삭제", icon="TRASH")


_CLASSES = (
    UV_OT_select_3d_from_uv,
    UV_OT_dissolve_3d_from_uv,
    UV_OT_delete_3d_from_uv,
)


def register():
    global _draw_handle
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.uv_3d_face_highlight = BoolProperty(
        name="UV-3D Face Color Highlight",
        default=False,
        update=_on_highlight_toggled,
        description="UV Editor에서 선택한 면을 실제 3D Edit Mode에서도 선명한 색상으로 실시간 강조 표시합니다",
    )
    if not bpy.app.background and _draw_handle is None:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_uv_3d_face_highlight, (), "WINDOW", "POST_VIEW"
        )
    bpy.types.Scene.auto_uv_texture_preview = BoolProperty(
        name="Auto UV Texture Preview",
        default=True,
        update=_on_mode_changed,
        description="Automatically show the selected object's texture in UV Editing",
    )
    bpy.types.Scene.auto_uv_channel_mode = EnumProperty(
        name="Channel",
        items=[
            ("AUTO", "Auto", "Prefer Base Color, fallback to first texture"),
            ("BASE_COLOR", "Color", "Show Base Color / Albedo map"),
            ("NORMAL", "Normal", "Show Normal map"),
            ("ROUGHNESS", "Roughness", "Show Roughness map"),
            ("METALLIC", "Metallic", "Show Metallic map"),
            ("EMISSIVE", "Emissive", "Show Emissive map"),
        ],
        default="AUTO",
        update=_on_mode_changed,
    )
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    bpy.types.IMAGE_HT_header.append(_draw_uv_header_toggle)


def unregister():
    global _draw_handle, _highlight_timer_running
    _highlight_timer_running = False
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    bpy.types.IMAGE_HT_header.remove(_draw_uv_header_toggle)
    if hasattr(bpy.types.Scene, "uv_3d_face_highlight"):
        del bpy.types.Scene.uv_3d_face_highlight
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if hasattr(bpy.types.Scene, "auto_uv_channel_mode"):
        del bpy.types.Scene.auto_uv_channel_mode
    if hasattr(bpy.types.Scene, "auto_uv_texture_preview"):
        del bpy.types.Scene.auto_uv_texture_preview
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

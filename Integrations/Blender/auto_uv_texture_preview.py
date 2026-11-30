bl_info = {
    "name": "Auto UV Texture Preview",
    "author": "UE Asset Atlas",
    "version": (1, 1, 0),
    "blender": (4, 0, 0),
    "location": "UV / Image Editor Header & Automatic on Object Select",
    "description": "Select Color/Normal/Roughness/Metallic mode in UV Editor and auto-switch textures per selected object",
    "category": "UV",
}

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty

_last_signature = None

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
    _last_signature = sig

    img = _pick_object_texture(obj, mode)
    if img is None:
        return

    wm = getattr(context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        screen = win.screen
        if not screen:
            continue
        for area in screen.areas:
            if area.type == "IMAGE_EDITOR":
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


def register():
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
    bpy.types.IMAGE_HT_header.remove(_draw_uv_header_toggle)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if hasattr(bpy.types.Scene, "auto_uv_channel_mode"):
        del bpy.types.Scene.auto_uv_channel_mode
    if hasattr(bpy.types.Scene, "auto_uv_texture_preview"):
        del bpy.types.Scene.auto_uv_texture_preview


if __name__ == "__main__":
    register()

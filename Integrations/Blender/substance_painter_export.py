bl_info = {
    "name": "Substance 3D Painter Bridge (Export & Import)",
    "author": "Open Source Bridge",
    "version": (1, 2, 0),
    "blender": (4, 1, 0),
    "location": "File > Export / Import, N-Panel (Seam & Painter), Drag-and-Drop",
    "description": "Two-way bridge with Substance 3D Painter: hotkeys, drag-and-drop PBR, and live object import",
    "category": "Import-Export",
}

import json
import os
import queue
import re
import socket
import socketserver
import subprocess
import tempfile
import threading
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import AddonPreferences, FileHandler, Operator


DEFAULT_PAINTER_EXE = r"C:\Program Files\Adobe\Adobe Substance 3D Painter\Adobe Substance 3D Painter.exe"
PAINTER_LIVE_LINK_HOST = "127.0.0.1"
PAINTER_LIVE_LINK_PORT = 49876
BLENDER_RECEIVER_PORT = 49877
IMAGE_EXTS = {".png", ".tga", ".exr", ".tif", ".tiff", ".jpg", ".jpeg"}

CHANNEL_KEYWORDS = {
    "base_color": ("basecolor", "base_color", "albedo", "diffuse", "color", "col"),
    "metallic": ("metallic", "metalness", "metal"),
    "roughness": ("roughness", "rough"),
    "normal": ("normal", "norm", "nrm"),
    "height": ("height", "displacement", "disp", "bump"),
    "ao": ("ambientocclusion", "ambient_occlusion", "ao"),
    "emissive": ("emissive", "emission", "emit"),
}

_incoming_queue: "queue.Queue[dict]" = queue.Queue()
_receiver_server = None
_receiver_thread = None
addon_keymaps = []


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "SelectedObject"


def _send_live_link_request(payload_dict: dict, timeout: float = 15.0) -> tuple[bool, dict]:
    payload = json.dumps(payload_dict).encode("utf-8")
    try:
        with socket.create_connection((PAINTER_LIVE_LINK_HOST, PAINTER_LIVE_LINK_PORT), timeout=0.8) as sock:
            sock.sendall(payload + b"\n")
            sock.settimeout(timeout)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
            raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
            if not raw:
                return True, {"ok": True, "message": "Sent via Live Link"}
            data = json.loads(raw)
            return bool(data.get("ok")), data
    except OSError as exc:
        return False, {"ok": False, "error": f"Live Link not listening ({exc})"}
    except Exception as exc:
        return False, {"ok": False, "error": f"Live Link error: {exc}"}


def _extract_prefix(stem: str) -> str:
    lower = stem.lower()
    for keywords in CHANNEL_KEYWORDS.values():
        for kw in sorted(keywords, key=len, reverse=True):
            for sep in ("_", "-", "."):
                token = sep + kw
                idx = lower.rfind(token)
                if idx > 0:
                    return stem[:idx]
    return ""


def _classify_channel(stem: str) -> str | None:
    lower = stem.lower()
    for channel, keywords in CHANNEL_KEYWORDS.items():
        for kw in sorted(keywords, key=len, reverse=True):
            if re.search(rf"(^|[_\-.]){re.escape(kw)}([_\-.]|$)", lower):
                return channel
    return None


def _find_pbr_maps(search_dirs: list[str], prefix_hint: str = "") -> dict[str, str]:
    candidates: list[tuple[str, str, str]] = []
    seen_dirs = set()
    for base_dir in search_dirs:
        if not base_dir or not os.path.isdir(base_dir):
            continue
        norm_dir = os.path.normpath(base_dir)
        if norm_dir in seen_dirs:
            continue
        seen_dirs.add(norm_dir)
        for entry in os.scandir(norm_dir):
            if entry.is_file():
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in IMAGE_EXTS:
                    stem = os.path.splitext(entry.name)[0]
                    ch = _classify_channel(stem)
                    if ch:
                        candidates.append((ch, stem, entry.path))

    result: dict[str, str] = {}
    hint_lower = prefix_hint.lower()
    if hint_lower:
        for ch, stem, path in candidates:
            if ch not in result and stem.lower().startswith(hint_lower):
                result[ch] = path

    for ch, _stem, path in candidates:
        if ch not in result:
            result[ch] = path
    return result


def _load_image_node(nodes, path: str, colorspace: str, location: tuple[int, int]):
    tex = nodes.new("ShaderNodeTexImage")
    tex.location = location
    img = bpy.data.images.load(path, check_existing=True)
    img.reload()
    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    tex.image = img
    return tex


def _apply_pbr_to_object(obj, maps: dict[str, str]) -> str:
    mat_name = f"{obj.name}_SP_PBR"
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(name=mat_name)
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)

    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (450, 0)

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (120, 0)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    if "base_color" in maps:
        tex = _load_image_node(nodes, maps["base_color"], "sRGB", (-420, 320))
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    if "metallic" in maps:
        tex = _load_image_node(nodes, maps["metallic"], "Non-Color", (-420, 60))
        links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])

    if "roughness" in maps:
        tex = _load_image_node(nodes, maps["roughness"], "Non-Color", (-420, -200))
        links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])

    normal_socket = bsdf.inputs["Normal"]
    if "height" in maps:
        tex_h = _load_image_node(nodes, maps["height"], "Non-Color", (-420, -720))
        bump = nodes.new("ShaderNodeBump")
        bump.location = (-120, -560)
        bump.inputs["Strength"].default_value = 0.25
        bump.inputs["Distance"].default_value = 0.01
        links.new(tex_h.outputs["Color"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], normal_socket)
        normal_socket = bump.inputs["Normal"]

    if "normal" in maps:
        tex_n = _load_image_node(nodes, maps["normal"], "Non-Color", (-420, -460))
        nrm_map = nodes.new("ShaderNodeNormalMap")
        nrm_map.location = (-140, -340)
        links.new(tex_n.outputs["Color"], nrm_map.inputs["Color"])
        links.new(nrm_map.outputs["Normal"], normal_socket)

    if "emissive" in maps and "Emission Color" in bsdf.inputs:
        tex_e = _load_image_node(nodes, maps["emissive"], "sRGB", (-420, -980))
        links.new(tex_e.outputs["Color"], bsdf.inputs["Emission Color"])
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = 1.0

    return mat.name


def _import_painter_object_into_scene(mesh_path: str, tex_dir: str, base_name: str) -> tuple[bool, str]:
    before_objs = set(bpy.data.objects.keys())
    if mesh_path and os.path.isfile(mesh_path):
        ext = os.path.splitext(mesh_path)[1].lower()
        if ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=mesh_path)
        elif ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=mesh_path)
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=mesh_path)

    new_objs = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before_objs and bpy.data.objects[name].type == "MESH"]
    if not new_objs:
        target = bpy.data.objects.get(base_name)
        if target and target.type == "MESH":
            new_objs = [target]

    if not new_objs:
        return False, "No mesh object imported or matched in Blender scene"

    maps = _find_pbr_maps([tex_dir], "") if tex_dir else {}
    for idx, obj in enumerate(new_objs):
        if obj.name in before_objs:
            continue
        desired = f"{base_name}_SP" if idx == 0 else f"{base_name}_SP_{idx}"
        obj.name = desired
        if maps:
            _apply_pbr_to_object(obj, maps)

    return True, f"Added {len(new_objs)} Substance Painter object(s) with {len(maps)} PBR map(s)"


class _BlenderReceiverHandler(socketserver.StreamRequestHandler):
    def handle(self):
        raw = self.rfile.readline(65536).decode("utf-8", errors="replace").strip()
        if not raw:
            return
        try:
            data = json.loads(raw)
        except Exception as exc:
            self.wfile.write((json.dumps({"ok": False, "error": f"Invalid JSON: {exc}"}) + "\n").encode("utf-8"))
            return
        _incoming_queue.put(data)
        self.wfile.write((json.dumps({"ok": True, "message": "Queued in Blender"}) + "\n").encode("utf-8"))


class _ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _poll_painter_push():
    while not _incoming_queue.empty():
        try:
            data = _incoming_queue.get_nowait()
        except queue.Empty:
            break
        if data.get("action") == "export_to_blender_object":
            _import_painter_object_into_scene(
                data.get("mesh_path", ""),
                data.get("tex_dir", ""),
                data.get("object_name", "PainterAsset"),
            )
    return 0.25


class SUBSTANCE_PAINTER_AddonPreferences(AddonPreferences):
    bl_idname = __name__

    painter_exe: StringProperty(
        name="Substance 3D Painter Executable",
        subtype="FILE_PATH",
        default=DEFAULT_PAINTER_EXE,
        description="Path to Adobe Substance 3D Painter.exe",
    )

    export_dir: StringProperty(
        name="Bridge Exchange Directory",
        subtype="DIR_PATH",
        default=os.path.join(tempfile.gettempdir(), "blender_substance_bridge"),
        description="Folder where selected FBX meshes and exported PBR textures are exchanged",
    )

    use_live_link: BoolProperty(
        name="Use Live Link (if Painter is already open)",
        default=True,
        description="Communicate with an already running Substance 3D Painter instance via local socket",
    )

    live_link_mode: EnumProperty(
        name="When Project Is Open",
        items=[
            ("RELOAD", "Reload Mesh (Preserve Strokes)", "Update mesh in the currently open Painter project"),
            ("NEW_PROJECT", "Create New Project", "Create a new Painter project with the exported mesh"),
        ],
        default="RELOAD",
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "painter_exe")
        layout.prop(self, "export_dir")
        layout.prop(self, "use_live_link")
        if self.use_live_link:
            layout.prop(self, "live_link_mode")


class EXPORT_OT_substance_painter(Operator):
    """Export selected mesh object(s) to FBX and open in Adobe Substance 3D Painter"""

    bl_idname = "export_scene.substance_painter"
    bl_label = "Substance 3D Painter (.fbx)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        selected_meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not selected_meshes:
            self.report({"ERROR"}, "No mesh object selected. Select at least one mesh object first.")
            return {"CANCELLED"}

        missing_uv = [obj.name for obj in selected_meshes if not obj.data.uv_layers]
        if missing_uv:
            self.report(
                {"WARNING"},
                f"Object(s) without UV map: {', '.join(missing_uv)}. Substance Painter requires UVs for painting.",
            )

        prefs = context.preferences.addons.get(__name__)
        if prefs:
            painter_exe = prefs.preferences.painter_exe
            export_dir = prefs.preferences.export_dir
            use_live_link = prefs.preferences.use_live_link
            live_link_mode = prefs.preferences.live_link_mode
        else:
            painter_exe = DEFAULT_PAINTER_EXE
            export_dir = os.path.join(tempfile.gettempdir(), "blender_substance_bridge")
            use_live_link = True
            live_link_mode = "RELOAD"

        os.makedirs(export_dir, exist_ok=True)
        active = context.active_object if context.active_object in selected_meshes else selected_meshes[0]
        base_name = _sanitize_filename(active.name)
        fbx_path = os.path.join(export_dir, f"{base_name}.fbx")

        has_ngons = any(len(p.vertices) > 4 for obj in selected_meshes for p in obj.data.polygons)
        try:
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                object_types={"MESH"},
                use_mesh_modifiers=True,
                mesh_smooth_type="FACE",
                use_tspace=not has_ngons,
                apply_scale_options="FBX_SCALE_ALL",
                axis_forward="-Y",
                axis_up="Z",
            )
        except Exception as exc:
            self.report({"ERROR"}, f"FBX export failed: {exc}")
            return {"CANCELLED"}

        # Record origin Blender file & object so Painter can export back as an additional object
        session_path = os.path.join(export_dir, "bridge_session.json")
        try:
            with open(session_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "blend_file": bpy.data.filepath,
                        "object_name": active.name,
                        "mesh_path": fbx_path,
                        "blender_exe": bpy.app.binary_path,
                    },
                    f,
                    indent=2,
                )
        except Exception:
            pass

        if use_live_link:
            ok, data = _send_live_link_request(
                {"action": "open_or_reload", "mesh_path": fbx_path, "mode": live_link_mode},
                timeout=3.0,
            )
            if ok:
                self.report({"INFO"}, f"Exported '{base_name}.fbx' -> Substance 3D Painter ({data.get('message', 'OK')})")
                return {"FINISHED"}

        if not os.path.isfile(painter_exe):
            self.report(
                {"ERROR"},
                f"Exported '{fbx_path}', but Substance 3D Painter executable not found at: {painter_exe}",
            )
            return {"CANCELLED"}

        try:
            subprocess.Popen([painter_exe, "--mesh", fbx_path])
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to launch Substance 3D Painter: {exc}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Exported '{base_name}.fbx' and launched Substance 3D Painter.")
        return {"FINISHED"}


class IMPORT_OT_substance_painter_textures(Operator):
    """Import Substance 3D Painter PBR textures (or drop .spp / texture file) onto the active mesh"""

    bl_idname = "import_scene.substance_painter_textures"
    bl_label = "Substance 3D Painter Textures (.spp / PBR)"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})

    def invoke(self, context, event):
        if self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        target_obj = context.active_object
        if target_obj is None or target_obj.type != "MESH":
            selected_meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
            target_obj = selected_meshes[0] if selected_meshes else None
        if target_obj is None:
            self.report({"ERROR"}, "Select a target mesh object in Blender first.")
            return {"CANCELLED"}

        path = self.filepath or self.directory
        if not path:
            self.report({"ERROR"}, "No file or folder selected.")
            return {"CANCELLED"}

        prefs = context.preferences.addons.get(__name__)
        bridge_dir = (
            prefs.preferences.export_dir
            if prefs
            else os.path.join(tempfile.gettempdir(), "blender_substance_bridge")
        )
        tex_out_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(target_obj.name))

        ext = os.path.splitext(path)[1].lower()
        search_dirs: list[str] = []
        prefix_hint = ""

        if ext == ".spp":
            spp_dir = os.path.dirname(path)
            spp_stem = os.path.splitext(os.path.basename(path))[0]
            prefix_hint = spp_stem
            search_dirs.extend([
                spp_dir,
                os.path.join(spp_dir, "textures"),
                os.path.join(spp_dir, "export"),
                os.path.join(spp_dir, f"{spp_stem}_textures"),
            ])
            maps = _find_pbr_maps(search_dirs, prefix_hint)
            if not maps:
                os.makedirs(tex_out_dir, exist_ok=True)
                ok, data = _send_live_link_request(
                    {"action": "export_to_blender", "spp_path": path, "export_dir": tex_out_dir},
                    timeout=30.0,
                )
                if ok:
                    search_dirs.insert(0, tex_out_dir)
                    maps = _find_pbr_maps(search_dirs, "")
                else:
                    self.report(
                        {"WARNING"},
                        f"No exported PBR textures found next to '{os.path.basename(path)}' and Painter Live Link was unavailable ({data.get('error', '')}).",
                    )
                    return {"CANCELLED"}
        elif os.path.isdir(path):
            search_dirs.extend([path, os.path.join(path, "textures"), os.path.join(path, "export")])
            maps = _find_pbr_maps(search_dirs, "")
        else:
            parent_dir = os.path.dirname(path)
            stem = os.path.splitext(os.path.basename(path))[0]
            prefix_hint = _extract_prefix(stem)
            search_dirs.append(parent_dir)
            maps = _find_pbr_maps(search_dirs, prefix_hint)

        if not maps:
            self.report({"ERROR"}, "Could not match any Substance Painter PBR maps (BaseColor/Roughness/Metallic/Normal).")
            return {"CANCELLED"}

        mat_name = _apply_pbr_to_object(target_obj, maps)
        self.report(
            {"INFO"},
            f"Applied {len(maps)} PBR map(s) ({', '.join(maps.keys())}) to '{target_obj.name}' [{mat_name}].",
        )
        return {"FINISHED"}


class IMPORT_OT_substance_painter_live_pull(Operator):
    """Ask the running Substance 3D Painter to export textures and apply them to the active mesh"""

    bl_idname = "import_scene.substance_painter_live_pull"
    bl_label = "Pull Textures from Running Substance Painter"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        target_obj = context.active_object
        if target_obj is None or target_obj.type != "MESH":
            self.report({"ERROR"}, "Select a target mesh object in Blender first.")
            return {"CANCELLED"}

        prefs = context.preferences.addons.get(__name__)
        bridge_dir = (
            prefs.preferences.export_dir
            if prefs
            else os.path.join(tempfile.gettempdir(), "blender_substance_bridge")
        )
        tex_out_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(target_obj.name))
        os.makedirs(tex_out_dir, exist_ok=True)

        ok, data = _send_live_link_request(
            {"action": "export_to_blender", "export_dir": tex_out_dir},
            timeout=30.0,
        )
        if not ok:
            self.report({"ERROR"}, f"Substance Painter Live Link failed: {data.get('error', 'Not connected')}")
            return {"CANCELLED"}

        maps = _find_pbr_maps([tex_out_dir], "")
        if not maps:
            self.report({"ERROR"}, f"Painter exported to '{tex_out_dir}', but no PBR maps were matched.")
            return {"CANCELLED"}

        mat_name = _apply_pbr_to_object(target_obj, maps)
        self.report({"INFO"}, f"Pulled {len(maps)} PBR map(s) from Substance Painter -> '{mat_name}'.")
        return {"FINISHED"}


class FILEHANDLER_FH_substance_painter(FileHandler):
    bl_idname = "FILEHANDLER_FH_substance_painter"
    bl_label = "Import Substance 3D Painter (.spp / PBR Textures)"
    bl_import_operator = "import_scene.substance_painter_textures"
    bl_file_extensions = ".spp;.png;.tga;.exr;.tif;.tiff"

    @classmethod
    def poll_drop(cls, context):
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and context.active_object is not None
            and context.active_object.type == "MESH"
        )


class VIEW3D_PT_substance_painter_bridge(bpy.types.Panel):
    bl_label = "Substance 3D Painter Bridge"
    bl_idname = "VIEW3D_PT_substance_painter_bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        selected_meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]

        box = layout.box()
        if selected_meshes:
            active = context.active_object if context.active_object in selected_meshes else selected_meshes[0]
            box.label(text=f"Selected: {active.name} ({len(selected_meshes)} mesh)", icon="MESH_DATA")
        else:
            box.label(text="Select a mesh object first", icon="ERROR")

        col = layout.column(align=True)
        col.enabled = bool(selected_meshes)
        col.operator(EXPORT_OT_substance_painter.bl_idname, text="Send to Painter [Ctrl+Alt+Shift+E]", icon="EXPORT")
        col.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull from Painter [Ctrl+Alt+Shift+I]", icon="IMPORT")
        col.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import .spp / PBR Textures", icon="FILE_IMAGE")

        layout.label(text="Tip: Drag & drop .spp or PNG onto viewport", icon="INFO")

        guide = layout.box()
        guide.label(text="Quick Tutorial (1-2-3):", icon="QUESTION")
        guide.label(text="1. Select Mesh -> Send to Painter")
        guide.label(text="2. Paint in SP -> File > Export to Blender")
        guide.label(text="   (or drag & drop PNG/.spp here)")
        guide.label(text="3. Edit Seams -> Re-Unwrap & Auto-Bake")
        guide.label(text="   (Ctrl+Z undoes in 1 step)")


def menu_func_export(self, context):
    self.layout.operator(EXPORT_OT_substance_painter.bl_idname, text="Substance 3D Painter (.fbx)")


def menu_func_import(self, context):
    self.layout.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Substance 3D Painter Textures (.spp / PBR)")
    self.layout.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull from Running Substance Painter")


def menu_func_context(self, context):
    if context.selected_objects:
        self.layout.separator()
        self.layout.operator(EXPORT_OT_substance_painter.bl_idname, text="Export to Substance 3D Painter")
        self.layout.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull Textures from Substance Painter")


classes = (
    SUBSTANCE_PAINTER_AddonPreferences,
    EXPORT_OT_substance_painter,
    IMPORT_OT_substance_painter_textures,
    IMPORT_OT_substance_painter_live_pull,
    FILEHANDLER_FH_substance_painter,
    VIEW3D_PT_substance_painter_bridge,
)


def register():
    global _receiver_server, _receiver_thread

    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.VIEW3D_MT_object_context_menu.append(menu_func_context)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi_e = km.keymap_items.new(
            EXPORT_OT_substance_painter.bl_idname,
            type="E",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi_i = km.keymap_items.new(
            IMPORT_OT_substance_painter_live_pull.bl_idname,
            type="I",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        addon_keymaps.extend([(km, kmi_e), (km, kmi_i)])

    if not bpy.app.background:
        try:
            _receiver_server = _ReusableTCPServer(("127.0.0.1", BLENDER_RECEIVER_PORT), _BlenderReceiverHandler)
            _receiver_thread = threading.Thread(target=_receiver_server.serve_forever, daemon=True)
            _receiver_thread.start()
            bpy.app.timers.register(_poll_painter_push, persistent=True)
        except OSError:
            pass


def unregister():
    global _receiver_server, _receiver_thread

    if bpy.app.timers.is_registered(_poll_painter_push):
        bpy.app.timers.unregister(_poll_painter_push)
    if _receiver_server is not None:
        _receiver_server.shutdown()
        _receiver_server.server_close()
        _receiver_server = None
        _receiver_thread = None

    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

    bpy.types.VIEW3D_MT_object_context_menu.remove(menu_func_context)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

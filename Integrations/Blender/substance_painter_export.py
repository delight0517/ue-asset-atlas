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
    return 0.75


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


def _find_or_create_paint_image(obj, prefer_mask=True):
    """Find active Ucupaint mask/layer image, Texture Paint canvas, or create a 1024x1024 mask image."""
    ts = bpy.context.scene.tool_settings
    canvas = getattr(getattr(ts, "image_paint", None), "canvas", None)
    if canvas is not None:
        return canvas

    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
        mat.use_nodes = True
        obj.data.materials.append(mat)
        obj.active_material = mat
    if not mat.use_nodes:
        mat.use_nodes = True

    nodes = mat.node_tree.nodes if mat.node_tree else []
    # Prefer active image node or any TEX_IMAGE
    active_node = getattr(mat.node_tree, "nodes", None)
    if active_node and active_node.active and active_node.active.type == "TEX_IMAGE" and active_node.active.image:
        return active_node.active.image
    for n in nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            return n.image

    img_name = f"{obj.name}_Mask" if prefer_mask else f"{obj.name}_Paint"
    img = bpy.data.images.get(img_name)
    if img is None:
        img = bpy.data.images.new(img_name, width=1024, height=1024, alpha=True)
        img.generated_color = (0.0, 0.0, 0.0, 1.0)
    if mat.node_tree:
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.location = (-320, 260)
        mat.node_tree.nodes.active = tex
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and not bsdf.inputs["Base Color"].is_linked:
            mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if hasattr(ts, "image_paint"):
        ts.image_paint.canvas = img
    return img


def _fill_uv_triangle_pixels(arr, w, h, uv0, uv1, uv2, rgba):
    """Fast NumPy vectorized triangle rasterizer into (h, w, 4) float32 array."""
    import numpy as np
    x0, y0 = uv0[0] * w, uv0[1] * h
    x1, y1 = uv1[0] * w, uv1[1] * h
    x2, y2 = uv2[0] * w, uv2[1] * h

    min_x = max(0, int(min(x0, x1, x2)))
    max_x = min(w - 1, int(max(x0, x1, x2)) + 1)
    min_y = max(0, int(min(y0, y1, y2)))
    max_y = min(h - 1, int(max(y0, y1, y2)) + 1)
    if max_x < min_x or max_y < min_y:
        return

    denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(denom) < 1e-8:
        return
    inv_d = 1.0 / denom

    xs = np.arange(min_x, max_x + 1, dtype=np.float32) + 0.5
    ys = (np.arange(min_y, max_y + 1, dtype=np.float32) + 0.5)[:, None]
    w0 = ((y1 - y2) * (xs - x2) + (x2 - x1) * (ys - y2)) * inv_d
    w1 = ((y2 - y0) * (xs - x2) + (x0 - x2) * (ys - y2)) * inv_d
    w2 = 1.0 - w0 - w1
    mask = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
    arr[min_y : max_y + 1, min_x : max_x + 1][mask] = rgba


class PAINT_OT_fill_selected_faces_mask(bpy.types.Operator):
    """Fill all selected faces with foreground/mask color (Alt+Backspace)"""

    bl_idname = "paint.fill_selected_faces_mask"
    bl_label = "Fill Selected Faces (Alt+Backspace)"
    bl_description = "선택된 면들을 Alt+Backspace 방식으로 전부 칠해 마스킹/채우기를 수행합니다"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        import bmesh
        obj = context.active_object
        was_edit = (obj.mode == "EDIT")
        if was_edit:
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)

        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            if not was_edit:
                bm.free()
            self.report({"WARNING"}, "먼저 오브젝트의 UV를 생성(Unwrap)해 주세요.")
            return {"CANCELLED"}

        img = _find_or_create_paint_image(obj, prefer_mask=True)
        if img is None:
            if not was_edit:
                bm.free()
            self.report({"ERROR"}, "칠할 텍스처/마스크 이미지를 찾거나 만들 수 없습니다.")
            return {"CANCELLED"}

        w, h = img.size[0], img.size[1]
        if w <= 0 or h <= 0:
            if not was_edit:
                bm.free()
            self.report({"ERROR"}, "이미지 해상도가 유효하지 않습니다.")
            return {"CANCELLED"}

        brush = getattr(getattr(context.scene.tool_settings, "image_paint", None), "brush", None)
        if brush is not None and hasattr(brush, "color"):
            col = brush.color
            rgba = (float(col[0]), float(col[1]), float(col[2]), 1.0)
        else:
            rgba = (1.0, 1.0, 1.0, 1.0)

        sel_faces = [f for f in bm.faces if not f.hide and f.select]
        if not sel_faces:
            sel_faces = [f for f in bm.faces if not f.hide]

        import numpy as np
        arr = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(arr)
        arr2d = arr.reshape((h, w, 4))
        rgba_np = np.array(rgba, dtype=np.float32)
        filled_faces = 0
        for f in sel_faces:
            loops = f.loops
            if len(loops) < 3:
                continue
            u0 = loops[0][uv_layer].uv
            p0 = (u0.x % 1.0, u0.y % 1.0)
            for i in range(1, len(loops) - 1):
                u1 = loops[i][uv_layer].uv
                u2 = loops[i + 1][uv_layer].uv
                _fill_uv_triangle_pixels(
                    arr2d, w, h, p0, (u1.x % 1.0, u1.y % 1.0), (u2.x % 1.0, u2.y % 1.0), rgba_np
                )
            filled_faces += 1

        if not was_edit:
            bm.free()

        img.pixels.foreach_set(arr)
        img.update()
        try:
            img.pack()
        except Exception:
            pass

        if context.screen:
            for area in context.screen.areas:
                if area.type in ("VIEW_3D", "IMAGE_EDITOR"):
                    area.tag_redraw()

        self.report({"INFO"}, f"선택된 {filled_faces}개 면을 '{img.name}'에 채웠습니다 (Alt+Backspace).")
        return {"FINISHED"}


class PAINT_OT_open_painter_layers_window(bpy.types.Operator):
    """Open Substance Painter-style Layer & Mask Stack window (Alt+L)"""

    bl_idname = "paint.open_painter_layers_window"
    bl_label = "Painter Layers & Masks"
    bl_description = "섭페와 동일한 방식의 레이어·마스크 창을 띄웁니다 (Ucupaint 연동)"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=360)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        obj = getattr(context, "active_object", None)
        layout.label(text="Painter Layer & Mask Stack", icon="RENDERLAYERS")
        layout.separator()
        if obj is None or obj.type != "MESH":
            layout.label(text="메쉬 오브젝트를 먼저 선택하세요.")
            return

        row = layout.row(align=True)
        row.operator(PAINT_OT_fill_selected_faces_mask.bl_idname, text="Alt+Backspace 선택 면 채우기", icon="BRUSH_DATA")
        if hasattr(obj.data, "use_paint_mask"):
            row.prop(obj.data, "use_paint_mask", text="면 마스크", toggle=True)

        mat = obj.active_material
        yp = getattr(getattr(mat, "node_tree", None), "yp", None) if mat else None
        # Try Ucupaint native layer panel draw when available
        yp_panel = getattr(bpy.types, "YP_PT_ypaint_panel", None) or getattr(bpy.types, "NODE_PT_y_paint", None)
        if yp_panel is not None:
            try:
                yp_panel.draw(self, context)
                return
            except Exception:
                pass

        # Fallback: show Ucupaint quick setup + material image layers
        if hasattr(bpy.ops, "wm") and hasattr(bpy.ops.wm, "y_quick_ypaint_node_setup"):
            layout.operator("wm.y_quick_ypaint_node_setup", text="+ Quick Ucupaint 레이어 셋업", icon="ADD")
        elif hasattr(bpy.ops, "node") and hasattr(bpy.ops.node, "y_new_ypaint_node"):
            layout.operator("node.y_new_ypaint_node", text="+ 새 Ucupaint 레이어 노드", icon="ADD")

        if mat and mat.use_nodes and mat.node_tree:
            box = layout.box()
            box.label(text=f"Material: {mat.name}", icon="MATERIAL")
            tex_nodes = [n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"]
            if not tex_nodes:
                box.label(text="아직 이미지 레이어가 없습니다. Alt+Backspace로 바로 생성 가능!")
            for n in tex_nodes[:8]:
                r = box.row(align=True)
                img_name = n.image.name if n.image else "(Empty)"
                r.label(text=img_name, icon="IMAGE_DATA")


class VIEW3D_PT_substance_painter_bridge(bpy.types.Panel):
    bl_label = "Painter Bridge"
    bl_idname = "VIEW3D_PT_substance_painter_bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        selected_meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]

        col = layout.column(align=True)
        col.enabled = bool(selected_meshes)

        r1 = col.row(align=True)
        r1.scale_y = 1.35
        r1.operator(EXPORT_OT_substance_painter.bl_idname, text="Send to Painter", icon="EXPORT")

        r2 = col.row(align=True)
        r2.scale_y = 1.2
        r2.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull from Painter", icon="IMPORT")

        col.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import PBR / .spp", icon="FILE_IMAGE")
        col.separator()
        r3 = col.row(align=True)
        r3.operator(PAINT_OT_open_painter_layers_window.bl_idname, text="Painter 레이어 창 (Alt+L)", icon="RENDERLAYERS")
        r4 = col.row(align=True)
        r4.operator(PAINT_OT_fill_selected_faces_mask.bl_idname, text="선택 면 채우기 (Alt+BS)", icon="BRUSH_DATA")


class VIEW3D_PT_substance_painter_help(bpy.types.Panel):
    bl_label = "Help & Shortcuts"
    bl_idname = "VIEW3D_PT_substance_painter_help"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_substance_painter_bridge"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.label(text="1. Send: Ctrl+Alt+Shift+E")
        col.label(text="2. Pull: Ctrl+Alt+Shift+I")
        col.label(text="3. Bake: Ctrl+Alt+Shift+U")
        col.separator()
        col.label(text="Drop .spp / PNG on 3D view")
        col.label(text="Ctrl+Z undoes in 1 step")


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
    PAINT_OT_fill_selected_faces_mask,
    PAINT_OT_open_painter_layers_window,
    FILEHANDLER_FH_substance_painter,
    VIEW3D_PT_substance_painter_bridge,
    VIEW3D_PT_substance_painter_help,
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
        kmi_fill = km.keymap_items.new(
            PAINT_OT_fill_selected_faces_mask.bl_idname,
            type="BACK_SPACE",
            value="PRESS",
            alt=True,
        )
        kmi_layers = km.keymap_items.new(
            PAINT_OT_open_painter_layers_window.bl_idname,
            type="L",
            value="PRESS",
            alt=True,
        )
        addon_keymaps.extend([(km, kmi_e), (km, kmi_i), (km, kmi_fill), (km, kmi_layers)])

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

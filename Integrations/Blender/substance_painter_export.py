bl_info = {
    "name": "Substance 3D Painter Bridge (Export & Import)",
    "author": "Open Source Bridge",
    "version": (1, 3, 0),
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
import threading
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import AddonPreferences, FileHandler, Operator


PAINTER_EXE_NAMES = (
    "Adobe Substance 3D Painter.exe",
    "Substance 3D Painter.exe",
    "Adobe Substance Painter.exe",
    "Substance Painter.exe",
)
# Fixed, user-visible exchange folder. Re-exporting the same object overwrites its files.
DEFAULT_EXPORT_DIR = os.path.join(os.path.expanduser("~"), "Documents", "AtlasPainterBridge")
# Fixed pointer so the Painter-side plugin can find a user-chosen exchange folder.
BRIDGE_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".atlas_painter_bridge.json")
PAINTER_LIVE_LINK_HOST = "127.0.0.1"
PAINTER_LIVE_LINK_PORT = 49876
BLENDER_RECEIVER_PORT = 49877
IMAGE_EXTS = {".png", ".tga", ".exr", ".tif", ".tiff", ".jpg", ".jpeg"}

CHANNEL_KEYWORDS = {
    "base_color": ("basecolor", "base_color", "albedo", "diffuse", "color", "col"),
    "metallic": ("metallic", "metalness", "metal"),
    "roughness": ("roughness", "rough"),
    "normal": ("normal_opengl", "normal_directx", "normal", "norm", "nrm"),
    "height": ("height", "displacement", "disp", "bump"),
    "ao": ("mixed_ao", "ambientocclusion", "ambient_occlusion", "ao"),
    "opacity": ("opacity", "alpha", "transparency"),
    "emissive": ("emissive", "emission", "emit"),
}

_incoming_queue: "queue.Queue[dict]" = queue.Queue()
_receiver_server = None
_receiver_thread = None
addon_keymaps = []


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "SelectedObject"


def _registry_values(root, key_path: str, names: tuple[str, ...]) -> dict[str, str]:
    import winreg

    values: dict[str, str] = {}
    try:
        with winreg.OpenKey(root, key_path) as key:
            for name in names:
                try:
                    values[name] = str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    return values


def _registry_painter_dirs() -> list[str]:
    """Install folders of Painter entries listed in Windows 'Installed apps'."""
    if os.name != "nt":
        return []
    import winreg

    dirs: list[str] = []
    for root, base in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ):
        try:
            with winreg.OpenKey(root, base) as key:
                subkeys = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
        except OSError:
            continue
        for sub in subkeys:
            info = _registry_values(root, f"{base}\\{sub}", ("DisplayName", "InstallLocation"))
            name = info.get("DisplayName", "").lower()
            if "substance" in name and "painter" in name and info.get("InstallLocation"):
                dirs.append(info["InstallLocation"].strip('"'))
    return dirs


def _steam_painter_dirs() -> list[str]:
    """Painter folders in every Steam library listed in libraryfolders.vdf."""
    if os.name != "nt":
        return []
    import winreg

    roots = [
        _registry_values(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Valve\Steam", ("SteamPath",)).get("SteamPath", ""),
        _registry_values(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", ("InstallPath",)).get(
            "InstallPath", ""
        ),
    ]
    libraries: list[str] = []
    for steam_root in filter(None, roots):
        libraries.append(steam_root)
        try:
            with open(os.path.join(steam_root, "steamapps", "libraryfolders.vdf"), "r", encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        libraries.extend(p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', text))
    return [d for lib in libraries for d in _painter_subdirs(os.path.join(lib, "steamapps", "common"))]


def _painter_subdirs(parent: str) -> list[str]:
    try:
        return [e.path for e in os.scandir(parent) if e.is_dir() and "painter" in e.name.lower()]
    except OSError:
        return []


def _file_version(path: str) -> str:
    """Windows file version of an executable ('' when unavailable)."""
    if os.name != "nt":
        return ""
    import ctypes

    try:
        api = ctypes.windll.version
        size = api.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        block = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not api.GetFileVersionInfoW(path, 0, size, data):
            return ""
        if not api.VerQueryValueW(data, "\\", ctypes.byref(block), ctypes.byref(length)) or not length.value:
            return ""
        info = ctypes.cast(block, ctypes.POINTER(ctypes.c_uint32 * 4)).contents
        ms, ls = info[2], info[3]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"
    except Exception:
        return ""


def find_painter_installs() -> list[dict]:
    """Every Substance Painter found on this PC, newest version first."""
    candidates = [(d, "Steam") for d in _steam_painter_dirs()]
    candidates += [(d, "설치됨") for d in _registry_painter_dirs()]
    for env in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            for vendor in ("Adobe", "Allegorithmic"):
                candidates += [(d, vendor) for d in _painter_subdirs(os.path.join(base, vendor))]

    installs: list[dict] = []
    seen = set()
    for folder, source in candidates:
        for exe_name in PAINTER_EXE_NAMES:
            exe = os.path.normpath(os.path.join(folder, exe_name))
            key = os.path.normcase(os.path.realpath(exe))
            if key in seen or not os.path.isfile(exe):
                continue
            seen.add(key)
            version = _file_version(exe)
            label = f"Substance 3D Painter {version or '(버전 확인 불가)'} - {source}"
            installs.append({"exe": exe, "version": version, "label": label})
    installs.sort(key=lambda i: [int(n) for n in re.findall(r"\d+", i["version"])], reverse=True)
    return installs


def resolve_painter_exe(saved: str = "") -> str:
    """The saved executable when it still exists, else the newest detected install."""
    saved = bpy.path.abspath(saved) if saved else ""
    if saved and os.path.isfile(saved):
        return saved
    installs = find_painter_installs()
    return installs[0]["exe"] if installs else ""


def _addon_prefs():
    addon = bpy.context.preferences.addons.get(__name__)
    return addon.preferences if addon else None


def _bridge_dir(override: str = "") -> str:
    """Absolute exchange folder; also records it for the Painter-side plugin."""
    prefs = _addon_prefs()
    folder = override or (prefs.export_dir if prefs else "")
    folder = os.path.normpath(bpy.path.abspath(folder)) if folder else DEFAULT_EXPORT_DIR
    os.makedirs(folder, exist_ok=True)
    if not override:
        try:
            with open(BRIDGE_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump({"export_dir": folder}, f)
        except OSError:
            pass
    return folder


_painter_enum_cache: list[tuple[str, str, str]] = []


def _painter_enum_items(_self, _context):
    # Blender needs the returned strings kept alive on the Python side.
    global _painter_enum_cache
    _painter_enum_cache = [(i["exe"], i["label"], i["exe"]) for i in find_painter_installs()] or [
        ("NONE", "Substance Painter를 찾지 못함", "")
    ]
    return _painter_enum_cache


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


def _channel_match(stem: str) -> tuple[str, int] | None:
    """(channel, start) of the right-most channel token, so 'Metal_Frame_Roughness' is roughness."""
    lower = stem.lower()
    best = None  # (end, length, channel, start)
    for channel, keywords in CHANNEL_KEYWORDS.items():
        for kw in keywords:
            for m in re.finditer(rf"(?:^|[_\-.]){re.escape(kw)}(?=[_\-.]|$)", lower):
                found = (m.end(), m.end() - m.start(), channel, m.start())
                if best is None or found[:2] > best[:2]:
                    best = found
    return (best[2], best[3]) if best else None


def _extract_prefix(stem: str) -> str:
    found = _channel_match(stem)
    return stem[: found[1]] if found else ""


def _classify_channel(stem: str) -> str | None:
    found = _channel_match(stem)
    return found[0] if found else None


def _set_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def _detect_udim(objs) -> bool:
    for obj in objs:
        if obj is None or obj.type != "MESH":
            continue
        mesh = obj.data
        uv_layer = getattr(mesh.uv_layers, "active", None)
        if uv_layer is None and mesh.uv_layers:
            uv_layer = mesh.uv_layers[0]
        if uv_layer is None:
            continue
        for item in uv_layer.data:
            uv = item.uv
            if uv.x >= 1.001 or uv.y >= 1.001 or uv.x < -0.001 or uv.y < -0.001:
                return True
    return False


def _find_companion_high_poly(low_objs: list) -> list:
    highs = []
    seen = set()
    for low in low_objs:
        base = re.sub(r"(_low(?:\.\d+)?)$", "", low.name, flags=re.IGNORECASE)
        candidates = (f"{base}_high", f"{low.name}_high", f"{base}_High")
        for cand_name in candidates:
            cand = bpy.data.objects.get(cand_name)
            if cand is not None and cand.type == "MESH" and cand not in low_objs and cand.name not in seen:
                seen.add(cand.name)
                highs.append(cand)
    return highs


def _export_open_painter_baked_maps(low_objs: list, out_dir: str) -> dict[str, dict[str, str]]:
    """{material / Texture Set name: {map kind: png path}}"""
    exported: dict[str, dict[str, str]] = {}
    scene = getattr(bpy.context, "scene", None)
    project = getattr(scene, "open_painter", None) if scene else None
    if project is None:
        return exported
    target_set = set(low_objs)
    matched_sets = [
        ts for ts in getattr(project, "texture_sets", ())
        if any(getattr(ref, "object", None) in target_set for ref in getattr(ts, "assignments", ()))
    ]
    if not matched_sets:
        return exported
    os.makedirs(out_dir, exist_ok=True)
    for ts in matched_sets:
        for prop in getattr(ts, "baked_maps", ()):
            img = getattr(prop, "image", None)
            kind = getattr(prop, "kind", "")
            if img is None or not kind or not getattr(img, "has_data", False):
                continue
            out_path = os.path.join(out_dir, f"{_sanitize_filename(ts.name)}_{kind}.png")
            prev_path = img.filepath_raw
            prev_fmt = img.file_format
            try:
                img.filepath_raw = out_path
                img.file_format = "PNG"
                img.save()
                if os.path.isfile(out_path):
                    set_name = getattr(getattr(ts, "material", None), "name", "") or ts.name
                    exported.setdefault(set_name, {})[kind] = out_path
            except Exception:
                pass
            finally:
                try:
                    img.filepath_raw = prev_path
                    img.file_format = prev_fmt
                except Exception:
                    pass
    return exported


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


def _load_image_node(nodes, path: str, colorspace: str, location: tuple[int, int], is_udim: bool = False):
    tex = nodes.new("ShaderNodeTexImage")
    tex.location = location
    img = bpy.data.images.load(path, check_existing=True)
    if is_udim or re.search(r"[._]10\d\d\.", os.path.basename(path)):
        try:
            img.source = "TILED"
        except Exception:
            pass
    img.reload()
    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    tex.image = img
    return tex


GLTF_GROUP_NAME = "glTF Material Output"


def _gltf_output_group():
    """The node group Blender's glTF exporter reads ambient occlusion from."""
    group = bpy.data.node_groups.get(GLTF_GROUP_NAME)
    if group is None:
        group = bpy.data.node_groups.new(GLTF_GROUP_NAME, "ShaderNodeTree")
        group.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    return group


def _apply_pbr_to_material(
    mat,
    maps: dict[str, str],
    normal_format: str = "OpenGL",
    is_udim: bool = False,
    include_height: bool = True,
    for_gltf: bool = False,
) -> str:
    """Wire the maps onto a Principled BSDF.

    ``for_gltf`` builds the plain layout the glTF exporter understands: AO goes to the
    glTF occlusion input instead of being multiplied in, and there is no bump chain.
    """
    mat["atlas_pbr_maps"] = json.dumps(
        {"maps": maps, "normal_format": normal_format, "udim": is_udim, "include_height": include_height}
    )
    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)

    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (180, 0)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    base_socket = None
    if "base_color" in maps and os.path.isfile(maps["base_color"]):
        tex_bc = _load_image_node(nodes, maps["base_color"], "sRGB", (-520, 360), is_udim=is_udim)
        base_socket = tex_bc.outputs["Color"]

    if "ao" in maps and os.path.isfile(maps["ao"]):
        tex_ao = _load_image_node(nodes, maps["ao"], "Non-Color", (-520, 620), is_udim=is_udim)
        if for_gltf:
            occlusion = nodes.new("ShaderNodeGroup")
            occlusion.node_tree = _gltf_output_group()
            occlusion.location = (180, 420)
            links.new(tex_ao.outputs["Color"], occlusion.inputs["Occlusion"])
            if base_socket is not None:
                links.new(base_socket, bsdf.inputs["Base Color"])
        elif base_socket is not None:
            mix = nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.location = (-160, 400)
            mix.inputs["Factor"].default_value = 1.0
            links.new(base_socket, mix.inputs["A"])
            links.new(tex_ao.outputs["Color"], mix.inputs["B"])
            links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
        else:
            links.new(tex_ao.outputs["Color"], bsdf.inputs["Base Color"])
    elif base_socket is not None:
        links.new(base_socket, bsdf.inputs["Base Color"])

    if "metallic" in maps and os.path.isfile(maps["metallic"]):
        tex = _load_image_node(nodes, maps["metallic"], "Non-Color", (-520, 80), is_udim=is_udim)
        links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])

    if "roughness" in maps and os.path.isfile(maps["roughness"]):
        tex = _load_image_node(nodes, maps["roughness"], "Non-Color", (-520, -180), is_udim=is_udim)
        links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])

    normal_out_socket = None
    if "normal" in maps and os.path.isfile(maps["normal"]):
        tex_n = _load_image_node(nodes, maps["normal"], "Non-Color", (-680, -460), is_udim=is_udim)
        nrm_map = nodes.new("ShaderNodeNormalMap")
        nrm_map.location = (-180, -440)
        if str(normal_format).lower() == "directx":
            sep = nodes.new("ShaderNodeSeparateColor")
            sep.location = (-460, -460)
            inv = nodes.new("ShaderNodeMath")
            inv.operation = "SUBTRACT"
            inv.location = (-360, -520)
            inv.inputs[0].default_value = 1.0
            comb = nodes.new("ShaderNodeCombineColor")
            comb.location = (-280, -460)
            links.new(tex_n.outputs["Color"], sep.inputs["Color"])
            links.new(sep.outputs["Red"], comb.inputs["Red"])
            links.new(sep.outputs["Green"], inv.inputs[1])
            links.new(inv.outputs["Value"], comb.inputs["Green"])
            links.new(sep.outputs["Blue"], comb.inputs["Blue"])
            links.new(comb.outputs["Color"], nrm_map.inputs["Color"])
        else:
            links.new(tex_n.outputs["Color"], nrm_map.inputs["Color"])
        normal_out_socket = nrm_map.outputs["Normal"]

    use_bump = not for_gltf and (include_height or normal_out_socket is None)
    if use_bump and "height" in maps and os.path.isfile(maps["height"]):
        tex_h = _load_image_node(nodes, maps["height"], "Non-Color", (-520, -740), is_udim=is_udim)
        bump = nodes.new("ShaderNodeBump")
        bump.location = (-20, -600)
        bump.inputs["Strength"].default_value = 0.25
        bump.inputs["Distance"].default_value = 0.01
        links.new(tex_h.outputs["Color"], bump.inputs["Height"])
        if normal_out_socket is not None:
            links.new(normal_out_socket, bump.inputs["Normal"])
        normal_out_socket = bump.outputs["Normal"]

    if normal_out_socket is not None:
        links.new(normal_out_socket, bsdf.inputs["Normal"])

    if "opacity" in maps and os.path.isfile(maps["opacity"]) and "Alpha" in bsdf.inputs:
        tex_op = _load_image_node(nodes, maps["opacity"], "Non-Color", (-520, -980), is_udim=is_udim)
        links.new(tex_op.outputs["Color"], bsdf.inputs["Alpha"])

    if "emissive" in maps and os.path.isfile(maps["emissive"]) and "Emission Color" in bsdf.inputs:
        tex_e = _load_image_node(nodes, maps["emissive"], "sRGB", (-520, -1220), is_udim=is_udim)
        links.new(tex_e.outputs["Color"], bsdf.inputs["Emission Color"])
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = 1.0

    return mat.name


def _apply_pbr_to_object(
    obj,
    maps: dict[str, str],
    normal_format: str = "OpenGL",
    is_udim: bool = False,
) -> str:
    mat_name = f"{obj.name}_SP_PBR"
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(name=mat_name)
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)
    return _apply_pbr_to_material(mat, maps, normal_format=normal_format, is_udim=is_udim)


def _sync_to_open_painter(
    obj,
    mat,
    maps: dict[str, str],
    mesh_maps: dict[str, str],
    layer_name: str,
    spp_path: str = "",
):
    """Mirror imported Substance Painter channels & baked mesh maps into Open Painter's set when enabled."""
    if spp_path:
        obj["sp_project_path"] = spp_path
    if mat is not None:
        mat["sp_texture_set"] = layer_name
    scene = getattr(bpy.context, "scene", None)
    project = getattr(scene, "open_painter", None) if scene else None
    if project is None:
        return
    try:
        import importlib
        bake_manager = importlib.import_module("bl_ext.user_default.open_painter.baking.bake_manager")
        ts = next(
            (
                item for item in project.texture_sets
                if item.material == mat or any(ref.object == obj and item.name == mat.name for ref in item.assignments)
            ),
            None,
        )
        if ts is None:
            ts = next(
                (item for item in project.texture_sets if any(ref.object == obj for ref in item.assignments)),
                None,
            )
        if ts is None:
            return
        for kind, img_path in (mesh_maps or {}).items():
            if not img_path or not os.path.isfile(img_path):
                continue
            img = bpy.data.images.load(img_path, check_existing=True)
            img.reload()
            try:
                img.colorspace_settings.name = "Non-Color"
            except Exception:
                pass
            bake_manager.register_map(ts, kind, img)
        layer = next((l for l in ts.layers if l.name == layer_name), None)
        if layer is None and maps:
            try:
                layer = ts.layers.add()
                layer.name = layer_name
                layer.layer_type = "FILL"
            except Exception:
                layer = None
        if layer is not None:
            ch_map = {
                "base_color": "BASE_COLOR",
                "metallic": "METALLIC",
                "roughness": "ROUGHNESS",
                "normal": "NORMAL",
                "height": "HEIGHT",
                "opacity": "OPACITY",
                "emissive": "EMISSIVE",
            }
            for src_key, op_ch in ch_map.items():
                img_path = maps.get(src_key)
                if not img_path or not os.path.isfile(img_path):
                    continue
                img = bpy.data.images.load(img_path, check_existing=True)
                ch_prop = next((c for c in getattr(layer, "channels", ()) if c.channel == op_ch), None)
                if ch_prop is None and hasattr(layer, "channels"):
                    try:
                        ch_prop = layer.channels.add()
                        ch_prop.channel = op_ch
                    except Exception:
                        ch_prop = None
                if ch_prop is not None:
                    ch_prop.enabled = True
                    if hasattr(ch_prop, "image"):
                        ch_prop.image = img
    except Exception:
        pass


def _resolve_slot_material(obj, ts_name: str, slot_fallback: int):
    for idx, mat in enumerate(obj.data.materials):
        if mat is not None and _set_key(mat.name) == _set_key(ts_name):
            return idx, mat
    if 0 <= slot_fallback < len(obj.data.materials) and obj.data.materials[slot_fallback] is not None and len(obj.data.materials) == 1:
        return slot_fallback, obj.data.materials[slot_fallback]
    mat = bpy.data.materials.get(ts_name) or bpy.data.materials.new(name=ts_name)
    obj.data.materials.append(mat)
    return len(obj.data.materials) - 1, mat


def _apply_roundtrip_manifest_to_object(obj, manifest_path: str) -> tuple[list[str], int]:
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    normal_format = manifest.get("normal_format", "OpenGL")
    is_udim = bool(manifest.get("use_udim", False))
    spp_path = manifest.get("spp_path", "") or ""
    obj["sp_roundtrip_manifest"] = manifest_path
    if spp_path:
        obj["sp_project_path"] = spp_path

    include_height = not manifest.get("normal_includes_height", False)

    applied_mats: list[str] = []
    total_maps = 0
    slot_keys = {_set_key(m.name) for m in obj.data.materials if m is not None}
    texture_sets = list(manifest.get("texture_sets", ()))
    # When the object already owns some of the sets, the others belong to other objects.
    any_match = any(_set_key(e.get("name", "")) in slot_keys for e in texture_sets)
    for idx, ts_entry in enumerate(texture_sets):
        ts_name = ts_entry.get("name") or f"{obj.name}_Set{idx}"
        channels = ts_entry.get("channels", {}) or {}
        mesh_maps = ts_entry.get("mesh_maps", {}) or {}
        if not channels and not mesh_maps:
            continue
        if any_match and _set_key(ts_name) not in slot_keys:
            continue
        _slot_idx, mat = _resolve_slot_material(obj, ts_name, idx)
        if channels:
            _apply_pbr_to_material(
                mat, channels, normal_format=normal_format, is_udim=is_udim, include_height=include_height
            )
        _sync_to_open_painter(
            obj,
            mat,
            channels,
            mesh_maps,
            layer_name=f"{ts_name}_SP",
            spp_path=spp_path,
        )
        applied_mats.append(mat.name)
        total_maps += len(channels) + len(mesh_maps)
    return applied_mats, total_maps


def _import_painter_object_into_scene(
    mesh_path: str,
    tex_dir: str,
    base_name: str,
    manifest_path: str = "",
) -> tuple[bool, str]:
    if not manifest_path and tex_dir:
        candidate = os.path.join(tex_dir, "sp_roundtrip_manifest.json")
        if os.path.isfile(candidate):
            manifest_path = candidate

    # Objects already in this scene that own one of the Texture Sets get the maps directly,
    # so a second round trip never adds a duplicate copy of the mesh.
    existing = []
    if manifest_path and os.path.isfile(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            set_keys = {_set_key(e.get("name", "")) for e in json.load(f).get("texture_sets", ())}
        existing = [
            o for o in bpy.context.scene.objects
            if o.type == "MESH"
            and not o.name.lower().endswith("_high")
            and any(m is not None and _set_key(m.name) in set_keys for m in o.data.materials)
        ]
    if existing:
        summary = []
        for obj in existing:
            mats, total = _apply_roundtrip_manifest_to_object(obj, manifest_path)
            summary.append(f"{obj.name}:{len(mats)}mat/{total}map")
        return True, f"Updated existing object(s) ({', '.join(summary)})"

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
    is_existing_target = False
    if not new_objs:
        target = bpy.data.objects.get(base_name)
        if target and target.type == "MESH":
            new_objs = [target]
            is_existing_target = True

    if not new_objs:
        return False, "No mesh object imported or matched in Blender scene"

    if manifest_path and os.path.isfile(manifest_path):
        summary = []
        for idx, obj in enumerate(new_objs):
            if not is_existing_target:
                obj.name = f"{base_name}_SP" if idx == 0 else f"{base_name}_SP_{idx}"
            mats, total = _apply_roundtrip_manifest_to_object(obj, manifest_path)
            summary.append(f"{obj.name}:{len(mats)}mat/{total}map")
        return True, f"Lossless round-trip applied ({', '.join(summary)})"

    maps = _find_pbr_maps([tex_dir], "") if tex_dir else {}
    for idx, obj in enumerate(new_objs):
        if not is_existing_target:
            desired = f"{base_name}_SP" if idx == 0 else f"{base_name}_SP_{idx}"
            obj.name = desired
        if maps:
            _apply_pbr_to_object(obj, maps, is_udim=_detect_udim([obj]))

    return True, f"Added {len(new_objs)} Substance Painter object(s) with {len(maps)} PBR map(s)"


class _BlenderReceiverHandler(socketserver.StreamRequestHandler):
    def handle(self):
        raw = self.rfile.readline(262144).decode("utf-8", errors="replace").strip()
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
                manifest_path=data.get("manifest_path", ""),
            )
    return 0.75


class SUBSTANCE_PAINTER_AddonPreferences(AddonPreferences):
    bl_idname = __name__

    painter_exe: StringProperty(
        name="Substance 3D Painter Executable",
        subtype="FILE_PATH",
        default="",
        description="Leave empty to auto-detect the installed Substance 3D Painter",
    )

    export_dir: StringProperty(
        name="섭페 내보내기 저장 위치",
        subtype="DIR_PATH",
        default=DEFAULT_EXPORT_DIR,
        description="Folder for exported meshes and textures. Re-exporting the same object overwrites its files",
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
        for install in find_painter_installs():
            layout.label(text=f"감지됨: {install['label']}  ({install['exe']})")
        layout.prop(self, "export_dir")
        layout.prop(self, "use_live_link")
        if self.use_live_link:
            layout.prop(self, "live_link_mode")


def _export_selected_fbx(filepath: str, has_ngons: bool):
    bpy.ops.export_scene.fbx(
        filepath=filepath,
        use_selection=True,
        object_types={"MESH"},
        use_mesh_modifiers=True,
        mesh_smooth_type="FACE",
        use_tspace=not has_ngons,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Y",
        axis_up="Z",
    )


class EXPORT_OT_substance_painter(Operator):
    """Export selected mesh(es), companion _high mesh, and Open Painter baked maps to Substance 3D Painter"""

    bl_idname = "export_scene.substance_painter"
    bl_label = "Substance 3D Painter (.fbx)"
    bl_options = {"REGISTER"}

    launch_painter: BoolProperty(
        name="Launch Substance Painter",
        default=True,
        options={"SKIP_SAVE"},
    )
    export_dir_override: StringProperty(
        name="Export Directory Override",
        default="",
        options={"SKIP_SAVE"},
    )
    painter_choice: EnumProperty(
        name="섭페 버전",
        items=_painter_enum_items,
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        # One install: export right away. Two or more: let the user pick the version.
        installs = find_painter_installs()
        if not self.launch_painter or len(installs) < 2:
            return self.execute(context)
        prefs = _addon_prefs()
        saved = os.path.normcase(prefs.painter_exe) if prefs and prefs.painter_exe else ""
        self.painter_choice = next(
            (i["exe"] for i in installs if os.path.normcase(i["exe"]) == saved), installs[0]["exe"]
        )
        return context.window_manager.invoke_props_dialog(self, width=520)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "painter_choice")
        prefs = _addon_prefs()
        if prefs:
            layout.prop(prefs, "export_dir", text="저장 위치")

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

        prefs = _addon_prefs()
        use_live_link = prefs.use_live_link if prefs else True
        live_link_mode = prefs.live_link_mode if prefs else "RELOAD"

        if self.properties.is_property_set("painter_choice") and os.path.isfile(self.painter_choice):
            painter_exe = self.painter_choice
            if prefs:
                prefs.painter_exe = painter_exe
        else:
            painter_exe = resolve_painter_exe(prefs.painter_exe if prefs else "")

        try:
            export_dir = _bridge_dir(self.export_dir_override)
        except OSError as exc:
            self.report({"ERROR"}, f"저장 위치를 만들 수 없습니다: {exc}")
            return {"CANCELLED"}
        active = context.active_object if context.active_object in selected_meshes else selected_meshes[0]
        base_name = _sanitize_filename(active.name)
        fbx_path = os.path.join(export_dir, f"{base_name}.fbx")

        has_ngons = any(len(p.vertices) > 4 for obj in selected_meshes for p in obj.data.polygons)
        try:
            _export_selected_fbx(fbx_path, has_ngons)
        except Exception as exc:
            self.report({"ERROR"}, f"FBX export failed: {exc}")
            return {"CANCELLED"}

        high_objs = _find_companion_high_poly(selected_meshes)
        high_fbx_path = ""
        if high_objs:
            high_fbx_path = os.path.join(export_dir, f"{base_name}_high.fbx")
            prev_selected = list(context.selected_objects)
            prev_active = context.view_layer.objects.active
            try:
                for obj in prev_selected:
                    obj.select_set(False)
                for h_obj in high_objs:
                    h_obj.select_set(True)
                context.view_layer.objects.active = high_objs[0]
                high_ngons = any(len(p.vertices) > 4 for obj in high_objs for p in obj.data.polygons)
                _export_selected_fbx(high_fbx_path, high_ngons)
            except Exception:
                high_fbx_path = ""
            finally:
                for obj in list(context.selected_objects):
                    obj.select_set(False)
                for obj in prev_selected:
                    try:
                        obj.select_set(True)
                    except Exception:
                        pass
                context.view_layer.objects.active = prev_active

        use_udim = _detect_udim(selected_meshes)
        baked_maps_dir = os.path.join(export_dir, "baked_maps", base_name)
        baked_maps_by_set = _export_open_painter_baked_maps(selected_meshes, baked_maps_dir)
        baked_maps = {kind: path for maps in baked_maps_by_set.values() for kind, path in maps.items()}
        material_slots = [
            mat.name for obj in selected_meshes for mat in obj.data.materials if mat is not None
        ]

        manifest = {
            "schema_version": 1,
            "mesh_path": fbx_path,
            "high_mesh_path": high_fbx_path,
            "object_name": active.name,
            "use_udim": use_udim,
            "normal_format": "OpenGL",
            "resolution": 2048,
            "material_slots": material_slots,
            "baked_maps": baked_maps,
            "baked_maps_by_set": baked_maps_by_set,
            "blend_file": bpy.data.filepath,
            "blender_exe": bpy.app.binary_path,
        }
        atlas_manifest_path = os.path.join(export_dir, "atlas_roundtrip_manifest.json")
        try:
            with open(atlas_manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)
        except Exception:
            pass

        session_path = os.path.join(export_dir, "bridge_session.json")
        try:
            with open(session_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)
        except Exception:
            pass

        if use_live_link and self.launch_painter:
            ok, data = _send_live_link_request(
                {
                    "action": "open_or_reload",
                    "mesh_path": fbx_path,
                    "high_mesh_path": high_fbx_path,
                    "use_udim": use_udim,
                    "normal_format": "OpenGL",
                    "resolution": 2048,
                    "baked_maps": baked_maps,
                    "baked_maps_by_set": baked_maps_by_set,
                    "mode": live_link_mode,
                },
                timeout=3.0,
            )
            if ok:
                self.report(
                    {"INFO"},
                    f"Exported '{base_name}.fbx' ({len(material_slots)} slot, {len(baked_maps)} baked maps) -> Substance 3D Painter ({data.get('message', 'OK')})",
                )
                return {"FINISHED"}

        if not self.launch_painter:
            self.report(
                {"INFO"},
                f"Exported lossless bridge package '{fbx_path}'.",
            )
            return {"FINISHED"}

        if not painter_exe:
            self.report(
                {"WARNING"},
                f"'{fbx_path}' 저장 완료. 설치된 Substance Painter를 찾지 못해 열지 않았습니다 "
                "(애드온 설정에서 실행 파일을 지정하세요).",
            )
            return {"FINISHED"}

        try:
            subprocess.Popen([painter_exe, "--mesh", fbx_path])
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to launch Substance 3D Painter: {exc}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"'{fbx_path}' 저장 후 Substance 3D Painter를 실행했습니다.")
        return {"FINISHED"}


def _opengl_normal_copy(path: str) -> str:
    """Write a green-flipped copy of a DirectX normal map next to the original."""
    import numpy as np

    out_path = os.path.splitext(path)[0] + "_toGL.png"
    source = bpy.data.images.load(path, check_existing=False)
    try:
        source.colorspace_settings.name = "Non-Color"
        width, height = source.size
        pixels = np.empty(width * height * 4, dtype=np.float32)
        source.pixels.foreach_get(pixels)
        pixels[1::4] = 1.0 - pixels[1::4]
        flipped = bpy.data.images.new("atlas_normal_gl", width, height, alpha=True)
        try:
            flipped.colorspace_settings.name = "Non-Color"
            flipped.pixels.foreach_set(pixels)
            flipped.filepath_raw = out_path
            flipped.file_format = "PNG"
            flipped.save()
        finally:
            bpy.data.images.remove(flipped)
    finally:
        bpy.data.images.remove(source)
    return out_path


def export_unreal_glb(filepath: str, objects: list) -> list[str]:
    """Export objects as one GLB for Unreal's built-in importer. Returns rebuilt material names.

    Materials wired by this add-on are swapped for a glTF-friendly twin during the export
    and restored afterwards, so the .blend is left as it was.
    """
    slots = [s for o in objects for s in o.material_slots if s.material is not None]
    originals = {s.material for s in slots if s.material.get("atlas_pbr_maps")}
    swapped = []  # (slot, original)
    twins = []  # (twin, original, original name)
    try:
        for original in originals:
            info = json.loads(original["atlas_pbr_maps"])
            if info.get("udim"):
                raise ValueError(f"'{original.name}' uses UDIM tiles, which glTF cannot carry")
            maps = dict(info["maps"])
            normal_format = str(info.get("normal_format", "OpenGL"))
            if normal_format.lower() == "directx" and os.path.isfile(maps.get("normal", "")):
                maps["normal"] = _opengl_normal_copy(maps["normal"])
            name = original.name
            original.name = name[:55] + "~atlas"
            twin = bpy.data.materials.new(name)
            twins.append((twin, original, name))
            _apply_pbr_to_material(twin, maps, for_gltf=True)
            twin.use_backface_culling = original.use_backface_culling
            for slot in slots:
                if slot.material == original:
                    slot.material = twin
                    swapped.append((slot, original))

        previous = list(bpy.context.selected_objects)
        active = bpy.context.view_layer.objects.active
        try:
            for obj in previous:
                obj.select_set(False)
            for obj in objects:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = objects[0]
            bpy.ops.export_scene.gltf(
                filepath=filepath, export_format="GLB", use_selection=True, export_apply=True, export_yup=True
            )
        finally:
            for obj in objects:
                obj.select_set(False)
            for obj in previous:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = active
    finally:
        for slot, original in swapped:
            slot.material = original
        for twin, original, name in twins:
            bpy.data.materials.remove(twin)
            original.name = name
    return sorted(name for _twin, _original, name in twins)


class EXPORT_OT_atlas_unreal_glb(Operator):
    """Export selected mesh(es) as a GLB with PBR textures; Unreal builds the materials on import"""

    bl_idname = "export_scene.atlas_unreal_glb"
    bl_label = "Unreal Engine (.glb, materials included)"
    bl_options = {"REGISTER"}

    export_dir_override: StringProperty(name="Export Directory Override", default="", options={"SKIP_SAVE"})

    def execute(self, context):
        meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not meshes:
            self.report({"ERROR"}, "No mesh object selected. Select at least one mesh object first.")
            return {"CANCELLED"}
        active = context.active_object if context.active_object in meshes else meshes[0]
        try:
            folder = os.path.join(_bridge_dir(self.export_dir_override), "unreal")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{_sanitize_filename(active.name)}.glb")
            rebuilt = export_unreal_glb(path, meshes)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, f"Unreal export failed: {exc}")
            return {"CANCELLED"}
        context.window_manager.clipboard = path
        self.report(
            {"INFO"},
            f"'{path}' 저장 ({len(rebuilt)} Painter 재질). 경로를 복사했습니다. Unreal 콘텐츠 브라우저에 끌어다 놓으세요.",
        )
        return {"FINISHED"}


class IMPORT_OT_substance_painter_textures(Operator):
    """Import Substance 3D Painter manifest / .spp / PBR textures losslessly onto the active mesh"""

    bl_idname = "import_scene.substance_painter_textures"
    bl_label = "Substance 3D Painter Textures (.spp / Manifest / PBR)"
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

        prefs = _addon_prefs()
        bridge_dir = _bridge_dir()
        painter_exe = resolve_painter_exe(prefs.painter_exe if prefs else "")
        tex_out_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(target_obj.name))

        ext = os.path.splitext(path)[1].lower()
        if ext == ".json" and os.path.isfile(path):
            mats, total = _apply_roundtrip_manifest_to_object(target_obj, path)
            self.report({"INFO"}, f"Applied manifest to '{target_obj.name}': {len(mats)} material(s), {total} map(s).")
            return {"FINISHED"}

        search_dirs: list[str] = []
        prefix_hint = ""
        manifest_path = ""

        if ext == ".spp":
            spp_dir = os.path.dirname(path)
            spp_stem = os.path.splitext(os.path.basename(path))[0]
            prefix_hint = spp_stem
            for cand_dir in (
                spp_dir,
                os.path.join(spp_dir, "textures"),
                os.path.join(spp_dir, "export"),
                os.path.join(spp_dir, f"{spp_stem}_textures"),
                tex_out_dir,
            ):
                m_cand = os.path.join(cand_dir, "sp_roundtrip_manifest.json")
                if os.path.isfile(m_cand):
                    manifest_path = m_cand
                    break
                search_dirs.append(cand_dir)

            if not manifest_path:
                os.makedirs(tex_out_dir, exist_ok=True)
                ok, data = _send_live_link_request(
                    {"action": "export_to_blender", "spp_path": path, "export_dir": tex_out_dir},
                    timeout=45.0,
                )
                if ok:
                    if data.get("manifest_path") and os.path.isfile(data["manifest_path"]):
                        manifest_path = data["manifest_path"]
                    elif os.path.isfile(os.path.join(tex_out_dir, "sp_roundtrip_manifest.json")):
                        manifest_path = os.path.join(tex_out_dir, "sp_roundtrip_manifest.json")
                    else:
                        search_dirs.insert(0, tex_out_dir)
                else:
                    maps = _find_pbr_maps(search_dirs, prefix_hint)
                    if not maps:
                        if os.path.isfile(painter_exe):
                            try:
                                subprocess.Popen([painter_exe, path])
                                self.report(
                                    {"WARNING"},
                                    f"Launched Substance Painter for '{os.path.basename(path)}'; click File > Export to Blender once loaded.",
                                )
                                return {"CANCELLED"}
                            except Exception:
                                pass
                        self.report(
                            {"WARNING"},
                            f"No exported PBR textures or manifest found next to '{os.path.basename(path)}' and Painter Live Link was unavailable ({data.get('error', '')}).",
                        )
                        return {"CANCELLED"}
        elif os.path.isdir(path):
            m_cand = os.path.join(path, "sp_roundtrip_manifest.json")
            if os.path.isfile(m_cand):
                manifest_path = m_cand
            search_dirs.extend([path, os.path.join(path, "textures"), os.path.join(path, "export")])
        else:
            parent_dir = os.path.dirname(path)
            m_cand = os.path.join(parent_dir, "sp_roundtrip_manifest.json")
            if os.path.isfile(m_cand):
                manifest_path = m_cand
            stem = os.path.splitext(os.path.basename(path))[0]
            prefix_hint = _extract_prefix(stem)
            search_dirs.append(parent_dir)

        if manifest_path and os.path.isfile(manifest_path):
            mats, total = _apply_roundtrip_manifest_to_object(target_obj, manifest_path)
            if ext == ".spp":
                target_obj["sp_project_path"] = path
            self.report(
                {"INFO"},
                f"Imported lossless Painter manifest to '{target_obj.name}': {len(mats)} material(s), {total} map(s).",
            )
            return {"FINISHED"}

        maps = _find_pbr_maps(search_dirs, prefix_hint)
        if not maps:
            self.report({"ERROR"}, "Could not match any Substance Painter PBR maps (BaseColor/Roughness/Metallic/Normal).")
            return {"CANCELLED"}

        mat_name = _apply_pbr_to_object(target_obj, maps, is_udim=_detect_udim([target_obj]))
        mat = target_obj.active_material
        _sync_to_open_painter(
            target_obj,
            mat,
            maps,
            {},
            layer_name=mat_name,
            spp_path=path if ext == ".spp" else "",
        )
        self.report(
            {"INFO"},
            f"Applied {len(maps)} PBR map(s) ({', '.join(maps.keys())}) to '{target_obj.name}' [{mat_name}].",
        )
        return {"FINISHED"}


class IMPORT_OT_substance_painter_live_pull(Operator):
    """Pull full multi-Texture-Set PBR + mesh maps + manifest from running Substance 3D Painter"""

    bl_idname = "import_scene.substance_painter_live_pull"
    bl_label = "Pull Textures from Running Substance Painter"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        target_obj = context.active_object
        if target_obj is None or target_obj.type != "MESH":
            self.report({"ERROR"}, "Select a target mesh object in Blender first.")
            return {"CANCELLED"}

        bridge_dir = _bridge_dir()
        tex_out_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(target_obj.name))
        os.makedirs(tex_out_dir, exist_ok=True)

        ok, data = _send_live_link_request(
            {"action": "export_to_blender", "export_dir": tex_out_dir},
            timeout=45.0,
        )
        if not ok:
            self.report({"ERROR"}, f"Substance Painter Live Link failed: {data.get('error', 'Not connected')}")
            return {"CANCELLED"}

        manifest_path = data.get("manifest_path") or os.path.join(tex_out_dir, "sp_roundtrip_manifest.json")
        if manifest_path and os.path.isfile(manifest_path):
            mats, total = _apply_roundtrip_manifest_to_object(target_obj, manifest_path)
            self.report(
                {"INFO"},
                f"Pulled lossless Substance Painter project -> '{target_obj.name}' ({len(mats)} material(s), {total} map(s)).",
            )
            return {"FINISHED"}

        maps = _find_pbr_maps([tex_out_dir], "")
        if not maps:
            self.report({"ERROR"}, f"Painter exported to '{tex_out_dir}', but no PBR maps were matched.")
            return {"CANCELLED"}

        mat_name = _apply_pbr_to_object(target_obj, maps, is_udim=_detect_udim([target_obj]))
        _sync_to_open_painter(target_obj, target_obj.active_material, maps, {}, layer_name=mat_name)
        self.report({"INFO"}, f"Pulled {len(maps)} PBR map(s) from Substance Painter -> '{mat_name}'.")
        return {"FINISHED"}


class FILEHANDLER_FH_substance_painter(FileHandler):
    bl_idname = "FILEHANDLER_FH_substance_painter"
    bl_label = "Import Substance 3D Painter (.spp / Manifest / PBR Textures)"
    bl_import_operator = "import_scene.substance_painter_textures"
    bl_file_extensions = ".spp;.json;.png;.tga;.exr;.tif;.tiff"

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

        prefs = _addon_prefs()
        if prefs:
            layout.prop(prefs, "export_dir", text="저장 위치")

        r2 = col.row(align=True)
        r2.scale_y = 1.2
        r2.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull from Painter", icon="IMPORT")

        col.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import PBR / .spp", icon="FILE_IMAGE")
        col.separator()
        col.operator(EXPORT_OT_atlas_unreal_glb.bl_idname, text="Send to Unreal (.glb)", icon="EXPORT")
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
    self.layout.operator(EXPORT_OT_atlas_unreal_glb.bl_idname)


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
    EXPORT_OT_atlas_unreal_glb,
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

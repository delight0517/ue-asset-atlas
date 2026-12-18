bl_info = {
    "name": "Substance 3D Painter Bridge (Export & Import)",
    "author": "Open Source Bridge",
    "version": (1, 4, 0),
    "blender": (4, 1, 0),
    "location": "3D Viewport Header & Studio (Ctrl+Alt+Shift+R), File > Export/Import, N-Panel",
    "description": "Two-way bridge with Substance 3D Painter: hotkeys, drag-and-drop PBR, and live object import",
    "category": "Import-Export",
}

import contextlib
import csv
import json
import math
import os
import queue
import re
import socket
import socketserver
import subprocess
import threading
import time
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
PAINTER_LIVE_LINK_PORT = 29876
BLENDER_RECEIVER_PORT = 29877
IMAGE_EXTS = {".png", ".tga", ".exr", ".tif", ".tiff", ".jpg", ".jpeg"}

CHANNEL_KEYWORDS = {
    "base_color": ("basecolor", "base_color", "albedo", "diffuse", "color", "col", "basemap", "albedotransparency"),
    "metallic": ("metallic", "metalness", "metal"),
    "roughness": ("roughness", "rough"),
    "normal": ("normal_opengl", "normal_directx", "normal", "norm", "nrm"),
    "height": ("height", "displacement", "disp", "bump"),
    "ao": ("mixed_ao", "ambientocclusion", "ambient_occlusion", "ao"),
    "opacity": ("opacity", "alpha", "transparency"),
    "emissive": ("emissive", "emission", "emit"),
    # Channel-packed maps written by Substance 3D Painter's engine export presets.
    "orm": ("occlusionroughnessmetallic", "orm"),  # Unreal Engine (Packed), glTF: R=AO G=rough B=metal
    "metallic_smoothness": ("metallicsmoothness",),  # Unity: R=metal A=smoothness
    "mask_map": ("maskmap",),  # Unity HDRP: R=metal G=AO A=smoothness
}

# Packed map -> {channel: (Separate Color output, invert)}. Alpha is read from the image node.
PACKED_LAYOUTS = {
    "orm": {"ao": ("Red", False), "roughness": ("Green", False), "metallic": ("Blue", False)},
    "metallic_smoothness": {"metallic": ("Red", False), "roughness": ("Alpha", True)},
    "mask_map": {"metallic": ("Red", False), "ao": ("Green", False), "roughness": ("Alpha", True)},
}


def _packed_sockets(nodes, links, maps: dict, is_udim: bool) -> dict:
    """Output sockets for channels that only exist inside a packed map."""
    sockets = {}
    y = 860
    for key, layout in PACKED_LAYOUTS.items():
        path = maps.get(key)
        if not path or not os.path.isfile(path):
            continue
        wanted = {ch: spec for ch, spec in layout.items()
                  if ch not in sockets and not (ch in maps and os.path.isfile(maps[ch]))}
        if not wanted:
            continue
        tex = _load_image_node(nodes, path, "Non-Color", (-900, y), is_udim=is_udim)
        sep = nodes.new("ShaderNodeSeparateColor")
        sep.location = (-700, y)
        links.new(tex.outputs["Color"], sep.inputs["Color"])
        for ch, (component, invert) in wanted.items():
            out = tex.outputs["Alpha"] if component == "Alpha" else sep.outputs[component]
            if invert:
                inv = nodes.new("ShaderNodeMath")
                inv.operation = "SUBTRACT"
                inv.inputs[0].default_value = 1.0
                inv.location = (-560, y)
                links.new(out, inv.inputs[1])
                out = inv.outputs["Value"]
            sockets[ch] = out
        y += 260
    return sockets


def _normal_format_from_name(path: str, default: str = "OpenGL") -> str:
    """Painter names the DirectX variant 'Normal_DirectX'; trust the name over the default."""
    stem = os.path.splitext(os.path.basename(path or ""))[0].lower()
    if stem.endswith("_togl"):  # green-flipped copy made by _opengl_normal_copy
        return "OpenGL"
    if "normal_directx" in stem:
        return "DirectX"
    if "normal_opengl" in stem:
        return "OpenGL"
    return default

_incoming_queue: "queue.Queue[dict]" = queue.Queue()
_receiver_server = None
_receiver_thread = None
_gpu_hud_handle = None
_painter_probe_lock = threading.Lock()
_painter_probe_cache = {"ts": 0.0, "alive": False, "checking": False}
addon_keymaps = []
_active_spp_imports = set()
_active_spp_imports_lock = threading.Lock()


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "SelectedObject"


def _canonical_file_path(value: str) -> str:
    if not value:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(str(value)))))
    except (OSError, TypeError, ValueError):
        return ""


def _painter_process_state(painter_exe: str = "") -> bool | None:
    # None means the process check was inconclusive, so avoid launching a duplicate Painter.
    if os.name != "nt":
        return None
    names = {name.lower() for name in PAINTER_EXE_NAMES}
    if painter_exe:
        names.add(os.path.basename(painter_exe).lower())
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if result.returncode != 0:
            return None
        rows = csv.reader(result.stdout.splitlines())
        return any(row and row[0].strip().lower() in names for row in rows)
    except (OSError, subprocess.SubprocessError, csv.Error):
        return None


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


def _bridge_settings(context=None):
    """Return AddonPreferences when enabled persistently, else WindowManager fallback settings."""
    prefs = _addon_prefs()
    if prefs is not None:
        return prefs
    ctx = context or getattr(bpy, "context", None)
    wm = getattr(ctx, "window_manager", None) if ctx else None
    return getattr(wm, "atlas_bridge_settings", None) if wm else None


def _bridge_dir(override: str = "") -> str:
    """Absolute exchange folder; also records it for the Painter-side plugin."""
    prefs = _bridge_settings()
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


def _image_ready(img) -> bool:
    """True when the image has pixels. A saved .blend loads them lazily, so has_data alone lies."""
    return img is not None and (getattr(img, "has_data", False) or img.size[0] > 0)


# ---- Send to Painter: pre-send checks and temporary export copies ----

# Sidecar in the exchange folder: how each object was last sent, and which materials a combined set stands for.
SEND_STATE_FILE = "atlas_send_state.json"


def _read_send_state(folder: str) -> dict:
    try:
        with open(os.path.join(folder, SEND_STATE_FILE), "r", encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    return state if isinstance(state, dict) else {}


def _write_send_state(folder: str, object_key: str, layout: str, set_name: str, materials: list[str]):
    state = _read_send_state(folder)
    state.setdefault("layouts", {})[object_key] = layout
    merged = state.setdefault("merged_sets", {})
    if layout == "PARTS":
        merged[_set_key(set_name)] = materials
    else:
        merged.pop(_set_key(set_name), None)
    try:
        with open(os.path.join(folder, SEND_STATE_FILE), "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass


def _transform_issues(context, objects: list) -> list[str]:
    context.view_layer.update()
    issues = []
    for obj in objects:
        matrix = obj.matrix_world
        _location, rotation, scale = matrix.decompose()
        found = []
        if matrix.to_3x3().determinant() < 0:
            found.append("음수 스케일(면이 뒤집힐 수 있음)")
        else:
            if any(abs(v - 1.0) > 1e-4 for v in scale):
                found.append("스케일 " + ", ".join(f"{v:.3f}" for v in scale))
            angle = min(rotation.angle, 6.283185307 - rotation.angle)
            if angle > 1e-4:
                found.append(f"회전 {angle * 57.29578:.1f}°")
        if found:
            issues.append(f"{obj.name}: 적용 안 된 {' / '.join(found)}")
    return issues


def _bake_issues(context, low_objs: list) -> list[tuple]:
    """[(object, message)] for meshes that look ready for baking but have no baked map."""
    project = getattr(context.scene, "open_painter", None)
    issues = []
    for obj in low_objs:
        if obj.name.lower().endswith(("_high", "_hp")):
            continue
        sets = [
            ts for ts in getattr(project, "texture_sets", ())
            if any(getattr(ref, "object", None) == obj for ref in getattr(ts, "assignments", ()))
        ]
        empty = [
            ts.name for ts in sets
            if not any(_image_ready(getattr(m, "image", None)) for m in getattr(ts, "baked_maps", ()))
        ]
        highs = _find_companion_high_poly([obj])
        if empty:
            issues.append((obj, f"{obj.name}: Texture Set '{', '.join(empty)}'에 베이크 맵이 없음"))
        elif highs and not sets:
            issues.append((obj, f"{obj.name}: 하이폴리 '{highs[0].name}'이 있는데 베이크 안 됨"))
    return issues


def _can_bake() -> bool:
    return hasattr(bpy.types, "PAINT_OT_atlas_easy_bake_all") and hasattr(bpy.types.Scene, "open_painter")


def _bake_missing(context, objects: list) -> list[str]:
    """Run Atlas's one-click bake on each object. Returns what is still missing afterwards."""
    previous = list(context.selected_objects)
    active = context.view_layer.objects.active
    # Open Painter swaps its own preview material into the active slot when it sets a mesh up.
    # Painter's Texture Set names (and the way back) depend on the artist's materials, so keep them.
    slots = [(obj, [slot.material for slot in obj.material_slots]) for obj in objects]
    errors = []
    try:
        for obj in objects:
            for other in list(context.selected_objects):
                other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            try:
                bpy.ops.paint.atlas_easy_bake_all("EXEC_DEFAULT", preset="GAME_READY", resolution="2048")
            except RuntimeError as exc:
                errors.append(f"{obj.name}: {str(exc).strip()}")
    finally:
        for obj, materials in slots:
            while len(obj.data.materials) > len(materials):
                obj.data.materials.pop()
            for index, material in enumerate(materials):
                obj.material_slots[index].material = material
        for other in list(context.selected_objects):
            other.select_set(False)
        for other in previous:
            other.select_set(True)
        context.view_layer.objects.active = active
    return errors + [message for _obj, message in _bake_issues(context, objects)]


def _material_names(objects: list) -> list[str]:
    """Distinct materials actually used by faces."""
    names: list[str] = []
    for obj in objects:
        used = {p.material_index for p in obj.data.polygons}
        for index, slot in enumerate(obj.material_slots):
            if index in used and slot.material is not None and slot.material.name not in names:
                names.append(slot.material.name)
    return names


def _materials_overlap_in_uv(objects: list, size: int = 512) -> bool:
    """True when two different materials paint the same UV area, so they cannot share one Texture Set."""
    import numpy as np

    masks: dict[str, "np.ndarray"] = {}
    for obj in objects:
        mesh = obj.data
        uv_layer = mesh.uv_layers.active
        if uv_layer is None:
            return True
        mesh.calc_loop_triangles()
        for tri in mesh.loop_triangles:
            slot = obj.material_slots[tri.material_index] if tri.material_index < len(obj.material_slots) else None
            key = slot.material.name if slot and slot.material else ""
            points = np.array([uv_layer.uv[i].vector for i in tri.loops], dtype=np.float64) * size
            low = np.clip(np.floor(points.min(axis=0)), 0, size).astype(int)
            high = np.clip(np.ceil(points.max(axis=0)), 0, size).astype(int)
            (x0, y0), (x1, y1), (x2, y2) = points
            denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denom) < 1e-9 or (high <= low).any():
                continue
            xs = np.arange(low[0], high[0]) + 0.5
            ys = (np.arange(low[1], high[1]) + 0.5)[:, None]
            w0 = ((y1 - y2) * (xs - x2) + (x2 - x1) * (ys - y2)) / denom
            w1 = ((y2 - y0) * (xs - x2) + (x0 - x2) * (ys - y2)) / denom
            inside = (w0 > 1e-6) & (w1 > 1e-6) & (1.0 - w0 - w1 > 1e-6)
            mask = masks.setdefault(key, np.zeros((size, size), dtype=bool))
            mask[low[1]:high[1], low[0]:high[0]] |= inside
    if len(masks) < 2:
        return False
    coverage = sum(m.astype(np.uint16) for m in masks.values())
    return int((coverage > 1).sum()) > 0.001 * max(int((coverage > 0).sum()), 1)


def _evaluated_copy(context, obj, apply_transforms: bool, baked_scale_out: list | None = None):
    """Temporary (mesh, matrix) with modifiers evaluated; rotation/scale baked in when asked."""
    from mathutils import Matrix

    hidden, hidden_viewport = obj.hide_get(), obj.hide_viewport
    obj.hide_viewport = False
    if hidden:
        obj.hide_set(False)
    try:
        depsgraph = context.evaluated_depsgraph_get()
        mesh = bpy.data.meshes.new_from_object(
            obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph
        )
        matrix = obj.matrix_world.copy()
    finally:
        obj.hide_viewport = hidden_viewport
        if hidden:
            obj.hide_set(True)
    for index, slot in enumerate(obj.material_slots):
        if index < len(mesh.materials):
            mesh.materials[index] = slot.material
    if apply_transforms:
        placement = Matrix.Translation(matrix.translation)
        baked = placement.inverted() @ matrix
        mesh.transform(baked)
        if baked.to_3x3().determinant() < 0:
            mesh.flip_normals()
        if baked_scale_out is not None:
            _loc, _rot, scl = matrix.decompose()
            baked_scale_out.append([float(scl.x), float(scl.y), float(scl.z)])
        matrix = placement
    elif baked_scale_out is not None:
        baked_scale_out.append([1.0, 1.0, 1.0])
    mesh.update()
    return mesh, matrix


def _split_by_material(mesh) -> list[tuple[str, "bpy.types.Mesh"]]:
    """One mesh per used material, keeping the original shading normals across the cut."""
    import bmesh

    normals = [n.vector.copy() for n in mesh.corner_normals]
    parts = []
    for index in sorted({p.material_index for p in mesh.polygons}):
        material = mesh.materials[index] if index < len(mesh.materials) else None
        keep = [normals[i] for p in mesh.polygons if p.material_index == index for i in p.loop_indices]
        part = mesh.copy()
        bm = bmesh.new()
        bm.from_mesh(part)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index != index], context="FACES")
        bm.to_mesh(part)
        bm.free()
        for polygon in part.polygons:
            polygon.material_index = 0
        part.normals_split_custom_set(keep)
        parts.append((material.name if material else "NoMaterial", part))
    return parts


@contextlib.contextmanager
def _export_copies(
    context,
    objects: list,
    apply_transforms: bool,
    combined_set: str = "",
    export_at_origin: bool = False,
    pivot_matrix=None,
):
    """Yield temporary objects to export; the originals are only renamed and then restored.

    With ``combined_set`` every material becomes its own mesh (named after it) inside one
    Texture Set, which is what Painter's geometry mask can select.
    With ``export_at_origin`` single objects are centered at (0,0,0) and multi-object
    selections are exported relative to ``pivot_matrix`` (or active/first object).
    """
    from mathutils import Matrix

    renamed = []  # (datablock, original name)
    created = []
    meshes = []
    material = None

    def park(datablock):
        renamed.append((datablock, datablock.name))
        datablock.name = datablock.name[:55] + "~src"

    pivot_inv = None
    if export_at_origin and objects:
        if len(objects) == 1:
            pivot_inv = objects[0].matrix_world.inverted_safe()
        else:
            ref = pivot_matrix if pivot_matrix is not None else objects[0].matrix_world
            pivot_inv = Matrix.Translation(ref.translation).inverted_safe()

    try:
        if combined_set:
            clash = bpy.data.materials.get(combined_set)
            if clash is not None:
                park(clash)
            material = bpy.data.materials.new(combined_set)
        sources = [(obj, obj.name, _evaluated_copy(context, obj, apply_transforms)) for obj in objects]
        for obj, name, (mesh, matrix) in sources:
            meshes.append(mesh)
            if export_at_origin:
                if len(objects) == 1:
                    # Single object: center at world origin with identity rotation/scale
                    # (if apply_transforms was True, scale is already baked into mesh).
                    _loc, _rot, scl = matrix.decompose()
                    matrix = Matrix.Identity(4) if apply_transforms else Matrix.Diagonal((scl.x, scl.y, scl.z, 1.0))
                elif pivot_inv is not None:
                    matrix = pivot_inv @ matrix
            if combined_set:
                pieces = _split_by_material(mesh)
                meshes.extend(piece for _n, piece in pieces)
                pieces = [(n if len(objects) == 1 else f"{name}_{n}", m) for n, m in pieces]
                for _n, piece in pieces:
                    piece.materials.clear()
                    piece.materials.append(material)
            else:
                park(obj)
                pieces = [(name, mesh)]
            for piece_name, piece in pieces:
                copy = bpy.data.objects.new(piece_name, piece)
                piece.name = copy.name
                context.scene.collection.objects.link(copy)
                copy.matrix_world = matrix
                created.append(copy)
        context.view_layer.update()
        yield created
    finally:
        for copy in created:
            bpy.data.objects.remove(copy)
        for mesh in meshes:
            bpy.data.meshes.remove(mesh)
        if material is not None:
            bpy.data.materials.remove(material)
        for datablock, name in reversed(renamed):
            datablock.name = name


def _export_objects_fbx(context, objects: list, filepath: str):
    """FBX-export exactly these objects and put the selection back."""
    previous = list(context.selected_objects)
    active = context.view_layer.objects.active
    try:
        for obj in previous:
            obj.select_set(False)
        for obj in objects:
            obj.select_set(True)
        context.view_layer.objects.active = objects[0]
        _export_selected_fbx(filepath, any(len(p.vertices) > 4 for o in objects for p in o.data.polygons))
    finally:
        for obj in list(context.selected_objects):
            obj.select_set(False)
        for obj in previous:
            obj.select_set(True)
        context.view_layer.objects.active = active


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
            if not kind or not _image_ready(img):
                continue
            out_path = os.path.join(out_dir, f"{_sanitize_filename(ts.name)}_{kind}.png")
            prev_path = img.filepath_raw
            prev_fmt = img.file_format
            try:
                img.filepath_raw = out_path
                img.file_format = "PNG"
                img.save()
                if os.path.isfile(out_path):
                    # Painter names its sets after the mesh's materials. ts.material can be Open
                    # Painter's own preview material ("OP · Cube"), which the mesh does not use;
                    # such a set covers every material of the objects it is assigned to.
                    own = getattr(getattr(ts, "material", None), "name", "")
                    used = _material_names([
                        ref.object for ref in getattr(ts, "assignments", ())
                        if getattr(ref, "object", None) in target_set
                    ])
                    for set_name in [own] if own in used else (used or [ts.name]):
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
    if maps.get("normal"):
        normal_format = _normal_format_from_name(maps["normal"], normal_format)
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

    packed = _packed_sockets(nodes, links, maps, is_udim)

    ao_socket = packed.get("ao")
    if "ao" in maps and os.path.isfile(maps["ao"]):
        ao_socket = _load_image_node(nodes, maps["ao"], "Non-Color", (-520, 620), is_udim=is_udim).outputs["Color"]
    if ao_socket is not None:
        if for_gltf:
            occlusion = nodes.new("ShaderNodeGroup")
            occlusion.node_tree = _gltf_output_group()
            occlusion.location = (180, 420)
            links.new(ao_socket, occlusion.inputs["Occlusion"])
            if base_socket is not None:
                links.new(base_socket, bsdf.inputs["Base Color"])
        elif base_socket is not None:
            mix = nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.location = (-160, 400)
            mix.inputs["Factor"].default_value = 1.0
            links.new(base_socket, mix.inputs["A"])
            links.new(ao_socket, mix.inputs["B"])
            links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
        else:
            links.new(ao_socket, bsdf.inputs["Base Color"])
    elif base_socket is not None:
        links.new(base_socket, bsdf.inputs["Base Color"])

    if "metallic" in maps and os.path.isfile(maps["metallic"]):
        tex = _load_image_node(nodes, maps["metallic"], "Non-Color", (-520, 80), is_udim=is_udim)
        links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])
    elif "metallic" in packed:
        links.new(packed["metallic"], bsdf.inputs["Metallic"])

    if "roughness" in maps and os.path.isfile(maps["roughness"]):
        tex = _load_image_node(nodes, maps["roughness"], "Non-Color", (-520, -180), is_udim=is_udim)
        links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
    elif "roughness" in packed:
        links.new(packed["roughness"], bsdf.inputs["Roughness"])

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


def _expand_combined_sets(manifest_path: str, texture_sets) -> list[dict]:
    """A set sent as "one set, materials as parts" goes back onto every one of those materials."""
    folder = os.path.dirname(os.path.abspath(manifest_path))
    merged: dict = {}
    # The manifest sits in <exchange>/textures_from_painter/<object>/, the state in <exchange>.
    for _depth in range(3):
        merged = _read_send_state(folder).get("merged_sets", {})
        if merged:
            break
        folder = os.path.dirname(folder)
    present = {_set_key(m.name) for o in bpy.data.objects if o.type == "MESH" for m in o.data.materials if m}
    result = []
    for entry in texture_sets:
        materials = merged.get(_set_key(entry.get("name", "")), [])
        if any(_set_key(n) in present for n in materials):
            result.extend({**entry, "name": name} for name in materials)
        else:
            result.append(entry)
    return result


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
    texture_sets = _expand_combined_sets(manifest_path, manifest.get("texture_sets", ()))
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


def _selected_targets_raw(context) -> list:
    if context is None:
        return []
    return [
        o for o in getattr(context, "selected_objects", ())
        if o is not None and (o.type == "MESH" or (o.type == "EMPTY" and o.instance_type == "COLLECTION" and o.instance_collection))
    ]


def _selected_source_meshes(context) -> list:
    """Resolve selected MESH objects plus meshes inside selected Collection Instances (deduplicated)."""
    meshes = []
    seen = set()

    def _add(o):
        if o is not None and o.type == "MESH" and o.name not in seen:
            seen.add(o.name)
            meshes.append(o)

    for obj in _selected_targets_raw(context):
        if obj.type == "MESH":
            _add(obj)
        elif obj.type == "EMPTY" and obj.instance_type == "COLLECTION" and obj.instance_collection:
            for col_obj in obj.instance_collection.all_objects:
                if col_obj.type == "MESH":
                    _add(col_obj)
    return meshes


def _expand_targets_with_instances(targets: list) -> list:
    """Expand selected MESH objects and Collection Instances to include all linked Alt+D instances."""
    expanded = []
    seen = set()
    seed_meshes = []

    def _add_obj(o):
        if o is not None and o.type == "MESH" and o.name not in seen:
            seen.add(o.name)
            expanded.append(o)
            if o.data is not None and o.data not in seed_meshes:
                seed_meshes.append(o.data)

    for obj in targets:
        if obj is None:
            continue
        if obj.type == "MESH":
            _add_obj(obj)
        elif obj.type == "EMPTY" and obj.instance_type == "COLLECTION" and obj.instance_collection:
            for col_obj in obj.instance_collection.all_objects:
                if col_obj.type == "MESH":
                    _add_obj(col_obj)

    if seed_meshes:
        mesh_set = set(seed_meshes)
        for obj in bpy.data.objects:
            if obj.type == "MESH" and obj.data in mesh_set:
                _add_obj(obj)
    return expanded


def _expand_collection_instance_empties(targets: list) -> list:
    """Find EMPTY collection instances referencing any collection used by targets."""
    target_cols = set()
    for obj in targets:
        if obj is None:
            continue
        if obj.type == "EMPTY" and obj.instance_type == "COLLECTION" and obj.instance_collection:
            target_cols.add(obj.instance_collection)
        elif obj.type == "MESH":
            for col in getattr(obj, "users_collection", ()):
                target_cols.add(col)
    if not target_cols:
        return []
    return [
        o for o in bpy.data.objects
        if o.type == "EMPTY" and o.instance_type == "COLLECTION" and o.instance_collection in target_cols
    ]


def _read_session_for_manifest(manifest_path: str, tex_dir: str) -> dict:
    """Look up bridge_session.json / atlas_roundtrip_manifest.json near the export directory."""
    candidates = []
    for base in (os.path.dirname(manifest_path) if manifest_path else "", tex_dir, _bridge_dir()):
        if not base:
            continue
        cur = os.path.abspath(base)
        for _ in range(4):
            candidates.append(os.path.join(cur, "bridge_session.json"))
            candidates.append(os.path.join(cur, "atlas_roundtrip_manifest.json"))
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
    return {}


def _import_temp_meshes(mesh_path: str) -> list:
    """Import mesh_path and return newly created MESH objects."""
    before_objs = set(bpy.data.objects.keys())
    if mesh_path and os.path.isfile(mesh_path):
        ext = os.path.splitext(mesh_path)[1].lower()
        if ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=mesh_path)
        elif ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=mesh_path)
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=mesh_path)
    return [
        bpy.data.objects[name]
        for name in bpy.data.objects.keys()
        if name not in before_objs and bpy.data.objects[name].type == "MESH"
    ]


def _unbake_mesh_transform(mesh, baked_matrix_rows=None, baked_scale=None):
    """Undo rotation/scale baked into FBX during export so placed objects & instances keep their own transforms."""
    from mathutils import Matrix

    if baked_matrix_rows and len(baked_matrix_rows) == 4:
        mat = Matrix(baked_matrix_rows)
        # Only invert the 3x3 linear part (rotation/scale); translation stays in object matrix_world.
        lin = mat.to_3x3()
        if abs(lin.determinant()) > 1e-8:
            inv_mat = lin.inverted().to_4x4()
            is_identity = all(
                abs(inv_mat[r][c] - (1.0 if r == c else 0.0)) <= 1e-4
                for r in range(4) for c in range(4)
            )
            if not is_identity:
                mesh.transform(inv_mat)
                if inv_mat.to_3x3().determinant() < 0:
                    mesh.flip_normals()
                mesh.update()
        return

    if not baked_scale or len(baked_scale) != 3:
        return
    sx, sy, sz = (float(v) for v in baked_scale)
    if all(abs(v - 1.0) <= 1e-4 for v in (sx, sy, sz)) or any(abs(v) <= 1e-6 for v in (sx, sy, sz)):
        return
    inv_scale = Matrix.Diagonal((1.0 / sx, 1.0 / sy, 1.0 / sz, 1.0))
    mesh.transform(inv_scale)
    if inv_scale.to_3x3().determinant() < 0:
        mesh.flip_normals()
    mesh.update()


def _join_temp_meshes(context, objs: list):
    """Join multiple temporary MESH objects into one object and return it."""
    if len(objs) <= 1:
        return objs[0] if objs else None
    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active
    try:
        for o in prev_sel:
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        context.view_layer.objects.active = objs[0]
        bpy.ops.object.join()
        return context.view_layer.objects.active
    finally:
        for o in list(context.selected_objects):
            o.select_set(False)
        for o in prev_sel:
            if o.name in bpy.data.objects:
                o.select_set(True)
        if prev_act and prev_act.name in bpy.data.objects:
            context.view_layer.objects.active = prev_act


def _reclaim_imported_duplicate_materials(mesh, old_materials=None, manifest_path: str = ""):
    """Replace FBX '.001' duplicate materials with existing canonical ones and preserve unused manifest slots."""
    if mesh is None:
        return
    dup_to_prune = []
    for idx, mat in enumerate(list(mesh.materials)):
        if mat is None:
            continue
        base_name = re.sub(r"\.\d{3}$", "", mat.name)
        if base_name != mat.name:
            canonical = bpy.data.materials.get(base_name)
            if canonical is not None and canonical != mat:
                mesh.materials[idx] = canonical
                dup_to_prune.append(mat)
    for dup in set(dup_to_prune):
        if dup.users == 0:
            bpy.data.materials.remove(dup)

    if old_materials and manifest_path and os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                entries = json.load(f).get("texture_sets", ()) or ()
            manifest_keys = {_set_key(e.get("name", "")) for e in entries if e.get("name")}
        except (OSError, ValueError):
            manifest_keys = set()
        if manifest_keys:
            present = {_set_key(m.name) for m in mesh.materials if m is not None}
            for old_m in old_materials:
                if old_m is None:
                    continue
                k = _set_key(old_m.name)
                if k in manifest_keys and k not in present:
                    mesh.materials.append(old_m)
                    present.add(k)


def _apply_materials_to_obj(obj, manifest_path: str, tex_dir: str) -> tuple[list[str], int]:
    if manifest_path and os.path.isfile(manifest_path):
        return _apply_roundtrip_manifest_to_object(obj, manifest_path)
    maps = _find_pbr_maps([tex_dir], "") if tex_dir else {}
    if maps:
        mat_name = _apply_pbr_to_object(obj, maps, is_udim=_detect_udim([obj]))
        return [mat_name], len(maps)
    return [], 0


def _replace_targets_with_imported(
    context,
    targets: list,
    imported_objs: list,
    manifest_path: str = "",
    tex_dir: str = "",
    session_meta: dict | None = None,
) -> tuple[bool, str]:
    """Replace mesh data & materials on all targets (+ all linked instances) preserving transforms."""
    targets = _expand_targets_with_instances(targets)
    if not targets or not imported_objs:
        return False, "No target or imported mesh objects available"

    session_meta = session_meta or {}
    source_list = session_meta.get("source_objects") or []
    baked_by_name = {
        _set_key(item.get("name", "")): item
        for item in source_list
        if isinstance(item, dict) and item.get("name")
    }
    default_item = source_list[0] if source_list and isinstance(source_list[0], dict) else {}

    unique_target_meshes = list({t.data for t in targets if t.data is not None})
    # If there is a single target mesh group and SP returned multiple mesh parts, join them so
    # every instance receives the full replacement mesh cleanly.
    if len(unique_target_meshes) == 1 and len(imported_objs) > 1:
        joined = _join_temp_meshes(context, imported_objs)
        imported_objs = [joined] if joined is not None else imported_objs

    old_meshes_to_prune = []
    updated_count = 0
    total_mats = 0
    total_maps = 0

    if len(imported_objs) == 1:
        imp = imported_objs[0]
        new_mesh = imp.data
        src_item = baked_by_name.get(_set_key(targets[0].name), default_item) if targets else default_item
        _unbake_mesh_transform(new_mesh, src_item.get("baked_matrix"), src_item.get("baked_scale"))
        prev_mats = list(targets[0].data.materials) if targets and targets[0].data is not None else []
        _reclaim_imported_duplicate_materials(new_mesh, prev_mats, manifest_path)

        for t in targets:
            if t.data is not None and t.data != new_mesh:
                old_meshes_to_prune.append(t.data)
            t.data = new_mesh
            updated_count += 1
        new_mesh.name = targets[0].name + "_Mesh"
        mats, nmaps = _apply_materials_to_obj(targets[0], manifest_path, tex_dir)
        for t in targets[1:]:
            if "sp_project_path" in targets[0]:
                t["sp_project_path"] = targets[0]["sp_project_path"]
            if "sp_roundtrip_manifest" in targets[0]:
                t["sp_roundtrip_manifest"] = targets[0]["sp_roundtrip_manifest"]
        total_mats = len(mats)
        total_maps = nmaps
    else:
        # Match multiple imported parts to target groups by name or fallback index.
        imp_by_key = {_set_key(o.name): o for o in imported_objs}
        groups_by_mesh: dict = {}
        for t in targets:
            groups_by_mesh.setdefault(t.data, []).append(t)

        for idx, (_old_mesh, group) in enumerate(groups_by_mesh.items()):
            rep = group[0]
            imp = imp_by_key.get(_set_key(rep.name))
            if imp is None:
                imp = imported_objs[idx] if idx < len(imported_objs) else imported_objs[0]
            new_mesh = imp.data
            src_item = baked_by_name.get(_set_key(rep.name), default_item)
            _unbake_mesh_transform(new_mesh, src_item.get("baked_matrix"), src_item.get("baked_scale"))
            prev_mats = list(rep.data.materials) if rep.data is not None else []
            _reclaim_imported_duplicate_materials(new_mesh, prev_mats, manifest_path)
            for t in group:
                if t.data is not None and t.data != new_mesh:
                    old_meshes_to_prune.append(t.data)
                t.data = new_mesh
                updated_count += 1
            mats, nmaps = _apply_materials_to_obj(rep, manifest_path, tex_dir)
            for t in group[1:]:
                if "sp_project_path" in rep:
                    t["sp_project_path"] = rep["sp_project_path"]
                if "sp_roundtrip_manifest" in rep:
                    t["sp_roundtrip_manifest"] = rep["sp_roundtrip_manifest"]
            total_mats = max(total_mats, len(mats))
            total_maps += nmaps

    # Remove temporary imported wrapper objects (keep their new_mesh datablocks now owned by targets)
    for imp in list(imported_objs):
        if imp.name in bpy.data.objects:
            bpy.data.objects.remove(imp, do_unlink=True)
    for old_m in set(old_meshes_to_prune):
        if old_m.users == 0:
            bpy.data.meshes.remove(old_m)

    if context and hasattr(context, "view_layer") and targets:
        try:
            for o in list(getattr(context, "selected_objects", ())):
                o.select_set(False)
            for t in targets:
                if t and t.name in bpy.data.objects:
                    t.select_set(True)
                    break
            if targets[0] and targets[0].name in bpy.data.objects:
                context.view_layer.objects.active = targets[0]
        except Exception:
            pass

    context.view_layer.update()
    inst_note = f" (인스턴스 포함 총 {updated_count}개 위치 유지 교체)" if updated_count > 1 else " (위치/회전/스케일 유지)"
    return True, f"Replaced {updated_count} object(s){inst_note}: {total_mats} mat / {total_maps} map"


def _import_painter_object_into_scene(
    mesh_path: str,
    tex_dir: str,
    base_name: str,
    manifest_path: str = "",
    replace_targets: list | None = None,
) -> tuple[bool, str]:
    if not manifest_path and tex_dir:
        candidate = os.path.join(tex_dir, "sp_roundtrip_manifest.json")
        if os.path.isfile(candidate):
            manifest_path = candidate

    prefs = _bridge_settings()
    replace_mode = prefs.replace_selected_on_import if prefs else True
    session_meta = _read_session_for_manifest(manifest_path, tex_dir)

    # 1) Explicit or selected targets when Replace mode is active:
    if replace_mode and replace_targets is None and bpy.context is not None:
        sel = _selected_targets_raw(bpy.context)
        if sel:
            replace_targets = sel

    if replace_targets:
        targets = _expand_targets_with_instances(replace_targets)
        if targets:
            if mesh_path and os.path.isfile(mesh_path):
                imported_objs = _import_temp_meshes(mesh_path)
                if imported_objs:
                    return _replace_targets_with_imported(
                        bpy.context,
                        targets,
                        imported_objs,
                        manifest_path=manifest_path,
                        tex_dir=tex_dir,
                        session_meta=session_meta,
                    )
            # Textures/manifest-only update across all targets & linked instances:
            summary = []
            seen_meshes = set()
            for obj in targets:
                if obj.data in seen_meshes:
                    continue
                seen_meshes.add(obj.data)
                mats, total = _apply_materials_to_obj(obj, manifest_path, tex_dir)
                summary.append(f"{obj.name}:{len(mats)}mat/{total}map")
            return True, f"Updated {len(targets)} object(s) (+instances): {', '.join(summary)}"

    # 2) Objects already in this scene matching Texture Sets or source object names:
    existing = []
    if manifest_path and os.path.isfile(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            entries = _expand_combined_sets(manifest_path, json.load(f).get("texture_sets", ()))
        set_keys = {_set_key(e.get("name", "")) for e in entries}
        existing = [
            o for o in bpy.context.scene.objects
            if o.type == "MESH"
            and not o.name.lower().endswith("_high")
            and any(m is not None and _set_key(m.name) in set_keys for m in o.data.materials)
        ]
    if not existing and base_name:
        cand = bpy.data.objects.get(base_name)
        if cand is not None and cand.type == "MESH":
            existing = [cand]
    if existing:
        targets = _expand_targets_with_instances(existing)
        summary = []
        seen_meshes = set()
        for obj in targets:
            if obj.data in seen_meshes:
                continue
            seen_meshes.add(obj.data)
            mats, total = _apply_materials_to_obj(obj, manifest_path, tex_dir)
            summary.append(f"{obj.name}:{len(mats)}mat/{total}map")
        return True, f"Updated {len(targets)} existing object(s) (+instances) ({', '.join(summary)})"

    # 3) Fallback: brand-new import into the scene
    new_objs = _import_temp_meshes(mesh_path) if mesh_path and os.path.isfile(mesh_path) else []
    if not new_objs:
        return False, "No mesh object imported or matched in Blender scene"

    if manifest_path and os.path.isfile(manifest_path):
        summary = []
        for idx, obj in enumerate(new_objs):
            obj.name = f"{base_name}_SP" if idx == 0 else f"{base_name}_SP_{idx}"
            mats, total = _apply_roundtrip_manifest_to_object(obj, manifest_path)
            summary.append(f"{obj.name}:{len(mats)}mat/{total}map")
        return True, f"Lossless round-trip applied ({', '.join(summary)})"

    maps = _find_pbr_maps([tex_dir], "") if tex_dir else {}
    for idx, obj in enumerate(new_objs):
        obj.name = f"{base_name}_SP" if idx == 0 else f"{base_name}_SP_{idx}"
        if maps:
            _apply_pbr_to_object(obj, maps, is_udim=_detect_udim([obj]))

    return True, f"Added {len(new_objs)} Substance Painter object(s) with {len(maps)} PBR map(s)"


def _find_matching_spp_manifest(spp_path: str, export_dir: str) -> str:
    spp_dir = os.path.dirname(os.path.abspath(spp_path))
    stem = os.path.splitext(os.path.basename(spp_path))[0]
    directories = (
        spp_dir,
        os.path.join(spp_dir, "textures"),
        os.path.join(spp_dir, "export"),
        os.path.join(spp_dir, f"{stem}_textures"),
        export_dir,
    )
    for directory in directories:
        candidate = os.path.join(directory, "sp_roundtrip_manifest.json")
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            continue
        if _canonical_file_path(manifest.get("spp_path", "")) == _canonical_file_path(spp_path):
            return candidate
    return ""


def _import_spp_manifest_to_scene(spp_path: str, manifest_path: str, texture_dir: str, require_project_match: bool = True) -> tuple[bool, str]:
    if not os.path.isfile(manifest_path):
        return False, f"Painter export manifest is missing: {manifest_path}"
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as exc:
        return False, f"Painter export manifest could not be read: {exc}"

    manifest_spp = manifest.get("spp_path", "") or ""
    if manifest_spp and _canonical_file_path(manifest_spp) != _canonical_file_path(spp_path):
        return False, f"Painter export belongs to a different project: {manifest_spp}"
    if require_project_match and not manifest_spp:
        return False, "Painter export did not identify the dropped .spp project; refusing to import an ambiguous export."

    mesh_path = manifest.get("mesh_path", "") or ""
    if not mesh_path:
        return False, "The dropped .spp has no linked source mesh path; its FBX cannot be summoned."
    mesh_path = os.path.normpath(bpy.path.abspath(mesh_path))
    if not os.path.isfile(mesh_path):
        return False, f"The .spp source mesh no longer exists: {mesh_path}"

    base_name = manifest.get("object_name") or os.path.splitext(os.path.basename(mesh_path))[0]
    export_dir = manifest.get("export_dir") or texture_dir
    imported, message = _import_painter_object_into_scene(mesh_path, export_dir, base_name, manifest_path)
    if not imported:
        return False, message
    return True, f"{message}; source mesh: {mesh_path}"


def _export_spp_worker(spp_path: str, export_dir: str, cancel_event: threading.Event, result_queue: queue.Queue):
    # Keep the network wait off Blender's UI thread and retry only known not-ready states.
    deadline = time.monotonic() + 180.0
    last_error = "Substance Painter Live Link did not become ready."
    payload = {"action": "export_to_blender", "spp_path": spp_path, "export_dir": export_dir}
    while time.monotonic() < deadline and not cancel_event.is_set():
        ok, data = _send_live_link_request(payload, timeout=120.0)
        if ok:
            result_queue.put({"ok": True, "data": data})
            return
        last_error = str(data.get("error", "Painter Live Link failed"))
        lower = last_error.lower()
        retryable = (
            "live link not listening" in lower
            or "busy" in lower
            or "opening requested project" in lower
            or "no substance painter project is currently open" in lower
        )
        if not retryable:
            result_queue.put({"ok": False, "error": last_error})
            return
        cancel_event.wait(1.0)
    if not cancel_event.is_set():
        result_queue.put({"ok": False, "error": last_error})


def _probe_painter_live_link(timeout: float = 0.08) -> bool:
    try:
        with socket.create_connection((PAINTER_LIVE_LINK_HOST, PAINTER_LIVE_LINK_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def _refresh_painter_probe_async(force: bool = False):
    now = time.monotonic()
    with _painter_probe_lock:
        if not force and now - _painter_probe_cache["ts"] < 3.0:
            return
        if _painter_probe_cache["checking"]:
            return
        _painter_probe_cache["checking"] = True

    def _worker():
        alive = _probe_painter_live_link(timeout=0.08)
        with _painter_probe_lock:
            _painter_probe_cache["alive"] = alive
            _painter_probe_cache["ts"] = time.monotonic()
            _painter_probe_cache["checking"] = False

    threading.Thread(target=_worker, daemon=True).start()


def _painter_live_link_cached() -> bool:
    _refresh_painter_probe_async(force=False)
    with _painter_probe_lock:
        return bool(_painter_probe_cache["alive"])


def _run_with_view3d_context(fn):
    """Run fn inside the active VIEW_3D window/area/region override when available."""
    ctx = bpy.context
    wm = getattr(ctx, "window_manager", None) if ctx else None
    win = wm.windows[0] if wm and wm.windows else None
    if win is None or win.screen is None:
        return fn(ctx)
    areas = [a for a in win.screen.areas if a.type == "VIEW_3D"]
    area = max(areas, key=lambda a: a.width * a.height) if areas else None
    region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
    if area and region:
        with ctx.temp_override(window=win, screen=win.screen, area=area, region=region):
            return fn(bpy.context)
    with ctx.temp_override(window=win, screen=win.screen):
        return fn(bpy.context)


def _find_latest_roundtrip_manifest(export_dir: str, active_name: str = "") -> tuple[str, dict]:
    candidates = []
    if active_name:
        candidates.append(
            os.path.join(export_dir, "textures_from_painter", _sanitize_filename(active_name), "sp_roundtrip_manifest.json")
        )
    tex_root = os.path.join(export_dir, "textures_from_painter")
    if os.path.isdir(tex_root):
        try:
            subdirs = sorted(
                (e.path for e in os.scandir(tex_root) if e.is_dir()),
                key=lambda p: os.path.getmtime(p),
                reverse=True,
            )
            for sub in subdirs[:6]:
                cand = os.path.join(sub, "sp_roundtrip_manifest.json")
                if cand not in candidates:
                    candidates.append(cand)
        except OSError:
            pass
    for cand in candidates:
        if os.path.isfile(cand):
            try:
                with open(cand, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return cand, data
            except (OSError, ValueError):
                pass
    return "", {}


def _inspect_exchange_artifacts(export_dir: str, active_name: str = "") -> dict:
    atlas_manifest_path = os.path.join(export_dir, "atlas_roundtrip_manifest.json")
    atlas_manifest = {}
    if os.path.isfile(atlas_manifest_path):
        try:
            with open(atlas_manifest_path, "r", encoding="utf-8") as f:
                atlas_manifest = json.load(f)
        except (OSError, ValueError):
            atlas_manifest = {}

    sp_manifest_path, sp_manifest = _find_latest_roundtrip_manifest(export_dir, active_name)
    mesh_path = atlas_manifest.get("mesh_path", "") if isinstance(atlas_manifest, dict) else ""
    high_path = atlas_manifest.get("high_mesh_path", "") if isinstance(atlas_manifest, dict) else ""
    if not mesh_path and active_name:
        cand_fbx = os.path.join(export_dir, f"{_sanitize_filename(active_name)}.fbx")
        if os.path.isfile(cand_fbx):
            mesh_path = cand_fbx

    def _file_meta(p: str) -> dict:
        if not p or not os.path.isfile(p):
            return {"exists": False, "path": p, "size_kb": 0.0, "mtime": 0.0}
        try:
            st = os.stat(p)
            return {"exists": True, "path": p, "size_kb": round(st.st_size / 1024.0, 1), "mtime": round(st.st_mtime, 2)}
        except OSError:
            return {"exists": False, "path": p, "size_kb": 0.0, "mtime": 0.0}

    channels_out: dict[str, str] = {}
    mesh_maps_out: dict[str, str] = {}
    texture_sets_out = []
    if isinstance(sp_manifest, dict):
        for ts in sp_manifest.get("texture_sets", ()) or ():
            ts_name = str(ts.get("name", ""))
            chs = {k: v for k, v in (ts.get("channels") or {}).items() if v and os.path.isfile(v)}
            mmaps = {k: v for k, v in (ts.get("mesh_maps") or {}).items() if v and os.path.isfile(v)}
            texture_sets_out.append({
                "name": ts_name,
                "channels": chs,
                "mesh_maps": mmaps,
                "layer_count": len(ts.get("layers") or ()),
            })
            for k, v in chs.items():
                channels_out.setdefault(k, v)
            for k, v in mmaps.items():
                mesh_maps_out.setdefault(k, v)

    if not channels_out and active_name:
        tex_dir = os.path.join(export_dir, "textures_from_painter", _sanitize_filename(active_name))
        if os.path.isdir(tex_dir):
            channels_out = _find_pbr_maps([tex_dir], "")

    unreal_glb = ""
    if active_name:
        cand_glb = os.path.join(export_dir, "unreal", f"{_sanitize_filename(active_name)}.glb")
        if os.path.isfile(cand_glb):
            unreal_glb = cand_glb

    return {
        "export_dir": export_dir,
        "atlas_manifest_path": atlas_manifest_path if os.path.isfile(atlas_manifest_path) else "",
        "atlas_manifest": atlas_manifest if isinstance(atlas_manifest, dict) else {},
        "sp_manifest_path": sp_manifest_path,
        "sp_manifest": sp_manifest if isinstance(sp_manifest, dict) else {},
        "fbx": _file_meta(mesh_path),
        "high_fbx": _file_meta(high_path),
        "unreal_glb": _file_meta(unreal_glb),
        "pbr_channels": channels_out,
        "mesh_maps": mesh_maps_out,
        "texture_sets": texture_sets_out,
    }


def _collect_atlas_bridge_state(context, probe_painter: bool = True) -> dict:
    prefs = _bridge_settings(context)
    export_dir = _bridge_dir()
    scene = getattr(context, "scene", None) if context else None
    raw_targets = _selected_targets_raw(context)
    source_meshes = _selected_source_meshes(context)
    expanded_meshes = _expand_targets_with_instances(raw_targets) if raw_targets else []
    expanded_empties = _expand_collection_instance_empties(raw_targets) if raw_targets else []
    active_obj = getattr(context, "active_object", None) if context else None
    rep_mesh = active_obj if (active_obj and active_obj in source_meshes) else (source_meshes[0] if source_meshes else None)
    rep_name = rep_mesh.name if rep_mesh else (active_obj.name if active_obj else "")

    high_objs = _find_companion_high_poly(source_meshes) if source_meshes else []
    transform_issues = _transform_issues(context, source_meshes + high_objs) if source_meshes else []
    bake_issues = [msg for _o, msg in _bake_issues(context, source_meshes)] if source_meshes else []
    materials = _material_names(source_meshes) if source_meshes else []
    use_udim = _detect_udim(source_meshes) if source_meshes else False
    uv_overlap = _materials_overlap_in_uv(source_meshes) if len(materials) > 1 else False
    missing_uv = [o.name for o in source_meshes if not o.data.uv_layers]

    parts_blocked = ""
    if len(materials) > 1:
        if use_udim:
            parts_blocked = "UDIM이라 재질마다 Texture Set으로 보냅니다."
        elif uv_overlap:
            parts_blocked = "재질끼리 UV가 겹쳐 Texture Set 1개로 합칠 수 없습니다."

    send_state = _read_send_state(export_dir)
    saved_layout = send_state.get("layouts", {}).get(_sanitize_filename(rep_name), "") if rep_name else ""
    recommended_layout = "SETS" if (parts_blocked or len(materials) <= 1) else (saved_layout or "PARTS")

    painter_alive = _probe_painter_live_link(timeout=0.08) if probe_painter else _painter_live_link_cached()
    exchange = _inspect_exchange_artifacts(export_dir, rep_name)

    items = []
    for obj in source_meshes[:12]:
        loc, rot, scl = obj.matrix_world.decompose()
        eul = rot.to_euler()
        mat_slots = []
        for slot in obj.material_slots:
            m = slot.material
            if m is None:
                continue
            pbr_raw = m.get("atlas_pbr_maps", "")
            pbr_info = {}
            if pbr_raw:
                try:
                    pbr_info = json.loads(pbr_raw)
                except Exception:
                    pbr_info = {}
            mat_slots.append({
                "name": m.name,
                "has_pbr": bool(pbr_info.get("maps")),
                "channels": sorted((pbr_info.get("maps") or {}).keys()),
                "normal_format": pbr_info.get("normal_format", "OpenGL"),
                "udim": bool(pbr_info.get("udim", False)),
            })
        items.append({
            "name": obj.name,
            "mesh_name": obj.data.name if obj.data else "",
            "has_uv": bool(obj.data and obj.data.uv_layers),
            "uv_layers": [uv.name for uv in obj.data.uv_layers] if obj.data else [],
            "poly_count": len(obj.data.polygons) if obj.data else 0,
            "location": [round(float(v), 3) for v in loc],
            "rotation_deg": [round(math.degrees(float(a)), 1) for a in eul],
            "scale": [round(float(v), 3) for v in scl],
            "needs_apply": bool(_transform_issues(context, [obj])),
            "negative_scale": obj.matrix_world.to_3x3().determinant() < 0,
            "material_slots": mat_slots,
        })

    instances_out = []
    selected_set = set(context.selected_objects) if context else set()
    for inst in expanded_meshes[:24]:
        loc, rot, scl = inst.matrix_world.decompose()
        eul = rot.to_euler()
        instances_out.append({
            "name": inst.name,
            "mesh_name": inst.data.name if inst.data else "",
            "is_active": inst == active_obj,
            "is_selected": inst in selected_set,
            "is_collection_instance": False,
            "location": [round(float(v), 3) for v in loc],
            "rotation_deg": [round(math.degrees(float(a)), 1) for a in eul],
            "scale": [round(float(v), 3) for v in scl],
        })
    for emp in expanded_empties[:16]:
        loc, rot, scl = emp.matrix_world.decompose()
        eul = rot.to_euler()
        instances_out.append({
            "name": emp.name,
            "mesh_name": emp.instance_collection.name if emp.instance_collection else "",
            "is_active": emp == active_obj,
            "is_selected": emp in selected_set,
            "is_collection_instance": True,
            "location": [round(float(v), 3) for v in loc],
            "rotation_deg": [round(math.degrees(float(a)), 1) for a in eul],
            "scale": [round(float(v), 3) for v in scl],
        })

    # Open Painter baked maps attached to selected meshes
    open_painter_maps = {}
    project = getattr(scene, "open_painter", None) if scene else None
    if project is not None and source_meshes:
        target_set = set(source_meshes)
        for ts in getattr(project, "texture_sets", ()):
            if any(getattr(ref, "object", None) in target_set for ref in getattr(ts, "assignments", ())):
                for prop in getattr(ts, "baked_maps", ()):
                    img = getattr(prop, "image", None)
                    kind = getattr(prop, "kind", "")
                    if kind and _image_ready(img):
                        open_painter_maps[kind] = img.name

    has_sp_mode = bool(scene is not None and hasattr(scene, "substance_view_mode"))
    current_view_channel = str(getattr(scene, "substance_view_mode", "MATERIAL")) if has_sp_mode else "MATERIAL"
    total_affected = max(len(expanded_meshes), len(instances_out))

    # 5-stage pipeline visualization states (concise copy so cards never truncate)
    if not source_meshes:
        stages = [
            {"id": "selection", "short_title": "1. Mesh", "title": "1. 씬 · UV", "status": "idle", "badge": "NONE", "summary": "선택 없음", "detail": "뷰포트에서 메시 선택"},
            {"id": "origin", "short_title": "2. Origin", "title": "2. 원점 · 변환", "status": "idle", "badge": "(0,0,0)" if (prefs and prefs.export_at_origin) else "WORLD", "summary": "원점 정렬 대기", "detail": "씬 배치/인스턴스 유지"},
            {"id": "painter", "short_title": "3. Painter", "title": "3. 베이크 · 섭페", "status": "ready" if painter_alive else "idle", "badge": "LIVE" if painter_alive else "WAIT", "summary": "Live Link 연결됨" if painter_alive else "Painter 대기", "detail": "포트 :29876"},
            {"id": "replace", "short_title": "4. Replace", "title": "4. 제자리 교체", "status": "ready" if exchange["sp_manifest_path"] else "idle", "badge": "READY" if exchange["sp_manifest_path"] else "IDLE", "summary": "매니페스트 준비" if exchange["sp_manifest_path"] else "대기 중", "detail": "Alt+D · 컬렉션 유지"},
            {"id": "unreal", "short_title": "5. UE GLB", "title": "5. 언리얼 GLB", "status": "ready" if exchange["unreal_glb"]["exists"] else "idle", "badge": "GLB" if exchange["unreal_glb"]["exists"] else "IDLE", "summary": "GLB 준비됨" if exchange["unreal_glb"]["exists"] else "내보내기 대기", "detail": "ORM + OpenGL Normal"},
        ]
    else:
        s1_status = "warn" if missing_uv else "ready"
        s2_status = "warn" if transform_issues else "ready"
        s3_status = "ready" if (painter_alive or open_painter_maps or exchange["fbx"]["exists"]) else ("warn" if bake_issues else "idle")
        s4_status = "ready" if (exchange["sp_manifest_path"] or exchange["pbr_channels"] or exchange["fbx"]["exists"]) else "idle"
        has_pbr = any(slot.get("has_pbr") for it in items for slot in it.get("material_slots", ())) or bool(exchange["pbr_channels"])
        s5_status = "warn" if use_udim else ("ready" if has_pbr else "idle")
        extra_inst = max(0, total_affected - len(source_meshes))
        stages = [
            {
                "id": "selection",
                "short_title": "1. Mesh",
                "title": "1. 씬 · UV",
                "status": s1_status,
                "badge": "NO UV" if missing_uv else f"×{total_affected}",
                "summary": f"{rep_name} (×{total_affected})" if total_affected > 1 else f"{rep_name} (단일)",
                "detail": f"UV 누락 {len(missing_uv)}개" if missing_uv else f"UV OK · 인스턴스 {extra_inst}개",
            },
            {
                "id": "origin",
                "short_title": "2. Origin",
                "title": "2. 원점 · 변환",
                "status": s2_status,
                "badge": "WARN" if transform_issues else ("(0,0,0)" if (prefs and prefs.export_at_origin) else "WORLD"),
                "summary": "원점(0,0,0) 정렬" if (prefs and prefs.export_at_origin) else "월드 좌표 유지",
                "detail": "스케일/회전 보정 필요" if transform_issues else "임시 복사본만 로컬 정렬",
            },
            {
                "id": "painter",
                "short_title": "3. Painter",
                "title": "3. 베이크 · 섭페",
                "status": s3_status,
                "badge": "LIVE" if painter_alive else (f"BK {len(open_painter_maps)}" if open_painter_maps else "WAIT"),
                "summary": "Live Link 연결됨" if painter_alive else "Painter 대기",
                "detail": f"HP {len(high_objs)} · 베이크 {len(open_painter_maps)} · {recommended_layout}",
            },
            {
                "id": "replace",
                "short_title": "4. Replace",
                "title": "4. 제자리 교체",
                "status": s4_status,
                "badge": f"{len(exchange['pbr_channels'])} PBR" if exchange["pbr_channels"] else ("FBX" if exchange["fbx"]["exists"] else "IDLE"),
                "summary": f"×{total_affected} 제자리 교체" if (prefs and prefs.replace_selected_on_import) else "텍스처만 갱신",
                "detail": f"PBR {len(exchange['pbr_channels'])}맵 준비" if exchange["pbr_channels"] else "Export 시 자동 반영",
            },
            {
                "id": "unreal",
                "short_title": "5. UE GLB",
                "title": "5. 언리얼 GLB",
                "status": s5_status,
                "badge": "UDIM" if use_udim else ("READY" if has_pbr else "IDLE"),
                "summary": "UDIM 미지원" if use_udim else ("GLB 내보내기 가능" if has_pbr else "재질 대기"),
                "detail": f"{len(materials)} Mat · OpenGL+ORM",
            },
        ]

    return {
        "ok": True,
        "blender_version": ".".join(map(str, bpy.app.version)),
        "blender_exe": bpy.app.binary_path,
        "blend_file": bpy.data.filepath or "(Unsaved .blend)",
        "scene_name": scene.name if scene else "",
        "active_object": rep_name,
        "mode": getattr(context, "mode", "OBJECT") if context else "OBJECT",
        "painter_live_link": painter_alive,
        "receiver_port": BLENDER_RECEIVER_PORT,
        "prefs": {
            "export_at_origin": bool(prefs.export_at_origin) if prefs else True,
            "replace_selected_on_import": bool(prefs.replace_selected_on_import) if prefs else True,
            "use_live_link": bool(prefs.use_live_link) if prefs else True,
            "live_link_mode": str(prefs.live_link_mode) if prefs else "RELOAD",
            "show_viewport_hud": bool(getattr(prefs, "show_viewport_hud", True)) if prefs else True,
        },
        "selected_count": len(source_meshes),
        "total_affected_instances": total_affected,
        "selected_items": items,
        "instances": instances_out,
        "high_poly_companions": [o.name for o in high_objs],
        "transform_issues": transform_issues,
        "bake_issues": bake_issues,
        "missing_uv": missing_uv,
        "materials": materials,
        "use_udim": use_udim,
        "parts_blocked_reason": parts_blocked,
        "recommended_layout": recommended_layout,
        "open_painter_baked_maps": open_painter_maps,
        "can_bake": _can_bake(),
        "has_sp_mode": has_sp_mode,
        "view_channel": current_view_channel,
        "exchange": exchange,
        "pipeline_stages": stages,
    }


def _exec_atlas_bridge_command(command: str, params: dict | None = None) -> dict:
    params = params or {}

    def _run(ctx):
        prefs = _bridge_settings(ctx)
        if command == "set_pref":
            key = str(params.get("key", ""))
            val = params.get("value")
            if prefs is None:
                return {"ok": False, "error": "Add-on preferences unavailable"}
            if key in ("export_at_origin", "replace_selected_on_import", "use_live_link", "show_viewport_hud"):
                setattr(prefs, key, bool(val))
            elif key == "live_link_mode" and str(val) in ("RELOAD", "NEW_PROJECT"):
                prefs.live_link_mode = str(val)
            elif key == "export_dir" and str(val).strip():
                prefs.export_dir = str(val).strip()
            else:
                return {"ok": False, "error": f"Unsupported preference key: {key}"}
            if ctx and ctx.screen:
                for area in ctx.screen.areas:
                    area.tag_redraw()
            return {"ok": True, "message": f"Updated {key}", "state": _collect_atlas_bridge_state(ctx)}

        if command == "set_preview_channel":
            channel = str(params.get("channel", "MATERIAL"))
            scene = getattr(ctx, "scene", None)
            if scene is None or not hasattr(scene, "substance_view_mode"):
                return {"ok": False, "error": "Substance Painter Mode 채널 미리보기가 비활성 상태입니다."}
            try:
                scene.substance_view_mode = channel
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "message": f"3D Channel -> {channel}", "state": _collect_atlas_bridge_state(ctx)}

        if command == "focus_object":
            name = str(params.get("name", ""))
            obj = bpy.data.objects.get(name)
            if obj is None:
                return {"ok": False, "error": f"Object not found: {name}"}
            for o in list(ctx.selected_objects):
                o.select_set(False)
            obj.select_set(True)
            ctx.view_layer.objects.active = obj
            return {"ok": True, "message": f"Selected '{obj.name}'", "state": _collect_atlas_bridge_state(ctx)}

        if command == "select_all_instances":
            res = bpy.ops.object.sp_select_linked_instances("EXEC_DEFAULT")
            return {"ok": "FINISHED" in res, "message": "인스턴스 전체 선택 완료", "state": _collect_atlas_bridge_state(ctx)}

        if command == "send_to_painter":
            launch = bool(params.get("launch_painter", True))
            preflight = str(params.get("preflight_action", "FIX" if params.get("bake_missing") else "AS_IS"))
            if "origin" in params and prefs is not None:
                prefs.export_at_origin = bool(params["origin"])
            kwargs = {"launch_painter": launch, "preflight_action": preflight}
            if params.get("material_layout") in ("PARTS", "SETS"):
                kwargs["material_layout"] = str(params["material_layout"])
            res = bpy.ops.export_scene.substance_painter("EXEC_DEFAULT", **kwargs)
            return {
                "ok": "FINISHED" in res,
                "message": "Substance Painter로 전송 완료" if "FINISHED" in res else "전송 취소됨",
                "state": _collect_atlas_bridge_state(ctx),
            }

        if command == "bake_and_send":
            res = bpy.ops.export_scene.substance_painter("EXEC_DEFAULT", launch_painter=True, preflight_action="FIX")
            return {
                "ok": "FINISHED" in res,
                "message": "베이크/정리 후 Painter로 전송 완료" if "FINISHED" in res else "전송 취소됨",
                "state": _collect_atlas_bridge_state(ctx),
            }

        if command == "pull_textures":
            res = bpy.ops.import_scene.substance_painter_live_pull("EXEC_DEFAULT")
            return {
                "ok": "FINISHED" in res,
                "message": "Painter 텍스처 가져오기 완료" if "FINISHED" in res else "가져오기 실패/취소",
                "state": _collect_atlas_bridge_state(ctx),
            }

        if command == "replace_instances":
            res = bpy.ops.import_scene.substance_painter_replace_instances("EXEC_DEFAULT")
            return {
                "ok": "FINISHED" in res,
                "message": "배치 오브젝트(+인스턴스) 제자리 교체 완료" if "FINISHED" in res else "교체 실패/취소",
                "state": _collect_atlas_bridge_state(ctx),
            }

        if command == "send_to_unreal":
            res = bpy.ops.export_scene.atlas_unreal_glb("EXEC_DEFAULT")
            return {
                "ok": "FINISHED" in res,
                "message": "Unreal Engine (.glb) 내보내기 완료" if "FINISHED" in res else "내보내기 실패/취소",
                "state": _collect_atlas_bridge_state(ctx),
            }

        if command == "open_pipeline_studio":
            res = bpy.ops.wm.atlas_pipeline_studio("INVOKE_DEFAULT")
            return {"ok": "CANCELLED" not in res, "message": "Atlas Pipeline Studio 열림"}

        return {"ok": False, "error": f"Unknown command: {command}"}

    return _run_with_view3d_context(_run)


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
        action = data.get("action", "")
        if action == "ping":
            self.wfile.write(
                (json.dumps({"ok": True, "blender_version": ".".join(map(str, bpy.app.version))}) + "\n").encode("utf-8")
            )
            return
        if action in ("get_atlas_state", "exec_atlas_command"):
            done = threading.Event()
            box: dict = {}
            _incoming_queue.put({"__sync__": (done, box), **data})
            timeout = 45.0 if action == "exec_atlas_command" else 4.0
            if not done.wait(timeout=timeout):
                box = {"ok": False, "error": f"Timed out waiting for Blender main thread ({action})"}
            self.wfile.write((json.dumps(box, ensure_ascii=False) + "\n").encode("utf-8"))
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
        sync_pair = data.pop("__sync__", None) if isinstance(data, dict) else None
        if sync_pair is not None:
            done, box = sync_pair
            try:
                action = data.get("action", "")
                if action == "get_atlas_state":
                    box.update(_run_with_view3d_context(lambda ctx: _collect_atlas_bridge_state(ctx, probe_painter=True)))
                elif action == "exec_atlas_command":
                    box.update(_exec_atlas_bridge_command(str(data.get("command", "")), data.get("params") or {}))
                else:
                    box.update({"ok": False, "error": f"Unsupported sync action: {action}"})
            except Exception as exc:
                box.update({"ok": False, "error": str(exc)})
            finally:
                done.set()
        elif data.get("action") == "export_to_blender_object":
            _run_with_view3d_context(
                lambda _ctx, d=data: _import_painter_object_into_scene(
                    d.get("mesh_path", ""),
                    d.get("tex_dir", ""),
                    d.get("object_name", "PainterAsset"),
                    manifest_path=d.get("manifest_path", ""),
                )
            )
    return 0.15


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

    export_at_origin: BoolProperty(
        name="원점(로컬) 기준으로 보내기",
        default=True,
        description="선택 오브젝트를 월드 원점(0,0,0) 기준으로 정렬해 섭페로 보냅니다(씬 배치 위치·회전·인스턴스는 유지)",
    )

    replace_selected_on_import: BoolProperty(
        name="가져올 때 선택 오브젝트(+인스턴스) 교체",
        default=True,
        description="섭페에서 돌아올 때 선택된 오브젝트와 연결된 모든 인스턴스의 메시·재질을 원래 자리 그대로 교체합니다",
    )

    show_viewport_hud: BoolProperty(
        name="뷰포트 파이프라인 상태 HUD",
        default=True,
        description="3D 뷰포트 하단에 현재 파이프라인 단계·인스턴스 수·원점 내보내기 상태를 깔끔하게 표시합니다",
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        box_path = layout.box()
        box_path.label(text="Painter & Exchange Paths", icon="FILE_FOLDER")
        box_path.prop(self, "painter_exe")
        for install in find_painter_installs():
            box_path.label(text=f"감지됨: {install['label']}", icon="CHECKMARK")
        box_path.prop(self, "export_dir")

        box_rt = layout.box()
        box_rt.label(text="Round-Trip & Live Link", icon="LINKED")
        box_rt.prop(self, "use_live_link")
        if self.use_live_link:
            box_rt.prop(self, "live_link_mode")
        box_rt.prop(self, "export_at_origin")
        box_rt.prop(self, "replace_selected_on_import")
        box_rt.prop(self, "show_viewport_hud")


class AtlasBridgeRuntimeSettings(bpy.types.PropertyGroup):
    """Session-safe fallback settings when add-on preferences are not persisted (e.g. transient enable)."""

    painter_exe: StringProperty(name="Painter Executable", subtype="FILE_PATH", default="")
    export_dir: StringProperty(name="교환 폴더", subtype="DIR_PATH", default=DEFAULT_EXPORT_DIR)
    use_live_link: BoolProperty(name="Painter Live Link (:29876)", default=True)
    live_link_mode: EnumProperty(
        name="When Project Is Open",
        items=[
            ("RELOAD", "Reload Mesh (Preserve Strokes)", "Update mesh in the currently open Painter project"),
            ("NEW_PROJECT", "Create New Project", "Create a new Painter project with the exported mesh"),
        ],
        default="RELOAD",
    )
    export_at_origin: BoolProperty(name="원점(0,0,0) 정렬", default=True)
    replace_selected_on_import: BoolProperty(name="선택+인스턴스 교체", default=True)
    show_viewport_hud: BoolProperty(name="뷰포트 하단 HUD", default=True)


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
    preflight_action: EnumProperty(
        name="보내는 방법",
        items=[
            ("FIX", "적용/베이크 후 전송", "적용은 임시 복사본에만 하고, 빠진 맵은 베이크합니다"),
            ("AS_IS", "그대로 전송", "지금 상태 그대로 보냅니다"),
        ],
        default="AS_IS",
        options={"SKIP_SAVE"},
    )
    material_layout: EnumProperty(
        name="재질 구성",
        items=[
            ("PARTS", "Texture Set 1개, 재질은 파트", "Painter의 geometry mask에서 재질 영역을 고를 수 있습니다"),
            ("SETS", "재질마다 Texture Set", "Texture Set 목록에서 재질을 고릅니다"),
        ],
        default="SETS",
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        # Ask only when there is something to decide: a problem, two materials, or two Painters.
        meshes = _selected_source_meshes(context)
        if not meshes:
            return self.execute(context)
        for obj in meshes:
            obj.update_from_editmode()
        installs = find_painter_installs() if self.launch_painter else []
        checked = meshes + _find_companion_high_poly(meshes)
        self._transform_issues = _transform_issues(context, checked)
        self._bake_issues = [message for _obj, message in _bake_issues(context, meshes)]
        self._choose_version = len(installs) > 1
        self._several_materials = len(_material_names(meshes)) > 1
        self._parts_blocked = ""
        if self._several_materials:
            if _detect_udim(meshes):
                self._parts_blocked = "UDIM이라 재질마다 Texture Set으로 보냅니다."
            elif _materials_overlap_in_uv(meshes):
                self._parts_blocked = "재질끼리 UV가 겹쳐 Texture Set 1개로 합칠 수 없습니다."
        if not (self._transform_issues or self._bake_issues or self._choose_version or self._several_materials):
            return self.execute(context)

        prefs = _bridge_settings(context)
        if self._choose_version:
            saved = os.path.normcase(prefs.painter_exe) if prefs and prefs.painter_exe else ""
            self.painter_choice = next(
                (i["exe"] for i in installs if os.path.normcase(i["exe"]) == saved), installs[0]["exe"]
            )
        self.preflight_action = "FIX" if self._transform_issues or self._bake_issues else "AS_IS"
        if self._several_materials and not self._parts_blocked:
            # Keep the layout of the previous send, so reloading in Painter does not lose strokes.
            active = context.active_object if context.active_object in meshes else meshes[0]
            state = _read_send_state(_bridge_dir(self.export_dir_override))
            self.material_layout = state.get("layouts", {}).get(_sanitize_filename(active.name), "PARTS")
        else:
            self.material_layout = "SETS"
        return context.window_manager.invoke_props_dialog(
            self, width=600, title="Send to Substance Painter  ·  Pre-flight", confirm_text="보내기"
        )

    def draw(self, context):
        layout = self.layout
        prefs = _bridge_settings(context)
        origin_on = prefs.export_at_origin if prefs else True
        selected_meshes = _selected_source_meshes(context)
        _exp, total_inst = _affected_instance_count(selected_meshes)
        active = context.active_object if context.active_object in selected_meshes else (selected_meshes[0] if selected_meshes else None)

        hdr = layout.box()
        hrow = hdr.row(align=True)
        hrow.label(
            text=f"대상: {active.name if active else '-'}  (영향 ×{total_inst})",
            icon="LINKED" if total_inst > 1 else "OBJECT_DATA",
        )
        pill = hrow.row(align=True)
        pill.alignment = "RIGHT"
        pill.label(
            text="원점 (0,0,0) 로컬 정렬" if origin_on else "월드 좌표 그대로",
            icon="ORIENTATION_LOCAL" if origin_on else "WORLD",
        )

        issues = self._transform_issues + self._bake_issues
        if issues:
            box = layout.box()
            warn_hdr = box.row(align=True)
            warn_hdr.alert = True
            warn_hdr.label(text=f"사전 점검 항목 {len(issues)}건 발견", icon="ERROR")
            for message in issues[:6]:
                box.label(text=f"• {message}")
            if len(issues) > 6:
                box.label(text=f"… 외 {len(issues) - 6}건")
            box.separator(factor=0.4)
            box.prop(self, "preflight_action", expand=True)
            if self._transform_issues:
                box.label(text="임시 복사본만 보정되며 원본 씬/인스턴스 배치는 유지됩니다.", icon="INFO")
            if self._bake_issues:
                box.label(
                    text="누락 맵 베이크 시 작업량에 따라 몇 초~몇 분 소요될 수 있습니다."
                    if _can_bake() else "Atlas 베이크 기능이 꺼져 있어 베이크는 건너뜁니다.",
                    icon="INFO",
                )

        if self._several_materials:
            mat_box = layout.box()
            mat_box.label(text="Texture Set 구성", icon="MATERIAL")
            if self._parts_blocked:
                mat_box.label(text=self._parts_blocked, icon="INFO")
            else:
                mat_box.prop(self, "material_layout", expand=True)
                mat_box.label(text="기존 Painter 프로젝트가 있으면 이전과 동일한 구성을 권장합니다.", icon="INFO")

        if self._choose_version or prefs:
            opt_box = layout.box()
            opt_box.use_property_split = True
            opt_box.use_property_decorate = False
            if self._choose_version:
                opt_box.prop(self, "painter_choice")
            if prefs:
                opt_box.prop(prefs, "export_at_origin", text="원점(0,0,0) 기준 내보내기")
                opt_box.prop(prefs, "export_dir", text="교환 폴더")

    def execute(self, context):
        selected_meshes = _selected_source_meshes(context)
        if not selected_meshes:
            self.report({"ERROR"}, "No mesh object selected. Select at least one mesh object first.")
            return {"CANCELLED"}

        missing_uv = [obj.name for obj in selected_meshes if not obj.data.uv_layers]
        if missing_uv:
            self.report(
                {"WARNING"},
                f"Object(s) without UV map: {', '.join(missing_uv)}. Substance Painter requires UVs for painting.",
            )

        prefs = _bridge_settings(context)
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
        for obj in selected_meshes:
            obj.update_from_editmode()
        high_objs = _find_companion_high_poly(selected_meshes)
        use_udim = _detect_udim(selected_meshes)
        materials = _material_names(selected_meshes)
        parts = self.material_layout == "PARTS" and len(materials) > 1
        if parts and (use_udim or _materials_overlap_in_uv(selected_meshes)):
            self.report({"ERROR"}, "재질끼리 UV가 겹치거나 UDIM이라 Texture Set 1개로 보낼 수 없습니다.")
            return {"CANCELLED"}

        fix = self.preflight_action == "FIX"
        if fix and _can_bake():
            targets = [obj for obj, _message in _bake_issues(context, selected_meshes)]
            errors = _bake_missing(context, targets) if targets else []
            if errors:
                self.report({"ERROR"}, "베이크를 끝내지 못해 보내지 않았습니다. " + " / ".join(errors[:4]))
                return {"CANCELLED"}
        apply_transforms = fix and bool(_transform_issues(context, selected_meshes + high_objs))
        export_at_origin = prefs.export_at_origin if prefs else True
        pivot_matrix = active.matrix_world.copy()

        source_objects = []
        for obj in selected_meshes:
            _loc, _rot, scl = obj.matrix_world.decompose()
            baked_scl = [float(scl.x), float(scl.y), float(scl.z)] if apply_transforms else [1.0, 1.0, 1.0]
            if apply_transforms:
                from mathutils import Matrix
                baked_mat = Matrix.Translation(obj.matrix_world.translation).inverted() @ obj.matrix_world
            else:
                from mathutils import Matrix
                baked_mat = Matrix.Identity(4)
            source_objects.append({
                "name": obj.name,
                "mesh_name": obj.data.name if obj.data else "",
                "scale": [float(scl.x), float(scl.y), float(scl.z)],
                "baked_scale": baked_scl,
                "baked_matrix": [list(row) for row in baked_mat],
                "matrix_world": [list(row) for row in obj.matrix_world],
            })

        try:
            if apply_transforms or parts or export_at_origin:
                with _export_copies(
                    context,
                    selected_meshes,
                    apply_transforms,
                    base_name if parts else "",
                    export_at_origin=export_at_origin,
                    pivot_matrix=pivot_matrix,
                ) as objs:
                    _export_objects_fbx(context, objs, fbx_path)
            else:
                _export_objects_fbx(context, selected_meshes, fbx_path)
        except Exception as exc:
            self.report({"ERROR"}, f"FBX export failed: {exc}")
            return {"CANCELLED"}

        high_fbx_path = ""
        if high_objs:
            high_fbx_path = os.path.join(export_dir, f"{base_name}_high.fbx")
            try:
                with _export_copies(
                    context,
                    high_objs,
                    apply_transforms,
                    export_at_origin=export_at_origin,
                    pivot_matrix=pivot_matrix,
                ) as objs:
                    _export_objects_fbx(context, objs, high_fbx_path)
            except Exception as exc:
                self.report({"WARNING"}, f"하이폴리 FBX를 내보내지 못했습니다: {exc}")
                high_fbx_path = ""

        baked_maps_dir = os.path.join(export_dir, "baked_maps", base_name)
        baked_maps_by_set = _export_open_painter_baked_maps(selected_meshes, baked_maps_dir)
        material_slots = [
            mat.name for obj in selected_meshes for mat in obj.data.materials if mat is not None
        ]
        if parts:
            material_slots = [base_name]
            # One set can only take maps that are the same for every material in it.
            per_material = [baked_maps_by_set.get(name) for name in materials]
            shared = per_material[0] if all(m == per_material[0] for m in per_material) else None
            if baked_maps_by_set and not shared:
                self.report(
                    {"WARNING"},
                    "베이크 맵이 재질마다 따로라 합친 Texture Set에는 넣지 않았습니다. Painter에서 Bake 하세요.",
                )
            baked_maps_by_set = {base_name: shared} if shared else {}
        baked_maps = {kind: path for maps in baked_maps_by_set.values() for kind, path in maps.items()}
        _write_send_state(export_dir, base_name, "PARTS" if parts else "SETS", base_name, materials)

        manifest = {
            "schema_version": 2,
            "mesh_path": fbx_path,
            "high_mesh_path": high_fbx_path,
            "object_name": active.name,
            "export_at_origin": export_at_origin,
            "source_objects": source_objects,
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
        meshes = _selected_source_meshes(context)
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
    """Import an .spp with its linked source mesh and baked maps, or apply maps to a selected mesh."""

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
        path = self.filepath or self.directory
        if not path:
            self.report({"ERROR"}, "No file or folder selected.")
            return {"CANCELLED"}
        ext = os.path.splitext(path)[1].lower()
        prefs = _bridge_settings(context)
        bridge_dir = _bridge_dir()

        if ext == ".spp":
            path = os.path.abspath(path)
            if not os.path.isfile(path):
                self.report({"ERROR"}, f".spp file not found: {path}")
                return {"CANCELLED"}
            spp_stem = os.path.splitext(os.path.basename(path))[0]
            export_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(spp_stem))
            os.makedirs(export_dir, exist_ok=True)
            manifest = _find_matching_spp_manifest(path, export_dir)
            if not manifest:
                with _active_spp_imports_lock:
                    if path in _active_spp_imports:
                        self.report({"WARNING"}, f"Already exporting '{os.path.basename(path)}' from Painter.")
                        return {"CANCELLED"}
                    _active_spp_imports.add(path)
                painter_exe = resolve_painter_exe(prefs.painter_exe if prefs else "")
                if _painter_process_state(painter_exe) is False:
                    if not painter_exe:
                        with _active_spp_imports_lock:
                            _active_spp_imports.discard(path)
                        self.report({"ERROR"}, "Substance Painter is not running and no installation was found.")
                        return {"CANCELLED"}
                    try:
                        subprocess.Popen([painter_exe, path])
                    except OSError as exc:
                        with _active_spp_imports_lock:
                            _active_spp_imports.discard(path)
                        self.report({"ERROR"}, f"Could not launch Substance Painter: {exc}")
                        return {"CANCELLED"}
                self._spp_path = path
                self._export_dir = export_dir
                self._cancel_event = threading.Event()
                self._result_queue = queue.Queue()
                self._worker = threading.Thread(
                    target=_export_spp_worker,
                    args=(path, export_dir, self._cancel_event, self._result_queue),
                    name="AtlasPainterSPPExport",
                    daemon=True,
                )
                self._worker.start()
                context.window_manager.modal_handler_add(self)
                self._timer = context.window_manager.event_timer_add(0.25, window=context.window)
                self.report({"INFO"}, f"Waiting for Painter to export '{os.path.basename(path)}'…")
                return {"RUNNING_MODAL"}
            ok, message = _import_spp_manifest_to_scene(path, manifest, export_dir)
            self.report({"INFO" if ok else "ERROR"}, message)
            return {"FINISHED"} if ok else {"CANCELLED"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._cancel_event.set()
            self._finish_spp_modal(context)
            self.report({"WARNING"}, "Cancelled waiting for Painter export.")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        try:
            result = self._result_queue.get_nowait()
        except queue.Empty:
            return {"RUNNING_MODAL"}
        self._finish_spp_modal(context)
        if not result.get("ok"):
            self.report({"ERROR"}, f"Painter export failed: {result.get('error', 'unknown error')}")
            return {"CANCELLED"}
        data = result.get("data", {})
        manifest = data.get("manifest_path") or os.path.join(self._export_dir, "sp_roundtrip_manifest.json")
        ok, message = _import_spp_manifest_to_scene(self._spp_path, manifest, self._export_dir)
        self.report({"INFO" if ok else "ERROR"}, message)
        return {"FINISHED"} if ok else {"CANCELLED"}

    def _finish_spp_modal(self, context):
        timer = getattr(self, "_timer", None)
        if timer is not None:
            context.window_manager.event_timer_remove(timer)
            self._timer = None
        with _active_spp_imports_lock:
            _active_spp_imports.discard(getattr(self, "_spp_path", ""))

        # Non-.spp import (.json manifest, folder, .fbx/.glb/.obj, or PBR image)
        sel_targets = _selected_targets_raw(context)
        replace_mode = prefs.replace_selected_on_import if prefs else True

        if ext in (".fbx", ".glb", ".gltf", ".obj") and os.path.isfile(path):
            tex_dir = os.path.dirname(path)
            manifest = os.path.join(tex_dir, "sp_roundtrip_manifest.json")
            if not os.path.isfile(manifest):
                manifest = ""
            ok, message = _import_painter_object_into_scene(
                path,
                tex_dir,
                os.path.splitext(os.path.basename(path))[0],
                manifest_path=manifest,
                replace_targets=sel_targets if (replace_mode and sel_targets) else None,
            )
            self.report({"INFO" if ok else "ERROR"}, message)
            return {"FINISHED"} if ok else {"CANCELLED"}

        if ext == ".json" and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    manifest_data = json.load(f)
            except (OSError, ValueError):
                manifest_data = {}
            mesh_path = manifest_data.get("mesh_path", "") or ""
            tex_dir = manifest_data.get("export_dir") or os.path.dirname(path)
            if replace_mode and sel_targets and mesh_path and os.path.isfile(mesh_path):
                ok, message = _import_painter_object_into_scene(
                    mesh_path,
                    tex_dir,
                    manifest_data.get("object_name") or os.path.splitext(os.path.basename(mesh_path))[0],
                    manifest_path=path,
                    replace_targets=sel_targets,
                )
                self.report({"INFO" if ok else "ERROR"}, message)
                return {"FINISHED"} if ok else {"CANCELLED"}
            targets = _expand_targets_with_instances(sel_targets)
            if not targets:
                self.report({"ERROR"}, "Select a target mesh before importing manifest.")
                return {"CANCELLED"}
            seen_meshes = set()
            total_mats, total_maps = 0, 0
            for t in targets:
                if t.data in seen_meshes:
                    continue
                seen_meshes.add(t.data)
                mats, total = _apply_roundtrip_manifest_to_object(t, path)
                total_mats = max(total_mats, len(mats))
                total_maps += total
            self.report({"INFO"}, f"Applied manifest to {len(targets)} object(s) (+instances): {total_mats} mat(s), {total_maps} map(s).")
            return {"FINISHED"}

        targets = _expand_targets_with_instances(sel_targets)
        if not targets:
            self.report({"ERROR"}, "Select a target mesh before importing texture files.")
            return {"CANCELLED"}

        if os.path.isdir(path):
            folders = [path]
            candidate = os.path.join(path, "sp_roundtrip_manifest.json")
        else:
            folders = [os.path.dirname(path)]
            candidate = os.path.join(os.path.dirname(path), "sp_roundtrip_manifest.json")
        if os.path.isfile(candidate):
            seen_meshes = set()
            total_mats, total_maps = 0, 0
            for t in targets:
                if t.data in seen_meshes:
                    continue
                seen_meshes.add(t.data)
                mats, total = _apply_roundtrip_manifest_to_object(t, candidate)
                total_mats = max(total_mats, len(mats))
                total_maps += total
            self.report({"INFO"}, f"Imported manifest to {len(targets)} object(s) (+instances): {total_mats} mat(s), {total_maps} map(s).")
            return {"FINISHED"}
        maps = _find_pbr_maps(folders, _extract_prefix(os.path.splitext(os.path.basename(path))[0]))
        if not maps:
            self.report({"ERROR"}, "Could not match Substance Painter PBR maps.")
            return {"CANCELLED"}
        seen_meshes = set()
        last_name = ""
        for t in targets:
            if t.data in seen_meshes:
                continue
            seen_meshes.add(t.data)
            last_name = _apply_pbr_to_object(t, maps, is_udim=_detect_udim([t]))
            _sync_to_open_painter(t, t.active_material, maps, {}, layer_name=last_name)
        self.report({"INFO"}, f"Applied {len(maps)} PBR map(s) to {len(targets)} object(s) (+instances).")
        return {"FINISHED"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._cancel_event.set()
            self._finish_spp_modal(context)
            self.report({"WARNING"}, "Cancelled waiting for Painter export.")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        try:
            result = self._result_queue.get_nowait()
        except queue.Empty:
            return {"RUNNING_MODAL"}
        self._finish_spp_modal(context)
        if not result.get("ok"):
            self.report({"ERROR"}, f"Painter export failed: {result.get('error', 'unknown error')}")
            return {"CANCELLED"}
        data = result.get("data", {})
        manifest = data.get("manifest_path") or os.path.join(self._export_dir, "sp_roundtrip_manifest.json")
        ok, message = _import_spp_manifest_to_scene(self._spp_path, manifest, self._export_dir)
        self.report({"INFO" if ok else "ERROR"}, message)
        return {"FINISHED"} if ok else {"CANCELLED"}

    def _finish_spp_modal(self, context):
        timer = getattr(self, "_timer", None)
        if timer is not None:
            context.window_manager.event_timer_remove(timer)
            self._timer = None
        with _active_spp_imports_lock:
            _active_spp_imports.discard(getattr(self, "_spp_path", ""))


class IMPORT_OT_substance_painter_live_pull(Operator):
    """Pull full multi-Texture-Set PBR + mesh maps + manifest from running Substance 3D Painter"""

    bl_idname = "import_scene.substance_painter_live_pull"
    bl_label = "Pull Textures from Running Substance Painter"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sel_targets = _selected_targets_raw(context)
        if not sel_targets and context.active_object is not None:
            sel_targets = [context.active_object]
        targets = _expand_targets_with_instances(sel_targets)
        if not targets:
            self.report({"ERROR"}, "Select a target mesh object in Blender first.")
            return {"CANCELLED"}

        target_obj = context.active_object if context.active_object in targets else targets[0]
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
            seen_meshes = set()
            total_mats, total_maps = 0, 0
            for t in targets:
                if t.data in seen_meshes:
                    continue
                seen_meshes.add(t.data)
                mats, total = _apply_roundtrip_manifest_to_object(t, manifest_path)
                total_mats = max(total_mats, len(mats))
                total_maps += total
            inst_note = f" (인스턴스 포함 {len(targets)}개)" if len(targets) > 1 else ""
            self.report(
                {"INFO"},
                f"Pulled Substance Painter -> '{target_obj.name}'{inst_note} ({total_mats} mat(s), {total_maps} map(s)).",
            )
            return {"FINISHED"}

        maps = _find_pbr_maps([tex_out_dir], "")
        if not maps:
            self.report({"ERROR"}, f"Painter exported to '{tex_out_dir}', but no PBR maps were matched.")
            return {"CANCELLED"}

        seen_meshes = set()
        mat_name = ""
        for t in targets:
            if t.data in seen_meshes:
                continue
            seen_meshes.add(t.data)
            mat_name = _apply_pbr_to_object(t, maps, is_udim=_detect_udim([t]))
            _sync_to_open_painter(t, t.active_material, maps, {}, layer_name=mat_name)
        self.report({"INFO"}, f"Pulled {len(maps)} PBR map(s) -> {len(targets)} object(s) (+instances) '{mat_name}'.")
        return {"FINISHED"}


class IMPORT_OT_substance_painter_replace_instances(Operator):
    """Replace selected placed object(s) and all linked instances with Painter mesh & textures, keeping transforms"""

    bl_idname = "import_scene.substance_painter_replace_instances"
    bl_label = "Replace Selected (+ Instances) from Painter"
    bl_description = "선택한 배치 오브젝트와 모든 인스턴스(Alt+D/컬렉션)를 섭페 메시+재질로 제자리 교체합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sel_targets = _selected_targets_raw(context)
        if not sel_targets:
            self.report({"ERROR"}, "교체할 배치 오브젝트(또는 인스턴스)를 먼저 선택하세요.")
            return {"CANCELLED"}

        targets = _expand_targets_with_instances(sel_targets)
        bridge_dir = _bridge_dir()
        rep = context.active_object if context.active_object in targets else targets[0]
        tex_out_dir = os.path.join(bridge_dir, "textures_from_painter", _sanitize_filename(rep.name))
        os.makedirs(tex_out_dir, exist_ok=True)

        manifest_path = ""
        mesh_path = ""

        # Try pulling live from running Substance Painter first
        ok, data = _send_live_link_request(
            {"action": "export_to_blender", "export_dir": tex_out_dir},
            timeout=45.0,
        )
        if ok:
            manifest_path = data.get("manifest_path") or os.path.join(tex_out_dir, "sp_roundtrip_manifest.json")

        # Fallback to latest manifest / session in bridge_dir if Painter isn't running
        if not manifest_path or not os.path.isfile(manifest_path):
            cand_manifest = os.path.join(tex_out_dir, "sp_roundtrip_manifest.json")
            if os.path.isfile(cand_manifest):
                manifest_path = cand_manifest

        if manifest_path and os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    mdata = json.load(f)
                mesh_path = mdata.get("mesh_path", "") or ""
                tex_out_dir = mdata.get("export_dir") or os.path.dirname(manifest_path)
            except (OSError, ValueError):
                pass

        if not mesh_path or not os.path.isfile(mesh_path):
            session_meta = _read_session_for_manifest(manifest_path, tex_out_dir)
            mesh_path = session_meta.get("mesh_path", "") or ""

        if not mesh_path or not os.path.isfile(mesh_path):
            cand_fbx = os.path.join(bridge_dir, f"{_sanitize_filename(rep.name)}.fbx")
            if os.path.isfile(cand_fbx):
                mesh_path = cand_fbx

        if not mesh_path and not manifest_path:
            self.report({"ERROR"}, "연결된 Substance Painter 프로젝트 또는 내보낸 FBX/매니페스트를 찾지 못했습니다.")
            return {"CANCELLED"}

        ok, message = _import_painter_object_into_scene(
            mesh_path,
            tex_out_dir,
            rep.name,
            manifest_path=manifest_path,
            replace_targets=sel_targets,
        )
        self.report({"INFO" if ok else "ERROR"}, message)
        return {"FINISHED"} if ok else {"CANCELLED"}


class OBJECT_OT_select_linked_instances(Operator):
    """Select all linked instances (Alt+D) and collection instances sharing the active mesh"""

    bl_idname = "object.sp_select_linked_instances"
    bl_label = "Select All Instances"
    bl_description = "선택된 오브젝트와 같은 메시 데이터(Alt+D) 또는 컬렉션을 공유하는 모든 인스턴스를 선택합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sel = _selected_targets_raw(context)
        if not sel:
            self.report({"WARNING"}, "메시 오브젝트 또는 컬렉션 인스턴스를 선택하세요.")
            return {"CANCELLED"}
        targets = _expand_targets_with_instances(sel)
        empties = _expand_collection_instance_empties(sel)
        for o in targets + empties:
            try:
                o.select_set(True)
            except Exception:
                pass
        total = len(set(targets + empties))
        self.report({"INFO"}, f"인스턴스 포함 총 {total}개 선택됨.")
        return {"FINISHED"}


class OBJECT_OT_atlas_toggle_pref(Operator):
    """Toggle a Substance Painter Bridge preference setting in 1 click"""

    bl_idname = "object.atlas_toggle_bridge_pref"
    bl_label = "Toggle Bridge Setting"
    bl_options = {"REGISTER"}

    key: StringProperty(default="export_at_origin", options={"SKIP_SAVE"})

    def execute(self, context):
        prefs = _bridge_settings(context)
        if prefs is None:
            return {"CANCELLED"}
        if hasattr(prefs, self.key):
            setattr(prefs, self.key, not bool(getattr(prefs, self.key)))
        if context.screen:
            for area in context.screen.areas:
                area.tag_redraw()
        return {"FINISHED"}


class PAINT_OT_atlas_set_channel_preview(Operator):
    """Switch 3D Viewport material/channel preview (Material, Base Color, Roughness, Metallic, Normal, AO)"""

    bl_idname = "paint.atlas_set_channel_preview"
    bl_label = "Channel Preview"
    bl_options = {"REGISTER"}

    channel: StringProperty(default="MATERIAL", options={"SKIP_SAVE"})

    def execute(self, context):
        scene = getattr(context, "scene", None)
        if scene is None:
            return {"CANCELLED"}
        if hasattr(scene, "substance_view_mode"):
            try:
                scene.substance_view_mode = self.channel
                self.report({"INFO"}, f"3D Channel Preview: {self.channel}")
                return {"FINISHED"}
            except Exception as exc:
                self.report({"WARNING"}, f"Channel switch failed: {exc}")
                return {"CANCELLED"}
        self.report({"INFO"}, "3D 채널 미리보기를 쓰려면 Substance Painter Mode 애드온을 활성화하세요.")
        return {"CANCELLED"}


class WM_OT_open_ue_asset_atlas_app(Operator):
    """Launch or open the UE Asset Atlas Desktop Pipeline Studio"""

    bl_idname = "wm.open_ue_asset_atlas_app"
    bl_label = "Open UE Asset Atlas App"
    bl_description = "UE Asset Atlas 앱의 파이프라인 스튜디오·텍스처 썸네일 뷰어를 엽니다"
    bl_options = {"REGISTER"}

    def execute(self, context):
        url = "http://127.0.0.1:4178/#pipeline-studio"
        try:
            with socket.create_connection(("127.0.0.1", 4178), timeout=0.25):
                import webbrowser
                webbrowser.open(url)
                self.report({"INFO"}, "UE Asset Atlas가 실행 중입니다. Pipeline Studio 탭을 열었습니다.")
                return {"FINISHED"}
        except OSError:
            pass

        candidates = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "UEAssetAtlas", "App", "ue_asset_atlas.exe"),
            r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\ue_asset_atlas.exe",
            r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\Launch_UE_Asset_Atlas.pyw",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                try:
                    if cand.endswith(".pyw"):
                        subprocess.Popen(["pythonw", cand], cwd=os.path.dirname(cand))
                    else:
                        subprocess.Popen([cand], cwd=os.path.dirname(cand))
                    self.report({"INFO"}, f"UE Asset Atlas 실행 중: {os.path.basename(cand)}")
                    return {"FINISHED"}
                except OSError as exc:
                    self.report({"ERROR"}, f"실행 실패: {exc}")
                    return {"CANCELLED"}
        self.report({"WARNING"}, "ue_asset_atlas.exe를 찾지 못했습니다.")
        return {"CANCELLED"}


class FILEHANDLER_FH_substance_painter(FileHandler):
    bl_idname = "FILEHANDLER_FH_substance_painter"
    bl_label = "Import Substance 3D Painter (.spp / Manifest / PBR Textures)"
    bl_import_operator = "import_scene.substance_painter_textures"
    bl_file_extensions = ".spp;.json;.png;.tga;.exr;.tif;.tiff"

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"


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


_CHANNEL_PREVIEW_ROWS = (
    (("MATERIAL", "Material", "SHADING_RENDERED"), ("BASE_COLOR", "Base", "IMAGE_RGB"), ("ROUGHNESS", "Rough", "NODE_TEXTURE")),
    (("METALLIC", "Metal", "MATERIAL"), ("NORMAL", "Norm", "NORMALS_FACE"), ("AO", "AO", "SHADING_SOLID")),
)

_PBR_MATRIX_SLOTS = (
    (("base_color", "BaseColor"), ("metallic", "Metallic"), ("roughness", "Roughness"), ("normal", "Normal")),
    (("height", "Height"), ("ao", "AO"), ("opacity", "Opacity"), ("emissive", "Emissive")),
)


def _draw_channel_preview_grid(layout, view_channel: str, has_sp_mode: bool = True):
    """Shared 3x2 3D Viewport channel preview grid for Studio and N-Panel."""
    for row_items in _CHANNEL_PREVIEW_ROWS:
        row = layout.row(align=True)
        row.scale_y = 1.1
        for ch_id, label, icon_id in row_items:
            op = row.operator(
                PAINT_OT_atlas_set_channel_preview.bl_idname,
                text=label,
                icon=icon_id,
                depress=(view_channel == ch_id),
            )
            op.channel = ch_id
    if not has_sp_mode:
        hint = layout.row()
        hint.scale_y = 0.85
        hint.label(text="Substance Painter Mode 활성화 시 실시간 채널 전환", icon="INFO")


def _draw_pbr_map_matrix(layout, pbr_channels: dict, compact: bool = False):
    """Presence badge grid for Painter PBR channels in the exchange folder (2x4 in narrow N-panel, 4x2 in Studio)."""
    normalized = {str(k).lower(): v for k, v in (pbr_channels or {}).items()}
    if compact:
        items = [cell for row in _PBR_MATRIX_SLOTS for cell in row]
        for idx in range(0, len(items), 2):
            row = layout.row(align=True)
            for key, label in items[idx : idx + 2]:
                cell = row.row(align=True)
                has_map = key in normalized or (key == "base_color" and "basecolor" in normalized)
                cell.enabled = has_map
                cell.label(text=label, icon="CHECKMARK" if has_map else "RADIOBUT_OFF")
        return
    for row_items in _PBR_MATRIX_SLOTS:
        row = layout.row(align=True)
        for key, label in row_items:
            cell = row.row(align=True)
            has_map = key in normalized or (key == "base_color" and "basecolor" in normalized)
            cell.enabled = has_map
            cell.label(text=label, icon="CHECKMARK" if has_map else "RADIOBUT_OFF")


def _draw_roundtrip_toggles(layout, prefs, compact: bool = False):
    """Shared toggle pill grid for round-trip bridge settings."""
    if prefs is None:
        return
    r1 = layout.row(align=True)
    r1.scale_y = 1.12
    r1.prop(prefs, "export_at_origin", text="Origin" if compact else "원점 (0,0,0)", icon="ORIENTATION_LOCAL", toggle=True)
    r1.prop(prefs, "replace_selected_on_import", text="In-Place" if compact else "제자리 교체", icon="FILE_REFRESH", toggle=True)
    if compact:
        r1.prop(prefs, "show_viewport_hud", text="HUD", icon="VIEW3D", toggle=True)
        return
    r2 = layout.row(align=True)
    r2.scale_y = 1.12
    r2.prop(prefs, "use_live_link", text="Live Link :29876", icon="LINKED", toggle=True)
    r2.prop(prefs, "show_viewport_hud", text="Viewport HUD", icon="VIEW3D", toggle=True)


class WM_OT_atlas_pipeline_studio(Operator):
    """Wide centered Pipeline Studio workbench inside Blender"""

    bl_idname = "wm.atlas_pipeline_studio"
    bl_label = "Atlas Pipeline Studio"
    bl_description = "넓은 다단 스튜디오 창에서 파이프라인 단계·인스턴스·트랜스폼·베이크·재질 미리보기와 원클릭 왕복 제어를 수행합니다"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        _refresh_painter_probe_async(force=True)
        return context.window_manager.invoke_props_dialog(
            self,
            width=1060,
            title="Atlas Pipeline Studio  ·  Blender ↔ Substance Painter ↔ UE 5.8",
            confirm_text="닫기",
        )

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        prefs = _bridge_settings(context)
        state = _collect_atlas_bridge_state(context, probe_painter=False)
        painter_alive = state["painter_live_link"]
        origin_on = state["prefs"]["export_at_origin"]
        sel_count = state["selected_count"]
        total_inst = state["total_affected_instances"]
        active_name = state["active_object"] or "선택된 오브젝트 없음"
        has_issues = bool(state["missing_uv"] or state["transform_issues"])

        # 1. Top Command Banner
        hdr = layout.box()
        top = hdr.row(align=True)
        left_hdr = top.row(align=True)
        left_hdr.label(
            text=f"ATLAS PIPELINE STUDIO   |   {active_name}" + (f" (×{total_inst})" if total_inst > 1 else ""),
            icon="SHADERFX",
        )
        badges = top.row(align=True)
        badges.alignment = "RIGHT"
        if prefs is not None:
            badges.prop(prefs, "export_at_origin", text="Origin (0,0,0)", icon="ORIENTATION_LOCAL", toggle=True)
        op_lk = badges.operator(
            OBJECT_OT_atlas_toggle_pref.bl_idname,
            text="Painter :29876 LIVE" if painter_alive else "Painter :29876 대기",
            icon="CHECKMARK" if painter_alive else "RADIOBUT_OFF",
            depress=painter_alive,
        )
        op_lk.key = "use_live_link"
        badges.operator(WM_OT_open_ue_asset_atlas_app.bl_idname, text="Atlas App", icon="WINDOW")

        layout.separator(factor=0.35)

        # 2. Visual 5-Stage Pipeline Stepper (even 5-column grid, zero truncation)
        flow = layout.grid_flow(row_major=True, columns=5, even_columns=True, align=True)
        stages = state["pipeline_stages"]
        icon_map = {"ready": "CHECKMARK", "warn": "ERROR", "blocked": "CANCEL", "idle": "RADIOBUT_OFF"}
        for st in stages:
            card = flow.box()
            c_hdr = card.row(align=True)
            c_hdr.alert = st["status"] in ("warn", "blocked")
            c_hdr.label(text=st["title"], icon=icon_map.get(st["status"], "INFO"))
            b_row = c_hdr.row(align=True)
            b_row.alignment = "RIGHT"
            b_row.label(text=f"[{st.get('badge', '')}]")
            card.label(text=st["summary"])
            sub = card.row()
            sub.scale_y = 0.85
            sub.enabled = False
            sub.label(text=st["detail"])

        layout.separator(factor=0.45)

        # 3. Three-Column Studio Workspace
        cols = layout.split(factor=0.32, align=False)

        # ---- Column A: Selection, Instances & Round-Trip Controls ----
        col_a = cols.column(align=False)
        box_tr = col_a.box()
        tr_hdr = box_tr.row(align=True)
        tr_hdr.label(text=f"타겟 & 트랜스폼  ·  {active_name}", icon="ORIENTATION_LOCAL")
        items = state["selected_items"]
        if items:
            first = items[0]
            loc = first["location"]
            rot = first["rotation_deg"]
            scl = first["scale"]
            meta_row = box_tr.row(align=True)
            meta_row.label(text=f"Polys: {first['poly_count']:,}", icon="MESH_DATA")
            uv_col = meta_row.row(align=True)
            uv_col.alert = not first["has_uv"]
            uv_col.label(text="UV OK" if first["has_uv"] else "UV 누락", icon="UV_DATA" if first["has_uv"] else "ERROR")

            grid_tr = box_tr.column(align=True)
            grid_tr.scale_y = 0.9
            grid_tr.label(text=f"위치: ({loc[0]}, {loc[1]}, {loc[2]})")
            grid_tr.label(text=f"회전°: ({rot[0]}, {rot[1]}, {rot[2]})")
            grid_tr.label(text=f"스케일: ({scl[0]}, {scl[1]}, {scl[2]})")

            orig_row = box_tr.row(align=True)
            orig_row.label(
                text="전송 기준: (0,0,0) 원점 (씬 배치 유지)" if origin_on else "전송 기준: 월드 좌표 그대로",
                icon="CHECKMARK" if origin_on else "WORLD",
            )
            if first["needs_apply"]:
                warn_row = box_tr.row(align=True)
                warn_row.alert = True
                warn_row.label(text="회전/스케일 미적용 (임시 복사본 자동 보정)", icon="ERROR")
        else:
            box_tr.label(text="뷰포트에서 메시 또는 컬렉션 인스턴스를 선택하세요.", icon="INFO")

        box_inst = col_a.box()
        box_inst.label(text=f"연결 인스턴스 (Alt+D / 컬렉션): 총 {total_inst}개", icon="OUTLINER_OB_EMPTY")
        instances = state["instances"]
        if instances:
            for inst in instances[:4]:
                tag = "ColInst" if inst["is_collection_instance"] else ("Active" if inst["is_active"] else "Alt+D")
                il = inst["location"]
                box_inst.label(
                    text=f"[{tag}] {inst['name']} @ ({il[0]}, {il[1]}, {il[2]})",
                    icon="OBJECT_DATA" if inst["is_active"] else "LINKED",
                )
            if len(instances) > 4:
                box_inst.label(text=f"… 외 {len(instances) - 4}개 인스턴스")
            r_sel = box_inst.row(align=True)
            r_sel.scale_y = 1.15
            r_sel.operator(
                OBJECT_OT_select_linked_instances.bl_idname,
                text=f"연결 인스턴스 모두 선택 ({total_inst})",
                icon="RESTRICT_SELECT_OFF",
            )
        else:
            box_inst.label(text="선택된 인스턴스가 없습니다.", icon="RADIOBUT_OFF")

        if prefs is not None:
            box_opt = col_a.box()
            box_opt.label(text="왕복 브릿지 설정", icon="PREFERENCES")
            _draw_roundtrip_toggles(box_opt, prefs, compact=False)
            box_opt.separator(factor=0.3)
            box_opt.prop(prefs, "export_dir", text="교환 폴더")

        # ---- Column B: Materials, PBR Matrix & 3D Channel Preview ----
        cols_mid_right = cols.split(factor=0.50, align=False)
        col_b = cols_mid_right.column(align=False)

        box_uv = col_b.box()
        box_uv.label(text="재질 슬롯 · UV · Texture Set", icon="MATERIAL")
        if items:
            uv_badge = "OK" if not state["missing_uv"] else "누락"
            udim_badge = "UDIM" if state["use_udim"] else "Single"
            r_uv = box_uv.row(align=True)
            r_uv.alert = bool(state["missing_uv"])
            r_uv.label(
                text=f"UV {uv_badge}  |  {udim_badge}  |  추천: {state['recommended_layout']}",
                icon="UV_DATA" if not state["missing_uv"] else "ERROR",
            )
            if state["parts_blocked_reason"]:
                box_uv.label(text=state["parts_blocked_reason"], icon="INFO")
            for slot in items[0]["material_slots"][:4]:
                ch_cnt = len(slot["channels"])
                box_uv.label(
                    text=f"• {slot['name']}  ({ch_cnt} PBR 맵)" if ch_cnt else f"• {slot['name']}  (기본 머티리얼)",
                    icon="SHADING_RENDERED" if slot["has_pbr"] else "MATERIAL",
                )
        else:
            box_uv.label(text="선택 오브젝트의 재질·UV 구성이 표시됩니다.", icon="INFO")

        box_bk = col_b.box()
        op_maps = state["open_painter_baked_maps"]
        ex = state["exchange"]
        pbr_ch = ex["pbr_channels"]
        box_bk.label(
            text=f"베이크 & PBR 출력  (Bake {len(op_maps)} · PBR {len(pbr_ch)})",
            icon="RENDER_STILL",
        )
        _draw_pbr_map_matrix(box_bk, pbr_ch)
        if state["high_poly_companions"]:
            box_bk.label(text=f"하이폴리 페어: {', '.join(state['high_poly_companions'])}", icon="LINKED")
        if op_maps:
            box_bk.label(text="Bake 완료: " + ", ".join(sorted(op_maps.keys())[:5]), icon="CHECKMARK")
        elif state["bake_issues"]:
            warn_b = box_bk.row(align=True)
            warn_b.alert = True
            warn_b.label(text=state["bake_issues"][0], icon="ERROR")
        if ex["fbx"]["exists"]:
            box_bk.label(text=f"최근 FBX: {os.path.basename(ex['fbx']['path'])} ({ex['fbx']['size_kb']} KB)", icon="FILE_3D")

        box_ch = col_b.box()
        box_ch.label(text=f"3D 채널 미리보기  (현재: {state['view_channel']})", icon="HIDE_OFF")
        _draw_channel_preview_grid(box_ch, state["view_channel"], state["has_sp_mode"])

        # ---- Column C: 1-Click Round-Trip Command Deck ----
        col_c = cols_mid_right.column(align=False)
        box_act = col_c.box()
        box_act.label(text="원클릭 왕복 커맨드 덱", icon="PLAY")

        act_send = box_act.column(align=True)
        act_send.enabled = bool(sel_count)
        r_send = act_send.row(align=True)
        r_send.scale_y = 1.5
        r_send.alert = has_issues and bool(sel_count)
        send_lbl = "Send to Painter  (원점 0,0,0)" if origin_on else "Send to Painter  (월드 좌표)"
        r_send.operator(EXPORT_OT_substance_painter.bl_idname, text=send_lbl, icon="EXPORT", depress=bool(sel_count) and not has_issues)
        sub_send = act_send.row()
        sub_send.scale_y = 0.85
        sub_send.enabled = False
        sub_send.label(text="임시 복사본만 로컬 정렬 · 씬 배치/인스턴스 보존")

        box_act.separator(factor=0.35)

        act_ret = box_act.column(align=True)
        act_ret.enabled = bool(sel_count)
        r_rep = act_ret.row(align=True)
        r_rep.scale_y = 1.38
        r_rep.operator(
            IMPORT_OT_substance_painter_replace_instances.bl_idname,
            text=f"Replace Placed  (메시+재질 ×{total_inst})" if total_inst > 1 else "Replace Placed  (메시+재질 교체)",
            icon="FILE_REFRESH",
        )
        r_pull = act_ret.row(align=True)
        r_pull.scale_y = 1.2
        r_pull.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull Textures Only  (메시 유지)", icon="IMPORT")

        r_imp = box_act.row(align=True)
        r_imp.scale_y = 1.15
        r_imp.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import .spp / Manifest / PBR", icon="FILE_IMAGE")

        box_act.separator(factor=0.35)

        act_ue = box_act.column(align=True)
        act_ue.enabled = bool(sel_count)
        r_ue = act_ue.row(align=True)
        r_ue.scale_y = 1.3
        r_ue.operator(EXPORT_OT_atlas_unreal_glb.bl_idname, text="Send to Unreal 5.8  (.glb)", icon="EXPORT")
        sub_ue = act_ue.row()
        sub_ue.scale_y = 0.85
        sub_ue.enabled = False
        sub_ue.label(text="glTF Occlusion + DirectX → OpenGL 자동 변환")

        box_app = col_c.box()
        box_app.label(text="빠른 페인트 & 데스크톱 앱", icon="DESKTOP")
        r_p = box_app.row(align=True)
        r_p.scale_y = 1.15
        r_p.operator(PAINT_OT_open_painter_layers_window.bl_idname, text="Layers (Alt+L)", icon="RENDERLAYERS")
        r_p.operator(PAINT_OT_fill_selected_faces_mask.bl_idname, text="Fill (Alt+BS)", icon="BRUSH_DATA")
        r_app = box_app.row(align=True)
        r_app.scale_y = 1.25
        r_app.operator(WM_OT_open_ue_asset_atlas_app.bl_idname, text="UE Asset Atlas 대시보드 열기", icon="WINDOW")


def _affected_instance_count(selected_targets: list) -> tuple[list, int]:
    """Return (expanded_mesh_objects, total_affected_count including collection instance empties)."""
    if not selected_targets:
        return [], 0
    expanded = _expand_targets_with_instances(selected_targets)
    col_empties = _expand_collection_instance_empties(selected_targets)
    seen_names = {o.name for o in expanded}
    extra = sum(1 for ce in col_empties if ce.name not in seen_names)
    return expanded, len(expanded) + extra


def _draw_view3d_atlas_header(self, context):
    layout = self.layout
    selected = _selected_targets_raw(context)
    _expanded, total_inst = _affected_instance_count(selected)
    row = layout.row(align=True)
    row.operator(WM_OT_atlas_pipeline_studio.bl_idname, text="Atlas Studio", icon="SHADERFX")
    if selected:
        row.operator(EXPORT_OT_substance_painter.bl_idname, text="Send → SP", icon="EXPORT")
        row.operator(
            IMPORT_OT_substance_painter_replace_instances.bl_idname,
            text=f"Replace ×{total_inst}" if total_inst > 1 else "Replace",
            icon="FILE_REFRESH",
        )


def _append_quad_tris(verts: list, indices: list, x: float, y: float, w: float, h: float):
    base = len(verts)
    verts.extend(((x, y), (x + w, y), (x + w, y + h), (x, y + h)))
    indices.extend(((base, base + 1, base + 2), (base, base + 2, base + 3)))


def _draw_quads(shader, rects: list[tuple[float, float, float, float]], color: tuple[float, float, float, float]):
    from gpu_extras.batch import batch_for_shader

    if not rects:
        return
    verts: list[tuple[float, float]] = []
    indices: list[tuple[int, int, int]] = []
    for x, y, w, h in rects:
        _append_quad_tris(verts, indices, x, y, w, h)
    batch = batch_for_shader(shader, "TRIS", {"pos": verts}, indices=indices)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_atlas_viewport_hud():
    """Draw a sleek, layered Studio Glass Pipeline HUD at bottom-center of the 3D Viewport."""
    try:
        ctx = bpy.context
        if ctx is None or getattr(bpy.app, "background", False):
            return
        prefs = _bridge_settings(ctx)
        if prefs is not None and not getattr(prefs, "show_viewport_hud", True):
            return
        area = getattr(ctx, "area", None)
        region = getattr(ctx, "region", None)
        if area is None or area.type != "VIEW_3D" or region is None or region.width < 560 or region.height < 260:
            return
        selected = _selected_targets_raw(ctx)
        if not selected:
            return

        import blf
        import gpu

        expanded, total_inst = _affected_instance_count(selected)
        meshes = [o for o in expanded if o.type == "MESH"]
        active = ctx.active_object if ctx.active_object in selected else selected[0]
        origin_on = prefs.export_at_origin if prefs else True
        replace_on = prefs.replace_selected_on_import if prefs else True
        painter_ok = _painter_live_link_cached()
        mats = _material_names(meshes[:8])
        missing_uv = any(not o.data.uv_layers for o in meshes) if meshes else False

        ui_scale = getattr(ctx.preferences.system, "ui_scale", 1.0) or 1.0
        font_id = 0
        pad_x = 14.0 * ui_scale
        pill_pad = 8.0 * ui_scale

        # Telemetry tokens
        badge_txt = "ATLAS"
        target_txt = f"{active.name} (×{total_inst})" if total_inst > 1 else active.name
        origin_txt = "Origin (0,0,0)" if origin_on else "World"
        painter_txt = "Painter :29876 LIVE" if painter_ok else "Painter :29876 WAIT"
        uv_txt = "NO UV" if missing_uv else "UV OK"
        mat_txt = f"{len(mats)} Mat"
        hint_txt = "Ctrl+Alt+Shift+R  Studio"

        # Compute step states without heavy disk scans on every draw tick
        step_items = (
            ("1 Mesh", "warn" if missing_uv else "ready"),
            ("2 Origin", "ready" if origin_on else "idle"),
            ("3 Painter", "ready" if painter_ok else "idle"),
            ("4 Replace", "ready" if replace_on else "idle"),
            ("5 UE GLB", "ready" if mats and not missing_uv else "idle"),
        )

        blf.size(font_id, int(10 * ui_scale))
        badge_w = blf.dimensions(font_id, badge_txt)[0] + 12.0 * ui_scale
        blf.size(font_id, int(11 * ui_scale))
        top_w = (
            badge_w
            + 10.0 * ui_scale
            + blf.dimensions(font_id, target_txt)[0]
            + 18.0 * ui_scale
            + blf.dimensions(font_id, origin_txt)[0]
            + 18.0 * ui_scale
            + blf.dimensions(font_id, painter_txt)[0]
            + 18.0 * ui_scale
            + blf.dimensions(font_id, uv_txt)[0]
            + 18.0 * ui_scale
            + blf.dimensions(font_id, mat_txt)[0]
        )

        blf.size(font_id, int(10 * ui_scale))
        step_widths = [blf.dimensions(font_id, lbl)[0] + 22.0 * ui_scale for lbl, _st in step_items]
        hint_w = blf.dimensions(font_id, hint_txt)[0] + 12.0 * ui_scale
        bot_w = sum(step_widths) + 6.0 * ui_scale * (len(step_items) - 1) + 18.0 * ui_scale + hint_w

        box_w = min(region.width - 40.0, max(top_w, bot_w) + pad_x * 2.0 + 6.0 * ui_scale)
        box_h = 54.0 * ui_scale
        x0 = max(16.0, (region.width - box_w) * 0.5)
        y0 = 16.0 * ui_scale

        # Colors (Dune Studio Glass)
        c_bg = (0.075, 0.068, 0.062, 0.88)
        c_border = (0.83, 0.53, 0.31, 0.42)
        c_divider = (1.0, 1.0, 1.0, 0.08)
        c_copper = (0.83, 0.53, 0.31, 0.96)
        c_green = (0.24, 0.78, 0.48, 0.95)
        c_coral = (0.92, 0.36, 0.28, 0.95)
        c_muted = (0.48, 0.46, 0.44, 0.75)
        c_pill_bg = (0.14, 0.13, 0.12, 0.85)
        c_pill_ready = (0.16, 0.24, 0.19, 0.88)
        c_pill_warn = (0.28, 0.14, 0.12, 0.90)

        accent_color = c_coral if missing_uv else (c_green if painter_ok else c_copper)
        bw = max(1.0, 1.0 * ui_scale)

        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        shader.bind()

        # Backdrop + 1px border + horizontal divider + left accent
        _draw_quads(shader, [(x0, y0, box_w, box_h)], c_bg)
        _draw_quads(
            shader,
            [
                (x0, y0 + box_h - bw, box_w, bw),
                (x0, y0, box_w, bw),
                (x0 + box_w - bw, y0, bw, box_h),
            ],
            c_border,
        )
        _draw_quads(shader, [(x0 + 4.0 * ui_scale, y0 + 27.0 * ui_scale, box_w - 8.0 * ui_scale, bw)], c_divider)
        _draw_quads(shader, [(x0, y0, 4.0 * ui_scale, box_h)], accent_color)

        # Top brand pill [ATLAS]
        bx = x0 + pad_x
        by_top = y0 + 33.0 * ui_scale
        _draw_quads(shader, [(bx, by_top - 2.0 * ui_scale, badge_w, 16.0 * ui_scale)], c_copper)

        # Bottom 5 step pills
        sx = x0 + pad_x
        sy = y0 + 6.0 * ui_scale
        sh = 17.0 * ui_scale
        dot_sz = 5.0 * ui_scale
        pill_positions = []
        for (lbl, st), sw in zip(step_items, step_widths):
            bg_c = c_pill_warn if st == "warn" else (c_pill_ready if st == "ready" else c_pill_bg)
            dot_c = c_coral if st == "warn" else (c_green if st == "ready" else c_muted)
            _draw_quads(shader, [(sx, sy, sw, sh)], bg_c)
            _draw_quads(shader, [(sx + 6.0 * ui_scale, sy + (sh - dot_sz) * 0.5, dot_sz, dot_sz)], dot_c)
            pill_positions.append((sx, lbl, st))
            sx += sw + 6.0 * ui_scale

        # Top telemetry status dots
        blf.size(font_id, int(11 * ui_scale))
        tx = bx + badge_w + 10.0 * ui_scale
        tx_target = tx
        tx += blf.dimensions(font_id, target_txt)[0] + 14.0 * ui_scale

        top_tokens = (
            (origin_txt, c_green if origin_on else c_muted),
            (painter_txt, c_green if painter_ok else c_muted),
            (uv_txt, c_coral if missing_uv else c_green),
            (mat_txt, c_copper if mats else c_muted),
        )
        token_positions = []
        for t_lbl, t_col in top_tokens:
            if tx + 14.0 * ui_scale + blf.dimensions(font_id, t_lbl)[0] > x0 + box_w - pad_x:
                break
            _draw_quads(shader, [(tx, by_top + 3.0 * ui_scale, dot_sz, dot_sz)], t_col)
            token_positions.append((tx + dot_sz + 5.0 * ui_scale, t_lbl, t_col))
            tx += dot_sz + 5.0 * ui_scale + blf.dimensions(font_id, t_lbl)[0] + 12.0 * ui_scale

        gpu.state.blend_set("NONE")

        # Draw Text
        blf.size(font_id, int(10 * ui_scale))
        blf.color(font_id, 0.08, 0.07, 0.06, 1.0)
        blf.position(font_id, bx + 6.0 * ui_scale, by_top + 2.0 * ui_scale, 0)
        blf.draw(font_id, badge_txt)

        blf.size(font_id, int(11 * ui_scale))
        blf.color(font_id, 0.96, 0.94, 0.90, 1.0)
        blf.position(font_id, tx_target, by_top + 1.5 * ui_scale, 0)
        blf.draw(font_id, target_txt)

        for px, t_lbl, t_col in token_positions:
            if t_col == c_coral:
                blf.color(font_id, 0.98, 0.58, 0.52, 1.0)
            elif t_col == c_green:
                blf.color(font_id, 0.85, 0.95, 0.88, 1.0)
            else:
                blf.color(font_id, 0.72, 0.68, 0.64, 0.95)
            blf.position(font_id, px, by_top + 1.5 * ui_scale, 0)
            blf.draw(font_id, t_lbl)

        blf.size(font_id, int(10 * ui_scale))
        for px, lbl, st in pill_positions:
            blf.color(font_id, 0.95, 0.93, 0.89, 1.0) if st != "idle" else blf.color(font_id, 0.70, 0.67, 0.63, 0.92)
            blf.position(font_id, px + 14.0 * ui_scale, sy + 4.5 * ui_scale, 0)
            blf.draw(font_id, lbl)

        hint_x = x0 + box_w - pad_x - blf.dimensions(font_id, hint_txt)[0]
        if hint_x > sx + 8.0 * ui_scale:
            blf.color(font_id, 0.83, 0.58, 0.36, 0.95)
            blf.position(font_id, hint_x, sy + 4.5 * ui_scale, 0)
            blf.draw(font_id, hint_txt)
    except Exception:
        pass


class VIEW3D_PT_substance_painter_bridge(bpy.types.Panel):
    bl_label = "Atlas Painter Bridge"
    bl_idname = "VIEW3D_PT_substance_painter_bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        selected_targets = _selected_targets_raw(context)
        source_meshes = _selected_source_meshes(context)
        expanded, total_inst = _affected_instance_count(selected_targets)
        prefs = _bridge_settings(context)
        painter_ok = _painter_live_link_cached()
        origin_on = prefs.export_at_origin if prefs else True
        missing_uv = [o.name for o in source_meshes if not o.data.uv_layers] if source_meshes else []
        mats = _material_names(source_meshes) if source_meshes else []

        # 1. Live Telemetry Pill Strip
        status_box = layout.box()
        top_pills = status_box.split(factor=0.56, align=True)
        op_live = top_pills.operator(
            OBJECT_OT_atlas_toggle_pref.bl_idname,
            text="Painter LIVE" if painter_ok else "Painter 대기",
            icon="CHECKMARK" if painter_ok else "RADIOBUT_OFF",
            depress=painter_ok,
        )
        op_live.key = "use_live_link"
        r_br = top_pills.row(align=True)
        r_br.enabled = False
        r_br.label(text=f":{BLENDER_RECEIVER_PORT} ON", icon="LINKED")

        if selected_targets:
            active = context.active_object if context.active_object in selected_targets else selected_targets[0]
            tgt_row = status_box.row(align=True)
            tgt_row.alert = bool(missing_uv)
            tgt_row.label(
                text=f"{active.name} (×{total_inst})" if total_inst > 1 else active.name,
                icon="ERROR" if missing_uv else ("LINKED" if total_inst > 1 else "OBJECT_DATA"),
            )
            info_r = tgt_row.row(align=True)
            info_r.alignment = "RIGHT"
            info_r.label(text=f"{len(mats)}M · {'NO UV' if missing_uv else 'UV OK'}")
        else:
            status_box.label(text="메시 또는 컬렉션 인스턴스 선택", icon="INFO")

        # 2. Hero Studio & Desktop App Split
        hero_split = layout.split(factor=0.66, align=True)
        hero_split.scale_y = 1.38
        hero_split.operator(WM_OT_atlas_pipeline_studio.bl_idname, text="Atlas Studio", icon="SHADERFX", depress=True)
        hero_split.operator(WM_OT_open_ue_asset_atlas_app.bl_idname, text="App", icon="WINDOW")

        # 3. 1-Click Round-Trip Command Deck
        deck = layout.box()
        deck_main = deck.column(align=True)
        deck_main.enabled = bool(selected_targets)

        r_send = deck_main.row(align=True)
        r_send.scale_y = 1.42
        r_send.alert = bool(missing_uv)
        r_send.operator(
            EXPORT_OT_substance_painter.bl_idname,
            text="Send → Painter (0,0,0)" if origin_on else "Send → Painter (World)",
            icon="EXPORT",
            depress=bool(selected_targets) and not missing_uv,
        )

        ret_split = deck_main.split(factor=0.58, align=True)
        ret_split.scale_y = 1.28
        ret_split.operator(
            IMPORT_OT_substance_painter_replace_instances.bl_idname,
            text=f"Replace ×{total_inst}" if total_inst > 1 else "Replace",
            icon="FILE_REFRESH",
        )
        ret_split.operator(IMPORT_OT_substance_painter_live_pull.bl_idname, text="Pull Tex", icon="IMPORT")

        if total_inst > len(selected_targets):
            sec_split = deck.split(factor=0.72, align=True)
            sec_split.scale_y = 1.1
            sec_split.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import .spp/PBR", icon="FILE_IMAGE")
            sec_split.operator(OBJECT_OT_select_linked_instances.bl_idname, text=f"×{total_inst}", icon="LINKED")
        else:
            sec_row = deck.row(align=True)
            sec_row.scale_y = 1.1
            sec_row.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import .spp / PBR", icon="FILE_IMAGE")

        # 4. Quick Mode Toggle Pills (always visible)
        if prefs is not None:
            _draw_roundtrip_toggles(layout, prefs, compact=True)

        # 5. Unreal & Quick Paint Strip
        ue_box = layout.box()
        ue_col = ue_box.column(align=True)
        ue_col.enabled = bool(selected_targets)
        r_ue = ue_col.row(align=True)
        r_ue.scale_y = 1.24
        r_ue.operator(EXPORT_OT_atlas_unreal_glb.bl_idname, text="Send to Unreal 5.8 (.glb)", icon="EXPORT")
        r_paint = ue_box.row(align=True)
        r_paint.scale_y = 1.12
        r_paint.operator(PAINT_OT_open_painter_layers_window.bl_idname, text="Layers (Alt+L)", icon="RENDERLAYERS")
        r_paint.operator(PAINT_OT_fill_selected_faces_mask.bl_idname, text="Fill (Alt+BS)", icon="BRUSH_DATA")


class VIEW3D_PT_substance_painter_preview(bpy.types.Panel):
    bl_label = "3D Channel & PBR Maps"
    bl_idname = "VIEW3D_PT_substance_painter_preview"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_substance_painter_bridge"

    def draw(self, context):
        layout = self.layout
        scene = getattr(context, "scene", None)
        has_sp_mode = bool(scene is not None and hasattr(scene, "substance_view_mode"))
        view_channel = str(getattr(scene, "substance_view_mode", "MATERIAL")) if has_sp_mode else "MATERIAL"
        _draw_channel_preview_grid(layout, view_channel, has_sp_mode)

        selected = _selected_source_meshes(context)
        active = context.active_object if context.active_object in selected else (selected[0] if selected else None)
        ex = _inspect_exchange_artifacts(_bridge_dir(), active.name if active else "")
        pbr_ch = ex["pbr_channels"]
        box = layout.box()
        box.label(text=f"교환 폴더 PBR 맵 ({len(pbr_ch)}개)", icon="IMAGE_DATA")
        _draw_pbr_map_matrix(box, pbr_ch, compact=True)


class VIEW3D_PT_substance_painter_settings(bpy.types.Panel):
    bl_label = "Bridge Paths & Live Link"
    bl_idname = "VIEW3D_PT_substance_painter_settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_substance_painter_bridge"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        prefs = _bridge_settings(context)
        if prefs is None:
            layout.label(text="애드온 설정을 사용할 수 없습니다.", icon="INFO")
            return
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(prefs, "export_dir", text="교환 폴더")
        layout.prop(prefs, "use_live_link", text="Live Link")
        if prefs.use_live_link:
            layout.prop(prefs, "live_link_mode", text="모드")
        layout.prop(prefs, "painter_exe", text="Painter 경로")


class VIEW3D_PT_substance_painter_help(bpy.types.Panel):
    bl_label = "Shortcuts & Roles"
    bl_idname = "VIEW3D_PT_substance_painter_help"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_substance_painter_bridge"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        shortcuts = (
            ("Ctrl+Alt+Shift+R", "Wide Studio"),
            ("Ctrl+Alt+Shift+E", "Send (Origin)"),
            ("Ctrl+Alt+Shift+I", "Pull Textures"),
            ("Alt+L / Alt+BS", "Layers / Face Fill"),
        )
        box = layout.box()
        for keys, desc in shortcuts:
            s = box.split(factor=0.52, align=True)
            s.label(text=keys)
            s.label(text=desc)
        box2 = layout.box()
        box2.label(text="Replace = 메시+재질 제자리 교체", icon="FILE_REFRESH")
        box2.label(text="Pull Tex = 메시 유지, 텍스처만 갱신", icon="IMPORT")
        box2.label(text=".spp / PNG 뷰포트 드래그 지원", icon="FILE_IMAGE")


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
    AtlasBridgeRuntimeSettings,
    EXPORT_OT_substance_painter,
    EXPORT_OT_atlas_unreal_glb,
    IMPORT_OT_substance_painter_textures,
    IMPORT_OT_substance_painter_live_pull,
    IMPORT_OT_substance_painter_replace_instances,
    OBJECT_OT_select_linked_instances,
    OBJECT_OT_atlas_toggle_pref,
    PAINT_OT_atlas_set_channel_preview,
    WM_OT_open_ue_asset_atlas_app,
    WM_OT_atlas_pipeline_studio,
    PAINT_OT_fill_selected_faces_mask,
    PAINT_OT_open_painter_layers_window,
    FILEHANDLER_FH_substance_painter,
    VIEW3D_PT_substance_painter_bridge,
    VIEW3D_PT_substance_painter_preview,
    VIEW3D_PT_substance_painter_settings,
    VIEW3D_PT_substance_painter_help,
)


def register():
    global _receiver_server, _receiver_thread, _gpu_hud_handle

    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.atlas_bridge_settings = bpy.props.PointerProperty(type=AtlasBridgeRuntimeSettings)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.VIEW3D_MT_object_context_menu.append(menu_func_context)
    bpy.types.VIEW3D_HT_header.append(_draw_view3d_atlas_header)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi_r = km.keymap_items.new(
            WM_OT_atlas_pipeline_studio.bl_idname,
            type="R",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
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
        addon_keymaps.extend([(km, kmi_r), (km, kmi_e), (km, kmi_i), (km, kmi_fill), (km, kmi_layers)])

    if not bpy.app.background:
        if _gpu_hud_handle is None:
            try:
                _gpu_hud_handle = bpy.types.SpaceView3D.draw_handler_add(
                    _draw_atlas_viewport_hud, (), "WINDOW", "POST_PIXEL"
                )
            except Exception:
                _gpu_hud_handle = None
        try:
            _receiver_server = _ReusableTCPServer(("127.0.0.1", BLENDER_RECEIVER_PORT), _BlenderReceiverHandler)
            _receiver_thread = threading.Thread(target=_receiver_server.serve_forever, daemon=True)
            _receiver_thread.start()
            bpy.app.timers.register(_poll_painter_push, persistent=True)
        except OSError:
            pass


def unregister():
    global _receiver_server, _receiver_thread, _gpu_hud_handle

    if _gpu_hud_handle is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_gpu_hud_handle, "WINDOW")
        except Exception:
            pass
        _gpu_hud_handle = None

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

    try:
        bpy.types.VIEW3D_HT_header.remove(_draw_view3d_atlas_header)
    except Exception:
        pass
    bpy.types.VIEW3D_MT_object_context_menu.remove(menu_func_context)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    if hasattr(bpy.types.WindowManager, "atlas_bridge_settings"):
        del bpy.types.WindowManager.atlas_bridge_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

bl_info = {
    "name": "Substance 3D Painter Bridge (Export & Import)",
    "author": "Open Source Bridge",
    "version": (1, 3, 0),
    "blender": (4, 1, 0),
    "location": "File > Export / Import, N-Panel (Seam & Painter), Drag-and-Drop",
    "description": "Two-way bridge with Substance 3D Painter: hotkeys, drag-and-drop PBR, and live object import",
    "category": "Import-Export",
}

import contextlib
import json
import os
import queue
import re
import socket
import socketserver
import subprocess
import threading
import time
import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty
from bpy.types import AddonPreferences, FileHandler, Operator, OperatorFileListElement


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


def _mat_set_key(mat) -> str:
    """Texture Set a material stands for (an imported duplicate keeps its set name)."""
    return _set_key(mat.get("sp_set_name") or mat.name)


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


def _evaluated_copy(context, obj, apply_transforms: bool):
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
        matrix = placement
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
def _export_copies(context, objects: list, apply_transforms: bool, combined_set: str = ""):
    """Yield temporary objects to export; the originals are only renamed and then restored.

    With ``combined_set`` every material becomes its own mesh (named after it) inside one
    Texture Set, which is what Painter's geometry mask can select.
    """
    renamed = []  # (datablock, original name)
    created = []
    meshes = []
    material = None

    def park(datablock):
        renamed.append((datablock, datablock.name))
        datablock.name = datablock.name[:55] + "~src"

    try:
        if combined_set:
            clash = bpy.data.materials.get(combined_set)
            if clash is not None:
                park(clash)
            material = bpy.data.materials.new(combined_set)
        sources = [(obj, obj.name, _evaluated_copy(context, obj, apply_transforms)) for obj in objects]
        for obj, name, (mesh, matrix) in sources:
            meshes.append(mesh)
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
        if mat is not None and _mat_set_key(mat) == _set_key(ts_name):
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


def _apply_roundtrip_manifest_to_object(obj, manifest_path: str, expand: bool = True) -> tuple[list[str], int]:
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
    slot_keys = {_mat_set_key(m) for m in obj.data.materials if m is not None}
    texture_sets = manifest.get("texture_sets", ())
    if expand:
        texture_sets = _expand_combined_sets(manifest_path, texture_sets)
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
            entries = _expand_combined_sets(manifest_path, json.load(f).get("texture_sets", ()))
        set_keys = {_set_key(e.get("name", "")) for e in entries}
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


# ---- Drag & drop a .spp: bring in its mesh with the Painter textures connected ----

SPP_DROP_TIMEOUT = 300.0
MESH_IMPORT_EXTS = (".fbx", ".glb", ".gltf", ".obj")
_spp_jobs: list[dict] = []


def _same_path(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _read_manifest(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _spp_side_dirs(spp_path: str) -> list[str]:
    folder = os.path.dirname(spp_path)
    stem = os.path.splitext(os.path.basename(spp_path))[0]
    return [folder, os.path.join(folder, "textures"), os.path.join(folder, "export"),
            os.path.join(folder, f"{stem}_textures")]


def _find_fresh_manifest(spp_path: str, bridge_dir: str) -> str:
    """Newest Painter export of this .spp that is not older than the .spp itself."""
    exchange = os.path.join(bridge_dir, "textures_from_painter")
    folders = [(d, False) for d in _spp_side_dirs(spp_path)]
    if os.path.isdir(exchange):
        folders += [(entry.path, True) for entry in os.scandir(exchange) if entry.is_dir()]

    saved_at = os.path.getmtime(spp_path)
    best, best_time = "", 0.0
    for folder, shared in folders:
        candidate = os.path.join(folder, "sp_roundtrip_manifest.json")
        if not os.path.isfile(candidate):
            continue
        data = _read_manifest(candidate)
        source = data.get("spp_path", "") or ""
        if shared:
            if not _same_path(source, spp_path):
                continue
        elif source and os.path.basename(source).lower() != os.path.basename(spp_path).lower():
            continue
        maps = [p for ts in data.get("texture_sets", ()) for p in (ts.get("channels") or {}).values()]
        if not maps or not all(os.path.isfile(p) for p in maps):
            continue
        written = os.path.getmtime(candidate)
        if written >= saved_at - 5.0 and written > best_time:
            best, best_time = candidate, written
    return best


def _import_mesh_file(path: str) -> list:
    before = set(bpy.data.objects.keys())
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    return [o for o in bpy.data.objects if o.name not in before and o.type == "MESH"]


def _import_set_mesh(path: str, set_names: dict[str, str]) -> list:
    """Import a mesh and record which Texture Set each of its materials is.

    Blender renames an incoming "Material.001" to "Material.002" when the name is taken, so
    same-named materials already in the file step aside during the import.
    """
    aside = [
        (mat, mat.name) for mat in list(bpy.data.materials)
        if mat.library is None and _set_key(mat.name) in set_names
    ]
    for index, (mat, _name) in enumerate(aside):
        mat.name = f"~atlas_aside_{index}"
    try:
        new_objs = _import_mesh_file(path)
        incoming = {m for o in new_objs for m in o.data.materials if m is not None}
        for mat in incoming:
            if _set_key(mat.name) in set_names:
                mat["sp_set_name"] = set_names[_set_key(mat.name)]
    finally:
        taken = []
        for index, (mat, name) in enumerate(aside):
            other = bpy.data.materials.get(name)
            if other is not None:  # Give the name back to its owner; the import takes a suffix.
                other.name = f"~atlas_incoming_{index}"
                taken.append((other, name))
            mat.name = name
        for mat, name in taken:
            mat.name = name
    return new_objs


def _summon_spp_mesh(spp_path: str, manifest_path: str, selected: list[str]) -> tuple[bool, str]:
    """Put the textured mesh of this .spp in the scene, updating it when it is already there."""
    data = _read_manifest(manifest_path)
    entries = _expand_combined_sets(manifest_path, data.get("texture_sets", ()))
    set_names = {_set_key(e["name"]): e["name"] for e in data.get("texture_sets", ()) if e.get("name")}
    wanted = {_set_key(e.get("name", "")) for e in entries}
    source_mesh = data.get("mesh_path", "") or ""
    mesh_paths = [
        p for p in (source_mesh, data.get("exported_mesh_path", "") or "")
        if os.path.isfile(p) and os.path.splitext(p)[1].lower() in MESH_IMPORT_EXTS
    ]
    scene = bpy.context.scene

    def keys_of(obj):
        return {_mat_set_key(m) for m in obj.data.materials if m is not None}

    targets = [
        o for o in scene.objects
        if o.type == "MESH" and _same_path(o.get("sp_project_path", ""), spp_path)
    ]
    if not targets and wanted:
        # The mesh the project was made from, selected while the .spp was dropped.
        source_stem = os.path.splitext(os.path.basename(source_mesh))[0].lower()
        targets = [
            o for o in (scene.objects.get(name) for name in selected)
            if o is not None and o.type == "MESH" and wanted <= keys_of(o)
            and (not mesh_paths or _sanitize_filename(o.name).lower() == source_stem)
        ]
    if targets:
        for obj in targets:
            _apply_roundtrip_manifest_to_object(obj, manifest_path)
            obj["sp_project_path"] = spp_path
        return True, f"Painter 텍스처 업데이트: {', '.join(o.name for o in targets)}"

    if not mesh_paths:
        return False, "이 .spp의 메시 파일을 찾지 못했습니다 (원본 FBX 없음, Painter 메시 내보내기 없음)."

    new_objs, errors = [], []
    for index, mesh_path in enumerate(mesh_paths):
        try:
            new_objs = _import_set_mesh(mesh_path, set_names)
        except RuntimeError as exc:
            errors.append(str(exc).strip())
            continue
        if any(keys_of(o) & set(set_names) for o in new_objs) or index == len(mesh_paths) - 1:
            break
        for obj in new_objs:
            bpy.data.objects.remove(obj, do_unlink=True)
        new_objs = []
    if not new_objs:
        return False, f"메시를 불러오지 못했습니다. {' / '.join(errors)}".strip()

    matching = [o for o in new_objs if keys_of(o) & set(set_names)]
    total = 0
    for obj in matching or new_objs:
        total += _apply_roundtrip_manifest_to_object(obj, manifest_path, expand=False)[1]
    for obj in new_objs:
        obj["sp_project_path"] = spp_path

    view_layer = bpy.context.view_layer
    for obj in view_layer.objects:
        obj.select_set(False)
    for obj in new_objs:
        obj.select_set(True)
    view_layer.objects.active = new_objs[0]
    return True, f"{', '.join(o.name for o in new_objs)} 불러옴 (텍스처 {total}장 연결)"


def _spp_fallback(job: dict, reason: str) -> tuple[bool, str]:
    """No Painter export available: use a mesh and textures saved next to the .spp by hand."""
    spp_path = job["spp"]
    folder = os.path.dirname(spp_path)
    stem = os.path.splitext(os.path.basename(spp_path))[0]
    maps = _find_pbr_maps(_spp_side_dirs(spp_path), stem)
    if not maps:
        return False, reason
    targets = []
    for ext in MESH_IMPORT_EXTS:
        mesh_path = os.path.join(folder, stem + ext)
        if os.path.isfile(mesh_path):
            targets = _import_mesh_file(mesh_path)
            break
    if not targets:
        targets = [
            o for o in (bpy.context.scene.objects.get(name) for name in job["selected"])
            if o is not None and o.type == "MESH"
        ][:1]
    if not targets:
        return False, reason
    for obj in targets:
        _apply_pbr_to_object(obj, maps, is_udim=_detect_udim([obj]))
        _sync_to_open_painter(obj, obj.active_material, maps, {}, obj.active_material.name, spp_path=spp_path)
    return True, f"{', '.join(o.name for o in targets)}: .spp 옆의 텍스처 {len(maps)}장을 연결"


def _live_link_reachable() -> bool:
    try:
        with socket.create_connection((PAINTER_LIVE_LINK_HOST, PAINTER_LIVE_LINK_PORT), timeout=0.8):
            return True
    except OSError:
        return False


def _painter_is_running() -> bool:
    if os.name != "nt":
        return False
    try:
        listed = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False
    return any(f'"{name.lower()}"'.encode("ascii") in listed for name in PAINTER_EXE_NAMES)


def _new_spp_job(spp_path: str, bridge_dir: str, painter_exe: str, selected: list[str]) -> dict:
    stem = os.path.splitext(os.path.basename(spp_path))[0]
    return {
        "spp": spp_path, "bridge": bridge_dir, "painter_exe": painter_exe, "selected": selected,
        "out_dir": os.path.join(bridge_dir, "textures_from_painter", f"{_sanitize_filename(stem)}__spp"),
        "deadline": time.monotonic() + SPP_DROP_TIMEOUT, "next_try": 0.0,
        "thread": None, "reply": None, "launched": False, "errors": 0,
        "last_error": "Painter가 응답하지 않습니다.", "status": "Painter에서 내보내는 중",
    }


def _spp_step(job: dict) -> tuple[bool, str] | None:
    """Advance one drop without blocking the UI. None while still waiting for Painter."""
    spp_path = job["spp"]
    thread = job["thread"]
    now = time.monotonic()

    if thread is None:
        manifest = _find_fresh_manifest(spp_path, job["bridge"])
        if manifest:
            return _summon_spp_mesh(spp_path, manifest, job["selected"])
        if now > job["deadline"]:
            return _spp_fallback(job, job["last_error"])
        if now < job["next_try"]:
            return None
        if not _live_link_reachable():
            if job["launched"]:
                job["next_try"] = now + 2.0
                return None
            if _painter_is_running():
                return _spp_fallback(job, "Painter는 켜져 있지만 blender_live_link 플러그인이 응답하지 않습니다. "
                                          "Painter의 Python 메뉴에서 켠 뒤 다시 드롭하세요.")
            if not os.path.isfile(job["painter_exe"]):
                return _spp_fallback(job, "Substance Painter를 찾지 못했습니다 (애드온 설정에서 지정).")
            try:
                subprocess.Popen([job["painter_exe"], spp_path])
            except OSError as exc:
                return _spp_fallback(job, f"Painter를 실행하지 못했습니다: {exc}")
            job["launched"] = True
            job["status"] = "Painter를 켜는 중"
            job["next_try"] = now + 8.0
            return None
        os.makedirs(job["out_dir"], exist_ok=True)
        request = {"action": "export_to_blender", "spp_path": spp_path,
                   "export_dir": job["out_dir"], "include_mesh": True}

        def ask(box=job, payload=request):
            box["reply"] = _send_live_link_request(payload, timeout=120.0)

        job["thread"] = threading.Thread(target=ask, daemon=True)
        job["thread"].start()
        job["status"] = "Painter에서 내보내는 중"
        return None

    if thread.is_alive():
        return None
    job["thread"] = None
    ok, data = job["reply"] or (False, {})
    other = "Painter에 다른 프로젝트가 열려 있습니다. 저장하고 닫은 뒤 .spp를 다시 드롭하세요."
    if ok:
        manifest = data.get("manifest_path") or ""
        if os.path.isfile(manifest) and _same_path(_read_manifest(manifest).get("spp_path", ""), spp_path):
            return _summon_spp_mesh(spp_path, manifest, job["selected"])
        # A plug-in from before this check exports whatever project is open.
        return _spp_fallback(job, other)
    if data.get("code") == "other_project":
        return _spp_fallback(job, other)
    job["last_error"] = str(data.get("error") or job["last_error"])
    if "busy" not in job["last_error"].lower():
        job["errors"] += 1
        if job["errors"] >= 20:
            return _spp_fallback(job, job["last_error"])
    job["next_try"] = now + 3.0
    return None


def _view3d_override() -> dict:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return {"window": window, "area": area, "region": region}
    return {}


def _show_materials():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D" and area.spaces.active.shading.type == "SOLID":
                area.spaces.active.shading.type = "MATERIAL"


def _set_status(text: str | None):
    workspace = getattr(bpy.context, "workspace", None)
    if workspace is None:
        windows = bpy.context.window_manager.windows
        workspace = windows[0].workspace if windows else None
    if workspace is not None:
        workspace.status_text_set(text)


def _poll_spp_jobs():
    if not _spp_jobs:
        return None
    job = _spp_jobs[0]
    try:
        with bpy.context.temp_override(**_view3d_override()):
            result = _spp_step(job)
            if result is None:
                left = f" (+{len(_spp_jobs) - 1})" if len(_spp_jobs) > 1 else ""
                _set_status(f"{os.path.basename(job['spp'])}: {job['status']}…{left}")
                return 1.0
            ok, message = result
            if ok:
                _show_materials()
                bpy.ops.ed.undo_push(message="Import Substance Painter project")
            _set_status(None)

            def draw(menu, _context, text=message):
                menu.layout.label(text=text)

            bpy.context.window_manager.popup_menu(
                draw, title=os.path.basename(job["spp"]), icon="CHECKMARK" if ok else "ERROR"
            )
    except Exception as exc:  # A timer that raises is dropped without a word.
        import traceback

        traceback.print_exc()
        message = f"실패: {exc}"
        _set_status(f"{os.path.basename(job['spp'])}: {message}")
    print(f"[Atlas] {os.path.basename(job['spp'])}: {message}")
    _spp_jobs.pop(0)
    return 1.0 if _spp_jobs else None


def _drop_spp_files(operator, context, spp_paths: list[str]) -> set[str]:
    missing = [p for p in spp_paths if not os.path.isfile(p)]
    if missing:
        operator.report({"ERROR"}, f".spp not found: {missing[0]}")
        return {"CANCELLED"}
    prefs = _addon_prefs()
    painter_exe = resolve_painter_exe(prefs.painter_exe if prefs else "")
    bridge_dir = _bridge_dir()
    selected = [o.name for o in context.selected_objects if o.type == "MESH"]
    active = context.active_object
    if active is not None and active.type == "MESH" and active.name not in selected:
        selected.append(active.name)
    jobs = [_new_spp_job(os.path.abspath(p), bridge_dir, painter_exe, selected) for p in spp_paths]

    if bpy.app.background:  # No event loop for timers: finish here.
        failed = False
        for job in jobs:
            result = None
            while result is None:
                result = _spp_step(job)
                if result is None:
                    time.sleep(0.2)
            ok, message = result
            failed = failed or not ok
            operator.report({"INFO"} if ok else {"WARNING"}, message)
        return {"CANCELLED"} if failed else {"FINISHED"}

    if not bpy.app.timers.is_registered(_poll_spp_jobs):
        _spp_jobs.clear()  # Left over when another file was loaded mid-wait.
        bpy.app.timers.register(_poll_spp_jobs, first_interval=0.1)
    _spp_jobs.extend(jobs)
    operator.report({"INFO"}, f"{len(jobs)}개 .spp 불러오는 중… (Painter 내보내기 대기)")
    return {"FINISHED"}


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
        meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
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

        prefs = _addon_prefs()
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
            self, width=520, title="Send to Painter", confirm_text="보내기"
        )

    def draw(self, context):
        layout = self.layout
        issues = self._transform_issues + self._bake_issues
        if issues:
            box = layout.box()
            for message in issues[:8]:
                box.label(text=message, icon="ERROR")
            if len(issues) > 8:
                box.label(text=f"… 외 {len(issues) - 8}건")
            layout.label(text="적용(apply) / 베이크(bake)해서 보내시겠습니까?")
            layout.prop(self, "preflight_action", expand=True)
            if self._transform_issues:
                layout.label(text="적용은 임시 복사본에만 합니다. 원본 오브젝트는 그대로입니다.")
            if self._bake_issues:
                layout.label(
                    text="베이크는 .blend에 맵을 추가하며 몇 분간 멈춘 듯 보일 수 있습니다."
                    if _can_bake() else "Atlas 베이크 기능이 꺼져 있어 베이크는 건너뜁니다.",
                    icon="INFO",
                )
        if self._several_materials:
            layout.separator()
            if self._parts_blocked:
                layout.label(text=self._parts_blocked, icon="INFO")
            else:
                layout.prop(self, "material_layout")
                layout.label(text="이미 칠한 Painter 프로젝트가 있으면 지난번과 같은 구성을 고르세요.")
        if self._choose_version:
            layout.prop(self, "painter_choice")
        prefs = _addon_prefs()
        if prefs:
            layout.prop(prefs, "export_dir", text="저장 위치")
        layout.label(text="보내지 않으려면 취소를 누르세요.")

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

        try:
            if apply_transforms or parts:
                with _export_copies(context, selected_meshes, apply_transforms, base_name if parts else "") as objs:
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
                with _export_copies(context, high_objs, apply_transforms) as objs:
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
    """Import a .spp (mesh + textures), or a Painter manifest / PBR textures onto the active mesh"""

    bl_idname = "import_scene.substance_painter_textures"
    bl_label = "Substance 3D Painter Textures (.spp / Manifest / PBR)"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})
    files: CollectionProperty(type=OperatorFileListElement, options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, context, event):
        if self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        dropped = [os.path.join(self.directory, f.name) for f in self.files if f.name]
        spp_paths = [p for p in dropped or [self.filepath] if p.lower().endswith(".spp")]
        if spp_paths:
            return _drop_spp_files(self, context, spp_paths)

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

        ext = os.path.splitext(path)[1].lower()
        if ext == ".json" and os.path.isfile(path):
            mats, total = _apply_roundtrip_manifest_to_object(target_obj, path)
            self.report({"INFO"}, f"Applied manifest to '{target_obj.name}': {len(mats)} material(s), {total} map(s).")
            return {"FINISHED"}

        search_dirs: list[str] = []
        prefix_hint = ""
        manifest_path = ""

        if os.path.isdir(path):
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
    bl_label = "Apply Substance 3D Painter Textures (Manifest / PBR)"
    bl_import_operator = "import_scene.substance_painter_textures"
    bl_file_extensions = ".json;.png;.tga;.exr;.tif;.tiff"

    @classmethod
    def poll_drop(cls, context):
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and context.active_object is not None
            and context.active_object.type == "MESH"
        )


class FILEHANDLER_FH_substance_painter_project(FileHandler):
    """A .spp brings its own mesh, so it can be dropped into an empty scene."""

    bl_idname = "FILEHANDLER_FH_substance_painter_project"
    bl_label = "Import Substance 3D Painter Project (.spp)"
    bl_import_operator = "import_scene.substance_painter_textures"
    bl_file_extensions = ".spp"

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

        # Usable with nothing selected: a .spp brings its own mesh.
        layout.operator(IMPORT_OT_substance_painter_textures.bl_idname, text="Import .spp / PBR", icon="FILE_IMAGE")
        col = layout.column(align=True)
        col.enabled = bool(selected_meshes)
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
    FILEHANDLER_FH_substance_painter_project,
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
    if bpy.app.timers.is_registered(_poll_spp_jobs):
        bpy.app.timers.unregister(_poll_spp_jobs)
    _spp_jobs.clear()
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

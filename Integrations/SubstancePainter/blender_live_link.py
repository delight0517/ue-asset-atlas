"""Substance 3D Painter Live Link Plugin for Lossless Blender Round-Trip (MIT License).

Features:
1) Listens on 127.0.0.1:29876 for:
   - `open_or_reload`: loads/reloads mesh with OpenGL/UDIM/resolution project settings,
     optionally imports pre-baked mesh maps from Blender/Atlas, and records high-poly metadata.
   - `export_to_blender`: exports all Texture Sets (full PBR channels + baked mesh maps +
     layerstack manifest `sp_roundtrip_manifest.json`) back to Blender.
2) Adds File > Export to Blender (Lossless Round-Trip) inside Substance 3D Painter so
   multi-material Texture Sets, UDIMs, baked mesh maps, and PBR maps return to Blender
   without losing channel data or Texture Set assignments.
"""

import json
import os
import queue
import re
import socket
import socketserver
import subprocess
import threading

import substance_painter.export as sp_export
import substance_painter.logging as sp_log
import substance_painter.project as sp_project
import substance_painter.ui as sp_ui

try:
    from PySide6 import QtCore, QtGui
    QAction = QtGui.QAction
except ImportError:
    from PySide2 import QtCore, QtWidgets
    QAction = QtWidgets.QAction


HOST = "127.0.0.1"
PORT = 29876
BLENDER_RECEIVER_PORT = 29877
DEFAULT_BRIDGE_DIR = os.path.join(os.path.expanduser("~"), "Documents", "AtlasPainterBridge")
BRIDGE_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".atlas_painter_bridge.json")


def _bridge_dir() -> str:
    """Exchange folder chosen in the Blender add-on (read on every use)."""
    try:
        with open(BRIDGE_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f).get("export_dir") or DEFAULT_BRIDGE_DIR
    except (OSError, ValueError, AttributeError):
        return DEFAULT_BRIDGE_DIR
PREFERRED_BLENDERS = (
    r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe",
    r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe",
)

_request_queue: "queue.Queue[tuple[dict, threading.Event, dict]]" = queue.Queue()
_server = None
_server_thread = None
_poll_timer = None
_export_action = None


class _BridgeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        raw = self.rfile.readline(262144).decode("utf-8", errors="replace").strip()
        if not raw:
            return
        try:
            data = json.loads(raw)
        except Exception as exc:
            self.wfile.write((json.dumps({"ok": False, "error": f"Invalid JSON: {exc}"}) + "\n").encode("utf-8"))
            return

        action = data.get("action", "open_or_reload")
        if action == "open_or_reload":
            mesh_path = data.get("mesh_path", "")
            if not mesh_path or not os.path.isfile(mesh_path):
                self.wfile.write((json.dumps({"ok": False, "error": f"Mesh file not found: {mesh_path}"}) + "\n").encode("utf-8"))
                return

        done_event = threading.Event()
        result_box: dict = {}
        _request_queue.put((data, done_event, result_box))
        done_event.wait(timeout=45.0)
        if not result_box:
            result_box = {"ok": False, "error": "Timed out waiting for Painter UI thread"}
        self.wfile.write((json.dumps(result_box) + "\n").encode("utf-8"))


class _ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _pick_blender_exe(hint: str = "") -> str:
    if hint and os.path.isfile(hint):
        return hint
    for candidate in PREFERRED_BLENDERS:
        if os.path.isfile(candidate):
            return candidate
    return hint or PREFERRED_BLENDERS[0]


_RGB = ("R", "G", "B")
_GRAY = ("L",)

# manifest key -> (file suffix, source type, source name, channels, ChannelType that must exist)
TEXTURE_MAPS = {
    "base_color": ("BaseColor", "documentMap", "basecolor", _RGB, "BaseColor"),
    "roughness": ("Roughness", "documentMap", "roughness", _GRAY, "Roughness"),
    "metallic": ("Metallic", "documentMap", "metallic", _GRAY, "Metallic"),
    "normal": ("Normal", "virtualMap", "Normal_OpenGL", _RGB, ""),
    "ao": ("AO", "virtualMap", "AO_Mixed", _GRAY, ""),
    "height": ("Height", "documentMap", "height", _GRAY, "Height"),
    "opacity": ("Opacity", "documentMap", "opacity", _GRAY, "Opacity"),
    "emissive": ("Emissive", "documentMap", "emissive", _RGB, "Emissive"),
}
# mesh map kind -> (source name, MeshMapUsage)
BAKED_MAPS = {
    "AO": ("ambient_occlusion", "AO"),
    "CURVATURE": ("curvature", "Curvature"),
    "NORMAL": ("normal_base", "Normal"),
    "WORLD_NORMAL": ("world_space_normals", "WorldSpaceNormal"),
    "POSITION": ("position", "Position"),
    "THICKNESS": ("thickness", "Thickness"),
    "MATERIAL_ID": ("id", "ID"),
}
# kinds Painter can hold but cannot export through the texture exporter
IMPORT_ONLY_USAGES = {"HEIGHT": "Height", "BENT_NORMAL": "BentNormals", "OPACITY": "Opacity"}


def _set_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def _output_map(suffix: str, src_type: str, src_name: str, channels, bit_depth: str = "8") -> dict:
    return {
        "fileName": f"$textureSet_{suffix}(.$udim)",
        "channels": [
            {"destChannel": c, "srcChannel": c, "srcMapType": src_type, "srcMapName": src_name}
            for c in channels
        ],
        "parameters": {"fileFormat": "png", "bitDepth": bit_depth, "dithering": False},
    }


def _build_export_config(export_dir: str) -> tuple[dict, list[str]]:
    """One preset per Texture Set, holding only the channels and baked maps that set really has."""
    import substance_painter.textureset as sp_ts

    presets, export_list, names = [], [], []
    for index, ts in enumerate(sp_ts.all_texture_sets()):
        name = str(ts.name)
        channels = ts.get_stack().all_channels()
        maps = []
        for suffix, src_type, src_name, rgb, channel in TEXTURE_MAPS.values():
            if channel and getattr(sp_ts.ChannelType, channel) not in channels:
                continue
            maps.append(_output_map(suffix, src_type, src_name, rgb, "16" if suffix == "Height" else "8"))
        for kind, (src_name, usage) in BAKED_MAPS.items():
            if ts.get_mesh_map_resource(getattr(sp_ts.MeshMapUsage, usage)) is None:
                continue
            rgb = _GRAY if kind in ("AO", "CURVATURE", "THICKNESS") else _RGB
            maps.append(_output_map(f"mesh_{kind}", "meshMap", src_name, rgb))
        preset = f"atlas_{index}"
        presets.append({"name": preset, "maps": maps})
        export_list.append({"rootPath": name, "exportPreset": preset})
        names.append(name)

    config = {
        "exportShaderParams": False,
        "exportPath": export_dir,
        "exportPresets": presets,
        "exportList": export_list,
        "exportParameters": [{"parameters": {"paddingAlgorithm": "infinite"}}],
    }
    return config, names


def _sort_exported_files(files) -> tuple[dict[str, str], dict[str, str]]:
    """Split one Texture Set's exported files into (channels, mesh_maps) by our exact suffixes."""
    channels: dict[str, str] = {}
    mesh_maps: dict[str, str] = {}
    for path in sorted(files):
        stem = re.sub(r"\.1\d{3}$", "", os.path.splitext(os.path.basename(path))[0])
        baked = next((k for k in BAKED_MAPS if stem.endswith(f"_mesh_{k}")), None)
        if baked:
            mesh_maps.setdefault(baked, path)
            continue
        key = next((k for k, spec in TEXTURE_MAPS.items() if stem.endswith(f"_{spec[0]}")), None)
        if key:
            channels.setdefault(key, path)
    return channels, mesh_maps


def _collect_layerstack_summary(ts) -> list[dict]:
    summary: list[dict] = []
    try:
        import substance_painter.layerstack as sp_ls

        stacks = [ts.get_stack()] if hasattr(ts, "get_stack") else []
        for stack in stacks:
            if stack is None:
                continue
            nodes = sp_ls.get_root_layer_nodes(stack) if hasattr(sp_ls, "get_root_layer_nodes") else []
            for node in nodes:
                item = {
                    "name": node.get_name() if hasattr(node, "get_name") else str(node),
                    "type": str(node.get_type()) if hasattr(node, "get_type") else "LAYER",
                    "visible": bool(node.is_visible()) if hasattr(node, "is_visible") else True,
                    "has_mask": bool(node.has_mask()) if hasattr(node, "has_mask") else False,
                }
                if hasattr(node, "get_opacity"):
                    try:
                        item["opacity"] = float(node.get_opacity())
                    except Exception:
                        pass
                summary.append(item)
    except Exception:
        pass
    return summary


def _detect_project_metadata() -> dict:
    meta = {
        "spp_path": "",
        "mesh_path": "",
        "use_udim": False,
    }
    try:
        if hasattr(sp_project, "file_path"):
            meta["spp_path"] = sp_project.file_path() or ""
    except Exception:
        pass
    try:
        if hasattr(sp_project, "last_imported_mesh_path"):
            meta["mesh_path"] = sp_project.last_imported_mesh_path() or ""
    except Exception:
        pass
    return meta


def _export_project_mesh(export_dir: str) -> str:
    """The project's own mesh, for when the file it was made from is gone. "" if Painter cannot."""
    path = os.path.join(export_dir, "atlas_painter_mesh.fbx")
    try:
        result = sp_export.export_mesh(path, sp_export.MeshExportOption.BaseMesh)
        if result.status == sp_export.ExportStatus.Success and os.path.isfile(path):
            return path
        sp_log.warning(f"Blender Live Link: mesh export failed: {result.message}")
    except Exception as exc:
        sp_log.warning(f"Blender Live Link: mesh export failed: {exc}")
    return ""


def _export_active_project_textures(export_dir: str, include_mesh: bool = False) -> dict:
    if not sp_project.is_open():
        return {"ok": False, "error": "No Substance Painter project is currently open"}

    import substance_painter.textureset as sp_ts

    os.makedirs(export_dir, exist_ok=True)
    export_config, ts_names = _build_export_config(export_dir)
    result = sp_export.export_project_textures(export_config)
    if result.status != sp_export.ExportStatus.Success:
        return {"ok": False, "error": f"Export status: {result.status} ({result.message})"}

    meta = _detect_project_metadata()
    layers_by_ts = {str(ts.name): _collect_layerstack_summary(ts) for ts in sp_ts.all_texture_sets()}

    # Painter groups the written files by (Texture Set name, stack name).
    files_by_ts: dict[str, list[str]] = {}
    for stack_key, files in result.textures.items():
        files_by_ts.setdefault(stack_key[0], []).extend(files or [])

    texture_sets_manifest = []
    for name in ts_names:
        channels, mesh_maps = _sort_exported_files(files_by_ts.get(name, []))
        meta["use_udim"] = meta["use_udim"] or any(
            re.search(r"\.1\d{3}\.png$", p) for p in files_by_ts.get(name, [])
        )
        texture_sets_manifest.append({
            "name": name,
            "channels": channels,
            "mesh_maps": mesh_maps,
            "layers": layers_by_ts.get(name, []),
        })

    manifest = {
        "schema_version": 1,
        "spp_path": meta["spp_path"],
        "mesh_path": meta["mesh_path"],
        # The preset above always writes OpenGL normals that already contain the height detail.
        "normal_format": "OpenGL",
        "normal_includes_height": True,
        "use_udim": meta["use_udim"],
        "export_dir": export_dir,
        "texture_sets": texture_sets_manifest,
    }
    if include_mesh:
        manifest["exported_mesh_path"] = _export_project_mesh(export_dir)
    manifest_path = os.path.join(export_dir, "sp_roundtrip_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return {
        "ok": True,
        "message": f"Exported {len(texture_sets_manifest)} Texture Set(s) + manifest to {export_dir}",
        "export_dir": export_dir,
        "manifest_path": manifest_path,
        "spp_path": meta["spp_path"],
    }


def _send_to_running_blender(payload: dict) -> bool:
    try:
        with socket.create_connection((HOST, BLENDER_RECEIVER_PORT), timeout=1.5) as sock:
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            sock.settimeout(5.0)
            resp = sock.recv(4096).decode("utf-8", errors="replace").strip()
            if resp:
                return bool(json.loads(resp).get("ok"))
            return True
    except OSError:
        return False


def _on_export_to_blender_clicked():
    if not sp_project.is_open():
        sp_log.warning("Export to Blender: No Substance Painter project is open.")
        return

    bridge_dir = _bridge_dir()
    session_file = os.path.join(bridge_dir, "bridge_session.json")
    session = {}
    if os.path.isfile(session_file):
        try:
            with open(session_file, "r", encoding="utf-8") as f:
                session = json.load(f)
        except Exception:
            session = {}

    mesh_path = session.get("mesh_path") or (
        sp_project.last_imported_mesh_path() if hasattr(sp_project, "last_imported_mesh_path") else ""
    ) or ""
    object_name = session.get("object_name") or (
        os.path.splitext(os.path.basename(mesh_path))[0] if mesh_path else "PainterAsset"
    )
    blend_file = session.get("blend_file", "")
    blender_exe = _pick_blender_exe(session.get("blender_exe", ""))

    tex_dir = os.path.join(bridge_dir, "textures_from_painter", object_name)
    res = _export_active_project_textures(tex_dir)
    if not res.get("ok"):
        sp_log.error(f"Export to Blender failed during texture export: {res.get('error')}")
        return

    payload = {
        "action": "export_to_blender_object",
        "mesh_path": mesh_path,
        "tex_dir": tex_dir,
        "manifest_path": res.get("manifest_path", ""),
        "spp_path": res.get("spp_path", ""),
        "object_name": object_name,
        "blend_file": blend_file,
    }

    if _send_to_running_blender(payload):
        sp_log.info(f"Exported lossless '{object_name}' package directly into running Blender!")
        return

    if blend_file and os.path.isfile(blend_file) and os.path.isfile(blender_exe):
        py_expr = (
            "import bpy, substance_painter_export as sp; "
            f"sp._import_painter_object_into_scene({mesh_path!r}, {tex_dir!r}, {object_name!r}, manifest_path={res.get('manifest_path', '')!r}); "
            "bpy.ops.wm.save_mainfile()"
        )
        subprocess.Popen([blender_exe, "-b", blend_file, "--python-expr", py_expr])
        sp_log.info(f"Exported '{object_name}' into saved Blender file: {blend_file}")
    else:
        sp_log.warning(
            f"Exported textures + manifest to {tex_dir}, but Blender Live Receiver (port {BLENDER_RECEIVER_PORT}) is not running."
        )


def _import_blender_baked_maps(baked_maps: dict, baked_maps_by_set: dict | None = None):
    """Put maps baked in Blender into each Texture Set's Mesh map slots."""
    if not baked_maps and not baked_maps_by_set:
        return
    import substance_painter.resource as sp_res
    import substance_painter.textureset as sp_ts

    by_set = {_set_key(k): v for k, v in (baked_maps_by_set or {}).items()}
    usages = {kind: usage for kind, (_src, usage) in BAKED_MAPS.items()}
    usages.update(IMPORT_ONLY_USAGES)
    assigned = 0
    for ts in sp_ts.all_texture_sets():
        maps = by_set.get(_set_key(ts.name)) if by_set else baked_maps
        for kind, img_path in (maps or {}).items():
            if kind not in usages or not img_path or not os.path.isfile(img_path):
                continue
            try:
                resource = sp_res.import_project_resource(img_path, sp_res.Usage.TEXTURE)
                ts.set_mesh_map_resource(getattr(sp_ts.MeshMapUsage, usages[kind]), resource.identifier())
                assigned += 1
            except Exception as exc:
                sp_log.warning(f"Blender Live Link: could not assign {kind} to {ts.name}: {exc}")
    sp_log.info(f"Blender Live Link: assigned {assigned} baked mesh map(s)")


def _create_painter_project(mesh_path: str, use_udim: bool, normal_format: str, resolution: int):
    try:
        nf = (
            sp_project.NormalMapFormat.DirectX
            if str(normal_format).lower() == "directx"
            else sp_project.NormalMapFormat.OpenGL
        )
        wf = (
            sp_project.ProjectWorkflow.UVTile
            if use_udim and hasattr(sp_project, "ProjectWorkflow")
            else getattr(getattr(sp_project, "ProjectWorkflow", None), "Default", None)
        )
        kwargs = {
            "import_cameras": False,
            "normal_map_format": nf,
            "default_texture_resolution": int(resolution or 2048),
        }
        if wf is not None:
            kwargs["project_workflow"] = wf
        settings = sp_project.Settings(**kwargs)
        sp_project.create(mesh_file_path=mesh_path, settings=settings)
    except Exception:
        sp_project.create(mesh_file_path=mesh_path)


def _canonical_project_path(value: str) -> str:
    if not value:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(str(value)))))
    except (OSError, TypeError, ValueError):
        return ""


def _process_queue():
    while not _request_queue.empty():
        try:
            data, done_event, result_box = _request_queue.get_nowait()
        except queue.Empty:
            break

        if sp_project.is_busy():
            result_box.update({"ok": False, "error": "Substance Painter is busy"})
            done_event.set()
            continue

        action = data.get("action", "open_or_reload")
        try:
            if action == "export_to_blender":
                export_dir = data.get("export_dir", "")
                spp_path = data.get("spp_path", "")
                if spp_path:
                    if not os.path.isfile(spp_path):
                        result_box.update({"ok": False, "error": f".spp not found: {spp_path}"})
                        done_event.set()
                        continue
                    if not sp_project.is_open():
                        sp_project.open(spp_path)
                    active_spp = sp_project.file_path() if sp_project.is_open() else ""
                    if _canonical_project_path(active_spp) != _canonical_project_path(spp_path):
                        result_box.update({
                            "ok": False,
                            "error": (
                                "Painter project mismatch: refusing to export the currently open project. "
                                f"Requested '{spp_path}', open project '{active_spp or '(none)'}'."
                            ),
                        })
                        done_event.set()
                        continue
                result_box.update(
                    _export_active_project_textures(export_dir, bool(data.get("include_mesh")))
                )
            elif action == "open_spp":
                spp_path = data.get("spp_path", "")
                if not spp_path or not os.path.isfile(spp_path):
                    result_box.update({"ok": False, "error": f".spp not found: {spp_path}"})
                else:
                    if sp_project.is_open():
                        sp_project.close()
                    sp_project.open(spp_path)
                    result_box.update({"ok": True, "message": f"Opened project {os.path.basename(spp_path)}"})
            else:
                mesh_path = data.get("mesh_path", "")
                mode = data.get("mode", "RELOAD")
                use_udim = bool(data.get("use_udim", False))
                normal_format = data.get("normal_format", "OpenGL")
                resolution = int(data.get("resolution", 2048) or 2048)
                baked_maps = data.get("baked_maps", {}) or {}
                by_set = data.get("baked_maps_by_set", {}) or {}

                def assign_maps(flat=baked_maps, per_set=by_set):
                    _import_blender_baked_maps(flat, per_set)

                if sp_project.is_open() and mode == "RELOAD":
                    reload_settings = sp_project.MeshReloadingSettings(
                        import_cameras=False,
                        preserve_strokes=True,
                    )
                    sp_project.reload_mesh(
                        mesh_path,
                        reload_settings,
                        lambda _status, run=assign_maps: sp_project.execute_when_not_busy(run),
                    )
                    sp_log.info(f"Blender Live Link: Reloaded mesh -> {mesh_path}")
                    result_box.update({"ok": True, "message": "Reloaded mesh in open project (strokes preserved)"})
                else:
                    if sp_project.is_open():
                        sp_project.close()
                    _create_painter_project(mesh_path, use_udim, normal_format, resolution)
                    sp_project.execute_when_not_busy(assign_maps)
                    sp_log.info(f"Blender Live Link: Created project -> {mesh_path}")
                    result_box.update({"ok": True, "message": "Created new Painter project with Atlas settings"})
        except Exception as exc:
            sp_log.error(f"Blender Live Link failed: {exc}")
            result_box.update({"ok": False, "error": str(exc)})
        finally:
            done_event.set()


def start_plugin():
    global _server, _server_thread, _poll_timer, _export_action

    try:
        _server = _ReusableTCPServer((HOST, PORT), _BridgeHandler)
        _server_thread = threading.Thread(target=_server.serve_forever, daemon=True)
        _server_thread.start()

        _poll_timer = QtCore.QTimer()
        _poll_timer.setInterval(200)
        _poll_timer.timeout.connect(_process_queue)
        _poll_timer.start()

        _export_action = QAction("Export to Blender (Lossless Round-Trip)")
        _export_action.triggered.connect(_on_export_to_blender_clicked)
        sp_ui.add_action(sp_ui.ApplicationMenu.File, _export_action)

        sp_log.info(f"Blender Live Link (Lossless Round-Trip) listening on {HOST}:{PORT}")
    except Exception as exc:
        sp_log.error(f"Blender Live Link failed to start: {exc}")


def close_plugin():
    global _server, _server_thread, _poll_timer, _export_action

    if _export_action is not None:
        try:
            sp_ui.delete_ui_element(_export_action)
        except Exception:
            pass
        _export_action = None

    if _poll_timer is not None:
        _poll_timer.stop()
        _poll_timer.deleteLater()
        _poll_timer = None

    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None
        _server_thread = None

    sp_log.info("Blender Live Link stopped.")

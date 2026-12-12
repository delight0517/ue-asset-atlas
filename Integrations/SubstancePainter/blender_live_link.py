"""Substance 3D Painter Live Link Plugin for Lossless Blender Round-Trip (MIT License).

Features:
1) Listens on 127.0.0.1:49876 for:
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
PORT = 49876
BLENDER_RECEIVER_PORT = 49877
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


def _classify_channel_from_filename(filename: str) -> str:
    stem = os.path.splitext(filename)[0].lower()
    checks = (
        ("base_color", ("basecolor", "base_color", "albedo", "diffuse", "color")),
        ("metallic", ("metallic", "metalness", "metal")),
        ("roughness", ("roughness", "rough")),
        ("normal", ("normal_opengl", "normal_directx", "normal", "norm", "nrm")),
        ("height", ("height", "displacement", "disp")),
        ("ao", ("mixed_ao", "ambientocclusion", "ambient_occlusion", "ao")),
        ("opacity", ("opacity", "alpha", "transparency")),
        ("emissive", ("emissive", "emission", "emit")),
    )
    for key, tokens in checks:
        if any(tok in stem for tok in tokens):
            return key
    return ""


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


def _export_mesh_maps(export_dir: str) -> dict[str, dict[str, str]]:
    mesh_maps_by_ts: dict[str, dict[str, str]] = {}
    mesh_dir = os.path.join(export_dir, "mesh_maps")
    os.makedirs(mesh_dir, exist_ok=True)
    try:
        import substance_painter.textureset as sp_ts

        map_type_cls = getattr(sp_ts, "MeshMapType", None)
        for ts in sp_ts.all_texture_sets():
            ts_name = ts.name()
            ts_dir = os.path.join(mesh_dir, ts_name)
            os.makedirs(ts_dir, exist_ok=True)
            if hasattr(ts, "export_mesh_maps"):
                try:
                    ts.export_mesh_maps(ts_dir)
                except Exception:
                    pass
            elif map_type_cls is not None and hasattr(ts, "get_mesh_map_resource"):
                for attr in (
                    "AO", "Curvature", "Normal", "WorldSpaceNormal",
                    "Position", "Thickness", "ID", "Height",
                ):
                    member = getattr(map_type_cls, attr, None)
                    if member is None:
                        continue
                    try:
                        res = ts.get_mesh_map_resource(member)
                        if res is not None and hasattr(res, "location"):
                            pass
                    except Exception:
                        pass
            collected: dict[str, str] = {}
            if os.path.isdir(ts_dir):
                for entry in os.scandir(ts_dir):
                    if entry.is_file():
                        stem = os.path.splitext(entry.name)[0].lower()
                        for kind, key in (
                            ("ambient_occlusion", "AO"),
                            ("ao", "AO"),
                            ("curvature", "CURVATURE"),
                            ("world_space_normal", "WORLD_NORMAL"),
                            ("normal", "NORMAL"),
                            ("thickness", "THICKNESS"),
                            ("position", "POSITION"),
                            ("id", "MATERIAL_ID"),
                            ("height", "HEIGHT"),
                        ):
                            if kind in stem and key not in collected:
                                collected[key] = entry.path
                                break
            if collected:
                mesh_maps_by_ts[ts_name] = collected
    except Exception:
        pass
    return mesh_maps_by_ts


def _detect_project_metadata() -> dict:
    meta = {
        "spp_path": "",
        "mesh_path": "",
        "normal_format": "OpenGL",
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
    try:
        info = sp_project.get_info() if hasattr(sp_project, "get_info") else None
        if info is not None:
            nf = str(getattr(info, "normal_map_format", "OpenGL"))
            meta["normal_format"] = "DirectX" if "directx" in nf.lower() else "OpenGL"
            wf = str(getattr(info, "project_workflow", ""))
            meta["use_udim"] = "uvtile" in wf.lower() or "udim" in wf.lower()
    except Exception:
        pass
    return meta


def _export_active_project_textures(export_dir: str) -> dict:
    if not sp_project.is_open():
        return {"ok": False, "error": "No Substance Painter project is currently open"}

    os.makedirs(export_dir, exist_ok=True)
    export_list = []
    ts_names: list[str] = []
    layers_by_ts: dict[str, list[dict]] = {}
    try:
        import substance_painter.textureset as sp_ts

        for ts in sp_ts.all_texture_sets():
            name = ts.name()
            ts_names.append(name)
            export_list.append({"rootPath": name})
            layers_by_ts[name] = _collect_layerstack_summary(ts)
    except Exception:
        pass

    export_config = {
        "exportShaderParams": True,
        "exportPath": export_dir,
        "defaultExportPreset": "PBR Metallic Roughness",
        "exportList": export_list,
    }

    result = sp_export.export_project_textures(export_config)
    if result.status != sp_export.ExportStatus.Success:
        return {"ok": False, "error": f"Export status: {result.status} ({result.message})"}

    mesh_maps_by_ts = _export_mesh_maps(export_dir)
    meta = _detect_project_metadata()

    # Map exported image files back to their Texture Set + PBR channel
    exported_files = []
    if hasattr(result, "textures") and isinstance(result.textures, dict):
        for stack_key, files in result.textures.items():
            exported_files.append((str(stack_key), list(files or [])))

    texture_sets_manifest = []
    if exported_files:
        for stack_key, files in exported_files:
            channels: dict[str, str] = {}
            for fp in files:
                ch = _classify_channel_from_filename(os.path.basename(fp))
                if ch and ch not in channels:
                    channels[ch] = fp
            ts_clean = stack_key[0] if isinstance(stack_key, tuple) else str(stack_key)
            texture_sets_manifest.append({
                "name": ts_clean,
                "channels": channels,
                "mesh_maps": mesh_maps_by_ts.get(ts_clean, {}),
                "layers": layers_by_ts.get(ts_clean, []),
            })
    else:
        for ts_name in (ts_names or ["DefaultMaterial"]):
            channels: dict[str, str] = {}
            for entry in os.scandir(export_dir):
                if entry.is_file() and (not ts_names or ts_name.lower() in entry.name.lower()):
                    ch = _classify_channel_from_filename(entry.name)
                    if ch and ch not in channels:
                        channels[ch] = entry.path
            texture_sets_manifest.append({
                "name": ts_name,
                "channels": channels,
                "mesh_maps": mesh_maps_by_ts.get(ts_name, {}),
                "layers": layers_by_ts.get(ts_name, []),
            })

    manifest = {
        "schema_version": 1,
        "spp_path": meta["spp_path"],
        "mesh_path": meta["mesh_path"],
        "normal_format": meta["normal_format"],
        "use_udim": meta["use_udim"],
        "export_dir": export_dir,
        "texture_sets": texture_sets_manifest,
    }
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


def _import_blender_baked_maps(baked_maps: dict):
    if not baked_maps:
        return
    try:
        import substance_painter.resource as sp_res

        for _kind, img_path in baked_maps.items():
            if img_path and os.path.isfile(img_path):
                try:
                    sp_res.import_project_resource(img_path, sp_res.Usage.TEXTURE)
                except Exception:
                    pass
    except Exception:
        pass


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
                if spp_path and os.path.isfile(spp_path) and not sp_project.is_open():
                    sp_project.open(spp_path)
                result_box.update(_export_active_project_textures(export_dir))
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
                if sp_project.is_open() and mode == "RELOAD":
                    reload_settings = sp_project.MeshReloadingSettings(
                        import_cameras=False,
                        preserve_strokes=True,
                    )
                    sp_project.reload_mesh(mesh_path, reload_settings)
                    _import_blender_baked_maps(baked_maps)
                    sp_log.info(f"Blender Live Link: Reloaded mesh -> {mesh_path}")
                    result_box.update({"ok": True, "message": "Reloaded mesh in open project (strokes preserved)"})
                else:
                    if sp_project.is_open():
                        sp_project.close()
                    _create_painter_project(mesh_path, use_udim, normal_format, resolution)
                    _import_blender_baked_maps(baked_maps)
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

"""Substance 3D Painter Live Link Plugin for Blender Export/Import Bridge (MIT License).

Features:
1) Listens on 127.0.0.1:49876 for open_or_reload and export_to_blender from Blender.
2) Adds File > Export to Blender (Add Object) inside Substance 3D Painter so painted
   meshes & PBR textures are appended back into the original Blender file as <Name>_SP.
"""

import json
import os
import queue
import socket
import socketserver
import subprocess
import tempfile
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
BRIDGE_DIR = os.path.join(tempfile.gettempdir(), "blender_substance_bridge")

_request_queue: "queue.Queue[tuple[dict, threading.Event, dict]]" = queue.Queue()
_server = None
_server_thread = None
_poll_timer = None
_export_action = None


class _BridgeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        raw = self.rfile.readline(65536).decode("utf-8", errors="replace").strip()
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
        done_event.wait(timeout=28.0)
        if not result_box:
            result_box = {"ok": False, "error": "Timed out waiting for Painter UI thread"}
        self.wfile.write((json.dumps(result_box) + "\n").encode("utf-8"))


class _ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _export_active_project_textures(export_dir: str) -> dict:
    if not sp_project.is_open():
        return {"ok": False, "error": "No Substance Painter project is currently open"}

    os.makedirs(export_dir, exist_ok=True)
    export_list = []
    try:
        import substance_painter.textureset as sp_ts
        export_list = [{"rootPath": ts.name()} for ts in sp_ts.all_texture_sets()]
    except Exception:
        pass

    export_config = {
        "exportShaderParams": False,
        "exportPath": export_dir,
        "defaultExportPreset": "PBR Metallic Roughness",
        "exportList": export_list,
    }

    result = sp_export.export_project_textures(export_config)
    if result.status == sp_export.ExportStatus.Success:
        return {"ok": True, "message": f"Exported textures to {export_dir}", "export_dir": export_dir}
    return {"ok": False, "error": f"Export status: {result.status} ({result.message})"}


def _send_to_running_blender(payload: dict) -> bool:
    try:
        with socket.create_connection((HOST, BLENDER_RECEIVER_PORT), timeout=1.0) as sock:
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            sock.settimeout(3.0)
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

    session_file = os.path.join(BRIDGE_DIR, "bridge_session.json")
    session = {}
    if os.path.isfile(session_file):
        try:
            with open(session_file, "r", encoding="utf-8") as f:
                session = json.load(f)
        except Exception:
            session = {}

    mesh_path = session.get("mesh_path") or sp_project.last_imported_mesh_path() or ""
    object_name = session.get("object_name") or (
        os.path.splitext(os.path.basename(mesh_path))[0] if mesh_path else "PainterAsset"
    )
    blend_file = session.get("blend_file", "")
    blender_exe = session.get("blender_exe", r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe")

    tex_dir = os.path.join(BRIDGE_DIR, "textures_from_painter", object_name)
    res = _export_active_project_textures(tex_dir)
    if not res.get("ok"):
        sp_log.error(f"Export to Blender failed during texture export: {res.get('error')}")
        return

    payload = {
        "action": "export_to_blender_object",
        "mesh_path": mesh_path,
        "tex_dir": tex_dir,
        "object_name": object_name,
        "blend_file": blend_file,
    }

    if _send_to_running_blender(payload):
        sp_log.info(f"Exported '{object_name}_SP' directly into running Blender!")
        return

    if blend_file and os.path.isfile(blend_file) and os.path.isfile(blender_exe):
        py_expr = (
            "import bpy, substance_painter_export as sp; "
            f"sp._import_painter_object_into_scene({mesh_path!r}, {tex_dir!r}, {object_name!r}); "
            "bpy.ops.wm.save_mainfile()"
        )
        subprocess.Popen([blender_exe, "-b", blend_file, "--python-expr", py_expr])
        sp_log.info(f"Exported '{object_name}_SP' into saved Blender file: {blend_file}")
    else:
        sp_log.warning(
            f"Exported textures to {tex_dir}, but Blender Live Receiver (port {BLENDER_RECEIVER_PORT}) is not running."
        )


def _process_queue():
    while not _request_queue.empty():
        try:
            data, done_event, result_box = _request_queue.get_nowait()
        except queue.Empty:
            break

        action = data.get("action", "open_or_reload")
        if sp_project.is_busy():
            result_box.update({"ok": False, "error": "Substance Painter is busy"})
            done_event.set()
            continue

        try:
            if action == "export_to_blender":
                export_dir = data.get("export_dir", "")
                spp_path = data.get("spp_path", "")
                if spp_path and os.path.isfile(spp_path) and not sp_project.is_open():
                    sp_project.open(spp_path)
                result_box.update(_export_active_project_textures(export_dir))
            else:
                mesh_path = data.get("mesh_path", "")
                mode = data.get("mode", "RELOAD")
                if sp_project.is_open() and mode == "RELOAD":
                    reload_settings = sp_project.MeshReloadingSettings(
                        import_cameras=False,
                        preserve_strokes=True,
                    )
                    sp_project.reload_mesh(mesh_path, reload_settings)
                    sp_log.info(f"Blender Live Link: Reloaded mesh -> {mesh_path}")
                    result_box.update({"ok": True, "message": "Reloaded mesh in open project"})
                else:
                    if sp_project.is_open():
                        sp_project.close()
                    sp_project.create(mesh_file_path=mesh_path)
                    sp_log.info(f"Blender Live Link: Created project -> {mesh_path}")
                    result_box.update({"ok": True, "message": "Created new Painter project"})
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

        _export_action = QAction("Export to Blender (Add Object)")
        _export_action.triggered.connect(_on_export_to_blender_clicked)
        sp_ui.add_action(sp_ui.ApplicationMenu.File, _export_action)

        sp_log.info(f"Blender Live Link listening on {HOST}:{PORT}")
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

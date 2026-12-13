import json
import os
import tempfile
import substance_painter.project
import substance_painter.logging as sp_log

try:
    from PySide6 import QtCore
except ImportError:
    from PySide2 import QtCore

TRIGGER_FILE = os.path.join(tempfile.gettempdir(), "sp_reimport_trigger.json")

_timer = None
_last_timestamp = 0.0


def _on_mesh_reloaded(status):
    if status == substance_painter.project.ReloadMeshStatus.SUCCESS:
        sp_log.info("[SP Auto Reimport] FBX mesh reloaded successfully! All layers/textures preserved.")
    else:
        sp_log.error(f"[SP Auto Reimport] Mesh reload failed with status: {status}")


def _check_trigger():
    global _last_timestamp
    if not os.path.exists(TRIGGER_FILE):
        return

    try:
        with open(TRIGGER_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return

    ts = float(data.get("timestamp", 0.0))
    fbx_path = data.get("fbx_path", "")

    if ts <= _last_timestamp or not fbx_path:
        return

    _last_timestamp = ts

    if not os.path.exists(fbx_path):
        sp_log.warning(f"[SP Auto Reimport] FBX file not found: {fbx_path}")
        return

    if not substance_painter.project.is_open():
        sp_log.warning("[SP Auto Reimport] No Substance Painter project is currently open. Open a .spp project first.")
        return

    try:
        if substance_painter.project.needs_saving():
            sp_log.info("[SP Auto Reimport] Saving current Substance Painter project...")
            substance_painter.project.save()

        sp_log.info(f"[SP Auto Reimport] Reloading mesh: {fbx_path}")
        settings = substance_painter.project.MeshReloadingSettings(
            import_cameras=False,
            preserve_strokes=True,
        )
        substance_painter.project.reload_mesh(fbx_path, settings, _on_mesh_reloaded)
    except Exception as e:
        sp_log.error(f"[SP Auto Reimport] Error during save/reload: {e}")


def start_plugin():
    global _timer, _last_timestamp
    if os.path.exists(TRIGGER_FILE):
        try:
            with open(TRIGGER_FILE, "r", encoding="utf-8") as f:
                _last_timestamp = float(json.load(f).get("timestamp", 0.0))
        except Exception:
            _last_timestamp = 0.0

    _timer = QtCore.QTimer()
    _timer.setInterval(500)
    _timer.timeout.connect(_check_trigger)
    _timer.start()
    sp_log.info("[SP Auto Reimport] Plugin started. Listening for Blender FBX exports.")


def close_plugin():
    global _timer
    if _timer is not None:
        _timer.stop()
        _timer = None
    sp_log.info("[SP Auto Reimport] Plugin stopped.")

"""Substance 3D Painter plug-in: send the open character to Mixamo.

One button: export the project mesh + base color, let Blender (headless) turn it into a
Mixamo-ready FBX, copy its path, show it in Explorer and open mixamo.com.
Mixamo has no public upload API, so signing in and choosing the file stay manual.
"""

import glob
import json
import os
import subprocess
import webbrowser

import substance_painter.export as sp_export
import substance_painter.logging as sp_log
import substance_painter.project as sp_project
import substance_painter.textureset as sp_ts
import substance_painter.ui as sp_ui

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    QAction = QtGui.QAction
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    QAction = QtWidgets.QAction

OUTPUT_ROOT = os.path.join(os.path.expanduser("~"), "Documents", "AtlasMixamo")
MIXAMO_URL = "https://www.mixamo.com/"
BRIDGE_SCRIPT = "atlas_mixamo_bridge.py"
ROTATIONS = (("자동", "auto"), ("그대로", 0), ("90°", 90), ("180°", 180), ("270°", 270))

_widgets = []
_action = None
_process = None
_panel = None


def _find_blender() -> str:
    hint = os.environ.get("ATLAS_BLENDER", "")
    if os.path.isfile(hint):
        return hint
    found = glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe")
    found += glob.glob(os.path.expandvars(
        r"%LOCALAPPDATA%\Programs\Blender Foundation\Blender *\blender*\blender.exe"))
    found += glob.glob(os.path.expandvars(
        r"%LOCALAPPDATA%\Programs\Blender Foundation\Blender *\blender.exe"))

    def version(path):
        parts = path.split("Blender ")[-1].split(os.sep)[0].split(".")
        return tuple(int(p) for p in parts if p.isdigit())

    return max(found, key=version) if found else ""


def _find_bridge_script() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "..", "modules", BRIDGE_SCRIPT),  # installed
        os.path.join(here, "..", "Blender", BRIDGE_SCRIPT),  # repository
    ]
    for path in candidates:
        if os.path.isfile(path):
            return os.path.normpath(path)
    return ""


def _export_job(rotate) -> tuple[dict, list]:
    """Write the raw mesh and one base color per Texture Set; return the Blender job."""
    spp = sp_project.file_path() or ""
    name = os.path.splitext(os.path.basename(spp))[0] or "character"
    out_dir = os.path.join(OUTPUT_ROOT, name)
    raw_dir = os.path.join(out_dir, "from_painter")
    os.makedirs(raw_dir, exist_ok=True)

    mesh = os.path.join(raw_dir, "painter_mesh.fbx")
    result = sp_export.export_mesh(mesh, sp_export.MeshExportOption.BaseMesh)
    if result.status != sp_export.ExportStatus.Success:
        raise RuntimeError(f"메시 내보내기 실패: {result.message}")

    warnings, presets, export_list, names = [], [], [], []
    for index, ts in enumerate(sp_ts.all_texture_sets()):
        ts_name = str(ts.name)
        if sp_ts.ChannelType.BaseColor not in ts.get_stack().all_channels():
            continue
        preset = f"atlas_mixamo_{index}"
        presets.append({"name": preset, "maps": [{
            "fileName": "$textureSet_BaseColor(.$udim)",
            "channels": [{"destChannel": c, "srcChannel": c, "srcMapType": "documentMap",
                          "srcMapName": "basecolor"} for c in "RGB"],
            "parameters": {"fileFormat": "png", "bitDepth": "8", "dithering": False, "sizeLog2": 11},
        }]})
        export_list.append({"rootPath": ts_name, "exportPreset": preset})
        names.append(ts_name)

    textures = {}
    if export_list:
        result = sp_export.export_project_textures({
            "exportShaderParams": False,
            "exportPath": raw_dir,
            "exportPresets": presets,
            "exportList": export_list,
            "exportParameters": [{"parameters": {"paddingAlgorithm": "infinite"}}],
        })
        if result.status != sp_export.ExportStatus.Success:
            warnings.append(f"텍스처 내보내기 실패: {result.message}")
        else:
            for key, files in result.textures.items():
                if files:
                    if len(files) > 1:
                        warnings.append(f"{key[0]}: UDIM 타일은 Mixamo가 지원하지 않아 첫 타일만 넣습니다.")
                    textures[key[0]] = sorted(files)[0]

    job = {
        "mesh": mesh,
        "textures": textures,
        "out_dir": out_dir,
        "name": name,
        "rotate": rotate,
        "report": os.path.join(out_dir, "mixamo_report.json"),
    }
    return job, warnings


def _hand_over(fbx: str):
    """Leave only the sign-in and the file choice to the user."""
    path = os.path.normpath(fbx)
    QtWidgets.QApplication.clipboard().setText(path)
    subprocess.Popen(f'explorer /select,"{path}"')
    webbrowser.open(MIXAMO_URL)


def _finished(job: dict, warnings: list):
    global _process
    _process = None
    _panel.set_busy(False)
    try:
        with open(job["report"], "r", encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, ValueError):
        report = {"ok": False, "error": "Blender가 결과를 남기지 않았습니다 (Painter 로그 확인)"}
    if not report.get("ok"):
        _fail(report.get("error", "알 수 없는 오류"))
        return

    _hand_over(report["fbx"])
    issues = warnings + report.get("issues", [])
    lines = [
        f"업로드 파일: {os.path.normpath(report['fbx'])}",
        f"키 {report['height_m']} m · 포즈 {report['pose']} · 면 {report['faces']:,} · {report['size_mb']} MB",
        "",
        "확인할 점:" if issues else "점검에서 문제를 찾지 못했습니다.",
        *[f"• {i}" for i in issues],
        "",
        "Mixamo에서: 로그인 → UPLOAD CHARACTER → 파일 선택창에 Ctrl+V → 열기",
    ]
    sp_log.info("Mixamo: " + " | ".join(line for line in lines if line))
    _panel.status.setText(f"준비 완료: {os.path.basename(report['fbx'])} (경로 복사됨)")
    QtWidgets.QMessageBox.information(sp_ui.get_main_window(), "Mixamo로 보내기", "\n".join(lines))


def _fail(message: str):
    sp_log.error(f"Mixamo: {message}")
    _panel.set_busy(False)
    _panel.status.setText(f"실패: {message}")
    QtWidgets.QMessageBox.warning(sp_ui.get_main_window(), "Mixamo로 보내기", message)


def send_to_mixamo():
    global _process
    if _process is not None:
        return
    if not sp_project.is_open():
        _fail("열린 Painter 프로젝트가 없습니다.")
        return
    if sp_project.is_busy():
        _fail("Painter가 작업 중입니다. 잠시 후 다시 눌러 주세요.")
        return
    blender, script = _find_blender(), _find_bridge_script()
    if not blender or not script:
        _fail("Blender를 찾지 못했습니다." if not blender else f"{BRIDGE_SCRIPT}가 없습니다. 다시 설치해 주세요.")
        return
    _panel.set_busy(True)
    try:
        job, warnings = _export_job(_panel.rotation.currentData())
        job_path = os.path.join(job["out_dir"], "mixamo_job.json")
        if os.path.isfile(job["report"]):
            os.remove(job["report"])
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        _fail(str(exc))
        return

    _process = QtCore.QProcess(_panel)
    _process.finished.connect(lambda *_: _finished(job, warnings))
    _process.errorOccurred.connect(
        lambda error: _process_failed() if error == QtCore.QProcess.FailedToStart else None)
    _process.start(blender, ["-b", "--factory-startup", "--python", script, "--", "--job", job_path])


def _process_failed():
    global _process
    _process = None
    _fail("Blender를 실행하지 못했습니다.")


class _Panel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("atlas_mixamo_panel")
        self.setWindowTitle("Mixamo")
        layout = QtWidgets.QVBoxLayout(self)
        self.button = QtWidgets.QPushButton("Mixamo로 보내기")
        self.button.clicked.connect(send_to_mixamo)
        self.rotation = QtWidgets.QComboBox()
        for label, value in ROTATIONS:
            self.rotation.addItem(label, value)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("정면 회전"))
        row.addWidget(self.rotation, 1)
        self.status = QtWidgets.QLabel("T/A 포즈의 사람형 캐릭터를 엽니다.")
        self.status.setWordWrap(True)
        layout.addWidget(self.button)
        layout.addLayout(row)
        layout.addWidget(self.status)
        layout.addStretch(1)

    def set_busy(self, busy: bool):
        self.button.setEnabled(not busy)
        if busy:
            self.status.setText("내보내는 중…")


def start_plugin():
    global _panel, _action
    _panel = _Panel()
    _widgets.append(sp_ui.add_dock_widget(_panel))
    _action = QAction("Mixamo로 보내기 (Atlas)")
    _action.triggered.connect(send_to_mixamo)
    sp_ui.add_action(sp_ui.ApplicationMenu.File, _action)
    _widgets.append(_action)


def close_plugin():
    global _panel, _action, _process
    if _process is not None:
        _process.kill()
        _process = None
    for widget in _widgets:
        try:
            sp_ui.delete_ui_element(widget)
        except Exception:
            pass
    _widgets.clear()
    _panel = _action = None

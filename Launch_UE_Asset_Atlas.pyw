"""Native Windows desktop app launcher for UE Asset Atlas (WebView2 via pywebview)."""

import os
import socket
import subprocess
import sys
import time
import webview

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
WEBSITE_DIR = os.path.join(APP_ROOT, "website")
ICO_PATH = os.path.join(APP_ROOT, "ue_asset_atlas.ico")
INSTALL_SCRIPT = os.path.join(APP_ROOT, "Tools", "install_dcc_bridges.ps1")
PORT = 4178
URL = f"http://127.0.0.1:{PORT}"


class AtlasBridgeApi:
    """Exposed to window.pywebview.api inside the UE Asset Atlas desktop app."""

    def install_dcc_bridges(self):
        if not os.path.isfile(INSTALL_SCRIPT):
            return {"ok": False, "message": f"설치 스크립트를 찾을 수 없습니다: {INSTALL_SCRIPT}"}
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            child_env = os.environ.copy()
            system_root = child_env.get("SystemRoot", r"C:\Windows")
            child_env["PSModulePath"] = os.path.join(
                system_root, "System32", "WindowsPowerShell", "v1.0", "Modules"
            )
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", INSTALL_SCRIPT],
                cwd=APP_ROOT,
                env=child_env,
                capture_output=True,
                text=True,
                timeout=300,
                creationflags=creation_flags,
            )
            if proc.returncode == 0:
                return {
                    "ok": True,
                    "message": "Blender add-ons installed and updated. If Blender was already open, restart it to load them. Enable the Painter Live Link once under Python > Plugins.",
                    "log": proc.stdout.strip(),
                }
            return {
                "ok": False,
                "message": f"설치 오류 (code {proc.returncode}): {(proc.stderr or proc.stdout).strip()[:200]}",
            }
        except Exception as exc:
            return {"ok": False, "message": f"실행 실패: {exc}"}

    def launch_unreal_ocean(self, quality: str = "Low"):
        ue_exe = r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"
        uproject = os.path.join(APP_ROOT, "UnrealHost", "AssetAtlasDesktop.uproject")
        quality_script = os.path.join(APP_ROOT, "Tools", "Set_Atlas_Quality.ps1")
        if not os.path.isfile(ue_exe) or not os.path.isfile(uproject):
            return {"ok": False, "message": "UE 5.8 또는 AssetAtlasDesktop.uproject를 찾을 수 없습니다."}
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        if os.path.isfile(quality_script):
            ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            subprocess.run(
                [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", quality_script, "-Quality", quality],
                cwd=APP_ROOT,
                creationflags=creation_flags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        args = [ue_exe, uproject, "-game", "-windowed", "-nosplash"]
        if quality == "Low":
            args.extend(["-ResX=960", "-ResY=540", "-dx11"])
        else:
            args.extend(["-ResX=1920", "-ResY=1080", "-dx12"])
        subprocess.Popen(args, cwd=os.path.dirname(uproject))
        return {"ok": True, "message": f"Unreal 5.8 Ocean ({quality}) 실행 중..."}


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _ensure_server():
    if _port_open(PORT):
        return
    py_exe = sys.executable.replace("pythonw.exe", "python.exe")
    if not os.path.isfile(py_exe):
        py_exe = "python"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    subprocess.Popen(
        [py_exe, "dev_server.py", "--port", str(PORT)],
        cwd=WEBSITE_DIR,
        creationflags=creation_flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _port_open(PORT):
            break
        time.sleep(0.1)


def main():
    _ensure_server()
    api = AtlasBridgeApi()
    webview.create_window(
        "UE Asset Atlas — BlackLion Asset Archive",
        URL,
        js_api=api,
        width=1360,
        height=880,
        min_size=(960, 640),
    )
    webview.start(icon=ICO_PATH if os.path.isfile(ICO_PATH) else None)


if __name__ == "__main__":
    main()


"""Loopback-only static server with content-hash manifests and Blender Bridge API."""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import socket
import subprocess
import sys
import tempfile
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


ROOT = Path(__file__).resolve().parent / "dist"
REPO_ROOT = Path(__file__).resolve().parent.parent
SHELL_FILES = ("app.js", "index.html", "modules.json", "runtime/activity.js", "runtime/frame-rate.js", "runtime/hot-reload.js", "runtime/preferences.js")

BLENDER_RECEIVER_PORT = 29877
PAINTER_LIVE_LINK_PORT = 29876
ALLOWED_BRIDGE_COMMANDS = {
    "send_to_painter",
    "bake_and_send",
    "pull_textures",
    "replace_instances",
    "select_all_instances",
    "send_to_unreal",
    "set_pref",
    "set_preview_channel",
    "focus_object",
    "open_pipeline_studio",
}
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"}


def digest(relative_path: str) -> str:
    data = (ROOT / relative_path).read_bytes()
    return hashlib.sha256(data).hexdigest()[:20]


def development_manifest() -> dict:
    source_manifest = json.loads((ROOT / "modules.json").read_text(encoding="utf-8"))
    modules = [{**definition, "hash": digest(relative_url(definition["src"]))} for definition in source_manifest.get("modules", [])]
    styles = [{**definition, "hash": digest(relative_url(definition["src"]))} for definition in source_manifest.get("styles", [])]
    return {
        "contractVersion": 1,
        "dev": True,
        "shellHash": hashlib.sha256("".join(digest(path) for path in SHELL_FILES).encode()).hexdigest()[:20],
        "modules": modules,
        "styles": styles,
    }


def relative_url(url: str) -> str:
    parsed = urlsplit(url)
    path = parsed.path
    if parsed.netloc or not (path.startswith("/modules/") or path == "/styles.css"):
        raise ValueError(f"Feature manifest URL is outside the local module and stylesheet paths: {url}")
    relative = Path(path.lstrip("/"))
    candidate = (ROOT / relative).resolve()
    if not candidate.is_relative_to(ROOT.resolve()) or not candidate.is_file():
        raise ValueError(f"Feature manifest path is missing or outside the static site: {url}")
    return relative.as_posix()


def _atlas_bridge_dir() -> Path:
    cfg = Path.home() / ".atlas_painter_bridge.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            export_dir = str(data.get("export_dir") or "").strip()
            if export_dir:
                return Path(export_dir)
        except Exception:
            pass
    return Path.home() / "Documents" / "AtlasPainterBridge"


def _tcp_port_open(port: int, timeout_s: float = 0.09) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout_s):
            return True
    except OSError:
        return False


def _query_blender_bridge(payload: dict, timeout_s: float = 2.0) -> dict:
    line = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
    with socket.create_connection(("127.0.0.1", BLENDER_RECEIVER_PORT), timeout=0.35) as sock:
        sock.settimeout(timeout_s)
        sock.sendall(line)
        chunks = []
        total = 0
        while total < 2_097_152:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
            total += len(data)
            if b"\n" in data:
                break
    raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
    return json.loads(raw)


def _detect_installed_blenders() -> list[dict]:
    found = []
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
    if pf.is_dir():
        for entry in pf.iterdir():
            exe = entry / "blender.exe"
            if exe.is_file():
                found.append({"label": entry.name, "exe": str(exe)})
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        p525 = Path(local_app) / "Programs" / "Blender Foundation" / "Blender 5.2.5" / "blender-5.2.5-windows-x64" / "blender.exe"
        if p525.is_file():
            found.append({"label": "Blender 5.2.5 Portable", "exe": str(p525)})
    found.sort(key=lambda item: item["label"], reverse=True)
    return found


def _read_json_file(path: Path):
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _discover_offline_artifacts(export_dir: Path) -> tuple[object, object, list[str]]:
    atlas_manifest = _read_json_file(export_dir / "atlas_roundtrip_manifest.json")
    newest_sp = None
    newest_mtime = -1.0
    tex_root = export_dir / "textures_from_painter"
    if tex_root.is_dir():
        for entry in tex_root.iterdir():
            cand = entry / "sp_roundtrip_manifest.json"
            if cand.is_file():
                mt = cand.stat().st_mtime
                if mt > newest_mtime:
                    newest_mtime = mt
                    newest_sp = cand
    sp_manifest = _read_json_file(newest_sp) if newest_sp else None
    scan_dir = newest_sp.parent if newest_sp else tex_root
    images = []
    if scan_dir.is_dir():
        for entry in scan_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() in ALLOWED_IMAGE_EXTS:
                images.append(str(entry))
                if len(images) >= 16:
                    break
    return atlas_manifest, sp_manifest, images


def blender_bridge_status() -> dict:
    export_dir = _atlas_bridge_dir()
    painter_live = _tcp_port_open(PAINTER_LIVE_LINK_PORT)
    installed = _detect_installed_blenders()
    try:
        live_state = _query_blender_bridge({"action": "get_atlas_state"}, timeout_s=1.8)
        return {
            "ok": True,
            "blender_connected": True,
            "painter_live_link": painter_live,
            "export_dir": str(export_dir),
            "installed_blenders": installed,
            "blender_state": live_state,
        }
    except Exception:
        atlas_manifest, sp_manifest, images = _discover_offline_artifacts(export_dir)
        return {
            "ok": True,
            "blender_connected": False,
            "painter_live_link": painter_live,
            "export_dir": str(export_dir),
            "installed_blenders": installed,
            "atlas_manifest": atlas_manifest,
            "sp_manifest": sp_manifest,
            "discovered_images": images,
        }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def guess_type(self, path):
        ext = Path(path).suffix.lower()
        if ext == ".wasm":
            return "application/wasm"
        if ext == ".tga":
            return "image/x-tga"
        if ext == ".zip":
            return "application/zip"
        return mimetypes.guess_type(path)[0] or super().guess_type(path)

    def _run_side_panel_ctl(self, args: list[str]) -> dict:
        if os.name != "nt":
            return {"ok": False, "message": "Windows Side Panel은 Windows 전용입니다."}
        script = REPO_ROOT / "Tools" / "WindowsSidePanel" / "side_panel_ctl.ps1"
        if not script.is_file():
            return {"ok": False, "message": f"제어 스크립트를 찾지 못했습니다: {script}"}
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=120,
                creationflags=creation_flags,
            )
            txt = proc.stdout.strip()
            if txt.startswith("{"):
                return json.loads(txt)
            detail = proc.stderr.strip() or txt or f"exit code {proc.returncode}"
            return {"ok": False, "message": detail}
        except Exception as exc:
            return {"ok": False, "message": f"실행 실패: {exc}"}

    def _ensure_side_panel_zip(self, rebuild: bool = False) -> Path | None:
        zip_path = ROOT / "downloads" / "UE-Asset-Atlas-SidePanel-Windows.zip"
        if zip_path.is_file() and not rebuild:
            return zip_path
        self._run_side_panel_ctl(["-Action", "build_zip"])
        return zip_path if zip_path.is_file() else None

    def _send_json(self, payload: dict | list, status: int = 200, no_store: bool = True) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if no_store:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlsplit(self.path)
        path_only = parsed.path

        if path_only == "/__dev__/manifest":
            try:
                body = json.dumps(development_manifest(), separators=(",", ":")).encode()
            except OSError as error:
                body = json.dumps({"error": str(error)}).encode()
                self.send_response(500)
            else:
                self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path_only == "/__api/blender_bridge/status":
            self._send_json(blender_bridge_status())
            return

        if path_only == "/__api/blender_bridge/image":
            params = parse_qs(parsed.query)
            raw_path = unquote((params.get("path") or [""])[0])
            export_dir = _atlas_bridge_dir().resolve()
            candidate = Path(raw_path).resolve() if raw_path else None
            if (
                candidate
                and candidate.suffix.lower() in ALLOWED_IMAGE_EXTS
                and candidate.is_file()
                and candidate.is_relative_to(export_dir)
            ):
                data = candidate.read_bytes()
                ctype = self.guess_type(str(candidate)) or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_error(404, "Image not found")
            return

        if path_only == "/__api/blender_bridge/open_export_dir":
            export_dir = _atlas_bridge_dir()
            export_dir.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", str(export_dir)])
            self._send_json({"ok": True, "export_dir": str(export_dir)})
            return

        if path_only == "/__api/blender_bridge/launch_blender":
            params = parse_qs(parsed.query)
            requested = unquote((params.get("exe") or [""])[0])
            installed = _detect_installed_blenders()
            target = next((item for item in installed if item["exe"].lower() == requested.lower()), installed[0] if installed else None)
            if not target:
                self._send_json({"ok": False, "message": "설치된 Blender를 찾지 못했습니다."})
                return
            try:
                subprocess.Popen([target["exe"]])
                self._send_json({"ok": True, "message": f"{target['label']} 실행 요청됨"})
            except OSError as exc:
                self._send_json({"ok": False, "message": f"실행 실패: {exc}"})
            return

        if path_only == "/__api/blender_bridge/sync_addons":
            self._handle_sync_addons()
            return

        if path_only == "/__api/side_panel/status":
            self._send_json(self._run_side_panel_ctl(["-Action", "status"]))
            return

        if path_only == "/__api/ai_pov_hud/status":
            params = parse_qs(parsed.query)
            sid = self._safe_pov_session_id((params.get("session_id") or [""])[0])
            args = ["--status"] + (["--session-id", sid] if sid else [])
            self._send_json(self._run_ai_pov_hud(args))
            return

        if path_only == "/__api/ai_pov_hud/history":
            params = parse_qs(parsed.query)
            include_all = (params.get("all") or [""])[0].lower() in {"1", "true"}
            args = ["--history"] + (["--history-all"] if include_all else [])
            self._send_json(self._run_ai_pov_hud(args))
            return

        if path_only == "/__api/ai_pov_hud/history_preview":
            params = parse_qs(parsed.query)
            entry_id = self._safe_pov_history_id((params.get("id") or params.get("file") or [""])[0])
            img_path = self._resolve_pov_history_image(entry_id)
            if not img_path:
                self.send_error(404, "AI POV history image not found")
                return
            data = img_path.read_bytes()
            ctype = self.guess_type(str(img_path)) or "image/webp"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path_only == "/__api/presentation/status":
            self._send_json(self._run_presentation_hub(["--action", "status"]))
            return

        if path_only == "/__api/presentation/preview":
            params = parse_qs(parsed.query)
            raw_path = unquote((params.get("path") or [""])[0])
            allowed = self._validate_presentation_preview(raw_path)
            if not allowed:
                self.send_error(404, "Presentation preview not found")
                return
            data = allowed.read_bytes()
            ctype = self.guess_type(str(allowed)) or "image/png"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path_only == "/__api/ai_pov_hud/preview":
            params = parse_qs(parsed.query)
            sid = self._safe_pov_session_id((params.get("session_id") or [""])[0])
            local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            base_dir = Path(local_app) / "UEAssetAtlas"
            img_path = (base_dir / "sessions" / f"{sid}.latest.png") if sid else (base_dir / "ai_pov_hud_latest.png")
            if sid and not img_path.is_file():
                self._run_ai_pov_hud(["--status", "--session-id", sid])
            if not img_path.is_file():
                self.send_error(404, "No AI POV preview image yet")
                return
            data = img_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path_only == "/__api/side_panel/download":
            params = parse_qs(parsed.query)
            rebuild = (params.get("rebuild") or [""])[0].lower() in {"1", "true"}
            zip_path = self._ensure_side_panel_zip(rebuild=rebuild)
            if not zip_path or not zip_path.is_file():
                self._send_json({"ok": False, "message": "Windows Side Panel 패키지 생성 실패"}, status=500)
                return
            data = zip_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", 'attachment; filename="UE-Asset-Atlas-SidePanel-Windows.zip"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        super().do_GET()

    @staticmethod
    def _safe_pov_session_id(raw: object) -> str:
        text = str(raw or "").strip()
        if not text or text.lower() == "auto":
            return ""
        cleaned = "".join(c if (c.isalnum() or c in "_-") else "_" for c in text).strip("_")
        return cleaned[:72]

    @staticmethod
    def _safe_pov_history_id(raw: object) -> str:
        text = str(raw or "").strip()
        if not text or ".." in text or "/" in text or "\\" in text:
            return ""
        cleaned = "".join(c for c in text if c.isalnum() or c in "_-.")
        return cleaned[:128]

    @staticmethod
    def _resolve_pov_history_image(entry_id: str) -> Path | None:
        if not entry_id:
            return None
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        hist_dir = (Path(local_app) / "UEAssetAtlas" / "history").resolve()
        if not hist_dir.is_dir():
            return None
        idx_file = hist_dir / "history_index.json"
        if idx_file.is_file():
            try:
                data = json.loads(idx_file.read_text(encoding="utf-8"))
                for item in data.get("items") or []:
                    if isinstance(item, dict) and (item.get("id") == entry_id or item.get("filename") == entry_id):
                        cand = (hist_dir / str(item.get("filename") or "")).resolve()
                        if cand.is_file() and cand.is_relative_to(hist_dir) and cand.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}:
                            return cand
            except Exception:
                pass
        for ext in ("", ".webp", ".jpg", ".jpeg", ".png"):
            cand = (hist_dir / (entry_id if (not ext or entry_id.lower().endswith(ext)) else f"{entry_id}{ext}")).resolve()
            if cand.is_file() and cand.is_relative_to(hist_dir) and cand.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}:
                return cand
        return None

    @classmethod
    def _build_pov_args(cls, base_flag: str, payload: dict) -> list[str]:
        args = [base_flag]
        sid = cls._safe_pov_session_id(payload.get("session_id"))
        if sid:
            args.extend(["--session-id", sid])
        target_sid = cls._safe_pov_session_id(payload.get("target_session_id"))
        if target_sid:
            args.extend(["--target-session-id", target_sid])
        watch_mode = str(payload.get("watch_mode") or "").strip().lower()
        if watch_mode in {"auto", "single", "multi"}:
            args.extend(["--mode", watch_mode])
        if payload.get("pin") is True:
            args.append("--pin")
        elif payload.get("pin") is False:
            args.append("--unpin")
        if payload.get("minimized") is True:
            args.append("--minimized")
        elif payload.get("minimized") is False:
            args.append("--no-minimized")
        preset = str(payload.get("preset") or "").strip().lower()
        if preset in {"bottom-left", "bottom-right", "top-left", "top-right", "cascade", "custom"}:
            args.extend(["--preset", preset])
        if isinstance(payload.get("x"), (int, float)) and isinstance(payload.get("y"), (int, float)):
            args.extend(["--x", str(int(payload["x"])), "--y", str(int(payload["y"]))])
        return args

    def _run_ai_pov_hud(self, args: list[str]) -> dict:
        script = REPO_ROOT / "Tools" / "ai_pov_hud.py"
        if not script.is_file():
            return {"ok": False, "message": f"ai_pov_hud.py를 찾지 못했습니다: {script}"}
        try:
            proc = subprocess.run(
                [sys.executable, str(script), *args],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=12,
            )
            out = (proc.stdout or "").strip()
            if out.startswith("{"):
                return json.loads(out)
            err = (proc.stderr or out or "unknown error").strip()
            return {"ok": False, "message": err}
        except Exception as exc:
            return {"ok": False, "message": f"AI POV HUD 실행 오류: {exc}"}

    def _run_presentation_hub(self, args: list[str], timeout_s: int = 300) -> dict:
        script = REPO_ROOT / "Tools" / "presentation_hub.py"
        if not script.is_file():
            return {"ok": False, "message": f"presentation_hub.py를 찾지 못했습니다: {script}"}
        try:
            proc = subprocess.run(
                [sys.executable, str(script), *args],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            out = (proc.stdout or "").strip()
            if out.startswith("{"):
                return json.loads(out)
            err = (proc.stderr or out or "unknown error").strip()
            return {"ok": False, "message": err}
        except Exception as exc:
            return {"ok": False, "message": f"3D 발표자료 도구 실행 오류: {exc}"}

    def _validate_presentation_preview(self, raw_path: str) -> Path | None:
        if not raw_path or not raw_path.strip():
            return None
        try:
            cand = Path(raw_path).resolve()
        except OSError:
            return None
        if not cand.is_file() or cand.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            return None
        home = Path.home()
        allowed_roots = [
            (home / "Documents" / "Unreal Projects" / "AtlasThirdPerson" / "Presentation").resolve(),
            (home / "Documents" / "Codex").resolve(),
            (home / "Documents" / "AtlasPresentations").resolve(),
        ]
        if any(cand == root or cand.is_relative_to(root) for root in allowed_roots):
            return cand
        return None

    def _handle_sync_addons(self) -> None:
        script = REPO_ROOT / "Tools" / "painter_parity" / "sync_and_verify_hashes.py"
        if not script.is_file():
            self._send_json({"ok": False, "message": f"동기화 스크립트를 찾지 못했습니다: {script}"})
            return
        try:
            proc = subprocess.run(["python", str(script)], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                self._send_json({"ok": True, "message": f"Blender 5.0/5.2/5.3/5.2.5 Portable 애드온 동기화 및 해시 검증 완료\n{proc.stdout.strip()}"})
            else:
                self._send_json({"ok": False, "message": f"동기화 오류: {proc.stderr.strip() or proc.stdout.strip()}"})
        except Exception as exc:
            self._send_json({"ok": False, "message": f"동기화 실패: {exc}"})

    def do_POST(self):
        parsed = urlsplit(self.path)
        path_only = parsed.path
        length = int(self.headers.get("Content-Length") or "0")
        raw_body = self.rfile.read(min(max(length, 0), 262144)) if length > 0 else b"{}"

        if path_only == "/__api/blender_bridge/sync_addons":
            self._handle_sync_addons()
            return

        if path_only == "/__api/ai_pov_hud/launch":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            self._send_json(self._run_ai_pov_hud(self._build_pov_args("--launch", payload)))
            return

        if path_only == "/__api/ai_pov_hud/stop":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            args = ["--stop"]
            sid = self._safe_pov_session_id(payload.get("session_id"))
            if sid:
                args.extend(["--session-id", sid])
            elif payload.get("all"):
                args.append("--all")
            self._send_json(self._run_ai_pov_hud(args))
            return

        if path_only == "/__api/ai_pov_hud/launch_multi":
            self._send_json(self._run_ai_pov_hud(["--launch-multi"]))
            return

        if path_only == "/__api/ai_pov_hud/history_cleanup":
            self._send_json(self._run_ai_pov_hud(["--cleanup-history"]))
            return

        if path_only == "/__api/ai_pov_hud/history_clear":
            self._send_json(self._run_ai_pov_hud(["--clear-history"]))
            return

        if path_only == "/__api/ai_pov_hud/control":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                self._send_json({"ok": False, "message": "유효하지 않은 JSON 요청입니다."}, status=400)
                return
            if not isinstance(payload, dict):
                payload = {}
            action = str(payload.get("action") or "").strip().lower()
            action_flag_map = {
                "hide": "--hide",
                "show": "--show",
                "minimize": "--minimize",
                "restore": "--restore",
                "toggle_minimize": "--toggle-minimize",
                "pin": "--configure",
                "unpin": "--configure",
                "set_mode": "--configure",
                "configure": "--configure",
                "move": "--configure",
            }
            if action == "pin":
                payload = {**payload, "pin": True}
            elif action == "unpin":
                payload = {**payload, "pin": False}
            flag = action_flag_map.get(action)
            if not flag:
                self._send_json({"ok": False, "message": f"지원하지 않는 HUD 제어 액션입니다: {action}"}, status=400)
                return
            self._send_json(self._run_ai_pov_hud(self._build_pov_args(flag, payload)))
            return

        if path_only == "/__api/presentation/generate":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                self._send_json({"ok": False, "message": "유효하지 않은 JSON 요청입니다."}, status=400)
                return
            if not isinstance(payload, dict):
                payload = {}
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
                    json.dump(payload, tf, ensure_ascii=False)
                    tmp_path = tf.name
                self._send_json(self._run_presentation_hub(["--action", "generate", "--request-file", tmp_path], timeout_s=300))
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
            return

        if path_only == "/__api/presentation/open":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                payload = {}
            target = str(payload.get("target") or "") if isinstance(payload, dict) else ""
            self._send_json(self._run_presentation_hub(["--action", "open", "--target", target], timeout_s=20))
            return

        if path_only in {"/__api/side_panel/install", "/__api/side_panel/configure", "/__api/side_panel/uninstall"}:
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                self._send_json({"ok": False, "message": "유효하지 않은 JSON 요청입니다."}, status=400)
                return
            if not isinstance(payload, dict):
                payload = {}
            if path_only.endswith("/uninstall"):
                self._send_json(self._run_side_panel_ctl(["-Action", "uninstall"]))
                return
            action = "install" if path_only.endswith("/install") else "configure"
            args = ["-Action", action]
            mode = str(payload.get("mode") or "")
            if mode in {"always_visible", "dock_autohide", "stardesk_guard"}:
                args.extend(["-Mode", mode])
            edge = str(payload.get("edge") or "")
            if edge in {"left", "right", "top", "bottom"}:
                args.extend(["-Edge", edge])
            if "side_autohide" in payload and payload["side_autohide"] is not None:
                args.extend(["-SideAutoHide", "true" if payload["side_autohide"] else "false"])
            if action == "install":
                if payload.get("install_yasb"):
                    args.append("-InstallYasb")
                if payload.get("start_yasb"):
                    args.append("-StartYasb")
                if payload.get("start_daemon", True):
                    args.append("-StartDaemon")
            else:
                if "taskbar_autohide" in payload and payload["taskbar_autohide"] is not None:
                    args.extend(["-TaskbarAutoHide", "true" if payload["taskbar_autohide"] else "false"])
                yasb_act = str(payload.get("yasb_action") or "")
                if yasb_act in {"install", "start", "stop", "reload", "enable-autostart", "disable-autostart"}:
                    args.extend(["-YasbAction", yasb_act])
                daemon_act = str(payload.get("daemon_action") or "")
                if daemon_act in {"start", "stop", "restart"}:
                    args.extend(["-DaemonAction", daemon_act])
            self._send_json(self._run_side_panel_ctl(args))
            return

        if path_only == "/__api/blender_bridge/exec":
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "유효하지 않은 JSON 본문입니다."}, status=400)
                return
            cmd = str(payload.get("command") or "")
            if not isinstance(payload, dict) or cmd not in ALLOWED_BRIDGE_COMMANDS:
                self._send_json({"ok": False, "error": "유효하지 않은 Blender 브릿지 명령입니다."}, status=400)
                return
            payload["action"] = "exec_atlas_command"
            try:
                resp = _query_blender_bridge(payload, timeout_s=45.0)
                self._send_json(resp)
            except Exception as exc:
                self._send_json({"ok": False, "blender_connected": False, "error": f"Blender bridge offline: {exc}"})
            return

        self.send_error(404, "Not found")

    def end_headers(self):
        path_only = urlsplit(self.path).path
        if path_only != "/__dev__/manifest" and not path_only.startswith("/__api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Loopback only; do not expose the development server to a network.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("The hot-reload server may bind only to loopback.")
    if not ROOT.is_dir():
        parser.error(f"Static site directory not found: {ROOT}")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"UE Asset Atlas dev server: http://{args.host}:{server.server_address[1]}/?dev=1", flush=True)
    print("Hot reload is enabled for this local browser session. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nStopping local development server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

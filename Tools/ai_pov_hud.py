"""
AI POV Cam — Multi-Session Game-Style PiP HUD & Snapshot Extractor.

Watches:
1. Claude Code session logs (~/.claude/projects/*/*.jsonl) for base64 image blocks,
   tool_result screenshots, and referenced screenshot/image file paths.
2. Antigravity recent brain workspaces (~/.gemini/antigravity/brain/*) for browser
   captures, uploaded/scratch images, and transcript image references.
3. Recent system screenshots (~/Pictures/Screenshots) as a fresh capture fallback.

Supports three explicit watch modes:
- single: Lock strictly to one chosen session/file (never flickers between AIs).
- multi:  2x2 Multi-Live Grid inside one HUD window (or launch independent windows for all active sessions).
- auto:   Follow the newest active AI session with clear source + file identity.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
ANTIGRAVITY_BRAIN = Path.home() / ".gemini" / "antigravity" / "brain"
CODEX_SESSIONS = Path.home() / ".codex" / "sessions"
BBS_REGISTRY_FILE = (
    Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    / "OnlyChat"
    / "bigbrother-machine"
    / "machine-registry-v1.json"
)
PICTURES_SCREENSHOTS = Path.home() / "Pictures" / "Screenshots"

STATE_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "UEAssetAtlas"
STATE_FILE = STATE_DIR / "ai_pov_hud_state.json"
LATEST_IMAGE_FILE = STATE_DIR / "ai_pov_hud_latest.png"
PID_FILE = STATE_DIR / "ai_pov_hud.pid"

HUD_VERSION = "2026-12-16-v2"
ACTIVE_WINDOW_SEC = 20.0
TASK_LOG_ACTIVE_WINDOW_SEC = 25.0
ENABLE_LIVE_PROCESS_SCAN = True
_PROCESS_SCAN_CACHE: dict[str, Any] = {"ts": 0.0, "codex": {}}
_BBS_CACHE: dict[str, Any] = {"path": "", "mtime": 0.0, "size": -1, "tasks": []}
CCTV_IDLE_GRACE_SEC = 60.0
CCTV_SLOT_COUNT = 4
IMAGE_SWAP_COOLDOWN_SEC = 1.8
IMAGE_LOSS_GRACE_POLLS = 4
AUTO_SESSION_SWITCH_DEBOUNCE_SEC = 3.0
AUTO_HIDE_GRACE_SEC = 5.0
RECENT_CAPTURE_SEC = 600.0
HISTORY_WINDOW_SEC = 3600.0
HISTORY_RETENTION_SEC = 3 * 24 * 3600.0
HISTORY_MAX_W = 640
HISTORY_MAX_H = 360
HISTORY_WEBP_QUALITY = 72
HISTORY_MAX_ITEMS = 600
POLL_MS = 1000
CMD_POLL_MS = 250
TAIL_BYTES = 524288
PIP_W = 340
PIP_H = 191
MULTI_TILE_W = 264
MULTI_TILE_H = 136
FULL_W = 364
FULL_H = 398
MULTI_W = 596
MULTI_H = 548
COMPACT_W = 460
COMPACT_H = 48
HISTORY_DRAWER_H = 96
MIN_SINGLE_W = 280
MIN_SINGLE_H = 260
MIN_MULTI_W = 420
MIN_MULTI_H = 340
MIN_COMPACT_W = 260
RESIZE_EDGE_PX = 5
RESIZE_CORNER_PX = 11
FADE_STEP_MS = 16
FADE_IN_DURATION_MS = 180
FADE_OUT_DURATION_MS = 150
FADE_TRANSITION_MS = 130
HUD_ALPHA_MAX = 1.0
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
PLACEMENT_PRESETS = {"bottom-left", "bottom-right", "top-left", "top-right", "cascade", "custom"}
WATCH_MODES = {"auto", "single", "multi"}

_WIN_PATH_RE = re.compile(
    r'(?:file:///+)?([A-Za-z]:[/\\][^\r\n"\'<>|*?\x00]+\.(?:png|jpg|jpeg|webp|bmp|gif))',
    re.IGNORECASE,
)
_POSIX_PATH_RE = re.compile(
    r'(?<![A-Za-z0-9_:])(/[^\r\n"\'<>|*?\x00\s]+\.(?:png|jpg|jpeg|webp|bmp|gif))',
    re.IGNORECASE,
)


@dataclass
class ExtractedImage:
    source: str
    origin_kind: str  # "base64" | "file"
    image_id: str
    label: str
    mtime: float
    raw_bytes: bytes | None = None
    file_path: Path | None = None
    media_type: str = "image/png"


@dataclass
class PovSnapshot:
    active: bool
    source: str
    title: str
    detail: str
    activity_mtime: float
    session_file: str
    image: ExtractedImage | None = None
    session_id: str = ""
    label: str = ""
    file_name: str = ""
    project_name: str = ""


@dataclass
class PovSessionInfo:
    session_id: str
    source: str
    label: str
    title: str
    detail: str
    active: bool
    activity_mtime: float
    session_file: str
    image: ExtractedImage | None = None
    file_name: str = ""
    project_name: str = ""


def normalize_session_id(session_id: str | None) -> str:
    """Normalize a session ID into a safe single-segment identifier ('' for auto)."""
    if not session_id:
        return ""
    raw = str(session_id).strip()
    if not raw or raw.lower() == "auto":
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_")
    return cleaned[:72]


def normalize_watch_mode(mode: str | None, session_id: str = "") -> str:
    m = str(mode or "").strip().lower()
    if m in WATCH_MODES:
        return m
    return "single" if normalize_session_id(session_id) else "auto"


def _sessions_dir() -> Path:
    return STATE_DIR / "sessions"


def _config_file() -> Path:
    return STATE_DIR / "ai_pov_hud_config.json"


def _cctv_slots_file() -> Path:
    return STATE_DIR / "ai_pov_cctv_slots.json"


def _pid_file(session_id: str = "") -> Path:
    sid = normalize_session_id(session_id)
    if not sid:
        return PID_FILE
    return _sessions_dir() / f"{sid}.pid"


def _state_file(session_id: str = "") -> Path:
    sid = normalize_session_id(session_id)
    if not sid:
        return STATE_FILE
    return _sessions_dir() / f"{sid}.state.json"


def _cmd_file(session_id: str = "") -> Path:
    sid = normalize_session_id(session_id)
    if not sid:
        return STATE_DIR / "ai_pov_hud.cmd.json"
    return _sessions_dir() / f"{sid}.cmd.json"


def _image_file(session_id: str = "") -> Path:
    sid = normalize_session_id(session_id)
    if not sid:
        return LATEST_IMAGE_FILE
    return _sessions_dir() / f"{sid}.latest.png"


def _history_dir() -> Path:
    return STATE_DIR / "history"


def _history_index_file() -> Path:
    return _history_dir() / "history_index.json"


def _is_ignored_pov_image(path: Path) -> bool:
    """Ignore HUD's own cached previews, temp artifacts, and saved history thumbnails."""
    low_name = path.name.lower()
    if low_name.startswith("ai_pov_hud_latest") or ".tmp." in low_name or low_name.endswith(".tmp"):
        return True
    try:
        resolved_str = os.path.normcase(os.path.abspath(str(path)))
        for root in (_history_dir(), _sessions_dir()):
            root_str = os.path.normcase(os.path.abspath(str(root)))
            if resolved_str == root_str or resolved_str.startswith(root_str + os.sep):
                return True
        if resolved_str == os.path.normcase(os.path.abspath(str(LATEST_IMAGE_FILE))):
            return True
    except OSError:
        pass
    return False


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def _safe_read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


class DuplicateHudInstanceError(RuntimeError):
    """Raised when another HUD instance already owns the single-instance mutex."""


class SingleInstanceMutex:
    """Windows Named Mutex guard ensuring at most one HUD instance per key."""

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, session_id: str = "") -> None:
        sid = normalize_session_id(session_id)
        key = sid or "auto"
        self.mutex_name = f"Local\\AtlasAiPovHud_{key}"
        self.handle: int | None = None
        self.acquired = False
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            kernel32.SetLastError(0)
            handle = kernel32.CreateMutexW(None, False, self.mutex_name)
            last_err = kernel32.GetLastError()
            if handle:
                if last_err == self.ERROR_ALREADY_EXISTS:
                    kernel32.CloseHandle(handle)
                    self.handle = None
                    self.acquired = False
                else:
                    self.handle = int(handle)
                    self.acquired = True
            else:
                self.acquired = False
        else:
            self.acquired = True

    def release(self) -> None:
        if os.name == "nt" and self.handle:
            kernel32 = ctypes.windll.kernel32
            try:
                kernel32.ReleaseMutex(self.handle)
            except Exception:
                pass
            try:
                kernel32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None
            self.acquired = False


def _cleanup_duplicate_hud_processes(session_id: str = "", exclude_pid: int | None = None) -> int:
    """Terminate any lingering ai_pov_hud.py processes for the same session key."""
    if os.name != "nt":
        return 0
    sid = normalize_session_id(session_id)
    self_pid = os.getpid()
    ps_script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" "
        "| Where-Object { $_.CommandLine -like '*ai_pov_hud.py*' } "
        "| Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return 0
        raw = json.loads(res.stdout.strip())
        procs = raw if isinstance(raw, list) else [raw]
    except Exception:
        return 0

    killed = 0
    for proc in procs:
        if not isinstance(proc, dict):
            continue
        pid = int(proc.get("ProcessId") or 0)
        cmd = str(proc.get("CommandLine") or "")
        if pid <= 0 or pid == self_pid or (exclude_pid is not None and pid == exclude_pid):
            continue
        if any(flag in cmd for flag in ("--status", "--once-json", "--stop", "--history", "--cleanup-history", "--clear-history", "--launch", "--hide", "--show", "--minimize", "--restore", "--configure")):
            continue
        m = re.search(r"--session-id(?:=|\s+)([^\s\"']+)", cmd)
        proc_sid = normalize_session_id(m.group(1)) if m else ""
        if proc_sid != sid:
            continue
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=3)
            killed += 1
        except Exception:
            pass
    return killed


def is_pid_alive(pid: int) -> bool:
    """Check whether a Windows/POSIX process ID is still running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_running_pid(session_id: str = "") -> int | None:
    pid_path = _pid_file(session_id)
    if not pid_path.is_file():
        return None
    try:
        raw = pid_path.read_text(encoding="utf-8").strip()
        pid = int(raw.splitlines()[0].strip())
    except Exception:
        return None
    if is_pid_alive(pid):
        return pid
    try:
        pid_path.unlink(missing_ok=True)
    except OSError:
        pass
    return None


def list_running_windows() -> list[dict[str, Any]]:
    """Return all currently alive HUD windows (auto + per-session)."""
    windows: list[dict[str, Any]] = []
    auto_pid = read_running_pid("")
    if auto_pid is not None:
        st = _safe_read_json(_state_file(""))
        windows.append(
            {
                "session_id": st.get("session_id") or "",
                "key": "auto",
                "pid": auto_pid,
                "watch_mode": st.get("watch_mode") or "auto",
                "visible": bool(st.get("visible", True)),
                "minimized": bool(st.get("minimized", False)),
                "hidden": bool(st.get("hidden", False)),
                "pinned": bool(st.get("pinned", False)),
                "position": st.get("position"),
                "preset": st.get("preset") or "bottom-left",
                "source": st.get("source") or "",
                "label": st.get("label") or "",
                "file_name": st.get("file_name") or "",
                "title": st.get("title") or "",
            }
        )
    sdir = _sessions_dir()
    if sdir.is_dir():
        for p in sorted(sdir.glob("*.pid")):
            sid = p.stem
            pid = read_running_pid(sid)
            if pid is None:
                continue
            st = _safe_read_json(_state_file(sid))
            windows.append(
                {
                    "session_id": sid,
                    "key": sid,
                    "pid": pid,
                    "watch_mode": st.get("watch_mode") or "single",
                    "visible": bool(st.get("visible", True)),
                    "minimized": bool(st.get("minimized", False)),
                    "hidden": bool(st.get("hidden", False)),
                    "pinned": bool(st.get("pinned", False)),
                    "position": st.get("position"),
                    "preset": st.get("preset") or "cascade",
                    "source": st.get("source") or "",
                    "label": st.get("label") or "",
                    "file_name": st.get("file_name") or "",
                    "title": st.get("title") or "",
                }
            )
    return windows


def load_all_window_configs() -> dict[str, Any]:
    data = _safe_read_json(_config_file())
    windows = data.get("windows")
    return windows if isinstance(windows, dict) else {}


def load_window_config(session_id: str = "") -> dict[str, Any]:
    key = normalize_session_id(session_id) or "auto"
    windows = load_all_window_configs()
    entry = windows.get(key)
    return dict(entry) if isinstance(entry, dict) else {}


def save_window_config(session_id: str = "", **updates: Any) -> dict[str, Any]:
    key = normalize_session_id(session_id) or "auto"
    cfg = _safe_read_json(_config_file())
    windows = cfg.get("windows")
    if not isinstance(windows, dict):
        windows = {}
    entry = dict(windows.get(key)) if isinstance(windows.get(key), dict) else {}
    for k, v in updates.items():
        if v is not None:
            entry[k] = v
    entry["updated_at"] = round(time.time(), 3)
    windows[key] = entry
    cfg["windows"] = windows
    try:
        _atomic_write_json(_config_file(), cfg)
    except OSError:
        pass
    return entry


def get_virtual_screen_bounds(fallback_w: int = 1920, fallback_h: int = 1080) -> tuple[int, int, int, int]:
    """Return (vx, vy, vw, vh) for virtual desktop bounds."""
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            vx = int(user32.GetSystemMetrics(76))
            vy = int(user32.GetSystemMetrics(77))
            vw = int(user32.GetSystemMetrics(78))
            vh = int(user32.GetSystemMetrics(79))
            if vw > 0 and vh > 0:
                return vx, vy, vw, vh
        except Exception:
            pass
    return 0, 0, fallback_w, fallback_h


def compute_preset_position(
    preset: str,
    screen_w: int,
    screen_h: int,
    win_w: int,
    win_h: int,
    slot_index: int = 0,
) -> tuple[int, int]:
    """Compute screen coordinates for a named placement preset."""
    norm = (preset or "bottom-left").strip().lower()
    if norm == "bottom-right":
        return max(18, screen_w - win_w - 18), max(20, screen_h - win_h - 56)
    if norm == "top-left":
        return 18, 44
    if norm == "top-right":
        return max(18, screen_w - win_w - 18), 24
    if norm == "cascade":
        col = max(0, slot_index) % 3
        row = max(0, slot_index) // 3
        x = min(max(18, 18 + col * (win_w + 14)), max(18, screen_w - win_w - 18))
        y = max(20, screen_h - win_h - 56 - row * 52)
        return x, y
    return 18, max(20, screen_h - win_h - 56)


def clamp_to_virtual_screen(x: int, y: int, win_w: int, win_h: int, bounds: tuple[int, int, int, int] | None = None) -> tuple[int, int]:
    """Ensure at least the HUD header remains reachable within virtual screen bounds."""
    vx, vy, vw, vh = bounds or get_virtual_screen_bounds()
    min_x = vx - max(0, win_w - 80)
    max_x = vx + vw - 80
    min_y = vy
    max_y = vy + vh - 40
    cx = max(min_x, min(int(x), max_x))
    cy = max(min_y, min(int(y), max_y))
    return cx, cy


def resolve_mode_window_size(
    cfg: dict[str, Any],
    watch_mode: str,
    minimized: bool = False,
    history_open: bool = False,
    bounds: tuple[int, int, int, int] | None = None,
) -> tuple[int, int]:
    """Resolve persisted custom or default (width, height) for the given HUD mode."""
    _vx, _vy, vw, vh = bounds or get_virtual_screen_bounds()
    max_w = max(MIN_MULTI_W, vw - 24)
    max_h = max(MIN_MULTI_H, vh - 40)
    if minimized:
        cw_raw = cfg.get("compact_width")
        if isinstance(cw_raw, (int, float)) and int(cw_raw) > 0:
            cw = max(MIN_COMPACT_W, min(int(cw_raw), max_w))
            return cw, COMPACT_H
        return COMPACT_W, COMPACT_H

    is_multi = str(watch_mode or "").strip().lower() == "multi"
    mode_key = "multi" if is_multi else "single"
    def_w, def_h = (MULTI_W, MULTI_H) if is_multi else (FULL_W, FULL_H)
    min_w, min_h = (MIN_MULTI_W, MIN_MULTI_H) if is_multi else (MIN_SINGLE_W, MIN_SINGLE_H)

    base_w, base_h = def_w, def_h
    custom_sizes = cfg.get("custom_sizes")
    if isinstance(custom_sizes, dict):
        entry = custom_sizes.get(mode_key)
        if isinstance(entry, dict):
            ew, eh = entry.get("width"), entry.get("height")
            if isinstance(ew, (int, float)) and isinstance(eh, (int, float)):
                base_w = max(min_w, min(int(ew), max_w))
                base_h = max(min_h, min(int(eh), max_h))

    extra_h = HISTORY_DRAWER_H if history_open else 0
    return base_w, min(max_h, base_h + extra_h)


def compute_dynamic_viewport_sizes(
    win_w: int,
    win_h: int,
    watch_mode: str,
    history_open: bool = False,
) -> tuple[int, int, int, int]:
    """Compute (pip_w, pip_h, tile_w, tile_h) from the current outer HUD window dimensions."""
    extra_h = HISTORY_DRAWER_H if history_open else 0
    pip_w = max(200, int(win_w) - 24)
    pip_h = max(100, int(win_h) - 228 - extra_h)
    tile_w = max(140, (int(win_w) - 68) // 2)
    tile_h = max(78, (int(win_h) - 296 - extra_h) // 2)
    return pip_w, pip_h, tile_w, tile_h


def resolve_window_position(
    session_id: str,
    screen_w: int,
    screen_h: int,
    win_w: int,
    win_h: int,
    x: int | None = None,
    y: int | None = None,
    preset: str | None = None,
) -> tuple[int, int, str]:
    """Resolve initial window (x, y, preset) from explicit args, saved config, or default."""
    cfg = load_window_config(session_id)
    bounds = get_virtual_screen_bounds(screen_w, screen_h)

    if x is not None and y is not None:
        cx, cy = clamp_to_virtual_screen(x, y, win_w, win_h, bounds)
        return cx, cy, preset or "custom"

    if preset and preset in PLACEMENT_PRESETS and preset != "custom":
        slot = len(list_running_windows()) if preset == "cascade" else 0
        px, py = compute_preset_position(preset, screen_w, screen_h, win_w, win_h, slot_index=slot)
        return px, py, preset

    if isinstance(cfg.get("x"), (int, float)) and isinstance(cfg.get("y"), (int, float)):
        cx, cy = clamp_to_virtual_screen(int(cfg["x"]), int(cfg["y"]), win_w, win_h, bounds)
        return cx, cy, str(cfg.get("preset") or "custom")

    default_preset = "cascade" if normalize_session_id(session_id) else "bottom-left"
    slot = len(list_running_windows()) if default_preset == "cascade" else 0
    px, py = compute_preset_position(default_preset, screen_w, screen_h, win_w, win_h, slot_index=slot)
    return px, py, default_preset


def extract_image_paths_from_text(text: str) -> list[Path]:
    """Extract existing local image file paths from arbitrary log/tool text."""
    if not text:
        return []
    normalized = text.replace("\\\\", "\\")
    found: list[Path] = []
    seen: set[str] = set()
    for match in _WIN_PATH_RE.finditer(normalized):
        cand = match.group(1).strip().rstrip(".,);]")
        key = cand.lower()
        if key in seen:
            continue
        seen.add(key)
        p = Path(cand)
        if p.suffix.lower() in IMAGE_EXTS and p.is_file() and not _is_ignored_pov_image(p):
            found.append(p)
    if not found and os.name != "nt":
        for match in _POSIX_PATH_RE.finditer(normalized):
            cand = match.group(1).strip().rstrip(".,);]")
            if cand in seen:
                continue
            seen.add(cand)
            p = Path(cand)
            if p.suffix.lower() in IMAGE_EXTS and p.is_file() and not _is_ignored_pov_image(p):
                found.append(p)
    return found


def _head_lines(path: Path, max_bytes: int = 16384, max_lines: int = 24) -> list[str]:
    try:
        with open(path, "rb") as f:
            data = f.read(max_bytes).decode("utf-8", errors="replace")
            return data.splitlines()[:max_lines]
    except OSError:
        return []


def _tail_lines(path: Path, max_bytes: int = TAIL_BYTES) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            offset = max(0, size - max_bytes)
            f.seek(offset)
            data = f.read().decode("utf-8", errors="replace")
            lines = data.splitlines()
            if offset > 0 and lines:
                lines = lines[1:]
            return lines
    except OSError:
        return []


def _decode_base64_image(source_dict: dict[str, Any], source_label: str, mtime: float) -> ExtractedImage | None:
    if not isinstance(source_dict, dict):
        return None
    if source_dict.get("type") != "base64":
        return None
    b64 = source_dict.get("data")
    if not isinstance(b64, str) or len(b64) < 32:
        return None
    media_type = str(source_dict.get("media_type") or "image/png")
    digest = hashlib.sha256(b64[:4096].encode("ascii", errors="ignore") + f":{len(b64)}".encode()).hexdigest()[:16]
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception:
        return None
    if len(raw) < 32:
        return None
    ext = media_type.split("/")[-1].upper()
    return ExtractedImage(
        source=source_label,
        origin_kind="base64",
        image_id=f"b64:{digest}",
        label=f"{source_label} · embedded {ext}",
        mtime=mtime,
        raw_bytes=raw,
        media_type=media_type,
    )


def _image_from_path(path: Path, source_label: str, fallback_mtime: float = 0.0) -> ExtractedImage | None:
    if _is_ignored_pov_image(path):
        return None
    try:
        st = path.stat()
        if st.st_size < 64:
            return None
        mtime = max(st.st_mtime, fallback_mtime)
    except OSError:
        return None
    return ExtractedImage(
        source=source_label,
        origin_kind="file",
        image_id=f"file:{path}:{int(st.st_mtime)}:{st.st_size}",
        label=f"{source_label} · {path.name}",
        mtime=mtime,
        file_path=path,
        media_type=f"image/{path.suffix.lstrip('.').lower() or 'png'}",
    )


def _extract_image_from_content_item(item: dict[str, Any], source_label: str, mtime: float) -> ExtractedImage | None:
    itype = item.get("type")
    if itype == "image":
        return _decode_base64_image(item.get("source") or {}, source_label, mtime)
    if itype == "tool_result":
        sub = item.get("content")
        if isinstance(sub, list):
            for s in reversed(sub):
                if isinstance(s, dict):
                    if s.get("type") == "image":
                        img = _decode_base64_image(s.get("source") or {}, source_label, mtime)
                        if img:
                            return img
                    txt = s.get("text")
                    if isinstance(txt, str):
                        paths = extract_image_paths_from_text(txt)
                        if paths:
                            img = _image_from_path(paths[-1], source_label, mtime)
                            if img:
                                return img
        elif isinstance(sub, str):
            paths = extract_image_paths_from_text(sub)
            if paths:
                img = _image_from_path(paths[-1], source_label, mtime)
                if img:
                    return img
    if itype == "tool_use":
        inp = item.get("input")
        if isinstance(inp, dict):
            for k in ("file_path", "path", "image_path", "screenshot_path", "target", "command", "url"):
                val = inp.get(k)
                if isinstance(val, str):
                    paths = extract_image_paths_from_text(val)
                    if paths:
                        img = _image_from_path(paths[-1], source_label, mtime)
                        if img:
                            return img
    if itype == "text":
        txt = item.get("text")
        if isinstance(txt, str):
            paths = extract_image_paths_from_text(txt)
            if paths:
                img = _image_from_path(paths[-1], source_label, mtime)
                if img:
                    return img
    return None


def find_recent_claude_jsonls(claude_projects: Path | None = None, limit: int = 5) -> list[tuple[Path, float]]:
    claude_projects = claude_projects if claude_projects is not None else CLAUDE_PROJECTS
    if not claude_projects.is_dir():
        return []
    entries: list[tuple[Path, float]] = []
    try:
        with os.scandir(claude_projects) as root_it:
            for root_ent in root_it:
                if root_ent.is_file() and root_ent.name.endswith(".jsonl"):
                    try:
                        entries.append((Path(root_ent.path), root_ent.stat().st_mtime))
                    except OSError:
                        continue
                elif root_ent.is_dir():
                    try:
                        with os.scandir(root_ent.path) as sub_it:
                            for ent in sub_it:
                                if ent.is_file() and ent.name.endswith(".jsonl"):
                                    try:
                                        entries.append((Path(ent.path), ent.stat().st_mtime))
                                    except OSError:
                                        continue
                    except OSError:
                        continue
    except OSError:
        return []
    entries.sort(key=lambda item: item[1], reverse=True)
    return entries[:limit]


def _infer_project_name(
    path_or_cwd: str = "",
    allowed_paths: list[str] | None = None,
    fallback_topic: str = "",
) -> str:
    """Derive a concise human-readable project name from workspace path, allowed paths, or topic."""
    generic_names = {"", "app dev", "desktop", "documents", "codex", "scratch-workspaces", "users", "delig", "scratch"}
    root_name = ""
    raw = str(path_or_cwd or "").strip()
    if raw:
        parts = [p for p in re.split(r"[/\\]+", raw.rstrip("/\\")) if p and not re.match(r"^[A-Za-z]:$", p)]
        for part in reversed(parts):
            if part.lower() not in generic_names:
                root_name = part
                break

    sub_tag = ""
    if allowed_paths:
        for ap in allowed_paths:
            ap_norm = str(ap or "").replace("\\", "/").strip("/")
            m = re.match(r"^public/games/([^/]+)/", ap_norm, re.IGNORECASE)
            if m:
                sub_tag = m.group(1)
                break
            m2 = re.match(r"^(?:Tools|website|RustApp|src|lib)/([^/]+)", ap_norm, re.IGNORECASE)
            if m2 and not sub_tag:
                sub_tag = m2.group(1)

    if root_name and sub_tag and sub_tag.lower() not in root_name.lower():
        if root_name.lower().startswith("brainwire"):
            return f"{sub_tag} ({root_name})"
        return f"{root_name}/{sub_tag}"
    if root_name:
        return root_name
    if sub_tag:
        return sub_tag
    return str(fallback_topic or "").strip()[:28]


def _parse_iso_utc_ts(raw_ts: Any) -> float:
    """Parse an ISO-8601 UTC timestamp into epoch seconds, or 0.0 on failure."""
    s = str(raw_ts or "").strip()
    if not s:
        return 0.0
    try:
        from datetime import datetime, timezone

        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _extract_claude_identity(jsonl_path: Path) -> tuple[str, str]:
    """Return human-readable (label, file_name) for a Claude .jsonl session."""
    head = _head_lines(jsonl_path, max_bytes=16384, max_lines=20)
    cwd_name = ""
    slug = ""
    first_prompt = ""
    for raw in head:
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if not cwd_name and isinstance(obj.get("cwd"), str) and obj["cwd"].strip():
            cwd_path = Path(obj["cwd"].strip())
            if "scratch-workspaces" not in str(cwd_path).lower():
                cwd_name = cwd_path.name
        if not slug and isinstance(obj.get("slug"), str) and obj["slug"].strip():
            slug = obj["slug"].strip()
        if not first_prompt:
            msg = obj.get("message")
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content")
                cand = ""
                if isinstance(content, str):
                    cand = content
                elif isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            cand = str(item.get("text") or "")
                            break
                cand = re.sub(r"<[^>]+>", " ", cand)
                cand = " ".join(cand.split()).strip()
                if cand and not cand.startswith("["):
                    first_prompt = cand[:28]

    dir_name = jsonl_path.parent.name
    if not cwd_name and "scratch-workspaces" not in dir_name.lower():
        cleaned = re.sub(r"^[A-Za-z]--", "", dir_name).replace("--", "/")
        parts = [p for p in re.split(r"[/\\]+", cleaned) if p]
        cwd_name = parts[-1] if parts else ""

    topic = first_prompt or slug or cwd_name or "Desktop"
    if cwd_name and first_prompt and cwd_name.lower() not in first_prompt.lower():
        label = f"Claude · {cwd_name[:16]} · {first_prompt[:18]}"
    else:
        label = f"Claude · {topic[:30]}"
    return label, jsonl_path.name


def parse_claude_jsonl(jsonl_path: Path, mtime: float | None = None, tail_bytes: int = TAIL_BYTES) -> tuple[str, str, ExtractedImage | None]:
    """Return (title, detail, latest_image) from the tail of a Claude .jsonl log."""
    if mtime is None:
        try:
            mtime = jsonl_path.stat().st_mtime
        except OSError:
            mtime = 0.0

    lines = _tail_lines(jsonl_path, max_bytes=tail_bytes)
    title = ""
    detail = ""
    latest_image: ExtractedImage | None = None

    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        if latest_image is None:
            tool_use_result = obj.get("toolUseResult")
            if tool_use_result:
                try:
                    tur_str = tool_use_result if isinstance(tool_use_result, str) else json.dumps(tool_use_result, ensure_ascii=False)
                    paths = extract_image_paths_from_text(tur_str)
                    if paths:
                        latest_image = _image_from_path(paths[-1], "Claude", mtime)
                except Exception:
                    pass

        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        role = msg.get("role", "")
        content = msg.get("content", [])
        if isinstance(content, list):
            for item in reversed(content):
                if not isinstance(item, dict):
                    continue
                if latest_image is None:
                    latest_image = _extract_image_from_content_item(item, "Claude", mtime)

                if not title:
                    itype = item.get("type")
                    if itype == "tool_use":
                        name = item.get("name", "Tool")
                        inp = item.get("input", {})
                        hint = ""
                        if isinstance(inp, dict):
                            for k in ("command", "file_path", "path", "image_path", "pattern", "query", "url"):
                                if k in inp and inp[k]:
                                    hint = str(inp[k]).strip().replace("\n", " ")[:96]
                                    break
                        title = f"⚡ Claude · {name}"
                        detail = hint or "도구 작업 수행 중..."
                    elif itype == "text" and role == "assistant":
                        txt = str(item.get("text", "")).strip().replace("\n", " ")
                        if txt:
                            title = "🤖 Claude 응답 중..."
                            detail = txt[:110]
                    elif itype == "image":
                        title = "👁️ Claude 시각 입력 확인"
                        detail = "스크린샷/이미지를 분석하는 중..."

        if title and latest_image is not None:
            break

    if not title:
        title = "🤖 Claude 작업 중..."
        detail = jsonl_path.name
    return title, detail, latest_image


def _extract_antigravity_identity(d: Path, transcript: Path) -> tuple[str, str]:
    """Return human-readable (label, file_name) for an Antigravity brain workspace."""
    topic = ""
    for md_name in ("task.md", "implementation_plan.md", "walkthrough.md"):
        md_path = d / md_name
        if md_path.is_file():
            try:
                for line in md_path.read_text(encoding="utf-8", errors="replace").splitlines()[:10]:
                    s = line.strip()
                    if s.startswith("#"):
                        topic = s.lstrip("#").strip()[:30]
                        break
            except OSError:
                pass
        if topic:
            break

    if not topic and transcript.is_file():
        for raw in _head_lines(transcript, max_bytes=16384, max_lines=8):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("type") == "USER_INPUT":
                content = str(obj.get("content") or "")
                goal_m = re.search(r"\[Goal\]\s*([^\r\n]+)", content)
                if goal_m:
                    topic = goal_m.group(1).strip()[:30]
                else:
                    cleaned = re.sub(r"</?USER_REQUEST>", "", content)
                    cleaned = re.sub(r"\[(?:ParentChat|Goal|Done|This Slice|Guard)\][^\r\n]*", "", cleaned)
                    lines = [" ".join(ln.split()) for ln in cleaned.splitlines() if ln.strip()]
                    if lines:
                        topic = lines[0][:30]
                break

    short_id = d.name[:8]
    label = f"Antigravity · {topic} ({short_id})" if topic else f"Antigravity · {short_id}"
    file_name = f"{short_id}/transcript.jsonl" if transcript.is_file() else f"{short_id}/"
    return label, file_name


def _extract_antigravity_project(d: Path, transcript: Path, topic: str = "") -> str:
    """Best-effort project name from Antigravity transcript head or task topic."""
    if transcript.is_file():
        for raw in _head_lines(transcript, max_bytes=32768, max_lines=20):
            m = re.search(
                r"(?:Desktop[/\\\\]+app dev|Documents[/\\\\]+Codex[/\\\\]+[^/\\\\\"'\s]+)[/\\\\]+([A-Za-z0-9._-]+)",
                raw,
                re.IGNORECASE,
            )
            if m:
                cand = m.group(1).strip()
                if cand:
                    return cand
    if topic:
        clean = re.sub(r"^(?:conversation://\S+\s*|5561a097[^\s]*\s*)", "", topic).strip()
        if clean:
            return clean[:28]
    return f"AG-{d.name[:8]}"


def _inspect_antigravity_bg_tasks(
    d: Path,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
) -> tuple[bool, float, str, str]:
    """Detect running Antigravity background task-* logs or RUNNING transcript tasks."""
    now = now if now is not None else time.time()
    tasks_dir = d / ".system_generated" / "tasks"
    newest_log_mtime = 0.0
    newest_log_name = ""
    newest_log_tail = ""
    if tasks_dir.is_dir():
        try:
            with os.scandir(tasks_dir) as it:
                for ent in it:
                    if not ent.is_file() or not ent.name.endswith(".log"):
                        continue
                    try:
                        st = ent.stat()
                    except OSError:
                        continue
                    if st.st_mtime > newest_log_mtime:
                        newest_log_mtime = st.st_mtime
                        newest_log_name = ent.name
        except OSError:
            pass

    transcript = d / ".system_generated" / "logs" / "transcript.jsonl"
    running_task_id = ""
    running_task_desc = ""
    if transcript.is_file():
        completed_ids: set[str] = set()
        for raw in reversed(_tail_lines(transcript, max_bytes=131072)):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            content = str(obj.get("content") or "")
            if obj.get("type") == "SYSTEM_MESSAGE":
                m_done = re.search(r'Task id\s+"[^"/]+/([^"]+)"\s+finished', content)
                if m_done:
                    completed_ids.add(m_done.group(1))
            elif obj.get("type") == "GENERIC" and obj.get("status") == "RUNNING":
                m_run = re.search(r"with task id:\s*[^/\s]+/(task-\d+)", content)
                if m_run and m_run.group(1) not in completed_ids:
                    running_task_id = m_run.group(1)
                    m_desc = re.search(r"Task Description:\s*([^\r\n]+)", content)
                    if m_desc:
                        running_task_desc = m_desc.group(1).strip()[:96]
                    break

    bg_window = max(float(active_window_sec), TASK_LOG_ACTIVE_WINDOW_SEC)
    log_recent = newest_log_mtime > 0 and (now - newest_log_mtime) <= bg_window
    running_recent = bool(running_task_id) and (
        newest_log_mtime <= 0 or (now - newest_log_mtime) <= 180.0
    )
    is_bg_active = log_recent or running_recent
    if is_bg_active and newest_log_name:
        log_path = tasks_dir / newest_log_name
        tail = _tail_lines(log_path, max_bytes=4096)
        for ln in reversed(tail):
            clean_ln = " ".join(ln.split()).strip()
            if clean_ln:
                newest_log_tail = clean_ln[:96]
                break

    task_label = running_task_id or (Path(newest_log_name).stem if newest_log_name else "")
    summary = newest_log_tail or running_task_desc or (f"{task_label} 백그라운드 실행 중" if task_label else "")
    return is_bg_active, newest_log_mtime, task_label, summary


def parse_antigravity_dir(d: Path) -> tuple[float, str, str, str, ExtractedImage | None]:
    """Inspect a single Antigravity brain directory for activity and images."""
    activity_mtime = 0.0
    title = ""
    detail = ""
    session_file = ""
    best_image: ExtractedImage | None = None

    transcript = d / ".system_generated" / "logs" / "transcript.jsonl"
    if transcript.is_file():
        try:
            tm = transcript.stat().st_mtime
        except OSError:
            tm = 0.0
        activity_mtime = tm
        session_file = str(transcript)
        lines = _tail_lines(transcript, max_bytes=TAIL_BYTES)
        for raw in reversed(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if best_image is None:
                paths = extract_image_paths_from_text(raw)
                if paths:
                    cand_img = _image_from_path(paths[-1], "Antigravity", tm)
                    if cand_img:
                        best_image = cand_img
            if not title:
                tcalls = obj.get("tool_calls")
                if isinstance(tcalls, list) and tcalls:
                    last_tc = tcalls[-1] if isinstance(tcalls[-1], dict) else {}
                    tname = last_tc.get("name", "tool")
                    title = f"⚡ Antigravity · {tname}"
                    args = last_tc.get("args")
                    if isinstance(args, dict):
                        summary = args.get("toolSummary") or args.get("Path") or args.get("Role") or ""
                        detail = str(summary).strip()[:96] or "작업 진행 중..."
                    else:
                        detail = "작업 진행 중..."
                elif obj.get("type") == "PLANNER_RESPONSE" and obj.get("content"):
                    title = "🪐 Antigravity 응답 중..."
                    detail = str(obj["content"]).strip().replace("\n", " ")[:110]
            if title and best_image is not None:
                break

    for sub in (d / "browser_sandbox", d / ".user_uploaded", d):
        if not sub.is_dir():
            continue
        try:
            iterator = sub.rglob("*") if sub.name == "browser_sandbox" else sub.iterdir()
            for p in iterator:
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                    cand_img = _image_from_path(p, "Antigravity")
                    if cand_img and (best_image is None or cand_img.mtime > best_image.mtime):
                        best_image = cand_img
        except OSError:
            continue

    return activity_mtime, title, detail, session_file, best_image


def scan_antigravity_pov(brain_dir: Path | None = None) -> tuple[float, str, str, str, ExtractedImage | None]:
    """Inspect top 5 most recent Antigravity brain dirs for activity and images."""
    brain_dir = brain_dir if brain_dir is not None else ANTIGRAVITY_BRAIN
    if not brain_dir.is_dir():
        return 0.0, "", "", "", None

    dirs: list[tuple[Path, float]] = []
    try:
        for d in brain_dir.iterdir():
            if d.is_dir():
                try:
                    dirs.append((d, d.stat().st_mtime))
                except OSError:
                    continue
    except OSError:
        return 0.0, "", "", "", None

    dirs.sort(key=lambda item: item[1], reverse=True)
    best_activity_mtime = 0.0
    best_title = ""
    best_detail = ""
    best_session = ""
    best_image: ExtractedImage | None = None

    for d, _ in dirs[:5]:
        tm, title, detail, sess, img = parse_antigravity_dir(d)
        if img and (best_image is None or img.mtime > best_image.mtime):
            best_image = img
        if tm > best_activity_mtime:
            best_activity_mtime = tm
            best_title = title
            best_detail = detail
            best_session = sess

    return best_activity_mtime, best_title, best_detail, best_session, best_image


def find_recent_claude_sessions(
    claude_projects: Path | None = None,
    limit: int = 8,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    tail_bytes: int = TAIL_BYTES,
) -> list[PovSessionInfo]:
    claude_projects = claude_projects if claude_projects is not None else CLAUDE_PROJECTS
    now = now if now is not None else time.time()
    sessions: list[PovSessionInfo] = []
    for p, mtime in find_recent_claude_jsonls(claude_projects, limit=limit):
        sid = f"claude-{normalize_session_id(p.stem)}"
        title, detail, img = parse_claude_jsonl(p, mtime=mtime, tail_bytes=tail_bytes)
        label, file_name = _extract_claude_identity(p)
        proj = ""
        for raw in _head_lines(p, max_bytes=16384, max_lines=10):
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("cwd"), str) and obj["cwd"].strip():
                proj = _infer_project_name(obj["cwd"])
                break
        if not proj:
            proj = _infer_project_name(p.parent.name, fallback_topic=label.replace("Claude · ", ""))
        sessions.append(
            PovSessionInfo(
                session_id=sid,
                source="Claude",
                label=label,
                title=title,
                detail=detail,
                active=(now - mtime) <= active_window_sec,
                activity_mtime=mtime,
                session_file=str(p),
                image=img,
                file_name=file_name,
                project_name=proj,
            )
        )
    return sessions


def find_recent_antigravity_sessions(
    antigravity_brain: Path | None = None,
    limit: int = 8,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
) -> list[PovSessionInfo]:
    antigravity_brain = antigravity_brain if antigravity_brain is not None else ANTIGRAVITY_BRAIN
    if not antigravity_brain.is_dir():
        return []
    now = now if now is not None else time.time()
    dirs: list[tuple[Path, float]] = []
    try:
        for d in antigravity_brain.iterdir():
            if d.is_dir():
                try:
                    dirs.append((d, d.stat().st_mtime))
                except OSError:
                    continue
    except OSError:
        return []
    dirs.sort(key=lambda item: item[1], reverse=True)

    sessions: list[PovSessionInfo] = []
    for d, dir_mtime in dirs[:limit]:
        tm, title, detail, sess_file, img = parse_antigravity_dir(d)
        bg_active, bg_mtime, bg_task_id, bg_summary = _inspect_antigravity_bg_tasks(
            d, now=now, active_window_sec=active_window_sec
        )
        effective_mtime = max(tm, bg_mtime, img.mtime if img else 0.0)
        if effective_mtime <= 0 and not title and img is None and not bg_active:
            continue
        if effective_mtime <= 0:
            effective_mtime = dir_mtime
        sid = f"ag-{normalize_session_id(d.name)}"
        transcript = d / ".system_generated" / "logs" / "transcript.jsonl"
        label, file_name = _extract_antigravity_identity(d, transcript)
        topic_hint = label.replace("Antigravity · ", "").rsplit(" (", 1)[0]
        proj = _extract_antigravity_project(d, transcript, topic=topic_hint)
        if bg_active and bg_mtime >= tm:
            title = f"⚙️ AG 백그라운드 · {bg_task_id or 'task'}"
            if bg_summary:
                detail = bg_summary
        is_active = bg_active or ((now - effective_mtime) <= active_window_sec)
        sessions.append(
            PovSessionInfo(
                session_id=sid,
                source="Antigravity",
                label=label,
                title=title or "🪐 Antigravity 작업 중...",
                detail=detail or "에이전트 작업 진행 중...",
                active=is_active,
                activity_mtime=effective_mtime,
                session_file=sess_file or str(d),
                image=img,
                file_name=file_name,
                project_name=proj,
            )
        )
    return sessions


def find_recent_codex_jsonls(codex_sessions: Path | None = None, limit: int = 10) -> list[tuple[Path, float]]:
    """Discover the newest Codex rollout .jsonl logs across ~/.codex/sessions."""
    codex_sessions = codex_sessions if codex_sessions is not None else CODEX_SESSIONS
    if not codex_sessions or not codex_sessions.is_dir():
        return []
    entries: list[tuple[Path, float]] = []
    stack: list[tuple[Path, int]] = [(codex_sessions, 0)]
    while stack:
        cur, depth = stack.pop()
        subdirs: list[tuple[Path, float]] = []
        try:
            with os.scandir(cur) as it:
                for ent in it:
                    if ent.is_file() and ent.name.endswith(".jsonl"):
                        try:
                            entries.append((Path(ent.path), ent.stat().st_mtime))
                        except OSError:
                            continue
                    elif ent.is_dir() and depth < 3:
                        try:
                            subdirs.append((Path(ent.path), ent.stat().st_mtime))
                        except OSError:
                            continue
        except OSError:
            continue
        if subdirs:
            subdirs.sort(key=lambda x: x[1], reverse=True)
            for sub, _ in reversed(subdirs[:12]):
                stack.append((sub, depth + 1))
    entries.sort(key=lambda item: item[1], reverse=True)
    return entries[:limit]


def parse_codex_jsonl(
    jsonl_path: Path,
    mtime: float | None = None,
    tail_bytes: int = TAIL_BYTES,
) -> tuple[str, str, str, str, str, ExtractedImage | None, bool]:
    """Return (thread_id, cwd, project_name, title, detail, latest_image, completed) for a Codex log."""
    if mtime is None:
        try:
            mtime = jsonl_path.stat().st_mtime
        except OSError:
            mtime = 0.0

    thread_id = ""
    cwd = ""
    first_prompt = ""
    for raw in _head_lines(jsonl_path, max_bytes=24576, max_lines=24):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        otype = obj.get("type")
        pl = obj.get("payload")
        if otype == "session_meta" and isinstance(pl, dict):
            if not thread_id and isinstance(pl.get("id"), str):
                thread_id = pl["id"].strip()
            if not cwd and isinstance(pl.get("cwd"), str):
                cwd = pl["cwd"].strip()
        elif otype == "event_msg" and isinstance(pl, dict) and pl.get("type") == "user_message" and not first_prompt:
            msg = " ".join(str(pl.get("message") or "").split()).strip()
            if msg:
                first_prompt = msg[:32]
        if thread_id and cwd and first_prompt:
            break

    if not thread_id:
        m_tid = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", jsonl_path.name, re.I)
        if m_tid:
            thread_id = m_tid.group(1)
        else:
            thread_id = jsonl_path.stem

    title = ""
    detail = ""
    latest_image: ExtractedImage | None = None
    completed = False
    seen_event = False
    for raw in reversed(_tail_lines(jsonl_path, max_bytes=tail_bytes)):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        otype = obj.get("type")
        pl = obj.get("payload")
        if latest_image is None:
            paths = extract_image_paths_from_text(raw)
            if paths:
                latest_image = _image_from_path(paths[-1], "Codex", mtime)
        if not isinstance(pl, dict):
            continue
        ptype = str(pl.get("type") or "")
        if not seen_event and otype == "event_msg" and ptype in ("task_complete", "turn_aborted"):
            completed = True
            seen_event = True
        elif not seen_event and (
            otype == "response_item"
            or (otype == "event_msg" and ptype in ("user_message", "agent_message", "item_completed"))
        ):
            seen_event = True

        if not title:
            if otype == "response_item" and ptype in ("custom_tool_call", "function_call"):
                tname = str(pl.get("name") or "tool")
                inp = str(pl.get("input") or pl.get("arguments") or "").strip().replace("\n", " ")
                title = f"⚡ Codex · {tname}"
                detail = inp[:96] or "도구 실행 중..."
            elif otype == "event_msg" and ptype == "item_completed":
                it = pl.get("item") if isinstance(pl.get("item"), dict) else {}
                itype = str(it.get("type") or "")
                ttool = str(it.get("tool") or itype or "작업")
                title = f"⚡ Codex · {ttool}"
                detail = first_prompt or "단계 처리 중..."
            elif otype == "event_msg" and ptype == "agent_message":
                txt = " ".join(str(pl.get("message") or "").split()).strip()
                if txt:
                    title = "🤖 Codex 응답 완료" if completed else "🤖 Codex 응답 중..."
                    detail = txt[:110]
            elif otype == "event_msg" and ptype == "task_complete":
                title = "✅ Codex 작업 완료"
                detail = first_prompt or jsonl_path.name
            elif otype == "event_msg" and ptype == "turn_aborted":
                title = "⏹️ Codex 중단됨"
                detail = str(pl.get("reason") or "turn_aborted")[:96]
        if title and latest_image is not None:
            break

    proj = _infer_project_name(cwd, fallback_topic=first_prompt or thread_id[:12])
    if not title:
        title = "🤖 Codex 작업 중..."
        detail = first_prompt or jsonl_path.name
    return thread_id, cwd, proj, title, detail, latest_image, completed


def find_running_codex_processes(cache_ttl_sec: float = 2.5) -> dict[str, dict[str, Any]]:
    """Return active CLI `codex exec resume <thread_id>` processes keyed by lowercase thread_id."""
    if os.name != "nt" or not ENABLE_LIVE_PROCESS_SCAN:
        return {}
    now_mono = time.monotonic()
    if (now_mono - float(_PROCESS_SCAN_CACHE.get("ts") or 0.0)) < cache_ttl_sec:
        cached = _PROCESS_SCAN_CACHE.get("codex")
        return dict(cached) if isinstance(cached, dict) else {}

    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Get-CimInstance Win32_Process -Filter \"Name='codex.exe' OR Name='node.exe'\" "
        "| Where-Object { $_.CommandLine -match 'codex' -and $_.CommandLine -match 'exec' } "
        "| Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
    )
    found: dict[str, dict[str, Any]] = {}
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = json.loads(res.stdout.strip())
            rows = raw if isinstance(raw, list) else [raw]
            for row in rows:
                if not isinstance(row, dict):
                    continue
                pid = int(row.get("ProcessId") or 0)
                cmd = str(row.get("CommandLine") or "")
                m_uuid = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", cmd, re.I)
                if m_uuid:
                    tid = m_uuid.group(1).lower()
                    found[tid] = {"pid": pid, "cmd": cmd}
    except Exception:
        pass

    _PROCESS_SCAN_CACHE["ts"] = now_mono
    _PROCESS_SCAN_CACHE["codex"] = dict(found)
    return found


def find_recent_codex_sessions(
    codex_sessions: Path | None = None,
    limit: int = 8,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    include_processes: bool | None = None,
) -> list[PovSessionInfo]:
    codex_sessions = codex_sessions if codex_sessions is not None else CODEX_SESSIONS
    now = now if now is not None else time.time()
    use_proc = ENABLE_LIVE_PROCESS_SCAN if include_processes is None else bool(include_processes)
    running_procs = find_running_codex_processes() if use_proc else {}

    sessions: list[PovSessionInfo] = []
    seen_tids: set[str] = set()
    for p, mtime in find_recent_codex_jsonls(codex_sessions, limit=max(limit, 12)):
        tid, cwd, proj, title, detail, img, completed = parse_codex_jsonl(p, mtime=mtime)
        tid_low = tid.lower()
        if tid_low in seen_tids:
            continue
        seen_tids.add(tid_low)
        proc_info = running_procs.get(tid_low)
        is_proc_alive = proc_info is not None
        is_recent = (now - mtime) <= active_window_sec
        is_active = is_proc_alive or (is_recent and not completed)
        if is_proc_alive and completed:
            title = "⚙️ Codex 백그라운드 실행 중"
        sid = f"codex-{normalize_session_id(tid)}"
        label = f"Codex · {proj}" if proj else f"Codex · {tid[:12]}"
        sessions.append(
            PovSessionInfo(
                session_id=sid,
                source="Codex",
                label=label,
                title=title,
                detail=detail,
                active=is_active,
                activity_mtime=max(mtime, now) if is_proc_alive else mtime,
                session_file=str(p),
                image=img,
                file_name=p.name,
                project_name=proj or tid[:12],
            )
        )

    for tid_low, proc_info in running_procs.items():
        if tid_low in seen_tids:
            continue
        sid = f"codex-{normalize_session_id(tid_low)}"
        sessions.append(
            PovSessionInfo(
                session_id=sid,
                source="Codex",
                label=f"Codex · {tid_low[:12]}",
                title=f"⚙️ Codex exec 실행 중 (PID {proc_info.get('pid')})",
                detail=str(proc_info.get("cmd") or "")[-110:],
                active=True,
                activity_mtime=now,
                session_file="",
                image=None,
                file_name=f"{tid_low[:8]}.jsonl",
                project_name=tid_low[:12],
            )
        )

    sessions.sort(key=lambda s: (1 if s.active else 0, s.activity_mtime), reverse=True)
    return sessions[:limit]


def collect_bbs_active_tasks(
    bbs_registry_file: Path | None = None,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Read live (non-expired) active/queued tasks from the local BBS machine registry."""
    reg_path = bbs_registry_file if bbs_registry_file is not None else BBS_REGISTRY_FILE
    if not reg_path or not reg_path.is_file():
        return []
    now = now if now is not None else time.time()
    try:
        st = reg_path.stat()
    except OSError:
        return []

    cache_key = str(reg_path)
    if (
        _BBS_CACHE.get("path") == cache_key
        and _BBS_CACHE.get("mtime") == st.st_mtime
        and _BBS_CACHE.get("size") == st.st_size
    ):
        raw_tasks = _BBS_CACHE.get("tasks") or []
    else:
        try:
            data = json.loads(reg_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        tasks_obj = data.get("tasks")
        raw_tasks = list(tasks_obj.values()) if isinstance(tasks_obj, dict) else (tasks_obj if isinstance(tasks_obj, list) else [])
        _BBS_CACHE["path"] = cache_key
        _BBS_CACHE["mtime"] = st.st_mtime
        _BBS_CACHE["size"] = st.st_size
        _BBS_CACHE["tasks"] = raw_tasks

    active_list: list[dict[str, Any]] = []
    for t in raw_tasks:
        if not isinstance(t, dict):
            continue
        status = str(t.get("status") or t.get("state") or "").lower()
        if status not in ("active", "queued"):
            continue
        res = t.get("reservation") if isinstance(t.get("reservation"), dict) else {}
        expires_at = str(res.get("expiresAt") or t.get("expiresAt") or "")
        exp_ts = _parse_iso_utc_ts(expires_at)
        if exp_ts > 0 and exp_ts <= now:
            continue
        owner = t.get("owner") if isinstance(t.get("owner"), dict) else {}
        root = str(t.get("canonicalRoot") or "")
        paths = [str(p) for p in (t.get("allowedPaths") or t.get("paths") or []) if p]
        obj_txt = str(t.get("objective") or "").strip()
        proj = _infer_project_name(root, allowed_paths=paths, fallback_topic=obj_txt)
        upd_ts = _parse_iso_utc_ts(t.get("updatedAt")) or _parse_iso_utc_ts(res.get("heartbeatAt")) or now
        active_list.append(
            {
                "task_id": str(t.get("taskId") or t.get("id") or ""),
                "status": status,
                "agent_id": str(owner.get("agentId") or "agent"),
                "session_id": str(owner.get("sessionId") or ""),
                "project_name": proj,
                "canonical_root": root,
                "objective": obj_txt[:140],
                "paths": paths[:6],
                "updated_at": round(upd_ts, 3),
                "expires_at": expires_at,
            }
        )
    active_list.sort(key=lambda x: (1 if x["status"] == "active" else 0, x["updated_at"]), reverse=True)
    return active_list


def build_background_summary(
    sessions: list[PovSessionInfo],
    bbs_tasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build concise '지금 ~~ 프로젝트 진행중' banner and active project breakdown."""
    projects: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for s in sessions:
        if not s.active:
            continue
        proj = (s.project_name or "").strip() or (s.label.split("·", 1)[-1].strip() if "·" in s.label else s.source)
        proj = re.sub(r"\s*\([0-9a-f]{6,10}\)$", "", proj, flags=re.I).strip() or proj
        k = f"{proj.lower()}::{s.source.lower()}"
        if k in seen_keys:
            continue
        seen_keys.add(k)
        projects.append(
            {
                "project": proj,
                "source": s.source,
                "label": s.label,
                "title": s.title,
                "detail": s.detail,
                "session_id": s.session_id,
                "kind": "session",
            }
        )

    for bt in bbs_tasks or []:
        if bt.get("status") != "active":
            continue
        proj = str(bt.get("project_name") or "").strip() or str(bt.get("task_id") or "BBS")
        src = str(bt.get("agent_id") or "BBS").capitalize()
        k = f"{proj.lower()}::{src.lower()}"
        if k in seen_keys:
            continue
        seen_keys.add(k)
        projects.append(
            {
                "project": proj,
                "source": src,
                "label": f"BBS · {proj}",
                "title": bt.get("objective") or bt.get("task_id") or "BBS 작업 진행 중",
                "detail": ", ".join(bt.get("paths") or [])[:96],
                "session_id": str(bt.get("session_id") or bt.get("task_id") or ""),
                "kind": "bbs",
            }
        )

    unique_proj_names: list[str] = []
    for p in projects:
        name = p["project"]
        if name not in unique_proj_names:
            unique_proj_names.append(name)

    if not unique_proj_names:
        banner = "대기 중 · 진행 중인 프로젝트 없음"
        detail = "Claude · Antigravity · Codex 작업이 시작되면 표시됩니다"
    elif len(unique_proj_names) == 1:
        banner = f"지금 {unique_proj_names[0]} 프로젝트 진행중"
        srcs = ", ".join(dict.fromkeys(p["source"] for p in projects))
        detail = f"{srcs} · 활성 {len(projects)}건"
    else:
        banner = f"지금 {unique_proj_names[0]} 외 {len(unique_proj_names) - 1}개 프로젝트 진행중"
        detail = " · ".join(f"{p['project']}({p['source']})" for p in projects[:4])

    return {
        "bg_status_banner": banner,
        "bg_status_detail": detail,
        "bg_active_count": len(projects),
        "bg_active_projects": projects,
    }


def collect_pov_sessions(
    claude_projects: Path | None = None,
    antigravity_brain: Path | None = None,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    limit: int = 10,
    codex_sessions: Path | None = None,
    bbs_registry_file: Path | None = None,
    include_processes: bool | None = None,
) -> list[PovSessionInfo]:
    """Discover recent Claude, Antigravity, Codex, and active BBS sessions, active first."""
    explicit_custom_roots = (claude_projects is not None) or (antigravity_brain is not None)
    claude_projects = claude_projects if claude_projects is not None else CLAUDE_PROJECTS
    antigravity_brain = antigravity_brain if antigravity_brain is not None else ANTIGRAVITY_BRAIN
    if codex_sessions is None and not explicit_custom_roots:
        codex_sessions = CODEX_SESSIONS
    if bbs_registry_file is None and not explicit_custom_roots:
        bbs_registry_file = BBS_REGISTRY_FILE
    if include_processes is None:
        include_processes = ENABLE_LIVE_PROCESS_SCAN and not explicit_custom_roots

    now = now if now is not None else time.time()
    combined = find_recent_claude_sessions(
        claude_projects, limit=limit, now=now, active_window_sec=active_window_sec
    ) + find_recent_antigravity_sessions(
        antigravity_brain, limit=limit, now=now, active_window_sec=active_window_sec
    )
    if codex_sessions is not None or include_processes:
        combined += find_recent_codex_sessions(
            codex_sessions=codex_sessions,
            limit=limit,
            now=now,
            active_window_sec=active_window_sec,
            include_processes=include_processes,
        )

    bbs_tasks = collect_bbs_active_tasks(bbs_registry_file=bbs_registry_file, now=now) if bbs_registry_file is not None else []
    if bbs_tasks:
        known_sids = {s.session_id.lower() for s in combined}
        for s in combined:
            if not s.active:
                continue
            for bt in bbs_tasks:
                if bt.get("status") != "active":
                    continue
                bsid = str(bt.get("session_id") or "")
                if bsid and bsid.lower() in s.session_id.lower():
                    if bt.get("project_name"):
                        s.project_name = bt["project_name"]
                    break
        for bt in bbs_tasks:
            if bt.get("status") != "active":
                continue
            bsid = normalize_session_id(bt.get("session_id") or bt.get("task_id") or "")
            ag_match = f"ag-{bsid}".lower()
            codex_match = f"codex-{bsid}".lower()
            if ag_match in known_sids or codex_match in known_sids:
                continue
            # Also skip if an active session already shares the same project_name + agent_id
            proj = str(bt.get("project_name") or bt.get("task_id") or "BBS")
            agent_lbl = str(bt.get("agent_id") or "BBS").capitalize()
            already_proj = any(
                s.active and s.project_name and s.project_name.lower() == proj.lower() and s.source.lower() == agent_lbl.lower()
                for s in combined
            )
            if already_proj:
                continue
            tid = str(bt.get("task_id") or bsid)
            combined.append(
                PovSessionInfo(
                    session_id=f"bbs-{normalize_session_id(tid)}",
                    source="BBS",
                    label=f"BBS · {proj}",
                    title=f"🔒 {bt.get('objective') or tid}"[:60],
                    detail=", ".join(bt.get("paths") or [])[:110] or f"BBS active ({agent_lbl})",
                    active=True,
                    activity_mtime=float(bt.get("updated_at") or now),
                    session_file=str(bbs_registry_file),
                    image=None,
                    file_name=tid[:24],
                    project_name=proj,
                )
            )

    dedup: dict[str, PovSessionInfo] = {}
    for item in combined:
        prev = dedup.get(item.session_id)
        if prev is None or item.activity_mtime > prev.activity_mtime:
            dedup[item.session_id] = item
    ordered = sorted(
        dedup.values(),
        key=lambda s: (1 if s.active else 0, s.activity_mtime),
        reverse=True,
    )
    return ordered[:limit]


def scan_recent_screenshots(screenshots_dir: Path | None = None, now: float | None = None) -> ExtractedImage | None:
    screenshots_dir = screenshots_dir if screenshots_dir is not None else PICTURES_SCREENSHOTS
    if not screenshots_dir.is_dir():
        return None
    now = now if now is not None else time.time()
    best_path: Path | None = None
    best_mtime = -1.0
    try:
        with os.scandir(screenshots_dir) as it:
            for ent in it:
                name = ent.name
                dot_idx = name.rfind(".")
                if dot_idx < 0 or name[dot_idx:].lower() not in IMAGE_EXTS:
                    continue
                if not ent.is_file():
                    continue
                try:
                    mt = ent.stat().st_mtime
                except OSError:
                    continue
                if mt > best_mtime:
                    best_mtime = mt
                    best_path = Path(ent.path)
    except OSError:
        return None
    if best_path is None:
        return None
    newest = _image_from_path(best_path, "Capture", fallback_mtime=best_mtime)
    if newest and (now - newest.mtime) <= RECENT_CAPTURE_SEC:
        return newest
    return newest


def collect_pov_snapshot(
    claude_projects: Path | None = None,
    antigravity_brain: Path | None = None,
    screenshots_dir: Path | None = None,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    session_id: str = "",
) -> PovSnapshot:
    claude_projects = claude_projects if claude_projects is not None else CLAUDE_PROJECTS
    antigravity_brain = antigravity_brain if antigravity_brain is not None else ANTIGRAVITY_BRAIN
    screenshots_dir = screenshots_dir if screenshots_dir is not None else PICTURES_SCREENSHOTS
    now = now if now is not None else time.time()
    norm_sid = normalize_session_id(session_id)

    if norm_sid:
        sessions = collect_pov_sessions(
            claude_projects=claude_projects,
            antigravity_brain=antigravity_brain,
            now=now,
            active_window_sec=active_window_sec,
            limit=20,
        )
        for sess in sessions:
            if sess.session_id == norm_sid:
                return PovSnapshot(
                    active=sess.active,
                    source=sess.source,
                    title=sess.title,
                    detail=sess.detail,
                    activity_mtime=sess.activity_mtime,
                    session_file=sess.session_file,
                    image=sess.image,
                    session_id=norm_sid,
                    label=sess.label,
                    file_name=sess.file_name,
                )
        return PovSnapshot(
            active=False,
            source="Idle",
            title=f"🎥 고정 세션 대기 ({norm_sid[:16]})",
            detail="해당 세션을 찾지 못했거나 로그가 아직 기록되지 않았습니다.",
            activity_mtime=0.0,
            session_file="",
            image=None,
            session_id=norm_sid,
            label=norm_sid,
            file_name=norm_sid,
        )

    claude_files = find_recent_claude_jsonls(claude_projects, limit=5)
    claude_mtime = 0.0
    claude_title = ""
    claude_detail = ""
    claude_session = ""
    claude_label = ""
    claude_file_name = ""
    claude_sid = ""
    claude_image: ExtractedImage | None = None

    if claude_files:
        top_path, claude_mtime = claude_files[0]
        claude_session = str(top_path)
        claude_sid = f"claude-{normalize_session_id(top_path.stem)}"
        claude_label, claude_file_name = _extract_claude_identity(top_path)
        claude_title, claude_detail, claude_image = parse_claude_jsonl(top_path, mtime=claude_mtime)
        if claude_image is None:
            for extra_path, extra_mtime in claude_files[1:]:
                _, _, extra_img = parse_claude_jsonl(extra_path, mtime=extra_mtime)
                if extra_img is not None:
                    claude_image = extra_img
                    break

    ag_mtime, ag_title, ag_detail, ag_session, ag_image = scan_antigravity_pov(antigravity_brain)
    ag_label = ""
    ag_file_name = ""
    ag_sid = ""
    if ag_session:
        ag_dir = Path(ag_session).parent.parent.parent
        ag_sid = f"ag-{normalize_session_id(ag_dir.name)}"
        ag_label, ag_file_name = _extract_antigravity_identity(ag_dir, Path(ag_session))

    capture_image = scan_recent_screenshots(screenshots_dir, now=now)

    claude_active = bool(claude_files) and (now - claude_mtime) <= active_window_sec
    ag_active = ag_mtime > 0 and (now - ag_mtime) <= active_window_sec
    capture_active = capture_image is not None and (now - capture_image.mtime) <= active_window_sec

    chosen_sid = ""
    chosen_label = ""
    chosen_file_name = ""

    if claude_active and (not ag_active or claude_mtime >= ag_mtime):
        source = "Claude"
        title = claude_title
        detail = claude_detail
        act_mtime = claude_mtime
        session_file = claude_session
        chosen_sid = claude_sid
        chosen_label = claude_label
        chosen_file_name = claude_file_name
    elif ag_active:
        source = "Antigravity"
        title = ag_title or "🪐 Antigravity 작업 중..."
        detail = ag_detail or "에이전트 작업 진행 중..."
        act_mtime = ag_mtime
        session_file = ag_session
        chosen_sid = ag_sid
        chosen_label = ag_label
        chosen_file_name = ag_file_name
    elif capture_active and capture_image is not None:
        source = "Capture"
        title = "📸 최근 스크린샷 감지"
        detail = capture_image.label
        act_mtime = capture_image.mtime
        session_file = str(capture_image.file_path or "")
        chosen_label = "Capture · 스크린샷"
        chosen_file_name = capture_image.file_path.name if capture_image.file_path else "capture.png"
    else:
        if claude_mtime >= ag_mtime and claude_files:
            source = "Claude"
            title = claude_title or "🤖 Claude 대기 중"
            detail = claude_detail or "새 작업을 기다리는 중..."
            act_mtime = claude_mtime
            session_file = claude_session
            chosen_sid = claude_sid
            chosen_label = claude_label
            chosen_file_name = claude_file_name
        elif ag_mtime > 0:
            source = "Antigravity"
            title = ag_title or "🪐 Antigravity 대기 중"
            detail = ag_detail or "새 작업을 기다리는 중..."
            act_mtime = ag_mtime
            session_file = ag_session
            chosen_sid = ag_sid
            chosen_label = ag_label
            chosen_file_name = ag_file_name
        else:
            source = "Idle"
            title = "🎥 AI POV Cam 대기 중"
            detail = "Claude 또는 Antigravity가 작업을 시작하면 자동으로 표시됩니다."
            act_mtime = 0.0
            session_file = ""
            chosen_label = "대기 중"
            chosen_file_name = ""

    candidates = [img for img in (claude_image, ag_image, capture_image) if img is not None]
    chosen_image: ExtractedImage | None = None
    if source == "Claude" and claude_image is not None:
        chosen_image = claude_image
    elif source == "Antigravity" and ag_image is not None:
        chosen_image = ag_image
    elif source == "Capture" and capture_image is not None:
        chosen_image = capture_image
    if chosen_image is None and candidates:
        chosen_image = max(candidates, key=lambda im: im.mtime)

    return PovSnapshot(
        active=(claude_active or ag_active or capture_active),
        source=source,
        title=title,
        detail=detail,
        activity_mtime=act_mtime,
        session_file=session_file,
        image=chosen_image,
        session_id=chosen_sid,
        label=chosen_label,
        file_name=chosen_file_name,
    )


def load_pil_image(extracted: ExtractedImage) -> Image.Image | None:
    try:
        if extracted.raw_bytes is not None:
            img = Image.open(io.BytesIO(extracted.raw_bytes))
            img.load()
            return img
        if extracted.file_path is not None and extracted.file_path.is_file():
            img = Image.open(extracted.file_path)
            img.load()
            return img
    except Exception:
        return None
    return None


def render_pip_frame(img: Image.Image, width: int = PIP_W, height: int = PIP_H) -> Image.Image:
    """Letterbox image to exact PiP viewport with subtle game-HUD corner brackets."""
    rgb = img.convert("RGB")
    contained = ImageOps.contain(rgb, (width, height), method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (width, height), (15, 13, 11))
    ox = (width - contained.width) // 2
    oy = (height - contained.height) // 2
    canvas.paste(contained, (ox, oy))

    draw = ImageDraw.Draw(canvas)
    c = (212, 136, 78)
    arm = 12
    draw.line([(4, 4), (4 + arm, 4)], fill=c, width=2)
    draw.line([(4, 4), (4, 4 + arm)], fill=c, width=2)
    draw.line([(width - 5, 4), (width - 5 - arm, 4)], fill=c, width=2)
    draw.line([(width - 5, 4), (width - 5, 4 + arm)], fill=c, width=2)
    draw.line([(4, height - 5), (4 + arm, height - 5)], fill=c, width=2)
    draw.line([(4, height - 5), (4, height - 5 - arm)], fill=c, width=2)
    draw.line([(width - 5, height - 5), (width - 5 - arm, height - 5)], fill=c, width=2)
    draw.line([(width - 5, height - 5), (width - 5, height - 5 - arm)], fill=c, width=2)
    return canvas


def _cache_extracted_image(
    extracted: ExtractedImage | None,
    cache_path: Path,
    last_image_id: str = "",
) -> tuple[dict[str, Any], str]:
    img_info: dict[str, Any] = {
        "image_available": cache_path.is_file(),
        "image_id": last_image_id,
        "image_label": "",
        "image_source": "",
        "image_dimensions": "",
        "image_updated_at": 0.0,
        "image_path": "",
        "cache_image_path": str(cache_path) if cache_path.is_file() else "",
    }
    if extracted is not None:
        img_info["image_label"] = extracted.label
        img_info["image_source"] = extracted.source
        img_info["image_updated_at"] = round(extracted.mtime, 3)
        img_info["image_path"] = str(extracted.file_path) if extracted.file_path else ""
        if extracted.image_id != last_image_id or not cache_path.is_file():
            pil_img = load_pil_image(extracted)
            if pil_img is not None:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                img_info["image_dimensions"] = f"{pil_img.width}x{pil_img.height}"
                tmp = cache_path.with_name(f"{cache_path.stem}.{os.getpid()}.tmp.png")
                pil_img.save(tmp, format="PNG")
                os.replace(tmp, cache_path)
                last_image_id = extracted.image_id
                img_info["image_available"] = True
                img_info["image_id"] = last_image_id
                img_info["cache_image_path"] = str(cache_path)
        else:
            img_info["image_available"] = True
            try:
                with Image.open(cache_path) as cached_im:
                    img_info["image_dimensions"] = f"{cached_im.width}x{cached_im.height}"
            except Exception:
                pass
    return img_info, last_image_id


def _format_relative_age(age_sec: float) -> str:
    sec = max(0, int(age_sec))
    if sec < 45:
        return "방금"
    if sec < 3600:
        return f"{max(1, sec // 60)}분 전"
    hours = sec // 3600
    mins = (sec % 3600) // 60
    return f"{hours}시간 {mins}분 전" if mins else f"{hours}시간 전"


def _load_history_index() -> list[dict[str, Any]]:
    hdir = _history_dir()
    idx_path = _history_index_file()
    raw = _safe_read_json(idx_path)
    items = raw.get("items")
    cleaned: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    if isinstance(items, list):
        for entry in items:
            if not isinstance(entry, dict):
                continue
            fname = str(entry.get("filename") or "").strip()
            if not fname or "/" in fname or "\\" in fname or fname in seen_files:
                continue
            fpath = hdir / fname
            if not fpath.is_file():
                continue
            seen_files.add(fname)
            try:
                fstat = fpath.stat()
                cap_at = float(entry.get("captured_at") or fstat.st_mtime)
                fsize = int(entry.get("bytes") or fstat.st_size)
            except OSError:
                continue
            cleaned.append({**entry, "captured_at": round(cap_at, 3), "bytes": fsize})

    if hdir.is_dir():
        for p in hdir.iterdir():
            if not p.is_file() or p.suffix.lower() not in {".webp", ".jpg", ".jpeg", ".png"}:
                continue
            if ".tmp" in p.name.lower() or p.name in seen_files:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            seen_files.add(p.name)
            cleaned.append(
                {
                    "id": p.stem,
                    "filename": p.name,
                    "captured_at": round(st.st_mtime, 3),
                    "source": "Capture",
                    "session_id": "",
                    "label": p.stem,
                    "file_name": p.name,
                    "title": p.name,
                    "image_id": f"orphan:{p.name}",
                    "image_label": p.name,
                    "orig_dimensions": "",
                    "thumb_dimensions": "",
                    "bytes": st.st_size,
                    "orig_path": "",
                }
            )
    cleaned.sort(key=lambda e: float(e.get("captured_at") or 0.0), reverse=True)
    return cleaned


def _save_history_index(items: list[dict[str, Any]]) -> None:
    hdir = _history_dir()
    hdir.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "window_sec": HISTORY_WINDOW_SEC,
        "retention_sec": HISTORY_RETENTION_SEC,
        "updated_at": round(time.time(), 3),
        "items": items,
    }
    try:
        _atomic_write_json(_history_index_file(), payload)
    except OSError:
        pass


def cleanup_expired_history(
    now: float | None = None,
    retention_sec: float = HISTORY_RETENTION_SEC,
) -> dict[str, Any]:
    """Delete any history screenshot older than retention_sec (default 72 hours / 3 days)."""
    now_ts = float(now if now is not None else time.time())
    cutoff = now_ts - max(0.0, float(retention_sec))
    hdir = _history_dir()
    if not hdir.is_dir():
        return {
            "ok": True,
            "deleted_count": 0,
            "deleted_bytes": 0,
            "remaining_count": 0,
            "remaining_bytes": 0,
            "retention_hours": round(retention_sec / 3600.0, 2),
        }

    items = _load_history_index()
    kept: list[dict[str, Any]] = []
    deleted_count = 0
    deleted_bytes = 0
    changed = False

    for idx, entry in enumerate(items):
        cap_at = float(entry.get("captured_at") or 0.0)
        fname = str(entry.get("filename") or "")
        fpath = hdir / fname if fname else None
        expired = cap_at < cutoff
        over_cap = idx >= HISTORY_MAX_ITEMS
        if expired or over_cap:
            changed = True
            if fpath and fpath.is_file():
                try:
                    deleted_bytes += int(fpath.stat().st_size)
                    fpath.unlink(missing_ok=True)
                    deleted_count += 1
                except OSError:
                    pass
        else:
            kept.append(entry)

    kept_names = {str(e.get("filename") or "") for e in kept}
    for p in hdir.iterdir():
        if not p.is_file() or p.name == "history_index.json" or ".tmp" in p.name.lower():
            continue
        if p.name in kept_names:
            continue
        try:
            st = p.stat()
            if st.st_mtime < cutoff:
                deleted_bytes += int(st.st_size)
                p.unlink(missing_ok=True)
                deleted_count += 1
                changed = True
        except OSError:
            pass

    if changed or not _history_index_file().is_file():
        _save_history_index(kept)

    rem_bytes = sum(int(e.get("bytes") or 0) for e in kept)
    return {
        "ok": True,
        "deleted_count": deleted_count,
        "deleted_bytes": deleted_bytes,
        "remaining_count": len(kept),
        "remaining_bytes": rem_bytes,
        "retention_hours": round(retention_sec / 3600.0, 2),
    }


def clear_all_history() -> dict[str, Any]:
    """Immediately delete all saved POV screenshot history files."""
    hdir = _history_dir()
    deleted_count = 0
    deleted_bytes = 0
    if hdir.is_dir():
        for p in hdir.iterdir():
            if not p.is_file() or p.name == "history_index.json":
                continue
            try:
                deleted_bytes += int(p.stat().st_size)
                p.unlink(missing_ok=True)
                deleted_count += 1
            except OSError:
                pass
        _save_history_index([])
    return {
        "ok": True,
        "deleted_count": deleted_count,
        "deleted_bytes": deleted_bytes,
        "remaining_count": 0,
        "remaining_bytes": 0,
        "message": f"저장된 히스토리 스샷 {deleted_count}장을 모두 삭제했습니다.",
    }


def record_history_snapshot(
    extracted: ExtractedImage | None,
    *,
    source: str = "",
    session_id: str = "",
    label: str = "",
    file_name: str = "",
    title: str = "",
    now: float | None = None,
    captured_at: float | None = None,
    retention_sec: float = HISTORY_RETENTION_SEC,
) -> dict[str, Any] | None:
    """Persist a lightweight resized WebP/JPEG thumbnail of an AI screenshot into history/."""
    if extracted is None:
        return None
    if extracted.file_path is not None and _is_ignored_pov_image(extracted.file_path):
        return None

    now_ts = float(now if now is not None else time.time())
    if captured_at is not None:
        cap_ts = float(captured_at)
    elif extracted.mtime > 0 and (now_ts - extracted.mtime) <= retention_sec:
        cap_ts = float(extracted.mtime)
    else:
        cap_ts = now_ts

    if (now_ts - cap_ts) > retention_sec:
        return None

    img_hash = hashlib.sha256(extracted.image_id.encode("utf-8")).hexdigest()[:12]
    items = _load_history_index()
    for existing in items:
        if existing.get("image_id") == extracted.image_id or existing.get("hash") == img_hash:
            if (_history_dir() / str(existing.get("filename") or "")).is_file():
                return existing

    pil_img = load_pil_image(extracted)
    if pil_img is None:
        return None

    orig_w, orig_h = pil_img.width, pil_img.height
    thumb = pil_img.convert("RGB")
    if thumb.width > HISTORY_MAX_W or thumb.height > HISTORY_MAX_H:
        thumb.thumbnail((HISTORY_MAX_W, HISTORY_MAX_H), Image.Resampling.LANCZOS)

    hdir = _history_dir()
    hdir.mkdir(parents=True, exist_ok=True)
    ts_str = time.strftime("%Y%m%d_%H%M%S", time.localtime(cap_ts))
    ms_part = int((cap_ts % 1.0) * 1000)
    short_sid = normalize_session_id(session_id or source or "ai")[:20] or "ai"
    base_id = f"{ts_str}_{ms_part:03d}_{short_sid}_{img_hash}"

    out_path = hdir / f"{base_id}.webp"
    tmp_path = hdir / f"{base_id}.{os.getpid()}.tmp.webp"
    fmt = "WEBP"
    try:
        thumb.save(tmp_path, format="WEBP", quality=HISTORY_WEBP_QUALITY, method=4)
    except Exception:
        out_path = hdir / f"{base_id}.jpg"
        tmp_path = hdir / f"{base_id}.{os.getpid()}.tmp.jpg"
        fmt = "JPEG"
        thumb.save(tmp_path, format="JPEG", quality=78, optimize=True)
    os.replace(tmp_path, out_path)

    try:
        size_bytes = int(out_path.stat().st_size)
    except OSError:
        size_bytes = 0

    entry = {
        "id": base_id,
        "hash": img_hash,
        "filename": out_path.name,
        "format": fmt.lower(),
        "captured_at": round(cap_ts, 3),
        "source": source or extracted.source or "AI",
        "session_id": normalize_session_id(session_id),
        "label": label or extracted.label or source,
        "file_name": file_name,
        "title": title,
        "image_id": extracted.image_id,
        "image_label": extracted.label,
        "orig_dimensions": f"{orig_w}x{orig_h}",
        "thumb_dimensions": f"{thumb.width}x{thumb.height}",
        "bytes": size_bytes,
        "orig_path": str(extracted.file_path) if extracted.file_path else "",
    }
    items.insert(0, entry)
    items.sort(key=lambda e: float(e.get("captured_at") or 0.0), reverse=True)
    _save_history_index(items[:HISTORY_MAX_ITEMS])
    cleanup_expired_history(now=now_ts, retention_sec=retention_sec)
    return entry


def list_history_entries(
    now: float | None = None,
    window_sec: float = HISTORY_WINDOW_SEC,
    retention_sec: float = HISTORY_RETENTION_SEC,
    include_all: bool = False,
    limit: int = 120,
) -> dict[str, Any]:
    """Run 72h auto-cleanup and return recent 1-hour (or full retained) history items."""
    now_ts = float(now if now is not None else time.time())
    cleanup_info = cleanup_expired_history(now=now_ts, retention_sec=retention_sec)
    all_items = _load_history_index()
    recent_1h_count = 0
    enriched: list[dict[str, Any]] = []

    for item in all_items:
        cap_at = float(item.get("captured_at") or 0.0)
        age = max(0.0, now_ts - cap_at)
        in_1h = age <= float(window_sec)
        if in_1h:
            recent_1h_count += 1
        if include_all or in_1h:
            enriched.append(
                {
                    **item,
                    "age_sec": round(age, 1),
                    "time_label": time.strftime("%H:%M:%S", time.localtime(cap_at)),
                    "date_label": time.strftime("%m-%d %H:%M", time.localtime(cap_at)),
                    "relative_label": _format_relative_age(age),
                    "in_1h_window": in_1h,
                }
            )

    total_bytes = sum(int(e.get("bytes") or 0) for e in all_items)
    return {
        "ok": True,
        "items": enriched[:limit],
        "recent_1h_count": recent_1h_count,
        "total_count": len(all_items),
        "total_bytes": total_bytes,
        "window_sec": float(window_sec),
        "retention_hours": round(retention_sec / 3600.0, 2),
        "include_all": bool(include_all),
        "history_dir": str(_history_dir()),
        "cleanup": cleanup_info,
    }


def get_history_image_path(entry_id: str) -> Path | None:
    """Resolve a history thumbnail file safely from its entry ID or filename."""
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "", str(entry_id or "").strip())
    if not clean or ".." in clean:
        return None
    hdir = _history_dir()
    if not hdir.is_dir():
        return None
    for item in _load_history_index():
        if item.get("id") == clean or item.get("filename") == clean:
            cand = hdir / str(item.get("filename") or "")
            try:
                res = cand.resolve()
                if res.is_file() and res.is_relative_to(hdir.resolve()):
                    return res
            except OSError:
                return None
    for ext in (".webp", ".jpg", ".jpeg", ".png", ""):
        cand = hdir / (clean if clean.endswith(ext) or not ext else f"{clean}{ext}")
        try:
            res = cand.resolve()
            if res.is_file() and res.is_relative_to(hdir.resolve()):
                return res
        except OSError:
            continue
    return None


def persist_snapshot(
    snapshot: PovSnapshot,
    last_image_id: str = "",
    session_id: str = "",
    window_state: dict[str, Any] | None = None,
    bg_summary: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    sid = normalize_session_id(session_id)
    cache_path = _image_file(sid)
    state_path = _state_file(sid)

    prev_image_id = last_image_id
    img_info, last_image_id = _cache_extracted_image(snapshot.image, cache_path, last_image_id)
    if snapshot.image is not None and (snapshot.image.image_id != prev_image_id or not _history_index_file().is_file()):
        record_history_snapshot(
            snapshot.image,
            source=snapshot.source,
            session_id=snapshot.session_id or sid,
            label=snapshot.label or snapshot.source,
            file_name=snapshot.file_name or (Path(snapshot.session_file).name if snapshot.session_file else ""),
            title=snapshot.title,
        )
    pid = read_running_pid(sid)
    cfg = load_window_config(sid)
    wstate = window_state or {}
    prev_state = _safe_read_json(state_path)

    watch_mode = normalize_watch_mode(
        wstate.get("watch_mode") or cfg.get("watch_mode"),
        session_id=sid or str(wstate.get("target_session_id") or cfg.get("target_session_id") or ""),
    )
    target_sid = normalize_session_id(
        wstate.get("target_session_id") or cfg.get("target_session_id") or sid or snapshot.session_id
    )
    minimized = bool(wstate.get("minimized", cfg.get("minimized", False)))
    hidden = bool(wstate.get("hidden", cfg.get("hidden", False)))
    pinned = bool(wstate.get("pinned", cfg.get("pinned", False)))
    if "visible" in wstate:
        visible = bool(wstate["visible"])
    elif pid is not None and int(prev_state.get("pid") or 0) == pid and "visible" in prev_state:
        visible = bool(prev_state["visible"])
    else:
        visible = bool(pid is not None and not hidden and (pinned or snapshot.active))
    preset = str(wstate.get("preset") or cfg.get("preset") or ("cascade" if sid else "bottom-left"))
    pos = wstate.get("position")
    if pos is None and isinstance(cfg.get("x"), (int, float)) and isinstance(cfg.get("y"), (int, float)):
        pos = {"x": int(cfg["x"]), "y": int(cfg["y"])}
    size_obj = wstate.get("size")
    if not isinstance(size_obj, dict):
        sw_cfg, sh_cfg = resolve_mode_window_size(cfg, watch_mode, minimized=minimized)
        size_obj = {"width": sw_cfg, "height": sh_cfg}
    custom_size = bool(
        wstate.get("custom_size")
        if "custom_size" in wstate
        else isinstance((cfg.get("custom_sizes") or {}).get("multi" if watch_mode == "multi" else "single"), dict)
    )

    payload = {
        "ok": True,
        "hud_version": HUD_VERSION,
        "session_id": sid or target_sid,
        "window_key": sid or "auto",
        "target_session_id": target_sid,
        "watch_mode": watch_mode,
        "running": pid is not None,
        "pid": pid,
        "visible": visible if pid is not None else False,
        "minimized": minimized,
        "hidden": hidden,
        "pinned": pinned,
        "preset": preset,
        "position": pos,
        "size": size_obj,
        "custom_size": custom_size,
        "active": snapshot.active,
        "source": snapshot.source,
        "label": snapshot.label or snapshot.source,
        "file_name": snapshot.file_name or (Path(snapshot.session_file).name if snapshot.session_file else ""),
        "project_name": snapshot.project_name,
        "title": snapshot.title,
        "detail": snapshot.detail,
        "activity_mtime": round(snapshot.activity_mtime, 3),
        "session_file": snapshot.session_file,
        "watched_dirs": [str(CLAUDE_PROJECTS), str(ANTIGRAVITY_BRAIN), str(CODEX_SESSIONS), str(PICTURES_SCREENSHOTS)],
        "updated_at": round(time.time(), 3),
        **(bg_summary or {}),
        **img_info,
    }
    try:
        _atomic_write_json(state_path, payload)
    except OSError:
        pass
    return payload, last_image_id


def send_hud_command(session_id: str, action: str, **params: Any) -> bool:
    """Write a command payload for an active HUD process to pick up within CMD_POLL_MS."""
    sid = normalize_session_id(session_id)
    if read_running_pid(sid) is None:
        return False
    cmd_path = _cmd_file(sid)
    payload = {"action": action, "ts": round(time.time(), 4), **params}
    try:
        _atomic_write_json(cmd_path, payload)
        return True
    except OSError:
        return False


def compute_idle_timing(
    sess: PovSessionInfo,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    idle_grace_sec: float = CCTV_IDLE_GRACE_SEC,
) -> tuple[float | None, float, float, bool]:
    """Return (idle_since, idle_elapsed_sec, grace_remaining_sec, cctv_eligible)."""
    now = now if now is not None else time.time()
    grace = max(0.0, float(idle_grace_sec))
    if sess.active:
        return None, 0.0, grace, True
    if sess.activity_mtime > 0:
        idle_since = float(sess.activity_mtime) + max(0.0, float(active_window_sec))
        idle_elapsed = max(0.0, now - idle_since)
    else:
        idle_since = 0.0
        idle_elapsed = grace + 1.0
    grace_remaining = max(0.0, grace - idle_elapsed)
    return idle_since, idle_elapsed, grace_remaining, (idle_elapsed <= grace)


def resolve_cctv_slots(
    sessions: list[PovSessionInfo],
    current_slots: list[str] | None = None,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    idle_grace_sec: float = CCTV_IDLE_GRACE_SEC,
    max_slots: int = CCTV_SLOT_COUNT,
) -> list[PovSessionInfo | None]:
    """Pin active/grace-eligible sessions to stable 2x2 CCTV slots without shifting."""
    now = now if now is not None else time.time()
    count = max(1, int(max_slots))
    prev_ids: list[str] = []
    for idx in range(count):
        raw = current_slots[idx] if current_slots and idx < len(current_slots) else ""
        sid = normalize_session_id(str(raw or ""))
        if sid and sid in prev_ids:
            sid = ""
        prev_ids.append(sid)

    by_id: dict[str, PovSessionInfo] = {}
    timing_by_id: dict[str, tuple[float | None, float, float, bool]] = {}
    for sess in sessions:
        if sess.session_id in by_id:
            continue
        by_id[sess.session_id] = sess
        timing_by_id[sess.session_id] = compute_idle_timing(
            sess,
            now=now,
            active_window_sec=active_window_sec,
            idle_grace_sec=idle_grace_sec,
        )

    slots: list[PovSessionInfo | None] = [None] * count
    placed: set[str] = set()

    for idx, sid in enumerate(prev_ids):
        if not sid or sid in placed:
            continue
        sess = by_id.get(sid)
        if sess is None:
            continue
        _, _, _, eligible = timing_by_id[sid]
        if eligible:
            slots[idx] = sess
            placed.add(sid)

    incoming = [
        s
        for s in sessions
        if s.session_id not in placed and timing_by_id[s.session_id][3]
    ]
    incoming.sort(
        key=lambda s: (1 if s.active else 0, s.activity_mtime, s.session_id),
        reverse=True,
    )
    for sess in incoming:
        target_idx = next((i for i, item in enumerate(slots) if item is None), -1)
        if target_idx < 0 and sess.active:
            oldest_idx = -1
            oldest_idle = -1.0
            for i, occ in enumerate(slots):
                if occ is not None and not occ.active:
                    occ_elapsed = timing_by_id[occ.session_id][1]
                    if occ_elapsed > oldest_idle:
                        oldest_idle = occ_elapsed
                        oldest_idx = i
            target_idx = oldest_idx
        if target_idx < 0:
            continue
        slots[target_idx] = sess
        placed.add(sess.session_id)

    return slots


def load_cctv_slots(max_slots: int = CCTV_SLOT_COUNT) -> list[str]:
    data = _safe_read_json(_cctv_slots_file())
    raw = data.get("slots")
    count = max(1, int(max_slots))
    if not isinstance(raw, list):
        return [""] * count
    out: list[str] = []
    for idx in range(count):
        val = normalize_session_id(str(raw[idx] or "")) if idx < len(raw) else ""
        if val and val in out:
            val = ""
        out.append(val)
    return out


def sync_cctv_slots(
    sessions: list[PovSessionInfo],
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    idle_grace_sec: float = CCTV_IDLE_GRACE_SEC,
    max_slots: int = CCTV_SLOT_COUNT,
) -> list[PovSessionInfo | None]:
    now = now if now is not None else time.time()
    prev_ids = load_cctv_slots(max_slots=max_slots)
    resolved = resolve_cctv_slots(
        sessions,
        current_slots=prev_ids,
        now=now,
        active_window_sec=active_window_sec,
        idle_grace_sec=idle_grace_sec,
        max_slots=max_slots,
    )
    next_ids = [s.session_id if s is not None else "" for s in resolved]
    if next_ids != prev_ids:
        try:
            _atomic_write_json(
                _cctv_slots_file(),
                {"slots": next_ids, "updated_at": round(now, 3)},
            )
        except OSError:
            pass
    return resolved


def _build_session_status_entry(
    sess: PovSessionInfo,
    cache_image: bool = False,
    now: float | None = None,
    cctv_slot: int | None = None,
) -> dict[str, Any]:
    sid = sess.session_id
    pid = read_running_pid(sid)
    st = _safe_read_json(_state_file(sid))
    cfg = load_window_config(sid)
    cache_path = _image_file(sid)
    prev_id = str(st.get("image_id") or "")
    idle_since, idle_elapsed, grace_rem, eligible = compute_idle_timing(sess, now=now)
    if cache_image or pid is not None:
        img_info, _ = _cache_extracted_image(sess.image, cache_path, prev_id)
    elif sess.image is not None:
        img_info = {
            "image_available": True,
            "image_id": sess.image.image_id,
            "image_label": sess.image.label,
            "image_source": sess.image.source,
            "image_dimensions": str(st.get("image_dimensions") or ""),
            "image_updated_at": round(sess.image.mtime, 3),
            "image_path": str(sess.image.file_path) if sess.image.file_path else "",
            "cache_image_path": str(cache_path) if cache_path.is_file() else "",
        }
    else:
        img_info = {
            "image_available": cache_path.is_file(),
            "image_id": prev_id,
            "image_label": "",
            "image_source": "",
            "image_dimensions": "",
            "image_updated_at": 0.0,
            "image_path": "",
            "cache_image_path": str(cache_path) if cache_path.is_file() else "",
        }
    pos = st.get("position")
    if pos is None and isinstance(cfg.get("x"), (int, float)) and isinstance(cfg.get("y"), (int, float)):
        pos = {"x": int(cfg["x"]), "y": int(cfg["y"])}
    return {
        "session_id": sid,
        "source": sess.source,
        "label": sess.label,
        "file_name": sess.file_name or (Path(sess.session_file).name if sess.session_file else ""),
        "project_name": sess.project_name,
        "title": sess.title,
        "detail": sess.detail,
        "active": sess.active,
        "activity_mtime": round(sess.activity_mtime, 3),
        "idle_since": round(idle_since, 3) if idle_since else None,
        "idle_elapsed_sec": round(idle_elapsed, 2),
        "cctv_grace_remaining_sec": round(grace_rem, 2),
        "cctv_visible": bool(eligible),
        "cctv_slot": cctv_slot,
        "session_file": sess.session_file,
        "running": pid is not None,
        "pid": pid,
        "visible": bool(st.get("visible", False)) if pid is not None else False,
        "minimized": bool(st.get("minimized", cfg.get("minimized", False))),
        "hidden": bool(st.get("hidden", cfg.get("hidden", False))),
        "pinned": bool(st.get("pinned", cfg.get("pinned", False))),
        "preset": str(st.get("preset") or cfg.get("preset") or "cascade"),
        "position": pos,
        **img_info,
    }


class _Win32TrayIcon:
    """Zero-dependency Windows System Tray icon (Shell_NotifyIconW) for hide/reopen."""

    WM_TRAY = 0x0400 + 21
    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CLOSE = 0x0010
    WM_DESTROY = 0x0002
    WM_COMMAND = 0x0111

    CMD_SHOW = 1001
    CMD_MINIMIZE = 1002
    CMD_HIDE = 1003
    CMD_PIN = 1004
    CMD_CLOSE = 1005

    def __init__(self, hud: "AiPovHud", tooltip: str = "Atlas AI POV Cam") -> None:
        self.hud = hud
        self.tooltip = tooltip[:120]
        self.hwnd = 0
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self._wndproc_ref = None

    def start(self) -> None:
        if os.name != "nt" or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="AiPovTray", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if os.name == "nt" and self.hwnd:
            try:
                ctypes.windll.user32.PostMessageW(self.hwnd, self.WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _run(self) -> None:
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            kernel32 = ctypes.windll.kernel32

            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSEXW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.UINT),
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                    ("hIconSm", wintypes.HICON),
                ]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128),
                ]

            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"AtlasAiPovTray_{os.getpid()}_{id(self)}"

            ico_path = Path(__file__).resolve().parent.parent / "ue_asset_atlas.ico"
            hicon = 0
            if ico_path.is_file():
                hicon = user32.LoadImageW(None, str(ico_path), 1, 16, 16, 0x00000010)
            if not hicon:
                hicon = user32.LoadIconW(None, 32512)

            def show_menu(hwnd_val: int) -> None:
                menu = user32.CreatePopupMenu()
                if not menu:
                    return
                try:
                    user32.AppendMenuW(menu, 0, self.CMD_SHOW, "👁️ 열기 / 보이기 (Reopen)")
                    user32.AppendMenuW(menu, 0, self.CMD_MINIMIZE, "— 최소화 / 복원")
                    user32.AppendMenuW(menu, 0, self.CMD_HIDE, "▽ 트레이로 숨기기")
                    user32.AppendMenuW(menu, 0, self.CMD_PIN, "📌 고정(Pin) 토글")
                    user32.AppendMenuW(menu, 0x00000800, 0, None)
                    user32.AppendMenuW(menu, 0, self.CMD_CLOSE, "× HUD 종료")
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    user32.SetForegroundWindow(hwnd_val)
                    user32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd_val, None)
                    user32.PostMessageW(hwnd_val, 0, 0, 0)
                finally:
                    user32.DestroyMenu(menu)

            def wndproc(hwnd_val, msg, wparam, lparam):
                if msg == self.WM_TRAY:
                    if lparam in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                        self.hud.dispatch_from_thread(self.hud._reopen_from_tray)
                    elif lparam == self.WM_RBUTTONUP:
                        show_menu(hwnd_val)
                    return 0
                if msg == self.WM_COMMAND:
                    cmd = wparam & 0xFFFF
                    if cmd == self.CMD_SHOW:
                        self.hud.dispatch_from_thread(self.hud._reopen_from_tray)
                    elif cmd == self.CMD_MINIMIZE:
                        self.hud.dispatch_from_thread(self.hud._toggle_minimize)
                    elif cmd == self.CMD_HIDE:
                        self.hud.dispatch_from_thread(self.hud._hide_to_tray)
                    elif cmd == self.CMD_PIN:
                        self.hud.dispatch_from_thread(self.hud._toggle_pin)
                    elif cmd == self.CMD_CLOSE:
                        self.hud.dispatch_from_thread(self.hud._close_window)
                    return 0
                if msg == self.WM_CLOSE:
                    user32.DestroyWindow(hwnd_val)
                    return 0
                if msg == self.WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd_val, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC(wndproc)
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            if not user32.RegisterClassExW(ctypes.byref(wc)):
                return

            self.hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, None, None, hinst, None)
            if not self.hwnd:
                return

            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = 1
            nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
            nid.uCallbackMessage = self.WM_TRAY
            nid.hIcon = hicon
            nid.szTip = self.tooltip
            shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid))

            msg = wintypes.MSG()
            while not self._stopped.is_set() and user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(nid))
            user32.UnregisterClassW(cls_name, hinst)
        except Exception:
            pass


class AiPovHud:
    def __init__(
        self,
        pinned: bool = False,
        session_id: str = "",
        minimized: bool | None = None,
        hidden: bool | None = None,
        x: int | None = None,
        y: int | None = None,
        preset: str | None = None,
        enable_tray: bool = True,
        watch_mode: str | None = None,
        target_session_id: str = "",
        enable_mutex: bool = True,
    ) -> None:
        import tkinter as tk

        self.tk = tk
        self.session_id = normalize_session_id(session_id)
        self._mutex: SingleInstanceMutex | None = None
        if enable_mutex:
            mutex = SingleInstanceMutex(self.session_id)
            if not mutex.acquired:
                raise DuplicateHudInstanceError(f"HUD already running for key '{self.session_id or 'auto'}'")
            self._mutex = mutex
        cfg = load_window_config(self.session_id)

        self.target_session_id = normalize_session_id(target_session_id or cfg.get("target_session_id") or self.session_id)
        self.watch_mode = normalize_watch_mode(
            watch_mode if watch_mode is not None else cfg.get("watch_mode"),
            session_id=self.session_id or self.target_session_id,
        )
        if self.watch_mode == "single" and not self.target_session_id:
            self.target_session_id = self.session_id

        self.pinned = bool(pinned or cfg.get("pinned", False) or self.watch_mode == "multi")
        self.minimized = bool(cfg.get("minimized", False)) if minimized is None else bool(minimized)
        self.hidden = bool(cfg.get("hidden", False)) if hidden is None else bool(hidden)
        self.enable_tray = enable_tray

        self.root = tk.Tk()
        self.root.title(f"Atlas AI POV Cam · {self.session_id[:16]}" if self.session_id else "Atlas AI POV Cam")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#181512")

        raw_custom_sizes = cfg.get("custom_sizes") if isinstance(cfg.get("custom_sizes"), dict) else {}
        self._custom_sizes: dict[str, dict[str, int]] = {}
        for mk in ("single", "multi"):
            ent = raw_custom_sizes.get(mk)
            if isinstance(ent, dict) and isinstance(ent.get("width"), (int, float)) and isinstance(ent.get("height"), (int, float)):
                self._custom_sizes[mk] = {"width": int(ent["width"]), "height": int(ent["height"])}
        self._compact_width = (
            max(MIN_COMPACT_W, int(cfg["compact_width"]))
            if isinstance(cfg.get("compact_width"), (int, float)) and int(cfg["compact_width"]) > 0
            else COMPACT_W
        )

        base_w, base_h = resolve_mode_window_size(cfg, self.watch_mode, minimized=False, history_open=False)
        self.width, self.height = resolve_mode_window_size(
            cfg, self.watch_mode, minimized=self.minimized, history_open=False
        )
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        init_x, init_y, init_preset = resolve_window_position(
            self.session_id, sw, sh, base_w, base_h, x=x, y=y, preset=preset
        )
        self.pos_x = init_x
        self.pos_y = init_y
        self.preset = init_preset
        self.root.geometry(f"{self.width}x{self.height}+{self.pos_x}+{self.pos_y}")

        self.dismissed_mtime = 0.0
        self.visible = False
        self._closing = False
        self._current_alpha = 0.0
        self._target_alpha = 0.0
        self._fade_after_id: str | None = None
        self._fade_on_complete: Any = None
        self._poll_after_id: str | None = None
        self._cmd_after_id: str | None = None
        self.last_image_id = ""
        self.last_rendered_id = ""
        self.photo_ref: Any = None
        self.multi_photo_refs: list[Any] = [None, None, None, None]
        self.multi_rendered_ids: list[str] = ["", "", "", ""]
        self._multi_tile_img_states: list[tuple[Any, ...]] = [(), (), (), ()]
        self._multi_tile_slot_sids: list[str] = ["", "", "", ""]
        self._multi_tile_miss_polls: list[int] = [0, 0, 0, 0]
        self._multi_tile_last_swap_at: list[float] = [0.0, 0.0, 0.0, 0.0]
        self._pip_img_state: tuple[Any, ...] = ()
        self._pip_session_id: str = ""
        self._pip_miss_polls: int = 0
        self._pip_last_swap_at: float = 0.0
        self._auto_active_sid: str = ""
        self._auto_challenger_sid: str = ""
        self._auto_challenger_since: float = 0.0
        self._auto_hide_deadline: float = 0.0
        self._recorded_history_ids: set[str] = set()
        self._widget_cfg_cache: dict[str, tuple[tuple[str, Any], ...]] = {}
        self._target_menu_sig: Any = None
        self._history_drawer_sig: Any = None
        self.multi_image_targets: list[Path | None] = [None, None, None, None]
        self.multi_session_ids: list[str] = ["", "", "", ""]
        self.current_image_target: Path | None = None
        self.history_open = False
        self.history_page = 0
        self.history_selected_id = ""
        self._history_items: list[dict[str, Any]] = []
        self._history_thumb_refs: list[Any] = [None, None, None, None, None]
        self._history_slot_ids: list[str] = ["", "", "", "", ""]
        self._last_history_refresh = 0.0
        self._drag_x = 0
        self._drag_y = 0
        self._dragging = False
        self._resizing = False
        self._resize_dir = ""
        self._resize_start = (0, 0, 0, 0, 0, 0)
        self._resize_rerender_after_id: str | None = None
        self._resize_grips: dict[str, Any] = {}
        self._resize_se_lbl: Any = None
        self._pip_w, self._pip_h, self._tile_w, self._tile_h = compute_dynamic_viewport_sizes(
            base_w, base_h, self.watch_mode, history_open=False
        )
        self._tray: _Win32TrayIcon | None = None
        self._latest_snapshot: PovSnapshot | None = None
        self._latest_payload: dict[str, Any] = {}
        self._cached_sessions: list[PovSessionInfo] = []
        self._cached_slotted: list[PovSessionInfo | None] = [None, None, None, None]

        self.outer = tk.Frame(
            self.root,
            bg="#181512",
            highlightbackground="#d4884e",
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        self.outer.pack(fill="both", expand=True)
        self.outer.bind("<Motion>", self._on_outer_motion)
        self.outer.bind("<ButtonPress-1>", self._on_outer_press)
        self.outer.bind("<B1-Motion>", self._on_resize)
        self.outer.bind("<ButtonRelease-1>", self._end_resize)

        # Header bar (draggable, double-click to minimize/restore)
        self.top_row = tk.Frame(self.outer, bg="#181512")
        self.top_row.pack(fill="x")
        self.top_row.bind("<ButtonPress-1>", self._start_drag)
        self.top_row.bind("<B1-Motion>", self._on_drag)
        self.top_row.bind("<ButtonRelease-1>", self._end_drag)
        self.top_row.bind("<Double-Button-1>", lambda _e: self._toggle_minimize())

        header_title = "POV" if self.session_id else "AI POV"
        self.cam_lbl = tk.Label(
            self.top_row,
            text=header_title,
            fg="#d4884e",
            bg="#181512",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.cam_lbl.pack(side="left")
        self.cam_lbl.bind("<ButtonPress-1>", self._start_drag)
        self.cam_lbl.bind("<B1-Motion>", self._on_drag)
        self.cam_lbl.bind("<ButtonRelease-1>", self._end_drag)
        self.cam_lbl.bind("<Double-Button-1>", lambda _e: self._toggle_minimize())

        self.live_lbl = tk.Label(
            self.top_row,
            text="● LIVE",
            fg="#6ee7b7",
            bg="#1f2922",
            font=("Segoe UI", 8, "bold"),
            padx=5,
            pady=1,
        )
        self.live_lbl.pack(side="left", padx=(5, 4))

        self.source_lbl = tk.Label(
            self.top_row,
            text="CLAUDE",
            fg="#f5efe6",
            bg="#2b231d",
            font=("Segoe UI", 8, "bold"),
            padx=5,
            pady=1,
        )
        self.source_lbl.pack(side="left")

        btn_box = tk.Frame(self.top_row, bg="#181512")
        btn_box.pack(side="right")

        close_btn = tk.Button(
            btn_box,
            text="×",
            fg="#f5efe6",
            bg="#2b231d",
            activebackground="#4a2824",
            activeforeground="#f5efe6",
            bd=0,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=5,
            pady=1,
            command=self._close_window,
        )
        close_btn.pack(side="right", padx=(2, 0))

        self.hide_btn = tk.Button(
            btn_box,
            text="▽",
            fg="#f5efe6",
            bg="#2b231d",
            activebackground="#3a2f26",
            activeforeground="#f5efe6",
            bd=0,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            padx=5,
            pady=1,
            command=self._hide_to_tray,
        )
        self.hide_btn.pack(side="right", padx=(2, 0))

        self.min_btn = tk.Button(
            btn_box,
            text="▢ 복원" if self.minimized else "—",
            fg="#f5efe6",
            bg="#2b231d",
            activebackground="#3a2f26",
            activeforeground="#f5efe6",
            bd=0,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            padx=5,
            pady=1,
            command=self._toggle_minimize,
        )
        self.min_btn.pack(side="right", padx=(2, 0))

        self.pin_btn = tk.Button(
            btn_box,
            text="📌",
            fg="#d4884e" if self.pinned else "#e7ddd1",
            bg="#36281c" if self.pinned else "#2b231d",
            activebackground="#3a2f26",
            activeforeground="#f5efe6",
            bd=0,
            font=("Segoe UI", 8),
            cursor="hand2",
            padx=5,
            pady=1,
            command=self._toggle_pin,
        )
        self.pin_btn.pack(side="right")

        self.compact_title_lbl = tk.Label(
            self.top_row,
            text="",
            fg="#f5efe6",
            bg="#181512",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            width=1,
        )
        self.compact_title_lbl.bind("<ButtonPress-1>", self._start_drag)
        self.compact_title_lbl.bind("<B1-Motion>", self._on_drag)
        self.compact_title_lbl.bind("<ButtonRelease-1>", self._end_drag)
        self.compact_title_lbl.bind("<Double-Button-1>", lambda _e: self._toggle_minimize())

        # Live background project status strip (shown in expanded mode)
        self.bg_banner_lbl = tk.Label(
            self.outer,
            text="⏸️ 대기 중 · 진행 중인 프로젝트 없음",
            fg="#f5efe6",
            bg="#221b15",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            width=1,
            padx=6,
            pady=2,
        )

        # Mode & Target bar (CCTV 2x2 / single lock / auto / 1h history + target menu)
        self.mode_row = tk.Frame(self.outer, bg="#181512")

        self.mode_multi_btn = tk.Button(
            self.mode_row,
            text="CCTV",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=6,
            pady=2,
            command=lambda: self._set_watch_mode("multi"),
        )
        self.mode_multi_btn.pack(side="left", padx=(0, 2))

        self.mode_single_btn = tk.Button(
            self.mode_row,
            text="고정",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=6,
            pady=2,
            command=self._lock_current_or_single,
        )
        self.mode_single_btn.pack(side="left", padx=(0, 2))

        self.mode_auto_btn = tk.Button(
            self.mode_row,
            text="자동",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=6,
            pady=2,
            command=lambda: self._set_watch_mode("auto"),
        )
        self.mode_auto_btn.pack(side="left", padx=(0, 2))

        self.history_btn = tk.Button(
            self.mode_row,
            text="1h (0)",
            bd=0,
            fg="#8c7d70",
            bg="#221c17",
            activebackground="#362c22",
            activeforeground="#f5efe6",
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=6,
            pady=2,
            command=self._toggle_history_drawer,
        )
        self.history_btn.pack(side="left", padx=(0, 4))

        self.target_menu_btn = tk.Menubutton(
            self.mode_row,
            text="대상 ▾",
            fg="#f5efe6",
            bg="#221c17",
            activebackground="#362c22",
            activeforeground="#f5efe6",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=5,
            pady=2,
            anchor="w",
        )
        self.target_menu = tk.Menu(
            self.target_menu_btn,
            tearoff=0,
            bg="#1d1915",
            fg="#f5efe6",
            activebackground="#d4884e",
            activeforeground="#181512",
            font=("Segoe UI", 8),
        )
        self.target_menu_btn.config(menu=self.target_menu)
        self.target_menu_btn.pack(side="right", fill="x", expand=True)

        # Clear file/session identity bar
        self.identity_lbl = tk.Label(
            self.outer,
            text="📄 대상 파일 탐색 중...",
            fg="#e7c6a5",
            bg="#221c17",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            width=1,
            padx=6,
            pady=3,
        )

        # Single / Auto PiP View
        self.single_frame = tk.Frame(self.outer, bg="#181512")

        self.pip_box = tk.Frame(
            self.single_frame,
            bg="#0f0d0b",
            highlightbackground="#4a392a",
            highlightthickness=1,
            width=PIP_W + 2,
            height=PIP_H + 2,
        )
        self.pip_box.pack(pady=(4, 5))
        self.pip_box.pack_propagate(False)

        self.image_lbl = tk.Label(
            self.pip_box,
            text="👁️ AI 시각 입력(스크린샷) 대기 중\nClaude / Antigravity가 화면을 보면 여기에 표시됩니다",
            fg="#bfaea0",
            bg="#0f0d0b",
            font=("Segoe UI", 9),
            justify="center",
            cursor="hand2",
        )
        self.image_lbl.pack(fill="both", expand=True)
        self.image_lbl.bind("<Button-1>", self._open_current_image)

        self.caption_lbl = tk.Label(
            self.single_frame,
            text="캡처 소스: 없음",
            fg="#bfaea0",
            bg="#181512",
            font=("Segoe UI", 8),
            anchor="w",
            width=1,
        )
        self.caption_lbl.pack(fill="x")

        self.title_lbl = tk.Label(
            self.single_frame,
            text="🤖 AI POV 대기 중",
            fg="#f5efe6",
            bg="#181512",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
            width=1,
        )
        self.title_lbl.pack(fill="x", pady=(2, 0))

        self.detail_lbl = tk.Label(
            self.single_frame,
            text="AI가 작업을 시작하면 자동으로 표시됩니다.",
            fg="#bfaea0",
            bg="#181512",
            font=("Segoe UI", 8),
            anchor="nw",
            justify="left",
            wraplength=340,
        )
        self.detail_lbl.pack(fill="both", expand=True, pady=(2, 0))

        # Multi-Live 2x2 Grid View
        self.multi_frame = tk.Frame(self.outer, bg="#181512")
        self.multi_tiles: list[dict[str, Any]] = []
        for idx in range(4):
            r, c = divmod(idx, 2)
            self.multi_frame.grid_columnconfigure(c, weight=1, uniform="cctv_col")
            self.multi_frame.grid_rowconfigure(r, weight=1, uniform="cctv_row")
            tile = tk.Frame(
                self.multi_frame,
                bg="#120f0c",
                highlightbackground="#3e3124",
                highlightthickness=1,
                padx=5,
                pady=4,
            )
            tile.grid(row=r, column=c, padx=3, pady=3, sticky="nsew")
            thead = tk.Frame(tile, bg="#120f0c")
            thead.pack(fill="x")
            src_badge = tk.Label(
                thead,
                text="IDLE",
                fg="#d4884e",
                bg="#251e18",
                font=("Segoe UI", 7, "bold"),
                padx=4,
            )
            src_badge.pack(side="left")
            live_dot = tk.Label(
                thead,
                text="○",
                fg="#bfaea0",
                bg="#120f0c",
                font=("Segoe UI", 7, "bold"),
                anchor="w",
                width=6,
                padx=3,
            )
            live_dot.pack(side="left")
            lock_btn = tk.Button(
                thead,
                text="🔒",
                fg="#bfaea0",
                bg="#120f0c",
                activebackground="#2a241f",
                bd=0,
                font=("Segoe UI", 8),
                cursor="hand2",
                padx=2,
                command=lambda i=idx: self._lock_multi_tile(i),
            )
            lock_btn.pack(side="right")

            name_lbl = tk.Label(
                tile,
                text="세션 대기 중",
                fg="#f5efe6",
                bg="#120f0c",
                font=("Segoe UI", 8, "bold"),
                anchor="w",
                width=1,
            )
            name_lbl.pack(fill="x", pady=(2, 2))

            img_box = tk.Frame(tile, bg="#0b0907", width=MULTI_TILE_W, height=MULTI_TILE_H)
            img_box.pack()
            img_box.pack_propagate(False)
            img_lbl = tk.Label(
                img_box,
                text="시각 입력 대기",
                fg="#7a6d62",
                bg="#0b0907",
                font=("Segoe UI", 8),
                cursor="hand2",
            )
            img_lbl.pack(fill="both", expand=True)
            img_lbl.bind("<Button-1>", lambda _e, i=idx: self._open_multi_tile_image(i))

            foot_lbl = tk.Label(
                tile,
                text="",
                fg="#bfaea0",
                bg="#120f0c",
                font=("Segoe UI", 7),
                anchor="w",
                width=1,
            )
            foot_lbl.pack(fill="x", pady=(2, 0))

            self.multi_tiles.append(
                {
                    "frame": tile,
                    "src_badge": src_badge,
                    "live_dot": live_dot,
                    "lock_btn": lock_btn,
                    "name_lbl": name_lbl,
                    "img_box": img_box,
                    "img_lbl": img_lbl,
                    "foot_lbl": foot_lbl,
                }
            )

        # Collapsible 1-hour screenshot history timeline drawer
        self.history_drawer = tk.Frame(
            self.outer,
            bg="#14110e",
            highlightbackground="#3e3124",
            highlightthickness=1,
            padx=5,
            pady=4,
        )
        h_head = tk.Frame(self.history_drawer, bg="#14110e")
        h_head.pack(fill="x", pady=(0, 3))
        self.history_header_lbl = tk.Label(
            h_head,
            text="🕒 최근 1시간 스샷 (72h 자동삭제)",
            fg="#e7c6a5",
            bg="#14110e",
            font=("Segoe UI", 7, "bold"),
            anchor="w",
        )
        self.history_header_lbl.pack(side="left")
        self.history_live_btn = tk.Button(
            h_head,
            text="🔴 라이브 복귀",
            fg="#181512",
            bg="#d4884e",
            activebackground="#e7a670",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=6,
            pady=1,
            command=self._exit_history_preview,
        )
        h_strip = tk.Frame(self.history_drawer, bg="#14110e")
        h_strip.pack(fill="x")
        self.history_prev_btn = tk.Button(
            h_strip,
            text="◀",
            fg="#f5efe6",
            bg="#26201a",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=4,
            command=lambda: self._shift_history_page(-1),
        )
        self.history_prev_btn.pack(side="left", padx=(0, 3), fill="y")
        self.history_slots: list[dict[str, Any]] = []
        for hidx in range(5):
            slot = tk.Frame(h_strip, bg="#0f0d0b", highlightbackground="#2d241c", highlightthickness=1)
            slot.pack(side="left", padx=2, expand=True, fill="both")
            thumb_lbl = tk.Label(
                slot,
                text="—",
                fg="#7a6d62",
                bg="#0f0d0b",
                font=("Segoe UI", 7),
                width=8,
                height=2,
                cursor="hand2",
            )
            thumb_lbl.pack(fill="x")
            time_lbl = tk.Label(
                slot,
                text="",
                fg="#bfaea0",
                bg="#0f0d0b",
                font=("Segoe UI", 6),
                cursor="hand2",
            )
            time_lbl.pack(fill="x")
            thumb_lbl.bind("<Button-1>", lambda _e, i=hidx: self._select_history_slot(i))
            time_lbl.bind("<Button-1>", lambda _e, i=hidx: self._select_history_slot(i))
            self.history_slots.append({"frame": slot, "thumb": thumb_lbl, "time": time_lbl})
        self.history_next_btn = tk.Button(
            h_strip,
            text="▶",
            fg="#f5efe6",
            bg="#26201a",
            bd=0,
            font=("Segoe UI", 7, "bold"),
            cursor="hand2",
            padx=4,
            command=lambda: self._shift_history_page(1),
        )
        self.history_next_btn.pack(side="right", padx=(3, 0), fill="y")

        self._setup_resize_grips()
        self._apply_layout_mode(save_config=False, animate=False)
        self._write_pid()
        save_window_config(
            self.session_id,
            x=self.pos_x,
            y=self.pos_y,
            preset=self.preset,
            minimized=self.minimized,
            hidden=self.hidden,
            pinned=self.pinned,
            watch_mode=self.watch_mode,
            target_session_id=self.target_session_id,
        )

        self._set_alpha_raw(0.0)
        if self.hidden or not self.pinned:
            self.root.withdraw()
            self.visible = False
        else:
            self.visible = True
            self._animate_alpha(HUD_ALPHA_MAX, duration_ms=FADE_IN_DURATION_MS)

        self.poll()
        self._cmd_after_id = self.root.after(CMD_POLL_MS, self._poll_commands)

    def dispatch_from_thread(self, fn: Any) -> None:
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _window_state_dict(self) -> dict[str, Any]:
        mode_key = "multi" if self.watch_mode == "multi" else "single"
        return {
            "visible": self.visible,
            "minimized": self.minimized,
            "hidden": self.hidden,
            "pinned": self.pinned,
            "watch_mode": self.watch_mode,
            "target_session_id": self.target_session_id,
            "preset": self.preset,
            "position": {"x": self.pos_x, "y": self.pos_y},
            "size": {"width": self.width, "height": self.height},
            "custom_size": mode_key in self._custom_sizes,
        }

    def _set_alpha_raw(self, alpha: float) -> None:
        clamped = max(0.0, min(HUD_ALPHA_MAX, float(alpha)))
        self._current_alpha = clamped
        try:
            self.root.attributes("-alpha", round(clamped, 3))
        except Exception:
            pass

    def _cancel_fade(self) -> None:
        if self._fade_after_id is not None:
            try:
                self.root.after_cancel(self._fade_after_id)
            except Exception:
                pass
            self._fade_after_id = None
        self._fade_on_complete = None

    def _animate_alpha(
        self,
        target_alpha: float,
        duration_ms: int = FADE_IN_DURATION_MS,
        start_alpha: float | None = None,
        on_complete: Any = None,
    ) -> None:
        self._cancel_fade()
        target = max(0.0, min(HUD_ALPHA_MAX, float(target_alpha)))
        self._target_alpha = target
        if start_alpha is not None:
            self._set_alpha_raw(start_alpha)
        start_val = self._current_alpha
        if duration_ms <= 0 or abs(target - start_val) < 0.015:
            self._set_alpha_raw(target)
            if on_complete is not None:
                on_complete()
            return

        start_t = time.perf_counter()
        dur_s = max(0.016, duration_ms / 1000.0)
        self._fade_on_complete = on_complete

        def _step() -> None:
            self._fade_after_id = None
            elapsed = time.perf_counter() - start_t
            t = min(1.0, max(0.0, elapsed / dur_s))
            eased = 1.0 - (1.0 - t) ** 3
            self._set_alpha_raw(start_val + (target - start_val) * eased)
            if t < 1.0:
                try:
                    self._fade_after_id = self.root.after(FADE_STEP_MS, _step)
                except Exception:
                    self._set_alpha_raw(target)
                    cb = self._fade_on_complete
                    self._fade_on_complete = None
                    if cb is not None:
                        cb()
            else:
                self._set_alpha_raw(target)
                cb = self._fade_on_complete
                self._fade_on_complete = None
                if cb is not None:
                    cb()

        try:
            self._fade_after_id = self.root.after(FADE_STEP_MS, _step)
        except Exception:
            self._set_alpha_raw(target)
            self._fade_on_complete = None
            if on_complete is not None:
                on_complete()

    def _show_window(self, immediate: bool = False) -> None:
        if self._closing:
            return
        try:
            is_withdrawn = str(self.root.state()) == "withdrawn"
        except Exception:
            is_withdrawn = True
        if (
            not is_withdrawn
            and self.visible
            and not immediate
            and self._target_alpha >= HUD_ALPHA_MAX - 0.015
            and (self._fade_after_id is not None or self._current_alpha >= HUD_ALPHA_MAX - 0.015)
        ):
            return
        self._cancel_fade()
        self.visible = True
        if is_withdrawn:
            if not immediate:
                self._set_alpha_raw(0.0)
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.root.lift()
        if immediate:
            self._set_alpha_raw(HUD_ALPHA_MAX)
        elif self._current_alpha < HUD_ALPHA_MAX - 0.015:
            self._animate_alpha(HUD_ALPHA_MAX, duration_ms=FADE_IN_DURATION_MS)
        else:
            self._set_alpha_raw(HUD_ALPHA_MAX)

    def _hide_window(self, on_complete: Any = None, immediate: bool = False) -> None:
        self._cancel_fade()
        self.visible = False

        def _finish_hide() -> None:
            if not self.visible:
                try:
                    self.root.withdraw()
                except Exception:
                    pass
            if on_complete is not None:
                on_complete()

        try:
            is_withdrawn = str(self.root.state()) == "withdrawn"
        except Exception:
            is_withdrawn = False
        if immediate or is_withdrawn or self._current_alpha <= 0.02:
            self._set_alpha_raw(0.0)
            _finish_hide()
        else:
            self._animate_alpha(0.0, duration_ms=FADE_OUT_DURATION_MS, on_complete=_finish_hide)

    def _setup_resize_grips(self) -> None:
        cursor_map = {
            "n": "size_ns",
            "s": "size_ns",
            "w": "size_we",
            "e": "size_we",
            "nw": "size_nw_se",
            "se": "size_nw_se",
            "ne": "size_ne_sw",
            "sw": "size_ne_sw",
        }
        for direction, cursor_name in cursor_map.items():
            grip = self.tk.Frame(self.root, bg="#181512", cursor=cursor_name)
            grip.bind("<ButtonPress-1>", lambda e, d=direction: self._start_resize(d, e))
            grip.bind("<B1-Motion>", self._on_resize)
            grip.bind("<ButtonRelease-1>", self._end_resize)
            grip.bind("<Enter>", lambda _e, g=grip: g.config(bg="#4a392a"))
            grip.bind("<Leave>", lambda _e, g=grip: g.config(bg="#181512"))
            self._resize_grips[direction] = grip
            if direction == "se":
                se_lbl = self.tk.Label(
                    grip,
                    text="◢",
                    fg="#8a745f",
                    bg="#181512",
                    font=("Segoe UI", 6),
                    cursor=cursor_name,
                    padx=0,
                    pady=0,
                )
                se_lbl.pack(fill="both", expand=True)
                se_lbl.bind("<ButtonPress-1>", lambda e: self._start_resize("se", e))
                se_lbl.bind("<B1-Motion>", self._on_resize)
                se_lbl.bind("<ButtonRelease-1>", self._end_resize)
                se_lbl.bind("<Enter>", lambda _e: se_lbl.config(fg="#d4884e", bg="#2a2119"))
                se_lbl.bind("<Leave>", lambda _e: se_lbl.config(fg="#8a745f", bg="#181512"))
                self._resize_se_lbl = se_lbl
        self._update_resize_grips_state()

    def _outer_hit_direction(self, event: Any) -> str:
        w = max(1, int(self.width))
        h = max(1, int(self.height))
        x, y = int(event.x), int(event.y)
        edge = RESIZE_EDGE_PX + 2
        corner = RESIZE_CORNER_PX + 2
        if self.minimized:
            if x <= edge:
                return "w"
            if x >= w - edge:
                return "e"
            return ""
        on_l = x <= edge
        on_r = x >= w - edge
        on_t = y <= edge
        on_b = y >= h - edge
        if x <= corner and y <= corner and (on_l or on_t):
            return "nw"
        if x >= w - corner and y <= corner and (on_r or on_t):
            return "ne"
        if x <= corner and y >= h - corner and (on_l or on_b):
            return "sw"
        if x >= w - corner and y >= h - corner and (on_r or on_b):
            return "se"
        if on_t:
            return "n"
        if on_b:
            return "s"
        if on_l:
            return "w"
        if on_r:
            return "e"
        return ""

    def _on_outer_motion(self, event: Any) -> None:
        if self._resizing:
            return
        d = self._outer_hit_direction(event)
        cmap = {
            "n": "size_ns",
            "s": "size_ns",
            "w": "size_we",
            "e": "size_we",
            "nw": "size_nw_se",
            "se": "size_nw_se",
            "ne": "size_ne_sw",
            "sw": "size_ne_sw",
        }
        try:
            self.outer.config(cursor=cmap.get(d, ""))
        except Exception:
            pass

    def _on_outer_press(self, event: Any) -> None:
        d = self._outer_hit_direction(event)
        if d:
            self._start_resize(d, event)

    def _update_resize_grips_state(self) -> None:
        if not self._resize_grips:
            return
        if self.minimized:
            for d in ("n", "s", "nw", "ne", "sw", "se"):
                self._resize_grips[d].place_forget()
            self._resize_grips["w"].place(x=1, y=1, width=RESIZE_EDGE_PX, relheight=1.0, height=-2)
            self._resize_grips["e"].place(relx=1.0, x=-(RESIZE_EDGE_PX + 1), y=1, width=RESIZE_EDGE_PX, relheight=1.0, height=-2)
            self._resize_grips["w"].lift()
            self._resize_grips["e"].lift()
            return

        placements = {
            "n": {"x": RESIZE_CORNER_PX, "y": 1, "relwidth": 1.0, "width": -2 * RESIZE_CORNER_PX, "height": RESIZE_EDGE_PX},
            "s": {"x": RESIZE_CORNER_PX, "rely": 1.0, "y": -(RESIZE_EDGE_PX + 1), "relwidth": 1.0, "width": -2 * RESIZE_CORNER_PX, "height": RESIZE_EDGE_PX},
            "w": {"x": 1, "y": RESIZE_CORNER_PX, "width": RESIZE_EDGE_PX, "relheight": 1.0, "height": -2 * RESIZE_CORNER_PX},
            "e": {"relx": 1.0, "x": -(RESIZE_EDGE_PX + 1), "y": RESIZE_CORNER_PX, "width": RESIZE_EDGE_PX, "relheight": 1.0, "height": -2 * RESIZE_CORNER_PX},
            "nw": {"x": 1, "y": 1, "width": RESIZE_CORNER_PX - 1, "height": RESIZE_CORNER_PX - 1},
            "ne": {"relx": 1.0, "x": -RESIZE_CORNER_PX, "y": 1, "width": RESIZE_CORNER_PX - 1, "height": RESIZE_CORNER_PX - 1},
            "sw": {"x": 1, "rely": 1.0, "y": -RESIZE_CORNER_PX, "width": RESIZE_CORNER_PX - 1, "height": RESIZE_CORNER_PX - 1},
            "se": {"relx": 1.0, "x": -RESIZE_CORNER_PX, "rely": 1.0, "y": -RESIZE_CORNER_PX, "width": RESIZE_CORNER_PX - 1, "height": RESIZE_CORNER_PX - 1},
        }
        for d, kw in placements.items():
            g = self._resize_grips[d]
            g.place(**kw)
            g.lift()

    def _get_mode_base_size(self) -> tuple[int, int]:
        return resolve_mode_window_size(
            {"custom_sizes": self._custom_sizes, "compact_width": self._compact_width},
            self.watch_mode,
            minimized=False,
            history_open=False,
        )

    def _sync_dynamic_viewport_sizes(self, rerender_images: bool = True) -> None:
        if self.minimized:
            return
        pip_w, pip_h, tile_w, tile_h = compute_dynamic_viewport_sizes(
            self.width, self.height, self.watch_mode, history_open=self.history_open
        )
        size_changed = (pip_w, pip_h, tile_w, tile_h) != (self._pip_w, self._pip_h, self._tile_w, self._tile_h)
        self._pip_w, self._pip_h, self._tile_w, self._tile_h = pip_w, pip_h, tile_w, tile_h
        if size_changed:
            self.pip_box.config(width=pip_w + 2, height=pip_h + 2)
            self.detail_lbl.config(wraplength=max(200, pip_w))
            for tile in self.multi_tiles:
                if "img_box" in tile:
                    tile["img_box"].config(width=tile_w, height=tile_h)
        if rerender_images or size_changed:
            if rerender_images:
                self._rerender_active_media()

    def _rerender_active_media(self) -> None:
        self.last_rendered_id = ""
        self._pip_img_state = ()
        self.multi_rendered_ids = ["", "", "", ""]
        if self.history_selected_id:
            img_path = get_history_image_path(self.history_selected_id)
            if img_path and img_path.is_file():
                try:
                    from PIL import ImageTk

                    with Image.open(img_path) as im:
                        im.load()
                        framed = render_pip_frame(im, self._pip_w, self._pip_h)
                    self.photo_ref = ImageTk.PhotoImage(framed)
                    self.image_lbl.config(image=self.photo_ref, text="")
                except Exception:
                    pass
        elif self.watch_mode == "multi" and (any(self._cached_slotted) or self._cached_sessions):
            self._update_multi_tiles(self._cached_slotted)
        elif self._latest_snapshot is not None:
            self._update_pip_image(self._latest_snapshot, self._latest_payload)
        if self.history_open:
            self._render_history_drawer()

    def _start_resize(self, direction: str, event: Any) -> None:
        self._resizing = True
        self._resize_dir = direction
        self._resize_start = (
            int(event.x_root),
            int(event.y_root),
            int(self.root.winfo_x()),
            int(self.root.winfo_y()),
            int(self.width),
            int(self.height),
        )

    def _on_resize(self, event: Any) -> None:
        if not self._resizing:
            return
        sx_mouse, sy_mouse, sx_win, sy_win, sw_win, sh_win = self._resize_start
        dx = int(event.x_root) - sx_mouse
        dy = int(event.y_root) - sy_mouse
        _vx, _vy, scr_w, scr_h = get_virtual_screen_bounds()
        max_w = max(MIN_MULTI_W, scr_w - 24)
        max_h = max(MIN_MULTI_H, scr_h - 40)

        if self.minimized:
            min_w, min_h = MIN_COMPACT_W, COMPACT_H
            max_h = COMPACT_H
        elif self.watch_mode == "multi":
            extra_h = HISTORY_DRAWER_H if self.history_open else 0
            min_w, min_h = MIN_MULTI_W, MIN_MULTI_H + extra_h
        else:
            extra_h = HISTORY_DRAWER_H if self.history_open else 0
            min_w, min_h = MIN_SINGLE_W, MIN_SINGLE_H + extra_h

        nx, ny, nw, nh = sx_win, sy_win, sw_win, sh_win
        d = self._resize_dir
        if "e" in d:
            nw = max(min_w, min(sw_win + dx, max_w))
        if "s" in d:
            nh = max(min_h, min(sh_win + dy, max_h))
        if "w" in d:
            nw = max(min_w, min(sw_win - dx, max_w))
            nx = sx_win + (sw_win - nw)
        if "n" in d:
            nh = max(min_h, min(sh_win - dy, max_h))
            ny = sy_win + (sh_win - nh)

        self.pos_x = nx
        self.pos_y = ny
        self.width = nw
        self.height = nh
        self.root.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self._sync_dynamic_viewport_sizes(rerender_images=False)
        if not self.minimized:
            if self._resize_rerender_after_id is not None:
                try:
                    self.root.after_cancel(self._resize_rerender_after_id)
                except Exception:
                    pass
            try:
                self._resize_rerender_after_id = self.root.after(55, self._on_resize_rerender_tick)
            except Exception:
                self._resize_rerender_after_id = None

    def _on_resize_rerender_tick(self) -> None:
        self._resize_rerender_after_id = None
        if self._resizing:
            self._rerender_active_media()

    def _end_resize(self, _event: Any = None) -> None:
        if not self._resizing:
            return
        self._resizing = False
        if self._resize_rerender_after_id is not None:
            try:
                self.root.after_cancel(self._resize_rerender_after_id)
            except Exception:
                pass
            self._resize_rerender_after_id = None

        cx, cy = clamp_to_virtual_screen(self.pos_x, self.pos_y, self.width, self.height)
        self.pos_x = cx
        self.pos_y = cy
        self.preset = "custom"
        self.root.geometry(f"{self.width}x{self.height}+{cx}+{cy}")

        if self.minimized:
            self._compact_width = self.width
            save_window_config(self.session_id, x=cx, y=cy, preset="custom", compact_width=self._compact_width)
        else:
            mode_key = "multi" if self.watch_mode == "multi" else "single"
            base_h = max(
                MIN_MULTI_H if mode_key == "multi" else MIN_SINGLE_H,
                self.height - (HISTORY_DRAWER_H if self.history_open else 0),
            )
            self._custom_sizes[mode_key] = {"width": int(self.width), "height": int(base_h)}
            self._sync_dynamic_viewport_sizes(rerender_images=True)
            save_window_config(
                self.session_id,
                x=cx,
                y=cy,
                preset="custom",
                width=int(self.width),
                height=int(base_h),
                custom_sizes=self._custom_sizes,
            )
        self._persist_current_state()

    def _reset_window_size(self) -> None:
        mode_key = "multi" if self.watch_mode == "multi" else "single"
        self._custom_sizes.pop(mode_key, None)
        if self.minimized:
            self._compact_width = COMPACT_W
        self._apply_layout_mode(save_config=False, animate=True)
        save_window_config(
            self.session_id,
            width=self.width,
            height=self.height - (HISTORY_DRAWER_H if self.history_open else 0),
            compact_width=self._compact_width,
            custom_sizes=self._custom_sizes,
        )
        self._persist_current_state()

    def _update_mode_buttons(self) -> None:
        active_bg, active_fg = "#d4884e", "#181512"
        idle_bg, idle_fg = "#251f19", "#bfaea0"
        self.mode_single_btn.config(
            bg=active_bg if self.watch_mode == "single" else idle_bg,
            fg=active_fg if self.watch_mode == "single" else idle_fg,
        )
        self.mode_multi_btn.config(
            bg=active_bg if self.watch_mode == "multi" else idle_bg,
            fg=active_fg if self.watch_mode == "multi" else idle_fg,
        )
        self.mode_auto_btn.config(
            bg=active_bg if self.watch_mode == "auto" else idle_bg,
            fg=active_fg if self.watch_mode == "auto" else idle_fg,
        )
        self.history_btn.config(
            bg=active_bg if self.history_open else idle_bg,
            fg=active_fg if self.history_open else "#e7c6a5",
        )

    def _apply_layout_mode(self, save_config: bool = True, animate: bool = True) -> None:
        self._update_mode_buttons()
        if self.minimized:
            self.bg_banner_lbl.pack_forget()
            self.mode_row.pack_forget()
            self.identity_lbl.pack_forget()
            self.single_frame.pack_forget()
            self.multi_frame.pack_forget()
            self.history_drawer.pack_forget()
            self.source_lbl.pack_forget()
            self.compact_title_lbl.pack(side="left", fill="x", expand=True, padx=(5, 4))
            self.width = self._compact_width
            self.height = COMPACT_H
            self.min_btn.config(text="▢ 복원")
        else:
            self.compact_title_lbl.pack_forget()
            if not self.source_lbl.winfo_manager():
                self.source_lbl.pack(side="left")
            self.bg_banner_lbl.pack(fill="x", pady=(3, 0))
            self.mode_row.pack(fill="x", pady=(3, 3))
            self.identity_lbl.pack(fill="x", pady=(0, 3))
            extra_h = HISTORY_DRAWER_H if self.history_open else 0
            base_w, base_h = self._get_mode_base_size()
            if self.watch_mode == "multi" and not self.history_selected_id:
                self.single_frame.pack_forget()
                self.multi_frame.pack(fill="both", expand=True)
                self.width = base_w
                self.height = base_h + extra_h
            else:
                self.multi_frame.pack_forget()
                self.single_frame.pack(fill="both", expand=True)
                self.width = base_w
                self.height = base_h + extra_h
            if self.history_open:
                self.history_drawer.pack(fill="x", pady=(4, 0))
            else:
                self.history_drawer.pack_forget()
            self.min_btn.config(text="—")

        self._sync_dynamic_viewport_sizes(rerender_images=not self.minimized)
        self._update_resize_grips_state()
        self.root.geometry(f"{self.width}x{self.height}+{self.pos_x}+{self.pos_y}")
        if save_config:
            save_window_config(
                self.session_id,
                minimized=self.minimized,
                watch_mode=self.watch_mode,
                target_session_id=self.target_session_id,
                x=self.pos_x,
                y=self.pos_y,
                width=self.width,
                height=self.height - (HISTORY_DRAWER_H if (not self.minimized and self.history_open) else 0),
                custom_sizes=self._custom_sizes,
                compact_width=self._compact_width,
            )
            self._persist_current_state()

    def _persist_current_state(self) -> None:
        active_sid = self.target_session_id if self.watch_mode == "single" and self.target_session_id else self.session_id
        snap = self._latest_snapshot or collect_pov_snapshot(session_id=active_sid)
        _, self.last_image_id = persist_snapshot(
            snap,
            self.last_image_id,
            session_id=self.session_id,
            window_state=self._window_state_dict(),
        )

    def _write_pid(self) -> None:
        pid_path = _pid_file(self.session_id)
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        pid_path.write_text(str(os.getpid()), encoding="utf-8")

    def _cleanup_pid(self) -> None:
        self._closing = True
        self._cancel_fade()
        for aid_attr in ("_poll_after_id", "_cmd_after_id", "_resize_rerender_after_id"):
            aid = getattr(self, aid_attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, aid_attr, None)
        if self._tray is not None:
            self._tray.stop()
            self._tray = None
        if getattr(self, "_mutex", None) is not None:
            self._mutex.release()
            self._mutex = None
        pid_path = _pid_file(self.session_id)
        try:
            if pid_path.is_file() and pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _start_drag(self, event: Any) -> None:
        self._drag_x = event.x
        self._drag_y = event.y
        self._dragging = True

    def _on_drag(self, event: Any) -> None:
        nx = self.root.winfo_x() + (event.x - self._drag_x)
        ny = self.root.winfo_y() + (event.y - self._drag_y)
        self.pos_x = nx
        self.pos_y = ny
        self.root.geometry(f"+{nx}+{ny}")

    def _end_drag(self, _event: Any = None) -> None:
        if not self._dragging:
            return
        self._dragging = False
        cx, cy = clamp_to_virtual_screen(self.pos_x, self.pos_y, self.width, self.height)
        self.pos_x = cx
        self.pos_y = cy
        self.preset = "custom"
        self.root.geometry(f"{self.width}x{self.height}+{cx}+{cy}")
        save_window_config(self.session_id, x=cx, y=cy, preset="custom")
        self._persist_current_state()

    def _set_watch_mode(self, mode: str, target_sid: str | None = None) -> None:
        norm_mode = normalize_watch_mode(mode, session_id=target_sid or self.target_session_id)
        if target_sid is not None:
            next_target_sid = normalize_session_id(target_sid)
        elif norm_mode == "single" and not self.target_session_id and self._latest_snapshot and self._latest_snapshot.session_id:
            next_target_sid = self._latest_snapshot.session_id
        elif norm_mode == "auto" and not self.session_id:
            next_target_sid = ""
        else:
            next_target_sid = self.target_session_id
        if norm_mode == self.watch_mode and next_target_sid == self.target_session_id:
            if self.watch_mode in {"single", "multi"} and not self.pinned:
                self.pinned = True
                self.pin_btn.config(fg="#d4884e", bg="#2b231d")
            return
        self.target_session_id = next_target_sid
        self.watch_mode = norm_mode
        if self.watch_mode in {"single", "multi"} and not self.pinned:
            self.pinned = True
            self.pin_btn.config(fg="#d4884e", bg="#2b231d")
        self.last_rendered_id = ""
        self._pip_img_state = ()
        self._pip_last_swap_at = 0.0
        self.multi_rendered_ids = ["", "", "", ""]
        self._multi_tile_last_swap_at = [0.0, 0.0, 0.0, 0.0]
        self._target_menu_sig = None
        self._apply_layout_mode(save_config=True, animate=False)
        self.poll_once()

    def _lock_current_or_single(self) -> None:
        cur_sid = self.target_session_id or (self._latest_snapshot.session_id if self._latest_snapshot else "")
        if not cur_sid and self._cached_sessions:
            cur_sid = self._cached_sessions[0].session_id
        self._set_watch_mode("single", target_sid=cur_sid)

    def _lock_multi_tile(self, idx: int) -> None:
        if 0 <= idx < len(self.multi_session_ids) and self.multi_session_ids[idx]:
            self._set_watch_mode("single", target_sid=self.multi_session_ids[idx])

    def _select_target_session(self, sid: str) -> None:
        self._set_watch_mode("single", target_sid=sid)

    def _refresh_target_menu(self, sessions: list[PovSessionInfo]) -> None:
        menu_sig = (
            self.watch_mode,
            self.target_session_id,
            self.minimized,
            tuple((s.session_id, bool(s.active), s.label[:30], s.file_name) for s in sessions[:10]),
        )
        if menu_sig == self._target_menu_sig:
            return
        self._target_menu_sig = menu_sig
        self.target_menu.delete(0, "end")
        self.target_menu.add_command(
            label="🎬 CCTV 멀티뷰 (2x2 전체 보기)",
            command=lambda: self._set_watch_mode("multi"),
        )
        self.target_menu.add_command(
            label="🔄 자동 전환 (최신 활성 AI)",
            command=lambda: self._set_watch_mode("auto", target_sid=""),
        )
        self.target_menu.add_separator()
        for sess in sessions[:10]:
            mark = "●" if sess.active else "○"
            lock = "✓ " if (self.watch_mode == "single" and self.target_session_id == sess.session_id) else ""
            item_lbl = f"{lock}{mark} {sess.label} [{sess.file_name}]"
            self.target_menu.add_command(
                label=item_lbl[:64],
                command=lambda s_id=sess.session_id: self._select_target_session(s_id),
            )
        self.target_menu.add_separator()
        self.target_menu.add_command(label="↙ 왼쪽 하단 배치", command=lambda: self._move_window(preset="bottom-left"))
        self.target_menu.add_command(label="↘ 오른쪽 하단 배치", command=lambda: self._move_window(preset="bottom-right"))
        self.target_menu.add_command(label="↖ 왼쪽 상단 배치", command=lambda: self._move_window(preset="top-left"))
        self.target_menu.add_command(label="↗ 오른쪽 상단 배치", command=lambda: self._move_window(preset="top-right"))
        self.target_menu.add_separator()
        self.target_menu.add_command(
            label="▢ 전체 창 복원" if self.minimized else "— 컴팩트 바로 최소화",
            command=self._toggle_minimize,
        )
        self.target_menu.add_command(label="📐 기본 크기로 복원", command=self._reset_window_size)
        self.target_menu.add_command(label="▽ 트레이로 숨기기", command=self._hide_to_tray)

    def _toggle_history_drawer(self) -> None:
        self.history_open = not self.history_open
        if not self.history_open:
            self.history_selected_id = ""
            self.last_rendered_id = ""
            self._pip_img_state = ()
        else:
            self.history_page = 0
            self._history_drawer_sig = None
            self._refresh_history_state(force=True)
        self._apply_layout_mode(save_config=False, animate=False)
        if self.history_open:
            self._render_history_drawer()
        else:
            self.poll_once()

    def _shift_history_page(self, delta: int) -> None:
        max_page = max(0, (len(self._history_items) - 1) // 5)
        self.history_page = max(0, min(self.history_page + delta, max_page))
        self._history_drawer_sig = None
        self._render_history_drawer()

    def _exit_history_preview(self) -> None:
        if not self.history_selected_id:
            return
        self.history_selected_id = ""
        self.last_rendered_id = ""
        self._pip_img_state = ()
        self.multi_rendered_ids = ["", "", "", ""]
        self._history_drawer_sig = None
        self.history_live_btn.pack_forget()
        self._apply_layout_mode(save_config=False, animate=False)
        self.poll_once()

    def _select_history_slot(self, slot_idx: int) -> None:
        if not (0 <= slot_idx < len(self._history_slot_ids)):
            return
        entry_id = self._history_slot_ids[slot_idx]
        if not entry_id:
            return
        entry = next((it for it in self._history_items if it.get("id") == entry_id), None)
        img_path = get_history_image_path(entry_id)
        if not entry or not img_path or not img_path.is_file():
            return
        self.history_selected_id = entry_id
        self.last_rendered_id = ""
        self._pip_img_state = ()
        self._history_drawer_sig = None
        self.current_image_target = img_path
        self._apply_layout_mode(save_config=False, animate=False)
        try:
            from PIL import ImageTk

            with Image.open(img_path) as im:
                im.load()
                framed = render_pip_frame(im, self._pip_w, self._pip_h)
            self.photo_ref = ImageTk.PhotoImage(framed)
            self.image_lbl.config(image=self.photo_ref, text="")
        except Exception:
            return
        self.caption_lbl.config(
            text=f"🕒 히스토리 [{entry.get('time_label', '')}] · {entry.get('relative_label', '')} · 클릭해 열기"
        )
        self.title_lbl.config(text=f"🕒 {entry.get('source', 'AI')} · {str(entry.get('title') or entry.get('label') or '')[:46]}")
        self.detail_lbl.config(text=f"저장 해상도 {entry.get('thumb_dimensions', '')} (원본 {entry.get('orig_dimensions', '')}) · 72시간 경과 시 자동 삭제")
        self.history_live_btn.pack(side="right")
        self._render_history_drawer()

    def _refresh_history_state(self, force: bool = False) -> None:
        now_ts = time.time()
        if not force and (now_ts - self._last_history_refresh) < 5.0:
            return
        self._last_history_refresh = now_ts
        res = list_history_entries(now=now_ts, limit=60)
        self._history_items = list(res.get("items") or [])
        cnt = int(res.get("recent_1h_count") or 0)
        total_cnt = int(res.get("total_count") or 0)
        mb = (int(res.get("total_bytes") or 0)) / (1024.0 * 1024.0)
        self._cfg_widget("history_btn", self.history_btn, text=f"🕒 1h ({cnt})")
        self._cfg_widget(
            "history_header_lbl",
            self.history_header_lbl,
            text=f"🕒 1시간 {cnt}장 · 보관 {total_cnt}장 ({mb:.1f}MB) · 72h 자동삭제",
        )

    def _render_history_drawer(self) -> None:
        from PIL import ImageTk

        thumb_w = max(56, min(96, (self.width - 110) // 5))
        thumb_h = max(32, min(46, int(thumb_w * 9 / 16)))
        start = self.history_page * 5
        page_items = self._history_items[start : start + 5]
        drawer_sig = (
            self.history_page,
            self.history_selected_id,
            thumb_w,
            thumb_h,
            tuple(str(it.get("id") or "") for it in page_items),
        )
        if drawer_sig == self._history_drawer_sig:
            return
        self._history_drawer_sig = drawer_sig
        for idx, slot in enumerate(self.history_slots):
            if idx < len(page_items):
                item = page_items[idx]
                eid = str(item.get("id") or "")
                self._history_slot_ids[idx] = eid
                is_sel = eid == self.history_selected_id
                slot["frame"].config(highlightbackground="#d4884e" if is_sel else "#2d241c")
                slot["time"].config(
                    text=str(item.get("time_label") or "")[:5],
                    fg="#d4884e" if is_sel else "#bfaea0",
                )
                img_path = get_history_image_path(eid)
                if img_path and img_path.is_file():
                    try:
                        with Image.open(img_path) as im:
                            im.load()
                            thumb = ImageOps.contain(im.convert("RGB"), (thumb_w, thumb_h), method=Image.Resampling.BILINEAR)
                        ref = ImageTk.PhotoImage(thumb)
                        self._history_thumb_refs[idx] = ref
                        slot["thumb"].config(image=ref, text="", width=thumb_w, height=thumb_h)
                    except Exception:
                        self._history_thumb_refs[idx] = None
                        slot["thumb"].config(image="", text="IMG")
                else:
                    self._history_thumb_refs[idx] = None
                    slot["thumb"].config(image="", text="—")
            else:
                self._history_slot_ids[idx] = ""
                self._history_thumb_refs[idx] = None
                slot["frame"].config(highlightbackground="#2d241c")
                slot["thumb"].config(image="", text="—", width=8, height=2)
                slot["time"].config(text="", fg="#7a6d62")

    def _set_minimized(self, value: bool) -> None:
        if self.minimized == bool(value):
            return
        self.minimized = bool(value)
        self._apply_layout_mode(save_config=True)

    def _toggle_minimize(self) -> None:
        self._set_minimized(not self.minimized)

    def _set_pinned(self, value: bool) -> None:
        self.pinned = bool(value)
        self.pin_btn.config(
            fg="#d4884e" if self.pinned else "#bfaea0",
            bg="#2b231d" if self.pinned else "#181512",
        )
        if self.pinned and not self.hidden and not self.visible:
            self._show_window()
        save_window_config(self.session_id, pinned=self.pinned)
        self._persist_current_state()

    def _toggle_pin(self) -> None:
        self._set_pinned(not self.pinned)

    def _hide_to_tray(self) -> None:
        self.hidden = True
        self._hide_window()
        save_window_config(self.session_id, hidden=True)
        self._persist_current_state()

    def _reopen_from_tray(self) -> None:
        self.hidden = False
        if not self.pinned:
            self.pinned = True
            self.pin_btn.config(fg="#d4884e", bg="#2b231d")
        self._show_window()
        save_window_config(self.session_id, hidden=False, pinned=self.pinned)
        self._persist_current_state()

    def _dismiss(self) -> None:
        self.pinned = False
        self.pin_btn.config(fg="#bfaea0", bg="#181512")
        self.dismissed_mtime = time.time()
        self._hide_window()
        save_window_config(self.session_id, pinned=False)
        self._persist_current_state()

    def _close_window(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._persist_current_state()

        def _destroy_now() -> None:
            self._cleanup_pid()
            try:
                self.root.quit()
                self.root.destroy()
            except Exception:
                pass

        self._hide_window(on_complete=_destroy_now)

    def _move_window(self, x: int | None = None, y: int | None = None, preset: str | None = None) -> None:
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        target_w, target_h = self._get_mode_base_size()
        nx, ny, npreset = resolve_window_position(
            self.session_id, sw, sh, target_w, target_h, x=x, y=y, preset=preset
        )
        self.pos_x = nx
        self.pos_y = ny
        self.preset = npreset
        self.root.geometry(f"{self.width}x{self.height}+{nx}+{ny}")
        save_window_config(self.session_id, x=nx, y=ny, preset=npreset)
        self._persist_current_state()

    def _poll_commands(self) -> None:
        if self._cmd_after_id is not None:
            try:
                self.root.after_cancel(self._cmd_after_id)
            except Exception:
                pass
            self._cmd_after_id = None
        if self._closing:
            return
        cmd_path = _cmd_file(self.session_id)
        if cmd_path.is_file():
            cmd = _safe_read_json(cmd_path)
            try:
                cmd_path.unlink(missing_ok=True)
            except OSError:
                pass
            action = str(cmd.get("action") or "").lower()
            if action == "hide":
                self._hide_to_tray()
            elif action == "show":
                self._reopen_from_tray()
            elif action == "minimize":
                self._set_minimized(True)
            elif action == "restore":
                self._set_minimized(False)
            elif action == "toggle_minimize":
                self._toggle_minimize()
            elif action == "pin":
                self._set_pinned(True)
            elif action == "unpin":
                self._set_pinned(False)
            elif action == "set_mode":
                self._set_watch_mode(
                    str(cmd.get("watch_mode") or "auto"),
                    target_sid=str(cmd.get("target_session_id")) if cmd.get("target_session_id") is not None else None,
                )
            elif action == "move":
                self._move_window(
                    x=int(cmd["x"]) if isinstance(cmd.get("x"), (int, float)) else None,
                    y=int(cmd["y"]) if isinstance(cmd.get("y"), (int, float)) else None,
                    preset=str(cmd["preset"]) if cmd.get("preset") else None,
                )
            elif action == "configure":
                if "watch_mode" in cmd and cmd["watch_mode"]:
                    self._set_watch_mode(
                        str(cmd["watch_mode"]),
                        target_sid=str(cmd.get("target_session_id")) if cmd.get("target_session_id") is not None else None,
                    )
                elif "target_session_id" in cmd and cmd["target_session_id"]:
                    self._set_watch_mode("single", target_sid=str(cmd["target_session_id"]))
                if "minimized" in cmd and cmd["minimized"] is not None:
                    self._set_minimized(bool(cmd["minimized"]))
                if "pinned" in cmd and cmd["pinned"] is not None:
                    self._set_pinned(bool(cmd["pinned"]))
                if cmd.get("hidden") is True:
                    self._hide_to_tray()
                elif cmd.get("hidden") is False:
                    self._reopen_from_tray()
                if cmd.get("preset") or (cmd.get("x") is not None and cmd.get("y") is not None):
                    self._move_window(
                        x=int(cmd["x"]) if isinstance(cmd.get("x"), (int, float)) else None,
                        y=int(cmd["y"]) if isinstance(cmd.get("y"), (int, float)) else None,
                        preset=str(cmd["preset"]) if cmd.get("preset") else None,
                    )
            elif action == "reset_size":
                self._reset_window_size()
            elif action == "stop":
                self._close_window()
                return
        if not self._closing:
            self._cmd_after_id = self.root.after(CMD_POLL_MS, self._poll_commands)

    def _open_current_image(self, _event: Any = None) -> None:
        cache_file = _image_file(self.session_id)
        target = self.current_image_target or (cache_file if cache_file.is_file() else None)
        if target and target.is_file():
            try:
                if os.name == "nt":
                    os.startfile(str(target))
                else:
                    subprocess.Popen(["xdg-open", str(target)])
            except OSError:
                pass

    def _open_multi_tile_image(self, idx: int) -> None:
        if 0 <= idx < len(self.multi_image_targets):
            target = self.multi_image_targets[idx]
            if target and target.is_file():
                try:
                    if os.name == "nt":
                        os.startfile(str(target))
                    else:
                        subprocess.Popen(["xdg-open", str(target)])
                except OSError:
                    pass

    def _cfg_widget(self, key: str, widget: Any, **kwargs: Any) -> bool:
        sig = tuple(sorted(kwargs.items()))
        if self._widget_cfg_cache.get(key) == sig:
            return False
        widget.config(**kwargs)
        self._widget_cfg_cache[key] = sig
        return True

    def _update_pip_image(self, snapshot: PovSnapshot, payload: dict[str, Any]) -> None:
        cache_file = _image_file(self.session_id)
        img_target = snapshot.image.file_path if (snapshot.image and snapshot.image.file_path) else None
        self.current_image_target = img_target or (cache_file if cache_file.is_file() else None)

        snap_sid = snapshot.session_id or snapshot.source
        session_changed = snap_sid != self._pip_session_id
        if session_changed:
            self._pip_session_id = snap_sid
            self._pip_miss_polls = 0
            self._pip_last_swap_at = 0.0

        render_key = payload.get("image_id") or ("cached" if cache_file.is_file() else "")
        pip_state = (render_key, self._pip_w, self._pip_h)
        already_showing = bool(self.last_rendered_id and self.photo_ref is not None)
        size_changed = bool(self._pip_img_state and self._pip_img_state[1:] != (self._pip_w, self._pip_h))

        if snapshot.image is None and not payload.get("image_available"):
            if already_showing and not session_changed:
                self._pip_miss_polls += 1
                if self._pip_miss_polls <= IMAGE_LOSS_GRACE_POLLS:
                    return
        else:
            self._pip_miss_polls = 0

        if render_key and (render_key != self.last_rendered_id or pip_state != self._pip_img_state):
            now_mono = time.monotonic()
            within_cooldown = (
                already_showing
                and not session_changed
                and not size_changed
                and (now_mono - self._pip_last_swap_at) < IMAGE_SWAP_COOLDOWN_SEC
            )
            if not within_cooldown:
                pil_src: Image.Image | None = None
                if snapshot.image is not None:
                    pil_src = load_pil_image(snapshot.image)
                elif cache_file.is_file():
                    try:
                        pil_src = Image.open(cache_file)
                        pil_src.load()
                    except Exception:
                        pil_src = None
                if pil_src is not None:
                    from PIL import ImageTk

                    framed = render_pip_frame(pil_src, self._pip_w, self._pip_h)
                    self.photo_ref = ImageTk.PhotoImage(framed)
                    self.image_lbl.config(image=self.photo_ref, text="")
                    self.last_rendered_id = render_key
                    self._pip_img_state = pip_state
                    self._pip_last_swap_at = now_mono

        if payload.get("image_label"):
            dim = payload.get("image_dimensions")
            dim_part = f" ({dim})" if dim else ""
            caption_txt = f"👁️ {payload['image_label']}{dim_part} · 클릭해 크게 보기"
        elif cache_file.is_file():
            caption_txt = "👁️ 최근 캡처 캐시 표시 중 · 클릭해 크게 보기"
        else:
            caption_txt = "캡처 소스: 스크린샷 대기 중"
        self._cfg_widget("caption_lbl", self.caption_lbl, text=caption_txt)

    def _update_multi_tiles(
        self,
        slotted: list[PovSessionInfo | None],
        now: float | None = None,
    ) -> None:
        from PIL import ImageTk

        now = now if now is not None else time.time()
        now_mono = time.monotonic()
        padded: list[PovSessionInfo | None] = list(slotted[:4]) + [None] * max(0, 4 - len(slotted))
        for idx in range(4):
            tile = self.multi_tiles[idx]
            sess = padded[idx]
            if sess is not None:
                slot_changed = self._multi_tile_slot_sids[idx] != sess.session_id
                if slot_changed:
                    self._multi_tile_slot_sids[idx] = sess.session_id
                    self._multi_tile_miss_polls[idx] = 0
                    self._multi_tile_last_swap_at[idx] = 0.0
                _, _, grace_rem, _ = compute_idle_timing(sess, now=now)
                self.multi_session_ids[idx] = sess.session_id
                src_tag = "AG" if sess.source == "Antigravity" else sess.source.upper()
                self._cfg_widget(
                    f"mt_{idx}_src",
                    tile["src_badge"],
                    text=f"C{idx + 1} · {src_tag}",
                    fg="#d4884e",
                )
                self._cfg_widget(
                    f"mt_{idx}_dot",
                    tile["live_dot"],
                    text="●" if sess.active else f"○ {max(0, int(round(grace_rem)))}s",
                    fg="#6ee7b7" if sess.active else "#8c7d70",
                )
                self._cfg_widget(f"mt_{idx}_name", tile["name_lbl"], text=sess.label[:24])
                self._cfg_widget(f"mt_{idx}_foot", tile["foot_lbl"], text=sess.title[:36])
                if sess.image is not None:
                    self._multi_tile_miss_polls[idx] = 0
                    self.multi_image_targets[idx] = sess.image.file_path
                    img_state = ("img", sess.image.image_id, self._tile_w, self._tile_h)
                    already_showing = bool(self.multi_rendered_ids[idx] and self.multi_photo_refs[idx] is not None)
                    size_changed = bool(
                        self._multi_tile_img_states[idx]
                        and self._multi_tile_img_states[idx][0] == "img"
                        and self._multi_tile_img_states[idx][2:] != (self._tile_w, self._tile_h)
                    )
                    if sess.image.image_id != self.multi_rendered_ids[idx] or img_state != self._multi_tile_img_states[idx]:
                        within_cooldown = (
                            already_showing
                            and not slot_changed
                            and not size_changed
                            and (now_mono - self._multi_tile_last_swap_at[idx]) < IMAGE_SWAP_COOLDOWN_SEC
                        )
                        if not within_cooldown:
                            pil_src = load_pil_image(sess.image)
                            if pil_src is not None:
                                framed = render_pip_frame(pil_src, self._tile_w, self._tile_h)
                                self.multi_photo_refs[idx] = ImageTk.PhotoImage(framed)
                                tile["img_lbl"].config(image=self.multi_photo_refs[idx], text="")
                                self.multi_rendered_ids[idx] = sess.image.image_id
                                self._multi_tile_img_states[idx] = img_state
                                self._multi_tile_last_swap_at[idx] = now_mono
                else:
                    already_showing = bool(self.multi_rendered_ids[idx] and self.multi_photo_refs[idx] is not None)
                    keep_existing = False
                    if already_showing and not slot_changed:
                        self._multi_tile_miss_polls[idx] += 1
                        keep_existing = self._multi_tile_miss_polls[idx] <= IMAGE_LOSS_GRACE_POLLS
                    if not keep_existing:
                        self.multi_image_targets[idx] = None
                        if sess.active:
                            proj_lbl = sess.project_name or sess.label
                            wait_txt = f"⚙️ 진행중\n{proj_lbl[:22]}\n{sess.title[:28]}"
                            wait_fg = "#e7c6a5"
                        else:
                            wait_txt = "시각 입력 대기"
                            wait_fg = "#7a6d62"
                        img_state = ("wait", wait_txt)
                        if self._multi_tile_img_states[idx] != img_state or self.multi_rendered_ids[idx] != "":
                            self.multi_photo_refs[idx] = None
                            tile["img_lbl"].config(image="", text=wait_txt, fg=wait_fg)
                            self.multi_rendered_ids[idx] = ""
                            self._multi_tile_img_states[idx] = img_state
                            self._multi_tile_last_swap_at[idx] = 0.0
            else:
                self._multi_tile_slot_sids[idx] = ""
                self._multi_tile_miss_polls[idx] = 0
                self._multi_tile_last_swap_at[idx] = 0.0
                self.multi_session_ids[idx] = ""
                self.multi_image_targets[idx] = None
                self._cfg_widget(f"mt_{idx}_src", tile["src_badge"], text=f"C{idx + 1} · EMPTY", fg="#7a6d62")
                self._cfg_widget(f"mt_{idx}_dot", tile["live_dot"], text="○", fg="#7a6d62")
                self._cfg_widget(f"mt_{idx}_name", tile["name_lbl"], text="대기 슬롯")
                self._cfg_widget(f"mt_{idx}_foot", tile["foot_lbl"], text="")
                img_state = ("empty", "감지된 세션 없음")
                if self._multi_tile_img_states[idx] != img_state or self.multi_rendered_ids[idx] != "":
                    self.multi_photo_refs[idx] = None
                    tile["img_lbl"].config(image="", text="감지된 세션 없음")
                    self.multi_rendered_ids[idx] = ""
                    self._multi_tile_img_states[idx] = img_state

    def _stabilize_auto_snapshot(
        self,
        sessions: list[PovSessionInfo],
        snapshot: PovSnapshot,
        now: float,
    ) -> PovSnapshot:
        """Prevent 1s auto-mode ping-ponging between concurrent active AI sessions."""
        if self.watch_mode != "auto" or self.target_session_id or self.session_id:
            return snapshot
        now_mono = time.monotonic()
        cur_sid = self._auto_active_sid
        if not cur_sid:
            if snapshot.active and snapshot.session_id:
                self._auto_active_sid = snapshot.session_id
            return snapshot
        cur_sess = next((s for s in sessions if s.session_id == cur_sid), None)
        if cur_sess is None or not cur_sess.active:
            self._auto_active_sid = snapshot.session_id if (snapshot.active and snapshot.session_id) else ""
            self._auto_challenger_sid = ""
            self._auto_challenger_since = 0.0
            return snapshot
        if snapshot.session_id == cur_sid or not snapshot.active:
            self._auto_challenger_sid = ""
            self._auto_challenger_since = 0.0
            if snapshot.session_id != cur_sid:
                return _snapshot_from_sessions(sessions, now=now, session_id=cur_sid)
            return snapshot
        challenger = snapshot.session_id
        if challenger != self._auto_challenger_sid:
            self._auto_challenger_sid = challenger
            self._auto_challenger_since = now_mono
        if (now_mono - self._auto_challenger_since) < AUTO_SESSION_SWITCH_DEBOUNCE_SEC:
            return _snapshot_from_sessions(sessions, now=now, session_id=cur_sid)
        self._auto_active_sid = challenger
        self._auto_challenger_sid = ""
        self._auto_challenger_since = 0.0
        return snapshot

    def poll_once(self) -> None:
        now = time.time()
        now_mono = time.monotonic()
        sessions = collect_pov_sessions(now=now, limit=16)
        bbs_tasks = collect_bbs_active_tasks(now=now)
        bg_summary = build_background_summary(sessions, bbs_tasks)
        slotted = sync_cctv_slots(sessions, now=now)
        self._cached_sessions = sessions
        self._cached_slotted = slotted
        self._refresh_target_menu(sessions)

        effective_sid = ""
        if self.watch_mode == "single":
            effective_sid = self.target_session_id or self.session_id
            if not effective_sid and sessions:
                effective_sid = sessions[0].session_id
                self.target_session_id = effective_sid
        snapshot = _snapshot_from_sessions(sessions, now=now, session_id=effective_sid)
        snapshot = self._stabilize_auto_snapshot(sessions, snapshot, now)
        self._latest_snapshot = snapshot

        bg_banner = str(bg_summary.get("bg_status_banner") or "대기 중")
        bg_detail = str(bg_summary.get("bg_status_detail") or "")
        bg_cnt = int(bg_summary.get("bg_active_count") or 0)
        if bg_cnt > 0:
            self._cfg_widget(
                "bg_banner_lbl",
                self.bg_banner_lbl,
                text=f"🔄 {bg_banner} · {bg_detail}",
                fg="#f5efe6",
                bg="#282018",
            )
        else:
            self._cfg_widget(
                "bg_banner_lbl",
                self.bg_banner_lbl,
                text=f"⏸️ {bg_banner}",
                fg="#bfaea0",
                bg="#1d1814",
            )

        mode_prefix = {"single": "🔒 고정", "multi": "🎬 멀티", "auto": "🔄 자동"}.get(self.watch_mode, "🔄 자동")
        if self.watch_mode == "multi":
            slotted_items = [s for s in slotted if s is not None]
            active_cnt = max(bg_cnt, sum(1 for s in slotted_items if s.active))
            conn_cnt = len(slotted_items)
            self._cfg_widget("source_lbl", self.source_lbl, text=f"MULTI ({conn_cnt})")
            self._cfg_widget(
                "live_lbl",
                self.live_lbl,
                text=f"● {active_cnt} 진행중" if active_cnt else "○ 대기",
                fg="#6ee7b7" if active_cnt else "#bfaea0",
                bg="#1f2922" if active_cnt else "#26211c",
            )
            self._cfg_widget(
                "identity_lbl",
                self.identity_lbl,
                text=f"🎬 멀티 라이브 · 활성 {active_cnt}개 / 연결 {conn_cnt}개 슬롯 고정",
            )
            self._cfg_widget(
                "compact_title_lbl",
                self.compact_title_lbl,
                text=bg_banner if bg_cnt > 0 else f"멀티 라이브 ({conn_cnt} 슬롯 대기)",
                fg="#f5efe6" if bg_cnt > 0 else "#bfaea0",
            )
            self._cfg_widget("target_menu_btn", self.target_menu_btn, text="🎬 멀티 라이브 (2x2) ▾")
            self._update_multi_tiles(slotted, now=now)
        else:
            src_upper = snapshot.source.upper()
            self._cfg_widget("source_lbl", self.source_lbl, text=src_upper)
            if snapshot.active:
                self._cfg_widget("live_lbl", self.live_lbl, text="● LIVE", fg="#6ee7b7", bg="#1f2922")
            else:
                self._cfg_widget("live_lbl", self.live_lbl, text="○ IDLE", fg="#bfaea0", bg="#26211c")

            id_label = snapshot.label or snapshot.source
            file_part = snapshot.file_name or (Path(snapshot.session_file).name if snapshot.session_file else "-")
            self._cfg_widget("identity_lbl", self.identity_lbl, text=f"{mode_prefix} · {id_label}  [{file_part}]")
            self._cfg_widget("target_menu_btn", self.target_menu_btn, text=f"🎯 {id_label[:22]} ▾")
            self._cfg_widget("title_lbl", self.title_lbl, text=snapshot.title[:54])
            self._cfg_widget("detail_lbl", self.detail_lbl, text=snapshot.detail[:140])
            compact_txt = (
                bg_banner
                if bg_cnt > 0
                else f"[{src_upper}] {snapshot.project_name or file_part[:16]} · {snapshot.title[:16]}"
            )
            self._cfg_widget(
                "compact_title_lbl",
                self.compact_title_lbl,
                text=compact_txt,
                fg="#f5efe6" if bg_cnt > 0 else "#bfaea0",
            )

        any_active = snapshot.active or bg_cnt > 0 or (self.watch_mode == "multi" and any(s.active for s in slotted if s is not None))
        if any_active and snapshot.activity_mtime > self.dismissed_mtime:
            self._auto_hide_deadline = now_mono + AUTO_HIDE_GRACE_SEC
        should_show = (not self.hidden) and (
            self.pinned
            or (any_active and snapshot.activity_mtime > self.dismissed_mtime)
            or (self.visible and now_mono < self._auto_hide_deadline and snapshot.activity_mtime > self.dismissed_mtime)
        )
        if should_show:
            if not self.visible:
                self._show_window()
        else:
            if self.visible:
                self._hide_window()

        payload, self.last_image_id = persist_snapshot(
            snapshot,
            self.last_image_id,
            session_id=self.session_id,
            window_state=self._window_state_dict(),
            bg_summary=bg_summary,
        )
        self._latest_payload = payload
        for sess in sessions[:4]:
            if sess.image is not None and sess.image.image_id not in self._recorded_history_ids:
                rec = record_history_snapshot(
                    sess.image,
                    source=sess.source,
                    session_id=sess.session_id,
                    label=sess.label,
                    file_name=sess.file_name,
                    title=sess.title,
                )
                if rec is not None:
                    self._recorded_history_ids.add(sess.image.image_id)
                    if len(self._recorded_history_ids) > 512:
                        self._recorded_history_ids.clear()
        self._refresh_history_state()
        if self.history_open:
            self._render_history_drawer()
        if self.watch_mode != "multi" and not self.history_selected_id:
            self._update_pip_image(snapshot, payload)

    def poll(self) -> None:
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        if self._closing:
            return
        if not self._resizing and not self._dragging:
            self.poll_once()
        if not self._closing:
            self._poll_after_id = self.root.after(POLL_MS, self.poll)

    def run(self) -> None:
        if self.enable_tray and os.name == "nt":
            tip = f"Atlas AI POV ({self.session_id[:12]})" if self.session_id else "Atlas AI POV Cam"
            self._tray = _Win32TrayIcon(self, tooltip=tip)
            self._tray.start()
        try:
            self.root.mainloop()
        finally:
            self._cleanup_pid()


def _snapshot_from_sessions(
    sessions_raw: list[PovSessionInfo],
    screenshots_dir: Path | None = None,
    now: float | None = None,
    active_window_sec: float = ACTIVE_WINDOW_SEC,
    session_id: str = "",
) -> PovSnapshot:
    now = now if now is not None else time.time()
    norm_sid = normalize_session_id(session_id)
    if norm_sid:
        for sess in sessions_raw:
            if sess.session_id == norm_sid:
                return PovSnapshot(
                    active=sess.active,
                    source=sess.source,
                    title=sess.title,
                    detail=sess.detail,
                    activity_mtime=sess.activity_mtime,
                    session_file=sess.session_file,
                    image=sess.image,
                    session_id=norm_sid,
                    label=sess.label,
                    file_name=sess.file_name,
                    project_name=sess.project_name,
                )
        return PovSnapshot(
            active=False,
            source="Idle",
            title=f"🎥 고정 세션 대기 ({norm_sid[:16]})",
            detail="해당 세션을 찾지 못했거나 로그가 아직 기록되지 않았습니다.",
            activity_mtime=0.0,
            session_file="",
            image=None,
            session_id=norm_sid,
            label=norm_sid,
            file_name=norm_sid,
            project_name="",
        )

    active_sess = [s for s in sessions_raw if s.active]
    top_active = max(active_sess, key=lambda s: s.activity_mtime) if active_sess else None
    top_any = max(sessions_raw, key=lambda s: s.activity_mtime) if sessions_raw else None
    capture_image = scan_recent_screenshots(screenshots_dir, now=now)
    capture_active = capture_image is not None and (now - capture_image.mtime) <= active_window_sec

    img_candidates = [s.image for s in sessions_raw if s.image is not None]
    if capture_image is not None:
        img_candidates.append(capture_image)

    chosen_sid = ""
    chosen_label = ""
    chosen_file_name = ""
    chosen_proj = ""

    if top_active is not None:
        source, title, detail, act_mtime, session_file = (
            top_active.source,
            top_active.title,
            top_active.detail,
            top_active.activity_mtime,
            top_active.session_file,
        )
        chosen_sid, chosen_label, chosen_file_name, chosen_proj = (
            top_active.session_id,
            top_active.label,
            top_active.file_name,
            top_active.project_name,
        )
        chosen_image = top_active.image
    elif capture_active and capture_image is not None:
        source, title, detail, act_mtime, session_file = (
            "Capture",
            "📸 최근 스크린샷 감지",
            capture_image.label,
            capture_image.mtime,
            str(capture_image.file_path or ""),
        )
        chosen_label = "Capture · 스크린샷"
        chosen_file_name = capture_image.file_path.name if capture_image.file_path else "capture.png"
        chosen_image = capture_image
    elif top_any is not None:
        source, title, detail, act_mtime, session_file = (
            top_any.source,
            top_any.title or f"🤖 {top_any.source} 대기 중",
            top_any.detail or "새 작업을 기다리는 중...",
            top_any.activity_mtime,
            top_any.session_file,
        )
        chosen_sid, chosen_label, chosen_file_name, chosen_proj = (
            top_any.session_id,
            top_any.label,
            top_any.file_name,
            top_any.project_name,
        )
        chosen_image = top_any.image
    else:
        source, title, detail, act_mtime, session_file = (
            "Idle",
            "🎥 AI POV Cam 대기 중",
            "Claude · Antigravity · Codex 작업이 시작되면 자동으로 표시됩니다.",
            0.0,
            "",
        )
        chosen_label = "대기 중"
        chosen_file_name = ""
        chosen_image = None

    if chosen_image is None and img_candidates:
        chosen_image = max(img_candidates, key=lambda im: im.mtime)

    return PovSnapshot(
        active=(top_active is not None or capture_active),
        source=source,
        title=title,
        detail=detail,
        activity_mtime=act_mtime,
        session_file=session_file,
        image=chosen_image,
        session_id=chosen_sid,
        label=chosen_label,
        file_name=chosen_file_name,
        project_name=chosen_proj,
    )


def cmd_status(session_id: str = "") -> dict[str, Any]:
    sid = normalize_session_id(session_id)
    now = time.time()
    sessions_raw = collect_pov_sessions(now=now, limit=16)
    bbs_tasks = collect_bbs_active_tasks(now=now)
    bg_summary = build_background_summary(sessions_raw, bbs_tasks)
    slotted = sync_cctv_slots(sessions_raw, now=now)
    slot_map = {s.session_id: idx for idx, s in enumerate(slotted) if s is not None}
    for sess in sessions_raw[:4]:
        if sess.image is not None:
            record_history_snapshot(
                sess.image,
                source=sess.source,
                session_id=sess.session_id,
                label=sess.label,
                file_name=sess.file_name,
                title=sess.title,
            )
    cfg = load_window_config("")
    effective_sid = sid
    if not sid and cfg.get("watch_mode") == "single" and cfg.get("target_session_id"):
        effective_sid = normalize_session_id(str(cfg["target_session_id"]))
    snapshot = _snapshot_from_sessions(sessions_raw, now=now, session_id=effective_sid)
    state_path = _state_file(sid)
    prev_state = _safe_read_json(state_path)
    prev_id = str(prev_state.get("image_id") or "")
    running_pid = read_running_pid(sid)
    live_hud_fresh = (
        running_pid is not None
        and int(prev_state.get("pid") or 0) == running_pid
        and prev_state.get("hud_version") == HUD_VERSION
        and (now - float(prev_state.get("updated_at") or 0.0)) < 5.0
    )
    if live_hud_fresh:
        payload = dict(prev_state)
        payload["ok"] = True
        payload["running"] = True
        payload["pid"] = running_pid
        payload.update(bg_summary)
    else:
        payload, _ = persist_snapshot(snapshot, prev_id, session_id=sid, bg_summary=bg_summary)
    sessions = [
        _build_session_status_entry(
            s,
            cache_image=(s.session_id == sid),
            now=now,
            cctv_slot=slot_map.get(s.session_id),
        )
        for s in sessions_raw
    ]
    cctv_slots = [
        (
            _build_session_status_entry(s, cache_image=False, now=now, cctv_slot=idx)
            if s is not None
            else None
        )
        for idx, s in enumerate(slotted)
    ]
    windows = list_running_windows()
    hist = list_history_entries(limit=48)
    payload["sessions"] = sessions
    payload["cctv_slots"] = cctv_slots
    payload["cctv_idle_grace_sec"] = CCTV_IDLE_GRACE_SEC
    payload["bbs_active_tasks"] = bbs_tasks
    payload.update(bg_summary)
    payload["windows"] = windows
    payload["window_count"] = len(windows)
    payload["history_summary"] = {
        "recent_1h_count": hist["recent_1h_count"],
        "total_count": hist["total_count"],
        "total_bytes": hist["total_bytes"],
        "retention_hours": hist["retention_hours"],
        "history_dir": hist["history_dir"],
    }
    payload["history_items"] = hist["items"]
    return payload


def cmd_history(include_all: bool = False, limit: int = 120) -> dict[str, Any]:
    return list_history_entries(include_all=include_all, limit=limit)


def cmd_cleanup_history(retention_hours: float = 72.0) -> dict[str, Any]:
    res = cleanup_expired_history(retention_sec=max(0.0, retention_hours) * 3600.0)
    hist = list_history_entries(limit=48)
    return {**hist, "cleanup": res, "message": f"72시간 경과 스샷 {res['deleted_count']}장을 정리했습니다."}


def cmd_clear_history() -> dict[str, Any]:
    res = clear_all_history()
    hist = list_history_entries(limit=48)
    return {**hist, "cleared": res, "message": res["message"]}


def _stop_single_pid(session_id: str = "") -> bool:
    sid = normalize_session_id(session_id)
    pid = read_running_pid(sid)
    stopped = False
    if pid is not None:
        send_hud_command(sid, "stop")
        for _ in range(5):
            if not is_pid_alive(pid):
                stopped = True
                break
            time.sleep(0.08)
        if not stopped:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
            else:
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
            for _ in range(10):
                if not is_pid_alive(pid):
                    stopped = True
                    break
                time.sleep(0.08)
    try:
        _pid_file(sid).unlink(missing_ok=True)
    except OSError:
        pass
    return stopped


def cmd_stop(session_id: str = "", stop_all: bool = False) -> dict[str, Any]:
    sid = normalize_session_id(session_id)
    stopped = False
    if sid:
        stopped = _stop_single_pid(sid)
        msg = f"세션({sid[:14]}) HUD를 종료했습니다." if stopped else f"세션({sid[:14]}) HUD 종료 확인 중입니다."
    else:
        stopped = _stop_single_pid("")
        if stop_all or True:
            for w in list_running_windows():
                if w["session_id"]:
                    stopped = _stop_single_pid(w["session_id"]) or stopped
        msg = "AI POV Cam HUD를 종료했습니다." if stopped else "실행 중인 AI POV Cam HUD가 없습니다."
    st = cmd_status(sid)
    st["stopped"] = stopped
    st["message"] = msg
    return st


def cmd_launch(
    pin: bool = False,
    session_id: str = "",
    minimized: bool = False,
    x: int | None = None,
    y: int | None = None,
    preset: str | None = None,
    watch_mode: str | None = None,
    target_session_id: str = "",
) -> dict[str, Any]:
    sid = normalize_session_id(session_id)
    target_sid = normalize_session_id(target_session_id or sid)
    mode = normalize_watch_mode(watch_mode, session_id=target_sid)
    existing = read_running_pid(sid)
    if existing is not None:
        st_existing = _safe_read_json(_state_file(sid))
        if st_existing.get("hud_version") != HUD_VERSION:
            _stop_single_pid(sid)
            existing = None
    if existing is not None:
        send_hud_command(
            sid,
            "configure",
            pinned=True if (pin or mode in {"single", "multi"}) else None,
            minimized=True if minimized else None,
            hidden=False,
            watch_mode=mode,
            target_session_id=target_sid,
            x=x,
            y=y,
            preset=preset,
        )
        time.sleep(0.15)
        st = cmd_status(sid)
        st["message"] = (
            f"세션({sid[:14]}) HUD를 보이기/업데이트했습니다 (PID {existing})."
            if sid
            else f"AI POV Cam HUD를 {mode} 모드로 업데이트했습니다 (PID {existing})."
        )
        return st

    if existing is None:
        _cleanup_duplicate_hud_processes(sid)

    save_updates: dict[str, Any] = {
        "hidden": False,
        "pinned": pin or bool(sid) or mode in {"single", "multi"},
        "watch_mode": mode,
        "target_session_id": target_sid,
    }
    if minimized:
        save_updates["minimized"] = True
    if x is not None and y is not None:
        save_updates["x"] = x
        save_updates["y"] = y
        save_updates["preset"] = preset or "custom"
    elif preset:
        save_updates["preset"] = preset
    save_window_config(sid, **save_updates)

    script = Path(__file__).resolve()
    exe = sys.executable
    if os.name == "nt":
        pyw = Path(exe).with_name("pythonw.exe")
        if pyw.is_file():
            exe = str(pyw)
    args = [exe, str(script), "--mode", mode]
    if sid:
        args.extend(["--session-id", sid])
    if target_sid:
        args.extend(["--target-session-id", target_sid])
    if pin or sid or mode in {"single", "multi"}:
        args.append("--pin")
    if minimized:
        args.append("--minimized")
    if x is not None and y is not None:
        args.extend(["--x", str(x), "--y", str(y)])
    if preset:
        args.extend(["--preset", preset])

    creation_flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0
    subprocess.Popen(
        args,
        cwd=str(script.parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
    )
    new_pid = None
    for _ in range(25):
        new_pid = read_running_pid(sid)
        if new_pid is not None:
            break
        time.sleep(0.1)
    if new_pid is not None:
        for _ in range(15):
            st_ready = _safe_read_json(_state_file(sid))
            if int(st_ready.get("pid") or 0) == new_pid and st_ready.get("hud_version") == HUD_VERSION:
                break
            time.sleep(0.1)
    st = cmd_status(sid)
    if sid:
        st["message"] = f"세션({sid[:14]}) 독립 고정 창을 실행했습니다."
    elif mode == "multi":
        st["message"] = "AI POV Cam 멀티 라이브(2x2) 창을 실행했습니다."
    elif mode == "single" and target_sid:
        st["message"] = f"선택한 세션({target_sid[:14]}) 단일 고정 모드로 HUD를 띄웠습니다."
    elif pin:
        st["message"] = "AI POV Cam HUD를 고정(Pin) 모드로 띄웠습니다."
    else:
        st["message"] = "AI POV Cam HUD 데몬을 시작했습니다."
    return st


def cmd_launch_multi(limit: int = 4) -> dict[str, Any]:
    """Launch independent single-locked HUD windows for all active (or top recent) sessions."""
    sessions = collect_pov_sessions(limit=8)
    targets = [s for s in sessions if s.active][:limit]
    if not targets:
        targets = sessions[: min(2, limit)]
    launched: list[str] = []
    for sess in targets:
        cmd_launch(pin=True, session_id=sess.session_id, preset="cascade", watch_mode="single", target_session_id=sess.session_id)
        launched.append(sess.session_id)
    st = cmd_status("")
    st["launched_sessions"] = launched
    st["message"] = (
        f"활성 세션 {len(launched)}개의 독립 관점캠 창을 나란히 띄웠습니다."
        if launched
        else "실행할 활성 Claude/Antigravity 세션을 찾지 못했습니다."
    )
    return st


def cmd_control(
    action: str,
    session_id: str = "",
    x: int | None = None,
    y: int | None = None,
    preset: str | None = None,
    pin: bool | None = None,
    minimized: bool | None = None,
    watch_mode: str | None = None,
    target_session_id: str | None = None,
) -> dict[str, Any]:
    """Apply hide/show/minimize/restore/move/set_mode/configure to a running HUD or saved config."""
    sid = normalize_session_id(session_id)
    act = action.strip().lower()

    if act == "show" and read_running_pid(sid) is None:
        return cmd_launch(
            pin=True if pin is None else pin,
            session_id=sid,
            minimized=bool(minimized),
            x=x,
            y=y,
            preset=preset,
            watch_mode=watch_mode,
            target_session_id=target_session_id or sid,
        )

    existing_pid = read_running_pid(sid)
    if existing_pid is not None:
        st_existing = _safe_read_json(_state_file(sid))
        if st_existing.get("hud_version") != HUD_VERSION:
            _stop_single_pid(sid)
            return cmd_launch(
                pin=True if pin is None else pin,
                session_id=sid,
                minimized=bool(minimized) if minimized is not None else (act == "minimize"),
                x=x,
                y=y,
                preset=preset,
                watch_mode=watch_mode,
                target_session_id=target_session_id or sid,
            )

    sent = False
    if act in {"hide", "show", "minimize", "restore", "toggle_minimize", "pin", "unpin"}:
        sent = send_hud_command(sid, act)
        if act == "hide":
            save_window_config(sid, hidden=True)
        elif act == "show":
            save_window_config(sid, hidden=False)
        elif act == "minimize":
            save_window_config(sid, minimized=True)
        elif act == "restore":
            save_window_config(sid, minimized=False)
    elif act in {"move", "configure", "set_mode"}:
        norm_target = normalize_session_id(target_session_id) if target_session_id is not None else None
        norm_mode = normalize_watch_mode(watch_mode, session_id=norm_target or sid) if watch_mode else None
        sent = send_hud_command(
            sid,
            act,
            x=x,
            y=y,
            preset=preset,
            pinned=pin,
            minimized=minimized,
            watch_mode=norm_mode,
            target_session_id=norm_target,
        )
        upd: dict[str, Any] = {}
        if norm_mode:
            upd["watch_mode"] = norm_mode
        if norm_target is not None:
            upd["target_session_id"] = norm_target
        if x is not None and y is not None:
            upd["x"] = x
            upd["y"] = y
            upd["preset"] = preset or "custom"
        elif preset:
            sw, sh = get_virtual_screen_bounds()[2:4]
            cfg_cur = load_window_config(sid)
            eff_mode = norm_mode or str(cfg_cur.get("watch_mode") or "auto")
            pw, ph = resolve_mode_window_size(cfg_cur, eff_mode)
            px, py = compute_preset_position(preset, sw, sh, pw, ph)
            upd["x"] = px
            upd["y"] = py
            upd["preset"] = preset
        if pin is not None:
            upd["pinned"] = pin
        if minimized is not None:
            upd["minimized"] = minimized
        if upd:
            save_window_config(sid, **upd)

    if sent:
        time.sleep(0.18)
    st = cmd_status(sid)
    msg_map = {
        "hide": "AI POV Cam 창을 트레이로 숨겼습니다.",
        "show": "AI POV Cam 창을 다시 열었습니다.",
        "minimize": "컴팩트 바 모드로 최소화했습니다.",
        "restore": "전체 PiP 모드로 복원했습니다.",
        "toggle_minimize": "최소화/복원 상태를 전환했습니다.",
        "move": "창 배치 위치를 업데이트했습니다.",
        "set_mode": "감시 모드를 변경했습니다.",
        "configure": "HUD 창 설정을 업데이트했습니다.",
    }
    st["message"] = msg_map.get(act, "HUD 상태를 업데이트했습니다.")
    return st


def main() -> int:
    parser = argparse.ArgumentParser(description="Atlas AI POV Cam HUD")
    parser.add_argument("--status", action="store_true", help="Print live POV & HUD status JSON")
    parser.add_argument("--launch", action="store_true", help="Start HUD background daemon")
    parser.add_argument("--launch-multi", action="store_true", help="Launch independent HUD windows for active sessions")
    parser.add_argument("--stop", action="store_true", help="Stop running HUD daemon")
    parser.add_argument("--all", action="store_true", help="Apply stop across all HUD windows")
    parser.add_argument("--hide", action="store_true", help="Hide running HUD to tray")
    parser.add_argument("--show", action="store_true", help="Reopen hidden HUD or launch if stopped")
    parser.add_argument("--minimize", action="store_true", help="Switch HUD to compact bar mode")
    parser.add_argument("--restore", action="store_true", help="Restore HUD from compact bar mode")
    parser.add_argument("--toggle-minimize", action="store_true", help="Toggle compact bar minimize")
    parser.add_argument("--configure", action="store_true", help="Update HUD position/preset/mode/state")
    parser.add_argument("--once-json", action="store_true", help="Alias for --status")
    parser.add_argument("--history", action="store_true", help="Print 1-hour screenshot history timeline JSON")
    parser.add_argument("--history-all", action="store_true", help="Include all retained (up to 72h) screenshots in --history")
    parser.add_argument("--cleanup-history", action="store_true", help="Purge screenshots older than 72 hours")
    parser.add_argument("--clear-history", action="store_true", help="Delete all saved screenshot history")
    parser.add_argument("--pin", action="store_true", help="Keep HUD visible even while idle")
    parser.add_argument("--unpin", action="store_true", help="Allow HUD to auto-hide when idle")
    parser.add_argument("--minimized", action="store_true", help="Start minimized in compact bar mode")
    parser.add_argument("--no-minimized", action="store_true", help="Restore expanded HUD mode")
    parser.add_argument("--session-id", default="", help="Dedicated window session ID")
    parser.add_argument("--target-session-id", default="", help="Target session ID for single-lock mode")
    parser.add_argument("--mode", default=None, help="Watch mode (auto|single|multi)")
    parser.add_argument("--x", type=int, default=None, help="Initial or target X coordinate")
    parser.add_argument("--y", type=int, default=None, help="Initial or target Y coordinate")
    parser.add_argument("--preset", default=None, help="Placement preset (bottom-left|bottom-right|top-left|top-right|cascade)")
    parser.add_argument("--no-tray", action="store_true", help="Disable Windows system tray icon")
    args = parser.parse_args()

    sid = normalize_session_id(args.session_id)
    target_sid = normalize_session_id(args.target_session_id)

    if args.status or args.once_json:
        print(json.dumps(cmd_status(sid), ensure_ascii=False))
        return 0
    if args.history:
        print(json.dumps(cmd_history(include_all=args.history_all), ensure_ascii=False))
        return 0
    if args.cleanup_history:
        print(json.dumps(cmd_cleanup_history(), ensure_ascii=False))
        return 0
    if args.clear_history:
        print(json.dumps(cmd_clear_history(), ensure_ascii=False))
        return 0
    if args.stop:
        print(json.dumps(cmd_stop(sid, stop_all=args.all), ensure_ascii=False))
        return 0
    if args.launch_multi:
        print(json.dumps(cmd_launch_multi(), ensure_ascii=False))
        return 0
    if args.hide:
        print(json.dumps(cmd_control("hide", session_id=sid), ensure_ascii=False))
        return 0
    if args.show:
        print(
            json.dumps(
                cmd_control(
                    "show",
                    session_id=sid,
                    x=args.x,
                    y=args.y,
                    preset=args.preset,
                    pin=True if args.pin else (False if args.unpin else None),
                    watch_mode=args.mode,
                    target_session_id=target_sid or None,
                ),
                ensure_ascii=False,
            )
        )
        return 0
    if args.minimize:
        print(json.dumps(cmd_control("minimize", session_id=sid), ensure_ascii=False))
        return 0
    if args.restore:
        print(json.dumps(cmd_control("restore", session_id=sid), ensure_ascii=False))
        return 0
    if args.toggle_minimize:
        print(json.dumps(cmd_control("toggle_minimize", session_id=sid), ensure_ascii=False))
        return 0
    if args.configure:
        pin_opt = True if args.pin else (False if args.unpin else None)
        min_opt = True if args.minimized else (False if args.no_minimized else None)
        print(
            json.dumps(
                cmd_control(
                    "configure",
                    session_id=sid,
                    x=args.x,
                    y=args.y,
                    preset=args.preset,
                    pin=pin_opt,
                    minimized=min_opt,
                    watch_mode=args.mode,
                    target_session_id=target_sid if args.target_session_id else None,
                ),
                ensure_ascii=False,
            )
        )
        return 0
    if args.launch:
        print(
            json.dumps(
                cmd_launch(
                    pin=args.pin,
                    session_id=sid,
                    minimized=args.minimized,
                    x=args.x,
                    y=args.y,
                    preset=args.preset,
                    watch_mode=args.mode,
                    target_session_id=target_sid,
                ),
                ensure_ascii=False,
            )
        )
        return 0

    try:
        AiPovHud(
            pinned=args.pin,
            session_id=sid,
            minimized=True if args.minimized else None,
            x=args.x,
            y=args.y,
            preset=args.preset,
            enable_tray=not args.no_tray,
            watch_mode=args.mode,
            target_session_id=target_sid,
        ).run()
    except DuplicateHudInstanceError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

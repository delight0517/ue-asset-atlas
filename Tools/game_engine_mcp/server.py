"""Unified Blender <-> Roblox Studio <-> Unreal Engine 5.8 MCP Server."""

from __future__ import annotations

import json
import os
import queue
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

from mixamo_pipeline import build_bundle, build_roblox_controller_stub, build_roblox_player_starter, parse_action_map_json, resolve_bundle_files, validate_action_map

from ue_remote import (
    build_ue5_import_and_objectify_script,
    build_ue5_motion_import_script,
    build_ue5_playable_character_script,
    discover_ue_nodes,
    execute_ue_python,
)

mcp = FastMCP("game-engine-mcp")

BLENDER_HOST = "127.0.0.1"
BLENDER_PORT = 9876
PAINTER_HOST = "127.0.0.1"
PAINTER_PORT = 29876
ROBLOX_HTTP_PORT = 28860
ATLAS_HTTP_PORT = 4178


def _is_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _resolve_substance_painter_exe() -> str:
    env_hint = os.environ.get("ATLAS_SUBSTANCE_PAINTER_EXE", "").strip()
    if env_hint and os.path.isfile(env_hint):
        return env_hint
    candidates: list[Path] = []
    # 1. Steam libraryfolders.vdf + default Steam path
    steam_roots = [
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
    ]
    vdf = Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf")
    if vdf.is_file():
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
            import re
            for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                steam_roots.append(Path(m.group(1).replace("\\\\", "\\")))
        except Exception:
            pass
    for root in steam_roots:
        common = root / "steamapps" / "common"
        if common.is_dir():
            for d in sorted(common.glob("Substance 3D Painter*"), reverse=True):
                exe = d / "Adobe Substance 3D Painter.exe"
                if exe.is_file():
                    candidates.append(exe)
    # 2. Standalone Adobe Program Files
    adobe_root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Adobe"
    if adobe_root.is_dir():
        for d in sorted(adobe_root.glob("Adobe Substance 3D Painter*"), reverse=True):
            exe = d / "Adobe Substance 3D Painter.exe"
            if exe.is_file():
                candidates.append(exe)
    return str(candidates[0]) if candidates else ""


def _send_painter_command(payload: dict[str, Any], timeout: float = 180.0) -> dict[str, Any]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((PAINTER_HOST, PAINTER_PORT))
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        return json.loads(raw) if raw else {"ok": False, "error": "Empty response from Substance Painter"}
    except Exception as exc:
        return {"ok": False, "error": f"Substance Painter Live Link not reachable on {PAINTER_HOST}:{PAINTER_PORT}: {exc}"}
    finally:
        s.close()


def _resolve_blender_exe() -> str:
    pf_root = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Blender Foundation")
    if os.path.isdir(pf_root):
        for d in sorted((x for x in os.listdir(pf_root) if x.startswith("Blender ")), reverse=True):
            exe = os.path.join(pf_root, d, "blender.exe")
            if os.path.isfile(exe):
                return exe
    return os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Programs",
        "Blender Foundation",
        "Blender 5.2.5",
        "blender-5.2.5-windows-x64",
        "blender.exe",
    )


BLENDER52_EXE = _resolve_blender_exe()
UE58_EDITOR_EXE = r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"
ROBLOX_PLUGINS_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "Plugins"

_roblox_cmd_queue: queue.Queue[dict[str, Any]] = queue.Queue()
_roblox_results: dict[str, dict[str, Any]] = {}
_roblox_last_poll_ts: float = 0.0
_roblox_place_name: str = ""
_roblox_http_started = False
_roblox_owns_port = False
_roblox_http_server: ThreadingHTTPServer | None = None
_roblox_lock = threading.Lock()


def _shared_roblox_hub_base() -> str:
    return f"http://127.0.0.1:{ROBLOX_HTTP_PORT}"


def _fetch_shared_roblox_status(timeout: float = 0.8) -> dict[str, Any] | None:
    try:
        req = urllib.request.Request(f"{_shared_roblox_hub_base()}/status", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _atlas_roblox_hub_active(timeout: float = 0.4) -> bool:
    """Return True if UE Asset Atlas is running and managing port 28860."""
    if ROBLOX_HTTP_PORT != 28860 or ATLAS_HTTP_PORT <= 0:
        return False
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{ATLAS_HTTP_PORT}/__api/roblox_bridge_status",
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _release_roblox_http_server_async() -> None:
    """Shut down the fallback HTTP server cleanly so UE Asset Atlas can claim port 28860."""
    def _stop() -> None:
        global _roblox_http_started, _roblox_owns_port, _roblox_http_server
        time.sleep(0.02)
        with _roblox_lock:
            srv = _roblox_http_server
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        with _roblox_lock:
            if _roblox_http_server is srv:
                _roblox_http_server = None
                _roblox_owns_port = False
                _roblox_http_started = False

    threading.Thread(target=_stop, daemon=True).start()


def _dispatch_via_shared_roblox_hub(cmd: dict[str, Any], wait_seconds: float = 8.0) -> dict[str, Any]:
    wait_ms = max(500, min(30000, int(wait_seconds * 1000)))
    url = f"{_shared_roblox_hub_base()}/dispatch?wait_ms={wait_ms}"
    payload = json.dumps(cmd).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(2.0, wait_seconds + 2.0)) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else {"ok": False, "error": "Invalid response from shared hub"}
    except Exception as exc:
        return {
            "ok": False,
            "queued": False,
            "note": f"Shared Roblox bridge hub on port {ROBLOX_HTTP_PORT} unreachable: {exc}",
        }


def _local_roblox_status_dict() -> dict[str, Any]:
    age = time.time() - _roblox_last_poll_ts if _roblox_last_poll_ts > 0 else None
    return {
        "ok": True,
        "hub": "game_engine_mcp",
        "http_listening": _roblox_owns_port,
        "port": ROBLOX_HTTP_PORT,
        "studio_connected": age is not None and age < 5.0,
        "last_poll_age_sec": round(age, 2) if age is not None else None,
        "place": _roblox_place_name,
        "pending_commands": _roblox_cmd_queue.qsize(),
        "plugin_installed": (ROBLOX_PLUGINS_DIR / "BlenderRobloxMCPBridge.lua").is_file(),
    }


class _RobloxHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        global _roblox_last_poll_ts, _roblox_place_name
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/poll":
            _roblox_last_poll_ts = time.time()
            qs = urllib.parse.parse_qs(parsed.query)
            place = (qs.get("place") or [""])[0]
            if place:
                _roblox_place_name = place
            try:
                cmd = _roblox_cmd_queue.get_nowait()
                body = json.dumps(cmd).encode("utf-8")
            except queue.Empty:
                body = b"null"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/status":
            body = json.dumps(_local_roblox_status_dict()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/result":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
                cmd_id = str(data.get("id", ""))
                if cmd_id:
                    _roblox_results[cmd_id] = data
            except Exception:
                pass
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return
        if parsed.path == "/handover":
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            body = b'{"ok":true,"handing_over":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            _release_roblox_http_server_async()
            return
        if parsed.path == "/dispatch":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                cmd = json.loads(raw)
            except Exception:
                cmd = {}
            if not isinstance(cmd, dict) or not cmd.get("id"):
                err = b'{"ok":false,"error":"Missing command id"}'
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                wait_ms = max(500, min(30000, int((qs.get("wait_ms") or ["8000"])[0])))
            except ValueError:
                wait_ms = 8000
            cmd_id = str(cmd["id"])
            _roblox_cmd_queue.put(cmd)
            deadline = time.time() + (wait_ms / 1000.0)
            resp_obj: dict[str, Any] = {
                "ok": False,
                "queued": True,
                "hub": "game_engine_mcp",
                "note": "Roblox Studio plugin did not reply within timeout (ensure Studio is open with Blender MCP Bridge enabled).",
            }
            while time.time() < deadline:
                if cmd_id in _roblox_results:
                    resp_obj = _roblox_results.pop(cmd_id)
                    break
                time.sleep(0.05)
            body = json.dumps(resp_obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


def _ensure_roblox_http_server() -> None:
    global _roblox_http_started, _roblox_owns_port, _roblox_http_server
    with _roblox_lock:
        if _roblox_owns_port:
            return
        if _fetch_shared_roblox_status(timeout=0.4) is not None or _atlas_roblox_hub_active(timeout=0.4):
            _roblox_http_server = None
            _roblox_owns_port = False
            _roblox_http_started = False
            return
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", ROBLOX_HTTP_PORT), _RobloxHandler)
            srv.daemon_threads = True
            t = threading.Thread(target=lambda s=srv: s.serve_forever(poll_interval=0.1), daemon=True)
            t.start()
            _roblox_http_server = srv
            _roblox_owns_port = True
            _roblox_http_started = True
        except OSError:
            _roblox_http_server = None
            _roblox_owns_port = False
            _roblox_http_started = False


def _send_blender_command(cmd_type: str, params: dict[str, Any] | None = None, timeout: float = 60.0) -> dict[str, Any]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((BLENDER_HOST, BLENDER_PORT))
        payload = json.dumps({"type": cmd_type, "params": params or {}}) + "\n"
        s.sendall(payload.encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        return json.loads(raw) if raw else {"status": "error", "message": "Empty response from Blender"}
    except Exception as exc:
        return {"status": "error", "message": f"Blender bridge not reachable on {BLENDER_HOST}:{BLENDER_PORT}: {exc}"}
    finally:
        s.close()


def _dispatch_roblox_command(cmd: dict[str, Any], wait_seconds: float = 8.0) -> dict[str, Any]:
    cmd_id = str(cmd.get("id") or uuid.uuid4())
    cmd["id"] = cmd_id
    if not _roblox_owns_port:
        if _fetch_shared_roblox_status(timeout=0.5) is not None:
            return _dispatch_via_shared_roblox_hub(cmd, wait_seconds=wait_seconds)
        _ensure_roblox_http_server()
        if not _roblox_owns_port:
            return _dispatch_via_shared_roblox_hub(cmd, wait_seconds=wait_seconds)

    _roblox_cmd_queue.put(cmd)
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if cmd_id in _roblox_results:
            return _roblox_results.pop(cmd_id)
        time.sleep(0.1)
    return {"ok": False, "queued": True, "note": "Roblox Studio plugin did not reply within timeout (ensure Studio is open with Blender MCP Bridge enabled)."}


def _build_rbxmx_xml(name: str, mode: str, interact_kind: str, dims: list[float]) -> str:
    sx = max(0.5, float(dims[0]) if len(dims) > 0 else 4.0)
    sy = max(0.5, float(dims[2]) if len(dims) > 2 else 4.0)
    sz = max(0.5, float(dims[1]) if len(dims) > 1 else 4.0)
    part_name = "HumanoidRootPart" if mode == "character" else ("Handle" if mode == "tool" else "PrimaryMesh")
    anchored = "true" if (mode == "prop" and interact_kind != "pickup") else "false"
    extra = ""
    if mode == "character":
        extra = f"""
      <Item class="Humanoid">
        <Properties>
          <string name="Name">Humanoid</string>
          <string name="DisplayName">{escape(name)}</string>
          <float name="WalkSpeed">16</float>
        </Properties>
      </Item>"""
    elif mode == "prop" and interact_kind in ("pickup", "door"):
        action = f"Pick Up {name}" if interact_kind == "pickup" else "Open / Close"
        extra = f"""
      <Item class="ProximityPrompt">
        <Properties>
          <string name="Name">ProximityPrompt</string>
          <string name="ActionText">{escape(action)}</string>
          <string name="ObjectText">{escape(name)}</string>
        </Properties>
      </Item>"""

    root_class = "Tool" if mode == "tool" else "Model"
    return f"""<roblox xmlns:xmime="http://www.w3.org/2005/05/xmlmime" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="http://www.roblox.com/roblox.xsd" version="4">
  <External>null</External>
  <External>nil</External>
  <Item class="{root_class}">
    <Properties>
      <string name="Name">{escape(name)}</string>
    </Properties>
    <Item class="Part">
      <Properties>
        <string name="Name">{part_name}</string>
        <bool name="Anchored">{anchored}</bool>
        <Vector3 name="size">
          <X>{sx}</X>
          <Y>{sy}</Y>
          <Z>{sz}</Z>
        </Vector3>
      </Properties>
      <Item class="SurfaceAppearance">
        <Properties>
          <string name="Name">BlenderPBR</string>
        </Properties>
      </Item>
    </Item>{extra}
  </Item>
</roblox>
"""


@mcp.tool()
def blender_get_scene_info() -> dict[str, Any]:
    """Inspect active objects, UVs, dimensions, and materials in live Blender."""
    return _send_blender_command("get_scene_info")


@mcp.tool()
def blender_execute_python(code: str) -> dict[str, Any]:
    """Execute Python (bpy) inside live Blender via the open-source compatible socket bridge."""
    return _send_blender_command("execute_code", {"code": code})


@mcp.tool()
def blender_auto_rig_for_game(
    object_name: str,
    rig_type: str = "roblox_r15",
) -> dict[str, Any]:
    """Automatically generate a Roblox R15 or UE5 Mannequin armature and skin-weight a Blender mesh."""
    return _send_blender_command("auto_rig_for_game", {"object_name": object_name, "rig_type": rig_type})


@mcp.tool()
def blender_auto_uv_from_image(
    object_name: str,
    image_path: str,
    method: str = "AUTO",
    angle_limit_degrees: float = 66.0,
    margin_pixels: int = 8,
    assign_material: bool = True,
) -> dict[str, Any]:
    """Unwrap a Blender mesh for a supplied image, preserve existing UV maps, and optionally connect a copied material."""
    path = Path(image_path).expanduser()
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".exr"}:
        return {"status": "error", "message": "Texture must be PNG, JPEG, TIFF, TGA, or EXR."}
    if not path.is_file():
        return {"status": "error", "message": f"Texture file not found: {path}"}
    method_key = method.strip().upper()
    if method_key not in {"AUTO", "SMART", "ANGLE", "CONFORMAL"}:
        return {"status": "error", "message": "method must be AUTO, SMART, ANGLE, or CONFORMAL."}
    if not 0 <= int(margin_pixels) <= 128:
        return {"status": "error", "message": "margin_pixels must be between 0 and 128."}
    return _send_blender_command(
        "auto_uv_from_image",
        {
            "object_name": object_name,
            "image_path": str(path.resolve()),
            "method": method_key,
            "angle_limit_degrees": float(angle_limit_degrees),
            "margin_pixels": int(margin_pixels),
            "assign_material": bool(assign_material),
        },
        timeout=120.0,
    )


@mcp.tool()
def blender_bake_and_export(
    object_name: str,
    target: str = "unreal",
    resolution: int = 1024,
    make_lowpoly: bool = False,
    lowpoly_ratio: float = 0.35,
    rig_type: str = "none",
    output_dir: str = "",
) -> dict[str, Any]:
    """Bake PBR maps (BaseColor, Normal, Roughness, AO, UE5 ORM), optional R15/UE5 rig, and export FBX/GLB."""
    params = {
        "object_name": object_name,
        "target": target,
        "resolution": resolution,
        "make_lowpoly": make_lowpoly,
        "lowpoly_ratio": lowpoly_ratio,
        "add_collision": target.lower() == "unreal",
        "rig_type": rig_type,
        "output_dir": output_dir,
    }
    res = _send_blender_command("bake_and_export_for_game", params, timeout=180.0)
    if res.get("status") == "success":
        return res
    # Headless Blender 5.2.5 fallback if Blender GUI bridge isn't running
    if not os.path.isfile(BLENDER52_EXE):
        return res
    return {
        "status": "error",
        "message": f"{res.get('message')}. Open Blender with 'Game Engine MCP Bridge (9876)' enabled or pass an active .blend file.",
    }


@mcp.tool()
def mixamo_list_player_actions(armature_name: str = "") -> dict[str, Any]:
    """List Blender animation actions and conservative gameplay-slot suggestions for a Mixamo character."""
    res = _send_blender_command("list_animation_actions", {"armature_name": armature_name})
    if res.get("status") != "success":
        return res
    actions = res.get("result", {}).get("actions", [])
    from mixamo_pipeline import suggest_slot
    for item in actions:
        item["suggested_slot"] = suggest_slot(item.get("name", ""))
    return res


@mcp.tool()
def mixamo_export_player_bundle(
    character_name: str,
    armature_name: str = "",
    target: str = "unreal",
    output_dir: str = "",
    action_map_json: str = "{}",
) -> dict[str, Any]:
    """Export one validated FBX per Mixamo action, mapped to gameplay slots, plus a cross-engine manifest."""
    from mixamo_pipeline import suggest_slot
    target_key = target.strip().lower()
    if target_key not in {"unreal", "roblox"}:
        return {"ok": False, "stage": "target_validation", "error": "target must be unreal or roblox"}
    try:
        action_map = parse_action_map_json(action_map_json)
    except ValueError as exc:
        return {"ok": False, "stage": "mapping_validation", "error": str(exc)}
    listed = _send_blender_command("list_animation_actions", {"armature_name": armature_name})
    if listed.get("status") != "success":
        return {"ok": False, "stage": "action_scan", "error": listed}
    action_rows = listed.get("result", {}).get("actions", [])
    names = [str(row.get("name", "")) for row in action_rows]
    try:
        validated_map = validate_action_map(names, action_map)
    except ValueError as exc:
        return {
            "ok": False,
            "stage": "mapping_validation",
            "error": str(exc),
            "suggestions": [{"name": row.get("name"), "suggested_slot": suggest_slot(row.get("name", ""))} for row in action_rows],
        }
    export = _send_blender_command("export_motion_bundle", {
        "character_name": character_name,
        "armature_name": armature_name,
        "target": target_key,
        "output_dir": output_dir,
        "action_slots": validated_map,
    }, timeout=180.0)
    if export.get("status") != "success":
        return {"ok": False, "stage": "fbx_export", "error": export}
    result = export.get("result", {})
    try:
        bundle = build_bundle(character_name, target_key, result.get("clips", []), rig_profile="mixamo_humanoid", bundle_root=result["output_dir"])
    except ValueError as exc:
        return {"ok": False, "stage": "bundle_validation", "error": str(exc), "export": result}
    manifest_path = Path(result["output_dir"]) / "motion_bundle.json"
    manifest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    controller_path = None
    starter_path = None
    if target_key == "roblox":
        output_dir = Path(result["output_dir"])
        controller_path = output_dir / "RobloxAnimationController.lua"
        starter_path = output_dir / "AtlasPlayerMotion.client.lua"
        controller_path.write_text(build_roblox_controller_stub(bundle), encoding="utf-8")
        starter_path.write_text(build_roblox_player_starter(), encoding="utf-8")
    return {
        "ok": True,
        "bundle": bundle,
        "manifest_path": str(manifest_path.resolve()),
        "roblox_controller_path": str(controller_path.resolve()) if controller_path else None,
        "roblox_starter_path": str(starter_path.resolve()) if starter_path else None,
        "ai_mapping": "reviewable deterministic suggestions; ambiguous names require explicit action_map_json",
        "target_warning": (
            "This FBX retains the Mixamo skeleton; Roblox R15 retargeting is not performed. Import onto the selected R15 rig and verify joint compatibility before publishing."
            if target_key == "roblox" else None
        ),
        "next_step": (
            "Choose the exact UE editor node and compatible Skeleton, then import the manifest."
            if target_key == "unreal" else
            "In Studio, select an R15 rig, use Atlas Motion Import for each FBX, review, and publish each animation."
        ),
    }


@mcp.tool()
def roblox_install_studio_plugin() -> dict[str, Any]:
    """Install BlenderRobloxMCPBridge.lua into Roblox Studio's local Plugins folder."""
    src = Path(__file__).parent / "roblox_plugin" / "BlenderRobloxMCPBridge.lua"
    ROBLOX_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    dst = ROBLOX_PLUGINS_DIR / "BlenderRobloxMCPBridge.lua"
    shutil.copy2(src, dst)
    _ensure_roblox_http_server()
    return {"ok": True, "installed_to": str(dst), "http_port": ROBLOX_HTTP_PORT}


@mcp.tool()
def roblox_get_studio_status() -> dict[str, Any]:
    """Check if Roblox Studio Plugin is connected and polling local MCP bridge."""
    if not _roblox_owns_port:
        shared = _fetch_shared_roblox_status()
        if shared is not None:
            return shared
    _ensure_roblox_http_server()
    if not _roblox_owns_port:
        shared = _fetch_shared_roblox_status()
        if shared is not None:
            return shared
    return _local_roblox_status_dict()


@mcp.tool()
def roblox_execute_luau(code: str) -> dict[str, Any]:
    """Execute Luau code inside live Roblox Studio."""
    return _dispatch_roblox_command({"type": "execute_luau", "code": code})


@mcp.tool()
def roblox_objectify_from_blender(
    object_name: str,
    mode: str = "prop",
    interact_kind: str = "static",
    resolution: int = 1024,
    make_lowpoly: bool = False,
) -> dict[str, Any]:
    """Bake & export a Blender object for Roblox, generate a ready .rbxmx (Character/Prop/Tool), and push live to Roblox Studio."""
    export_res = blender_bake_and_export(
        object_name=object_name,
        target="roblox",
        resolution=resolution,
        make_lowpoly=make_lowpoly,
        rig_type="roblox_r15" if mode == "character" else "none",
    )
    dims = [4.0, 4.0, 4.0]
    out_dir = Path.home() / "Documents" / "BlenderGameExports" / object_name
    if export_res.get("status") == "success":
        info = export_res.get("result", {})
        dims = info.get("dimensions", dims)
        out_dir = Path(info.get("output_dir", str(out_dir)))
    out_dir.mkdir(parents=True, exist_ok=True)
    rbxmx_path = out_dir / f"{object_name}_{mode}.rbxmx"
    rbxmx_path.write_text(_build_rbxmx_xml(object_name, mode, interact_kind, dims), encoding="utf-8")

    studio_res = _dispatch_roblox_command({
        "type": "create_game_object",
        "name": object_name,
        "mode": mode,
        "interact_kind": interact_kind,
        "dimensions": dims,
    })
    return {
        "ok": True,
        "blender_export": export_res,
        "rbxmx_path": str(rbxmx_path),
        "roblox_studio_live": studio_res,
    }


@mcp.tool()
def unreal_import_player_motion_bundle(
    manifest_path: str,
    skeleton_asset_path: str,
    ue_content_folder: str = "/Game/Atlas/Motion",
    target_node_id: str = "",
) -> dict[str, Any]:
    """Import integrity-checked motion clips into one selected Unreal 5.8 editor without replacing existing assets."""
    try:
        manifest_file = Path(manifest_path).expanduser().resolve()
        bundle = json.loads(manifest_file.read_text(encoding="utf-8"))
        if bundle.get("schema_version") not in (1, 2) or bundle.get("target") != "unreal":
            return {"ok": False, "stage": "manifest_validation", "error": "Expected schema_version 1 or 2 and target='unreal'"}
        verified_clips = resolve_bundle_files(bundle, manifest_file.parent)
        bundle = build_bundle(
            bundle.get("character", ""),
            "unreal",
            verified_clips,
            bundle.get("rig_profile", "mixamo_humanoid"),
            bundle_root=manifest_file.parent,
        )
        ue_script = build_ue5_motion_import_script(
            bundle, skeleton_asset_path, ue_content_folder, bundle_root=manifest_file.parent
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return {"ok": False, "stage": "manifest_validation", "error": str(exc)}
    live = execute_ue_python(ue_script, target_node_id=target_node_id or None, expected_marker="ATLAS_MOTION_IMPORT_OK:")
    return {
        "ok": bool(live.get("ok")),
        "stage": "unreal_import",
        "skeleton_asset_path": skeleton_asset_path,
        "ue_content_folder": ue_content_folder,
        "clip_slots": [clip["slot"] for clip in bundle["clips"]],
        "live_execution": live,
        "player_binding": "Call PlayAction from the server-authoritative ability; use GetMotionClip from the AnimBP locomotion graph.",
    }


@mcp.tool()
def unreal_get_status() -> dict[str, Any]:
    """Check installed Unreal Engine 5.8 and live UE5 Python Remote Execution nodes."""
    nodes = discover_ue_nodes(timeout=1.0)
    return {
        "ue58_installed": os.path.isfile(UE58_EDITOR_EXE),
        "ue58_path": UE58_EDITOR_EXE,
        "live_editor_nodes": nodes,
    }


@mcp.tool()
def unreal_execute_python(code: str, target_node_id: str = "") -> dict[str, Any]:
    """Execute a requested Python command only in the explicitly selected Unreal Editor node."""
    return execute_ue_python(code, target_node_id=target_node_id or None)


@mcp.tool()
def unreal_bake_and_objectify_from_blender(
    object_name: str,
    asset_type: str = "prop",
    ue_content_folder: str = "/Game/BlenderAssets",
    resolution: int = 1024,
    make_lowpoly: bool = False,
) -> dict[str, Any]:
    """1-Click bake PBR+ORM+UCX collision in Blender, then import & build PBR Material/Actor in Unreal Engine 5.8."""
    export_res = blender_bake_and_export(
        object_name=object_name,
        target="unreal",
        resolution=resolution,
        make_lowpoly=make_lowpoly,
        rig_type="ue5_mannequin" if asset_type == "character" else "none",
    )
    if export_res.get("status") != "success":
        return {"ok": False, "stage": "blender_bake_and_export", "error": export_res}

    info = export_res["result"]
    ue_script = build_ue5_import_and_objectify_script(
        object_name=info["object"],
        fbx_path=info["fbx_path"],
        textures=info.get("textures", {}),
        ue_content_folder=ue_content_folder,
        asset_type=asset_type,
    )
    script_path = Path(info["output_dir"]) / f"ue5_import_{info['object']}.py"
    script_path.write_text(ue_script, encoding="utf-8")
    live_res = execute_ue_python(ue_script)
    return {
        "ok": True,
        "blender_export": info,
        "ue5_import_script": str(script_path),
        "ue5_live_execution": live_res,
    }


@mcp.tool()
def dcc_discover_environment() -> dict[str, Any]:
    """Discover Blender, Steam/standalone Substance 3D Painter, Unreal Engine 5.8, and live bridge ports."""
    painter_exe = _resolve_substance_painter_exe()
    painter_live = _send_painter_command({"action": "ping"}, timeout=2.0) if _is_port_open(PAINTER_HOST, PAINTER_PORT) else None
    blender_live = _is_port_open(BLENDER_HOST, BLENDER_PORT)
    ue_nodes = discover_ue_nodes(timeout=0.8) if os.path.isfile(UE58_EDITOR_EXE) else []
    return {
        "blender": {
            "exe": BLENDER52_EXE,
            "installed": os.path.isfile(BLENDER52_EXE),
            "bridge_port_open": blender_live,
            "port": BLENDER_PORT,
        },
        "substance_painter": {
            "exe": painter_exe,
            "installed": bool(painter_exe and os.path.isfile(painter_exe)),
            "is_steam": "steamapps" in painter_exe.lower() if painter_exe else False,
            "live_link_open": bool(painter_live and painter_live.get("ok")),
            "live_status": painter_live,
            "port": PAINTER_PORT,
        },
        "unreal_engine": {
            "exe": UE58_EDITOR_EXE,
            "installed": os.path.isfile(UE58_EDITOR_EXE),
            "live_editor_nodes": ue_nodes,
        },
    }


@mcp.tool()
def painter_get_status() -> dict[str, Any]:
    """Check installed Steam/standalone Substance 3D Painter and Live Link (127.0.0.1:29876) status."""
    exe = _resolve_substance_painter_exe()
    live = _send_painter_command({"action": "ping"}, timeout=2.0) if _is_port_open(PAINTER_HOST, PAINTER_PORT) else None
    return {
        "installed": bool(exe and os.path.isfile(exe)),
        "exe_path": exe,
        "is_steam": "steamapps" in exe.lower() if exe else False,
        "live_link_open": bool(live and live.get("ok")),
        "live_status": live,
        "port": PAINTER_PORT,
    }


@mcp.tool()
def painter_launch(spp_path: str = "", wait_seconds: int = 60) -> dict[str, Any]:
    """Launch Substance 3D Painter (Steam or standalone) and wait for Live Link (29876) readiness."""
    if _is_port_open(PAINTER_HOST, PAINTER_PORT):
        if spp_path:
            return _send_painter_command({"action": "open_spp", "spp_path": spp_path}, timeout=60.0)
        return _send_painter_command({"action": "ping"}, timeout=3.0)

    exe = _resolve_substance_painter_exe()
    if not exe or not os.path.isfile(exe):
        return {"ok": False, "error": "Adobe Substance 3D Painter.exe not found in Steam or Program Files."}

    args = [exe]
    if spp_path:
        p = Path(spp_path).expanduser().resolve()
        if not p.is_file():
            return {"ok": False, "error": f".spp file not found: {p}"}
        args.append(str(p))

    subprocess.Popen(args, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    deadline = time.monotonic() + max(10, min(int(wait_seconds), 180))
    while time.monotonic() < deadline:
        if _is_port_open(PAINTER_HOST, PAINTER_PORT, timeout=0.5):
            ping = _send_painter_command({"action": "ping"}, timeout=5.0)
            if ping.get("ok"):
                return {"ok": True, "launched": True, "exe_path": exe, "live_status": ping}
        time.sleep(1.0)
    return {"ok": False, "launched": True, "exe_path": exe, "error": f"Launched Substance Painter, but Live Link port {PAINTER_PORT} did not respond within {wait_seconds}s."}


@mcp.tool()
def painter_export_spp_bundle(spp_path: str, export_dir: str = "") -> dict[str, Any]:
    """Auto-launch Substance Painter if needed, open .spp, and export BaseMesh FBX + PBR textures + manifest."""
    p = Path(spp_path).expanduser().resolve()
    if not p.is_file():
        return {"ok": False, "error": f".spp file not found: {p}"}
    if not _is_port_open(PAINTER_HOST, PAINTER_PORT):
        launch = painter_launch(spp_path=str(p), wait_seconds=90)
        if not launch.get("ok"):
            return launch
    payload: dict[str, Any] = {"action": "export_spp_bundle", "spp_path": str(p), "timeout": 180.0}
    if export_dir:
        payload["export_dir"] = str(Path(export_dir).expanduser().resolve())
    return _send_painter_command(payload, timeout=190.0)


@mcp.tool()
def unreal_setup_playable_character(
    character_name: str,
    skeletal_fbx_path: str,
    motion_manifest_path: str = "",
    ue_content_folder: str = "/Game/Atlas/Playable",
    default_perspective: str = "third_person",
    target_node_id: str = "",
) -> dict[str, Any]:
    """Import SkeletalMesh + Mixamo motion bundle and create a 1st/3rd-person playable Character + GameMode in UE 5.8."""
    fbx = Path(skeletal_fbx_path).expanduser().resolve()
    if not fbx.is_file():
        return {"ok": False, "error": f"Skeletal FBX not found: {fbx}"}
    ue_script = build_ue5_playable_character_script(
        character_name=character_name,
        skeletal_fbx_path=str(fbx),
        motion_manifest_path=motion_manifest_path,
        ue_content_folder=ue_content_folder,
        default_perspective=default_perspective,
    )
    script_path = fbx.parent / f"ue5_playable_{character_name}.py"
    script_path.write_text(ue_script, encoding="utf-8")
    live_res = execute_ue_python(ue_script, target_node_id=target_node_id or None, expected_marker="ATLAS_PLAYABLE_CHARACTER_OK:")
    return {
        "ok": bool(live_res.get("ok")),
        "ue5_playable_script": str(script_path),
        "ue5_live_execution": live_res,
    }


@mcp.tool()
def blender_launch(blend_path: str = "", wait_seconds: int = 30) -> dict[str, Any]:
    """Launch Blender if bridge port 9876 is not open, optionally opening a .blend file."""
    if _is_port_open(BLENDER_HOST, BLENDER_PORT) and not blend_path:
        return {"ok": True, "already_running": True, "port": BLENDER_PORT}
    if not os.path.isfile(BLENDER52_EXE):
        return {"ok": False, "error": f"Blender executable not found: {BLENDER52_EXE}"}
    args = [BLENDER52_EXE]
    if blend_path:
        p = Path(blend_path).expanduser().resolve()
        if not p.is_file():
            return {"ok": False, "error": f".blend file not found: {p}"}
        args.append(str(p))
    subprocess.Popen(args, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    deadline = time.monotonic() + max(5, min(int(wait_seconds), 120))
    while time.monotonic() < deadline:
        if _is_port_open(BLENDER_HOST, BLENDER_PORT, timeout=0.5):
            return {"ok": True, "launched": True, "exe_path": BLENDER52_EXE, "port": BLENDER_PORT}
        time.sleep(1.0)
    return {"ok": False, "launched": True, "exe_path": BLENDER52_EXE, "error": f"Launched Blender, but bridge port {BLENDER_PORT} did not respond within {wait_seconds}s."}


def _load_presentation_hub():
    import importlib.util

    hub_path = Path(__file__).resolve().parent.parent / "presentation_hub.py"
    if not hub_path.is_file():
        raise FileNotFoundError(f"presentation_hub.py not found at {hub_path}")
    spec = importlib.util.spec_from_file_location("atlas_presentation_hub", str(hub_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load spec for {hub_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@mcp.tool()
def presentation_status() -> dict[str, Any]:
    """Check 3D Presentation (PDF + editable PPTX) tool readiness, presets, and recent outputs."""
    hub = _load_presentation_hub()
    return hub.get_status()


@mcp.tool()
def presentation_build(
    project_dir: str = "",
    blend_path: str = "",
    format: str = "both",
    preset: str = "library_escape",
    title: str = "",
    subtitle: str = "",
    dimensions_label: str = "",
    prompt: str = "",
    skip_render: bool = True,
) -> dict[str, Any]:
    """Build 4-page 3D Presentation PDF and/or 100% native editable PPTX via Atlas Presentation Hub."""
    hub = _load_presentation_hub()
    return hub.run_generate({
        "preset": preset,
        "format": format,
        "project_dir": project_dir,
        "blend_path": blend_path,
        "title": title,
        "subtitle": subtitle,
        "dimensions_label": dimensions_label,
        "prompt": prompt,
        "skip_render": skip_render,
    })


@mcp.tool()
def presentation_markdown_to_pptx(
    markdown_path: str,
    out_pptx: str = "",
    layout: str = "16:9",
) -> dict[str, Any]:
    """Convert a Marp/Deckset-style Markdown deck (--- slide breaks) into a 100% native editable dark-grid PPTX."""
    import importlib.util

    md = Path(markdown_path).expanduser().resolve()
    if not md.is_file():
        return {"ok": False, "error": f"Markdown file not found: {md}"}
    builder_path = Path.home() / "Documents" / "Unreal Projects" / "AtlasThirdPerson" / "Presentation" / "build_pptx.py"
    if not builder_path.is_file():
        return {"ok": False, "error": f"build_pptx.py not found at {builder_path}"}
    spec = importlib.util.spec_from_file_location("atlas_build_pptx", str(builder_path))
    if spec is None or spec.loader is None:
        return {"ok": False, "error": f"Failed to load {builder_path}"}
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out_path = Path(out_pptx).expanduser().resolve() if out_pptx else md.with_suffix(".pptx")
    chosen_layout = layout if layout in {"a4", "16:9"} else "16:9"
    result = mod.build_pptx_from_markdown(md, out_path, layout=chosen_layout)
    return {
        "ok": result.is_file(),
        "pptx_path": str(result),
        "bytes": result.stat().st_size if result.is_file() else 0,
        "layout": chosen_layout,
    }


@mcp.tool()
def fast_render_psd(psd_path: str, out_dir: str, scale: float = 1.0) -> dict[str, Any]:
    """Composite a PSD to PNG; unchanged files return instantly from cache."""
    import atlas_features as af
    if (err := af.require("fast-deliverables")):
        return err
    import fast_deliverables as fd
    return fd.render_psd_cached(psd_path, out_dir, scale)


@mcp.tool()
def fast_contact_sheet(images: list[str], out_path: str, cols: int = 6, thumb_w: int = 320) -> dict[str, Any]:
    """Merge many images into one thumbnail sheet: view 1 image instead of N (saves tokens)."""
    import atlas_features as af
    if (err := af.require("fast-deliverables")):
        return err
    import fast_deliverables as fd
    return fd.contact_sheet(images, out_path, cols, thumb_w)


@mcp.tool()
def fast_images_to_pdf(images: list[str], pdf_path: str, resolution: float = 150.0) -> dict[str, Any]:
    """Merge page images into one PDF."""
    import atlas_features as af
    if (err := af.require("fast-deliverables")):
        return err
    import fast_deliverables as fd
    return fd.images_to_pdf(images, pdf_path, resolution)


@mcp.tool()
def fast_run_python(code: str, timeout: int = 300) -> dict[str, Any]:
    """Run Python via temp file (no shell quoting/pipe errors); returns tail of output only."""
    import atlas_features as af
    if (err := af.require("fast-deliverables")):
        return err
    import fast_deliverables as fd
    return fd.run_py_safe(code, timeout)


@mcp.tool()
def fast_export_recipe(recipe_path: str = "C:/Users/delig/Desktop/app dev/ue-asset-atlas/recipes/vanity_graduation.json", force: bool = False, pdf: bool = True) -> dict[str, Any]:
    """One-call PSD->pages->PDF from a saved recipe (which groups/layers to show per page). Unchanged pages are cached."""
    import atlas_features as af
    if (err := af.require("fast-deliverables")):
        return err
    import fast_deliverables as fd
    return fd.run_export_recipe(recipe_path, force, pdf)


@mcp.tool()
def atlas_feature_list() -> dict[str, Any]:
    """List optional Atlas features with ON/OFF and installed state."""
    import atlas_features as af
    return af.list_features()


@mcp.tool()
def atlas_feature_set(name: str, on: bool) -> dict[str, Any]:
    """Turn an optional feature ON (installs it first time) or OFF. OFF features auto-uninstall after the idle period."""
    import atlas_features as af
    return af.set_feature(name, on)


@mcp.tool()
def atlas_feature_idle_days(days: int) -> dict[str, Any]:
    """Set how many days a feature may stay OFF before it is auto-uninstalled (default 14)."""
    import atlas_features as af
    return af.set_idle_days(days)


if __name__ == "__main__":
    import atlas_features as _af
    _af.gc()
    _af.activate_paths()
    mcp.run(transport="stdio")

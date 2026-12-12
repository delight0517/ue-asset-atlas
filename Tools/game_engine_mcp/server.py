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
    discover_ue_nodes,
    execute_ue_python,
)

mcp = FastMCP("game-engine-mcp")

BLENDER_HOST = "127.0.0.1"
BLENDER_PORT = 9876
ROBLOX_HTTP_PORT = 28860
ATLAS_HTTP_PORT = 4178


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


if __name__ == "__main__":
    mcp.run(transport="stdio")

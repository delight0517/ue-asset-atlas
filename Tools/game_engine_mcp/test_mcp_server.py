"""End-to-end verification for game-engine-mcp (Blender <-> Roblox Studio <-> UE 5.8)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ATLAS_ROOT = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from ue_remote import build_ue5_import_and_objectify_script  # noqa: E402


class SharedRobloxHubTests(unittest.TestCase):
    def test_second_mcp_client_forwards_to_shared_hub(self) -> None:
        cmd_queue: list[dict[str, object]] = []
        results: dict[str, dict[str, object]] = {}
        last_poll: dict[str, float] = {"ts": 0.0}

        class FakeAtlasHubHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/status":
                    payload = {
                        "ok": True,
                        "hub": "ue_asset_atlas",
                        "http_listening": True,
                        "port": self.server.server_port,
                        "studio_connected": True,
                        "last_poll_age_sec": 0.2,
                        "place": "ExpeditionPlace",
                        "plugin_installed": True,
                    }
                    body = json.dumps(payload).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path == "/poll":
                    last_poll["ts"] = time.time()
                    body = json.dumps(cmd_queue.pop(0)).encode("utf-8") if cmd_queue else b"null"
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
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                data = json.loads(raw) if raw else {}
                if parsed.path == "/dispatch":
                    cmd_id = str(data["id"])
                    cmd_queue.append(data)
                    deadline = time.time() + 2.0
                    while time.time() < deadline:
                        if cmd_id in results:
                            body = json.dumps(results.pop(cmd_id)).encode("utf-8")
                            self.send_response(200)
                            self.send_header("Content-Type", "application/json")
                            self.send_header("Content-Length", str(len(body)))
                            self.end_headers()
                            self.wfile.write(body)
                            return
                        time.sleep(0.02)
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"ok":false,"queued":true}')
                    return
                if parsed.path == "/result":
                    results[str(data["id"])] = data
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"ok":true}')
                    return
                self.send_response(404)
                self.end_headers()

        hub = ThreadingHTTPServer(("127.0.0.1", 0), FakeAtlasHubHandler)
        port = hub.server_port
        hub_thread = threading.Thread(target=hub.serve_forever, daemon=True)
        hub_thread.start()

        stop_studio = threading.Event()

        def fake_studio_poller() -> None:
            while not stop_studio.is_set():
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/poll", timeout=1.0) as resp:
                        cmd = json.loads(resp.read().decode("utf-8"))
                    if isinstance(cmd, dict) and cmd.get("id"):
                        res = {"id": cmd["id"], "ok": True, "result": "studio_ok"}
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/result",
                            data=json.dumps(res).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        urllib.request.urlopen(req, timeout=1.0).close()
                except Exception:
                    pass
                time.sleep(0.03)

        studio_thread = threading.Thread(target=fake_studio_poller, daemon=True)
        studio_thread.start()

        old_port = server.ROBLOX_HTTP_PORT
        old_owns = server._roblox_owns_port
        try:
            server.ROBLOX_HTTP_PORT = port
            server._roblox_owns_port = False

            status = server.roblox_get_studio_status()
            self.assertTrue(status["studio_connected"])
            self.assertEqual(status["hub"], "ue_asset_atlas")
            self.assertEqual(status["place"], "ExpeditionPlace")

            exec_res = server.roblox_execute_luau("return 'ok'")
            self.assertTrue(exec_res["ok"])
            self.assertEqual(exec_res["result"], "studio_ok")
        finally:
            stop_studio.set()
            server.ROBLOX_HTTP_PORT = old_port
            server._roblox_owns_port = old_owns
            hub.shutdown()
            hub.server_close()

    def test_fallback_server_releases_port_on_handover(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        old_port = server.ROBLOX_HTTP_PORT
        old_owns = server._roblox_owns_port
        old_started = server._roblox_http_started
        old_srv = server._roblox_http_server
        try:
            server.ROBLOX_HTTP_PORT = port
            server._roblox_owns_port = False
            server._roblox_http_started = False
            server._roblox_http_server = None

            server._ensure_roblox_http_server()
            self.assertTrue(server._roblox_owns_port)
            self.assertIsNotNone(server._roblox_http_server)

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/handover",
                data=b"",
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["handing_over"])

            deadline = time.time() + 2.0
            while time.time() < deadline and (server._roblox_owns_port or server._roblox_http_server is not None):
                time.sleep(0.02)

            self.assertFalse(server._roblox_owns_port)
            self.assertIsNone(server._roblox_http_server)

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as verify_bind:
                verify_bind.bind(("127.0.0.1", port))
        finally:
            if server._roblox_http_server is not None:
                try:
                    server._roblox_http_server.shutdown()
                except Exception:
                    pass
                try:
                    server._roblox_http_server.server_close()
                except Exception:
                    pass
            server.ROBLOX_HTTP_PORT = old_port
            server._roblox_owns_port = old_owns
            server._roblox_http_started = old_started
            server._roblox_http_server = old_srv


def main() -> None:
    # 1. Verify Roblox plugin install & MCP server tool registration
    install_res = server.roblox_install_studio_plugin()
    assert install_res["ok"] is True
    assert Path(install_res["installed_to"]).is_file()
    print("CHECK_01_ROBLOX_PLUGIN_INSTALLED_OK")

    # 2. Verify .rbxmx generation for Character and Prop
    for mode, interact in (("character", "npc_patrol"), ("prop", "pickup"), ("tool", "static")):
        xml_text = server._build_rbxmx_xml(f"Test_{mode}", mode, interact, [2.0, 2.0, 3.0])
        root = ET.fromstring(xml_text)
        assert root.tag == "roblox"
    print("CHECK_02_RBXMX_XML_GENERATION_OK")

    # 3. Verify UE5 import & PBR ORM material script syntax
    ue_py = build_ue5_import_and_objectify_script(
        "TestProp",
        "C:/Temp/TestProp.fbx",
        {"base_color": "C:/Temp/TestProp_BC.png", "normal": "C:/Temp/TestProp_N.png", "orm": "C:/Temp/TestProp_ORM.png"},
    )
    ast.parse(ue_py)
    print("CHECK_03_UE5_IMPORT_SCRIPT_SYNTAX_OK")

    # 4. Run real Blender 5.2.5 bake & export for both Roblox and Unreal targets
    blender_exe = server.BLENDER52_EXE
    assert os.path.isfile(blender_exe), f"Blender 5.2.5 not found at {blender_exe}"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        roblox_out = tmp_path / "roblox_out"
        ue_out = tmp_path / "ue_out"
        bridge_path = ATLAS_ROOT / "Integrations" / "Blender" / "blender_game_mcp_bridge.py"
        probe_script = tmp_path / "blender_probe.py"
        probe_script.write_text(
            f"""
import importlib.util, json, sys
import bpy

spec = importlib.util.spec_from_file_location("blender_game_mcp_bridge", {json.dumps(str(bridge_path))})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_monkey_add(size=2.0)
obj = bpy.context.active_object
obj.name = "HeroAsset"

info = mod._handle_command({{"type": "get_scene_info"}})
assert info["status"] == "success" and info["result"]["object_count"] == 1

rbx = mod._handle_command({{
    "type": "bake_and_export_for_game",
    "params": {{"object_name": "HeroAsset", "target": "roblox", "resolution": 128, "rig_type": "roblox_r15", "output_dir": {json.dumps(str(roblox_out))}}},
}})
assert rbx["status"] == "success", rbx
assert bpy.data.objects.get("HeroAsset_R15Rig") is not None

ue = mod._handle_command({{
    "type": "bake_and_export_for_game",
    "params": {{"object_name": "HeroAsset", "target": "unreal", "resolution": 128, "make_lowpoly": True, "output_dir": {json.dumps(str(ue_out))}}},
}})
assert ue["status"] == "success", ue
print("BLENDER_BRIDGE_E2E_OK")
""",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [blender_exe, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe_script)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, f"Blender failed:\n{proc.stdout}\n{proc.stderr}"
        assert "BLENDER_BRIDGE_E2E_OK" in proc.stdout
        assert (roblox_out / "HeroAsset.fbx").is_file()
        assert (roblox_out / "HeroAsset.glb").is_file()
        assert (roblox_out / "HeroAsset_BC.png").is_file()
        assert (ue_out / "HeroAsset.fbx").is_file()
        assert (ue_out / "HeroAsset_ORM.png").is_file()
        assert (ue_out / "HeroAsset_N.png").is_file()
    print("CHECK_04_BLENDER_BAKE_EXPORT_ROBLOX_UE5_OK")
    print("ALL_GAME_ENGINE_MCP_CHECKS_PASSED")


if __name__ == "__main__":
    main()

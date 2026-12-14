"""Unit and packaging verification tests for UE Asset Atlas Windows Side Panel & YASB Focus MCP."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SIDE_PANEL_DIR = Path(__file__).resolve().parent
REPO_ROOT = SIDE_PANEL_DIR.parent.parent
MCP_DIR = SIDE_PANEL_DIR / "yasb-focus-mcp"
sys.path.insert(0, str(MCP_DIR))

import server as yasb_mcp  # noqa: E402


class YasbFocusMcpTests(unittest.TestCase):
    def test_mcp_initialize_and_tools_list(self) -> None:
        init_resp = yasb_mcp._handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "yasb-focus-mcp")

        tools_resp = yasb_mcp._handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert tools_resp is not None
        names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("get_focus_bar_status", names)
        self.assertIn("set_taskbar_autohide", names)
        self.assertIn("set_taskbar_position", names)
        self.assertIn("set_side_panel_policy", names)
        self.assertIn("install_yasb", names)
        self.assertIn("control_yasb", names)

    def test_set_taskbar_autohide_kills_explorer_before_writing_registry_and_syncs_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            la = Path(tmp)
            guard_dir = la / "StarDeskTaskbarGuard"
            guard_dir.mkdir(parents=True, exist_ok=True)
            policy_path = guard_dir / "policy.json"
            policy_path.write_text(
                json.dumps({"mode": "stardesk_guard", "starDeskSkipAiLimit": False, "sideAutoHide": False}),
                encoding="utf-8",
            )
            captured_scripts: list[str] = []

            def fake_run_ps(script: str, timeout: int = 30):
                captured_scripts.append(script)
                return 0, json.dumps({"taskbar_autohide": False, "explorer_running": True}), ""

            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(la)}):
                with mock.patch.object(yasb_mcp, "_run_ps", side_effect=fake_run_ps):
                    res = yasb_mcp.set_taskbar_autohide(False)

            self.assertTrue(res["ok"])
            self.assertEqual(len(captured_scripts), 1)
            ps = captured_scripts[0]
            kill_idx = ps.index("taskkill /F /IM explorer.exe")
            reg_idx = ps.index("Set-ItemProperty -Path $path -Name Settings")
            start_idx = ps.index("Start-ScheduledTask -TaskName 'YASBFocusRestartExplorer'")
            self.assertLess(kill_idx, reg_idx)
            self.assertLess(reg_idx, start_idx)

            updated_policy = json.loads(policy_path.read_text(encoding="utf-8"))
            self.assertEqual(updated_policy["mode"], "always_visible")
            self.assertFalse(updated_policy["starDeskSkipAiLimit"])
            self.assertFalse(updated_policy["sideAutoHide"])

    def test_set_taskbar_position_writes_byte12_after_killing_explorer(self) -> None:
        captured: list[str] = []

        def fake_run_ps(script: str, timeout: int = 30):
            captured.append(script)
            return 0, json.dumps({"taskbar_edge_byte": 2, "explorer_running": True}), ""

        with mock.patch.object(yasb_mcp, "_run_ps", side_effect=fake_run_ps):
            res = yasb_mcp.set_taskbar_position("right")

        self.assertTrue(res["ok"])
        self.assertEqual(res["taskbar_edge"], "right")
        ps = captured[0]
        self.assertIn("$v[12] = [byte]2", ps)
        self.assertLess(ps.index("taskkill /F /IM explorer.exe"), ps.index("Set-ItemProperty -Path $path -Name Settings"))

    def test_set_taskbar_position_rejects_invalid_edge(self) -> None:
        res = yasb_mcp.set_taskbar_position("diagonal")
        self.assertFalse(res["ok"])

    def test_set_side_panel_policy_preserves_skip_limit_and_writes_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            la = Path(tmp)
            guard_dir = la / "StarDeskTaskbarGuard"
            guard_dir.mkdir(parents=True, exist_ok=True)
            policy_path = guard_dir / "policy.json"
            policy_path.write_text(
                json.dumps({"mode": "stardesk_guard", "starDeskSkipAiLimit": False, "sideAutoHide": True}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(la)}):
                res = yasb_mcp.set_side_panel_policy(mode="dock_autohide", side_autohide=False)
            self.assertTrue(res["ok"])
            saved = json.loads(policy_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["mode"], "dock_autohide")
            self.assertFalse(saved["sideAutoHide"])
            self.assertFalse(saved["starDeskSkipAiLimit"])

    def test_bundled_zip_contains_expected_executables_and_scripts(self) -> None:
        zip_path = REPO_ROOT / "website" / "dist" / "downloads" / "UE-Asset-Atlas-SidePanel-Windows.zip"
        if not zip_path.is_file():
            self.skipTest("Side panel zip bundle not built yet")
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
        expected = {
            "stardesk_taskbar_guard.exe",
            "Install-SidePanel.ps1",
            "Install-SidePanel.bat",
            "Uninstall-SidePanel.ps1",
            "Uninstall-SidePanel.bat",
            "README.md",
            "yasb-focus-mcp/server.py",
            "yasb-focus-mcp/mcp-config.example.json",
            "stardesk_taskbar_guard_src/Cargo.toml",
            "stardesk_taskbar_guard_src/src/main.rs",
        }
        missing = expected - names
        self.assertEqual(missing, set(), f"Missing entries in side panel zip: {missing}")

    def test_rust_guard_cargo_tests_pass(self) -> None:
        cargo_toml = SIDE_PANEL_DIR / "stardesk_taskbar_guard" / "Cargo.toml"
        proc = subprocess.run(
            ["cargo", "test", "--manifest-path", str(cargo_toml)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)


if __name__ == "__main__":
    unittest.main()

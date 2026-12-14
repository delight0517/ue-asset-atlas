"""Lightweight zero-dependency MCP server for YASB & Windows Side Panel / Taskbar Focus Mode."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

STUCK_RECTS_PATH = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3"
ADVANCED_PATH = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
EDGE_TO_BYTE = {"left": 0, "top": 1, "right": 2, "bottom": 3}
BYTE_TO_EDGE = {0: "left", 1: "top", 2: "right", 3: "bottom"}
VALID_MODES = {"stardesk_guard", "always_visible", "dock_autohide"}


def _resolve_yasb_paths() -> tuple[str, str]:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    la = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(pf) / "YASB",
        Path(la) / "Programs" / "YASB" if la else Path(r"C:\Program Files\YASB"),
    ]
    for base in candidates:
        exe = base / "yasb.exe"
        ctl = base / "yasbc.exe"
        if exe.is_file() or ctl.is_file():
            return str(exe), str(ctl)
    return str(candidates[0] / "yasb.exe"), str(candidates[0] / "yasbc.exe")


def _guard_paths() -> tuple[Path, Path]:
    la = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    policy = la / "StarDeskTaskbarGuard" / "policy.json"
    exe = la / "Programs" / "StarDeskTaskbarGuard" / "stardesk_taskbar_guard.exe"
    return policy, exe


def _read_guard_policy() -> dict[str, Any]:
    policy_path, _ = _guard_paths()
    if not policy_path.is_file():
        return {"exists": False, "mode": "always_visible", "sideAutoHide": False, "starDeskSkipAiLimit": True}
    try:
        data = json.loads(policy_path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    mode = str(data.get("mode") or "stardesk_guard")
    if mode not in VALID_MODES:
        mode = "stardesk_guard"
    return {
        "exists": True,
        "mode": mode,
        "sideAutoHide": bool(data.get("sideAutoHide", True)),
        "starDeskSkipAiLimit": bool(data.get("starDeskSkipAiLimit", True)),
    }


def _sync_guard_policy(
    mode: str | None = None,
    side_autohide: bool | None = None,
    *,
    only_if_exists: bool = False,
) -> dict[str, Any]:
    policy_path, guard_exe = _guard_paths()
    if only_if_exists and not policy_path.is_file() and not guard_exe.is_file():
        return {"updated": False, "reason": "guard_not_installed"}

    cur = _read_guard_policy()
    next_mode = mode if mode in VALID_MODES else cur["mode"]
    next_side = cur["sideAutoHide"] if side_autohide is None else bool(side_autohide)
    next_skip = bool(cur.get("starDeskSkipAiLimit", True))

    policy_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = policy_path.with_suffix(".json.tmp")
    payload = {
        "mode": next_mode,
        "starDeskSkipAiLimit": next_skip,
        "sideAutoHide": next_side,
    }
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, policy_path)
    return {"updated": True, **payload}


def _run_ps(script: str, timeout: int = 30) -> tuple[int, str, str]:
    kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": timeout}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        **kwargs,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def get_focus_bar_status() -> dict[str, Any]:
    yasb_exe, _ = _resolve_yasb_paths()
    policy_info = _read_guard_policy()
    ps = f"""
    $exp = Get-Process explorer -ErrorAction SilentlyContinue | Select-Object -First 1 Id, SessionId, Responding, @{{N='MemMB';E={{[math]::Round($_.WorkingSet64/1MB,1)}}}}
    $yasb = Get-Process yasb -ErrorAction SilentlyContinue | Select-Object -First 1 Id, SessionId, Responding, @{{N='MemMB';E={{[math]::Round($_.WorkingSet64/1MB,1)}}}}
    $guard = Get-Process stardesk_taskbar_guard -ErrorAction SilentlyContinue | Select-Object -First 1 Id, SessionId, Responding, @{{N='MemMB';E={{[math]::Round($_.WorkingSet64/1MB,1)}}}}
    $v = (Get-ItemProperty -Path '{STUCK_RECTS_PATH}' -Name Settings -ErrorAction SilentlyContinue).Settings
    $autohide = if ($v -and $v.Length -ge 9) {{ [bool]($v[8] -band 1) }} else {{ $null }}
    $b12 = if ($v -and $v.Length -ge 13) {{ [int]$v[12] }} else {{ $null }}
    $edge = switch ($b12) {{ 0 {{ 'left' }} 1 {{ 'top' }} 2 {{ 'right' }} 3 {{ 'bottom' }} default {{ 'unknown' }} }}
    [PSCustomObject]@{{
        yasb_installed = (Test-Path '{yasb_exe}')
        taskbar_autohide = $autohide
        taskbar_edge = $edge
        settings_byte12 = $b12
        explorer = $exp
        yasb = $yasb
        guard = $guard
    }} | ConvertTo-Json -Depth 3
    """
    code, out, err = _run_ps(ps)
    if code != 0:
        return {"ok": False, "error": err or out}
    try:
        status = json.loads(out)
        status["guard_policy"] = policy_info
        return {"ok": True, "status": status}
    except json.JSONDecodeError:
        return {"ok": True, "raw": out, "guard_policy": policy_info}


def set_taskbar_autohide(enabled: bool) -> dict[str, Any]:
    # Sync guard policy BEFORE restarting explorer.exe so stardesk_guard will not
    # overwrite Settings[8] back to auto-hide 3 seconds later.
    target_mode = "dock_autohide" if enabled else "always_visible"
    policy_sync = _sync_guard_policy(mode=target_mode, only_if_exists=True)

    op = "-bor 1" if enabled else "-band (-bnot 1)"
    adv_val = 1 if enabled else 0
    ps = f"""
    $path = '{STUCK_RECTS_PATH}'
    $adv = '{ADVANCED_PATH}'
    if (Test-Path $adv) {{
        Set-ItemProperty -Path $adv -Name 'TaskbarAutoHide' -Value {adv_val} -Type DWord -ErrorAction SilentlyContinue
    }}
    taskkill /F /IM explorer.exe 2>$null | Out-Null
    Start-Sleep -Milliseconds 500
    $v = (Get-ItemProperty -Path $path -Name Settings).Settings
    $v[8] = ($v[8] {op})
    Set-ItemProperty -Path $path -Name Settings -Value $v
    $action = New-ScheduledTaskAction -Execute 'C:\\Windows\\explorer.exe'
    Register-ScheduledTask -TaskName 'YASBFocusRestartExplorer' -Action $action -Force | Out-Null
    Start-ScheduledTask -TaskName 'YASBFocusRestartExplorer'
    Start-Sleep -Seconds 2
    Unregister-ScheduledTask -TaskName 'YASBFocusRestartExplorer' -Confirm:$false -ErrorAction SilentlyContinue
    $v2 = (Get-ItemProperty -Path $path -Name Settings).Settings
    [PSCustomObject]@{{
        taskbar_autohide = [bool]($v2[8] -band 1)
        explorer_running = [bool](Get-Process explorer -ErrorAction SilentlyContinue)
    }} | ConvertTo-Json
    """
    code, out, err = _run_ps(ps, timeout=30)
    if code != 0:
        return {"ok": False, "error": err or out, "guard_policy_sync": policy_sync}
    try:
        return {"ok": True, **json.loads(out), "guard_policy_sync": policy_sync}
    except json.JSONDecodeError:
        return {"ok": True, "raw": out, "guard_policy_sync": policy_sync}


def set_taskbar_position(edge: str) -> dict[str, Any]:
    clean = edge.strip().lower()
    if clean not in EDGE_TO_BYTE:
        return {"ok": False, "error": f"Unsupported edge '{edge}'. Expected left, top, right, or bottom."}
    byte_val = EDGE_TO_BYTE[clean]
    ps = f"""
    $path = '{STUCK_RECTS_PATH}'
    taskkill /F /IM explorer.exe 2>$null | Out-Null
    Start-Sleep -Milliseconds 500
    $v = (Get-ItemProperty -Path $path -Name Settings).Settings
    if ($v.Length -ge 13) {{
        $v[12] = [byte]{byte_val}
        Set-ItemProperty -Path $path -Name Settings -Value $v
    }}
    $action = New-ScheduledTaskAction -Execute 'C:\\Windows\\explorer.exe'
    Register-ScheduledTask -TaskName 'YASBFocusRestartExplorer' -Action $action -Force | Out-Null
    Start-ScheduledTask -TaskName 'YASBFocusRestartExplorer'
    Start-Sleep -Seconds 2
    Unregister-ScheduledTask -TaskName 'YASBFocusRestartExplorer' -Confirm:$false -ErrorAction SilentlyContinue
    $v2 = (Get-ItemProperty -Path $path -Name Settings).Settings
    $b12 = if ($v2.Length -ge 13) {{ [int]$v2[12] }} else {{ -1 }}
    [PSCustomObject]@{{
        taskbar_edge_byte = $b12
        explorer_running = [bool](Get-Process explorer -ErrorAction SilentlyContinue)
    }} | ConvertTo-Json
    """
    code, out, err = _run_ps(ps, timeout=30)
    if code != 0:
        return {"ok": False, "error": err or out}
    try:
        parsed = json.loads(out)
        actual_edge = BYTE_TO_EDGE.get(parsed.get("taskbar_edge_byte"), "unknown")
        return {"ok": True, "taskbar_edge": actual_edge, **parsed}
    except json.JSONDecodeError:
        return {"ok": True, "raw": out}


def set_side_panel_policy(mode: str | None = None, side_autohide: bool | None = None) -> dict[str, Any]:
    if mode is not None and mode not in VALID_MODES:
        return {"ok": False, "error": f"Unsupported mode '{mode}'. Expected one of {sorted(VALID_MODES)}."}
    synced = _sync_guard_policy(mode=mode, side_autohide=side_autohide, only_if_exists=False)
    _, guard_exe = _guard_paths()
    enforced = None
    if guard_exe.is_file():
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 10}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.run([str(guard_exe), "--enforce"], **kwargs)
        if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
            try:
                enforced = json.loads(proc.stdout.strip())
            except json.JSONDecodeError:
                enforced = proc.stdout.strip()
    return {"ok": True, "policy": synced, "enforced": enforced}


def install_yasb() -> dict[str, Any]:
    yasb_exe, yasbc_exe = _resolve_yasb_paths()
    if os.path.exists(yasb_exe):
        return {"ok": True, "already_installed": True, "path": yasb_exe}
    proc = subprocess.run(
        [
            "winget",
            "install",
            "--id",
            "AmN.yasb",
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--silent",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return {"ok": False, "error": proc.stderr or proc.stdout}
    yasb_exe, yasbc_exe = _resolve_yasb_paths()
    if os.path.exists(yasbc_exe):
        subprocess.run([yasbc_exe, "enable-autostart"], capture_output=True, text=True, timeout=15)
    return {"ok": True, "installed": os.path.exists(yasb_exe), "path": yasb_exe}


def control_yasb(action: str) -> dict[str, Any]:
    allowed = {"start", "stop", "reload", "enable-autostart", "disable-autostart"}
    if action not in allowed:
        return {"ok": False, "error": f"Unsupported action: {action}"}
    yasb_exe, yasbc_exe = _resolve_yasb_paths()
    if not os.path.exists(yasbc_exe) and not os.path.exists(yasb_exe):
        return {"ok": False, "error": "YASB is not installed."}
    if action == "start":
        ps = f"""
        $action = New-ScheduledTaskAction -Execute '{yasb_exe}'
        Register-ScheduledTask -TaskName 'YASBFocusStartYASB' -Action $action -Force | Out-Null
        Start-ScheduledTask -TaskName 'YASBFocusStartYASB'
        Start-Sleep -Seconds 2
        Unregister-ScheduledTask -TaskName 'YASBFocusStartYASB' -Confirm:$false -ErrorAction SilentlyContinue
        [bool](Get-Process yasb -ErrorAction SilentlyContinue)
        """
        code, out, err = _run_ps(ps, timeout=20)
        return {"ok": code == 0, "running": out.strip().lower() == "true", "error": err or None}
    proc = subprocess.run([yasbc_exe, action], capture_output=True, text=True, timeout=20)
    return {"ok": proc.returncode == 0, "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()}


TOOLS = [
    {
        "name": "get_focus_bar_status",
        "description": "Get YASB installation/running status, explorer.exe health, taskbar edge/auto-hide, and guard policy.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "set_taskbar_autohide",
        "description": "Enable or disable Windows taskbar auto-hide, sync guard policy, and safely restart explorer.exe.",
        "inputSchema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean", "description": "True to auto-hide taskbar, False to keep it visible."}},
            "required": ["enabled"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_taskbar_position",
        "description": "Move Windows taskbar edge (left, right, top, bottom) in StuckRects3 and safely restart explorer.exe.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "edge": {
                    "type": "string",
                    "enum": ["left", "top", "right", "bottom"],
                    "description": "Target taskbar screen edge.",
                }
            },
            "required": ["edge"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_side_panel_policy",
        "description": "Configure StarDeskTaskbarGuard policy mode and sideAutoHide hover behavior without Explorer CPU loops.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["stardesk_guard", "always_visible", "dock_autohide"]},
                "side_autohide": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "install_yasb",
        "description": "Install YASB (Yet Another Status Bar) via winget and enable autostart.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "control_yasb",
        "description": "Control YASB status bar: start, stop, reload, enable-autostart, disable-autostart.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["start", "stop", "reload", "enable-autostart", "disable-autostart"],
                }
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
]


def _handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "yasb-focus-mcp", "version": "1.1.0"},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {}) or {}
        if name == "get_focus_bar_status":
            res = get_focus_bar_status()
        elif name == "set_taskbar_autohide":
            res = set_taskbar_autohide(bool(args["enabled"]))
        elif name == "set_taskbar_position":
            res = set_taskbar_position(str(args["edge"]))
        elif name == "set_side_panel_policy":
            mode_val = str(args["mode"]) if "mode" in args and args["mode"] is not None else None
            side_val = bool(args["side_autohide"]) if "side_autohide" in args and args["side_autohide"] is not None else None
            res = set_side_panel_policy(mode=mode_val, side_autohide=side_val)
        elif name == "install_yasb":
            res = install_yasb()
        elif name == "control_yasb":
            res = control_yasb(str(args["action"]))
        else:
            res = {"ok": False, "error": f"Unknown tool: {name}"}
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}]},
        }
    if req_id is not None:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return None


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--status":
        print(json.dumps(get_focus_bar_status(), ensure_ascii=False, indent=2))
        return
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = _handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

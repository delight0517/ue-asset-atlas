# YASB Focus Bar MCP Server (`yasb-focus-mcp`)

Zero-dependency Python MCP server (stdio JSON-RPC 2.0) for controlling:
- **Windows Taskbar auto-hide** (`set_taskbar_autohide`): safely terminates `explorer.exe` *before* writing `StuckRects3\Settings[8]`, syncs `StarDeskTaskbarGuard\policy.json` to prevent overwrite conflicts, and cleanly restarts `explorer.exe`.
- **Windows Taskbar edge** (`set_taskbar_position`): switches `left`, `right`, `top`, `bottom` (`StuckRects3\Settings[12]`) and restarts `explorer.exe`.
- **Side Panel Guard policy** (`set_side_panel_policy`): configures `mode` (`stardesk_guard`, `always_visible`, `dock_autohide`) and `side_autohide`.
- **YASB status bar** (`get_focus_bar_status`, `install_yasb`, `control_yasb`).

## Quick Test
```powershell
python server.py --status
```

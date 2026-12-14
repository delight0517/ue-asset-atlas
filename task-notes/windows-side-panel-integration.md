# Windows Side Panel & YASB Focus MCP Integration

- **Project**: `ue-asset-atlas` (`C:\Users\delig\Desktop\app dev\ue-asset-atlas`)
- **BBS Task**: `bb-1b54239e-16f5-4033-8420-a9bdd68520e6`
- **Summary**:
  1. Fixed `stardesk_taskbar_guard` infinite `ABM_SETSTATE` loop on Windows 11 right/side taskbars (`Settings[12]=2`, `sideAutoHide=false`, `ABM_GETSTATE=0`) and `stardesk_guard` forced-overwrite conflicts via pure `plan_reconcile` state planning, `WM_SETTINGCHANGE` 2.5s cooldown, and idle external-override respect.
  2. Integrated enhanced `yasb-focus-mcp/server.py` (preserving safe `explorer.exe` termination before `StuckRects3` registry writes, syncing `StarDeskTaskbarGuard/policy.json`, adding `set_taskbar_position` and `set_side_panel_policy`).
  3. Packaged canonical sources, 1-click installer/uninstaller, bundle builder, and unit tests in `Tools/WindowsSidePanel/`.
  4. Added `/__api/side_panel/{status,download,install,configure,uninstall}` endpoints to both `RustApp/src/main.rs` and `website/dev_server.py`, plus the `#side-panel` UI module (`website/dist/modules/windows-side-panel.{js,css}`) and release pipeline support in `Tools/release_installer.ps1`.

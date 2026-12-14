# Windows Side Panel Toolkit (UE Asset Atlas)

Windows 11 우측/사이드 작업 표시줄 제어(`stardesk_taskbar_guard.exe`)와 YASB 포커스 바 + MCP 서버(`yasb-focus-mcp/server.py`) 통합 패키지입니다.

## 포함 구성
- `stardesk_taskbar_guard.exe` + 전체 Rust 소스 (`stardesk_taskbar_guard_src/` 또는 `stardesk_taskbar_guard/`):
  - Windows 11 우측/사이드 작업 표시줄(`Settings[12]=2`)에서 `sideAutoHide: false`이고 `ABM_GETSTATE == 0`일 때 발생하던 `SHAppBarMessage(ABM_SETSTATE)` 무한 루프 및 `explorer.exe` UI 스레드 CPU 50%+ 멈춤 버그 수정판
  - `stardesk_guard` 강제 덮어쓰기 충돌 방지 (`sideAutoHide: false` 사이드 작업 표시줄 비간섭, 유휴 중 수동/YASB 변경 존중)
- `yasb-focus-mcp/server.py`:
  - `explorer.exe` 선종료 → `StuckRects3\Settings` 레지스트리 반영 → 안전 재시작 순서 및 `StarDeskTaskbarGuard\policy.json` 동기화
  - `get_focus_bar_status`, `set_taskbar_autohide`, `set_taskbar_position`, `set_side_panel_policy`, `install_yasb`, `control_yasb` MCP 도구 제공
- `Install-SidePanel.bat` / `Install-SidePanel.ps1`:
  - 1클릭 설치 및 `mcp-config.ready.json` 경로 자동 생성
- `Uninstall-SidePanel.bat` / `Uninstall-SidePanel.ps1`:
  - 안전 제거 및 자동 실행 등록 정리

## 빠른 시작
1. `Install-SidePanel.bat` 실행 (또는 `powershell -ExecutionPolicy Bypass -File .\Install-SidePanel.ps1 -InstallYasb -StartYasb`)
2. Claude / Antigravity / Codex / Cursor MCP 설정에 `%LOCALAPPDATA%\UEAssetAtlas\SidePanel\yasb-focus-mcp\mcp-config.ready.json` 내용 추가

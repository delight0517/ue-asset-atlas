# StarDesk Taskbar Guard (Rust Native Edition)

초경량(~135 KB), **0.00% CPU**, 이벤트 기반(Event-driven) 윈도우 작업 표시줄 및 사이드 패널 제어 가디언입니다.

## 주요 기능 및 수정 사항 (v2.1.0)
- **Windows 11 우측/사이드 작업 표시줄(`Settings[12]=2`) 무한 루프 버그 수정**:
  - `policy.json`에서 `sideAutoHide: false`이거나 사이드 작업 표시줄에서 `ABM_GETSTATE`가 `0`을 반환할 때 `SHAppBarMessage(ABM_SETSTATE)`를 반복 호출해 `explorer.exe` UI 스레드(`Shell_TrayWnd`)가 CPU 50%+ 루프에 빠지던 문제를 차단했습니다.
  - `WM_SETTINGCHANGE` 자가 에코 쿨다운(2.5초) 및 동일 타깃 백오프(`plan_reconcile`)를 적용했습니다.
- **`stardesk_guard` 강제 덮어쓰기 충돌 방지**:
  - 사이드 작업 표시줄에서 `sideAutoHide: false`일 때 레지스트리(`StuckRects3`)를 강제 덮어쓰지 않으며, 유휴 중 수동/YASB MCP 변경을 존중합니다.
- **CLI 제어**:
  - `--status`: 작업 표시줄 위치(`left`/`right`/`top`/`bottom`), 자동숨김, 정책, YASB 실행 상태 JSON 출력
  - `--set-policy <stardesk_guard|always_visible|dock_autohide> [--side-autohide <true|false>]`
  - `--enforce`, `--autohide`, `--always-visible`, `--daemon`, `--stop-daemon`

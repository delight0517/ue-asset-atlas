# 면 채우기 · X 흑백 반전 · 칠하기 경계선 (B1~B4)

"섭페"는 Blender 안의 Painter 방식 모드(`substance_painter_mode.py`)로 판단했다. 같은 요청의
경계선(add sharp 방식)과 버킷은 Blender 메시 편집이라 Substance Painter 앱에서는 구현할 수 없다.

## 쓰는 법 (Painter ON, Texture Paint)
- 면 채우기: 면을 선택하고 `Alt+Backspace` 또는 사이드바 "선택 면 채우기".
  Edit Mode 선택과 Texture Paint의 "면 선택 모드" 선택 모두 쓴다. 선택이 없으면 칠하지 않는다.
- `X`: 마스크를 칠할 때 흰색/검정을 브러시와 채우기 값에서 함께 바꾼다.
  색 레이어에서는 기존처럼 전경/배경색을 바꾼다. 채우기는 색 레이어에 브러시 색을 쓴다.
- 경계선: Edit Mode에서 에지를 선택하고 `Ctrl+E` > Mark Paint Boundary. 초록 선으로 보인다.
  seam, sharp와 별개인 edge 속성 `atlas_paint_boundary`이다.
- 버킷: `4` 키 뒤 모드에서 **Bucket**을 고르고 클릭. 경계선에서 멈춘다. UV 모드도 경계선을 지킨다.
  Tri/Poly는 면 하나만 칠한다. 여백(Bleed)은 옆의 칠하지 않은 면을 덮지 않는다.

## 코드
- 새 로직: `Integrations/Blender/atlas_face_fill.py`. `substance_painter_mode.py`에는 연결 코드만.
- 설치본에 반영하려면 main 병합 뒤 `Tools/painter_parity/sync_and_verify_hashes.py`를 실행한다
  (이 스크립트는 원본 폴더 경로가 고정돼 있어 워크트리에서 돌리면 원본 폴더의 파일이 복사된다).
  `atlas_face_fill.py`는 `substance_painter_mode.py`와 같은 addons 폴더에 있어야 한다.

## 검증 (Blender 5.2.5, 합성 그리드)
- `verify_face_fill.py` 헤드리스: `FACE_FILL_OK`.
- 같은 파일 `--enable-event-simulate`: 실제 keymap으로 클릭 버킷, X, Alt+Backspace 통과, 화면 캡처 확인.
- 이 워크트리 소스를 `sys.path` 앞에 두고 `verify_sp_keymaps_and_toggle.py`,
  `verify_top10_sp_features.py`, `verify_all_parity.py` 통과.

## 확인하지 않은 것
- 사용자의 실제 .blend, Ucupaint 마스크를 대상으로 한 채우기와 X, 태블릿, 큰 메시 속도.
- 채우기를 Ctrl+Z로 되돌릴 수 있는지.

## 남은 것
- `substance_painter_export.py`의 `paint.fill_selected_faces_mask`("Painter Bridge" 패널 버튼)는
  그대로다. 선택이 없으면 모든 면을 칠한다. Painter ON일 때 Alt+Backspace는 새 연산자가 받는다.

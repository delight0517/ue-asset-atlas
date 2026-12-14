# Painter 방식 레이어 UI (Material Studio 1.2)

요청: 참고 이미지(Substance Painter 레이어 스택과 전체 화면)의 UI와 쓰임새를 Blender 안에 구현.

## 구성
- `Integrations/Blender/atlas_painter_layers.py`: GPU로 그리는 레이어 스택. 마크한 화면의 빈 Text Editor 영역에 표시.
- `atlas_material_studio.py`: 1.2.0. 위 모듈을 자동 등록. 사이드바에 "Painter 레이어 화면 열기" 버튼.
- 설치: 두 파일을 addons 폴더에 함께 둔다. 켜는 것은 Atlas Material Studio 하나.

## 화면 여는 방식
- 페인터 애드온이 있고 Open Painter가 없으면: 섭페 모드 화면에 레이어 영역을 더한다.
- Open Painter가 설치돼 있거나 페인터 애드온이 없으면: "Painter" 워크스페이스를 따로 만든다.
  Open Painter는 섭페 모드 진입 때 머티리얼을 `OP · …`로 바꿔 레이어가 사라져 보이기 때문.

## Painter와 다른 점
- 2D 뷰는 합성 결과가 아니라 지금 칠하는 이미지(페인트 레이어/마스크)만 보여준다. 필 레이어 선택 시 비어 있다.
- 페인트 레이어는 Base color에만 칠한다(Painter처럼 한 획에 여러 채널을 칠하지 않음).
- 왼쪽 도구열과 아래 에셋 선반은 Blender 기본 것을 쓴다.
- 탭 이름은 좁은 폭에서 잘린다. 아이콘 설명은 스택 아래 줄에 나온다.
- 페인터 애드온 도크가 있는 화면에서는 그 애드온의 기존 패널이 속성 아래에 함께 남는다.

## 검증
- `verify_material_studio.py`: 5.0, 5.2.5, 5.3 통과.
- `verify_material_studio_gui.py`(`--enable-event-simulate`, 가짜 마우스 이벤트): 5.0(섭페 화면 통합), 5.3("Painter" 화면) 통과.
- 사람 손으로는 확인 안 함: 실제 마우스/태블릿 조작감, 고해상도 UI 배율, 이름 바꾸기 창(더블클릭), 불투명도 팝업 조작, 휠 스크롤.

## 이어받은 작업 카드 — 슬롯 레이어 블렌딩과 효과
- Project ID/type: ue-asset-atlas / Blender Material Studio add-on.
- Canonical root/source: `C:\Users\delig\Desktop\app dev\ue-asset-atlas\.claude\worktrees\optimistic-kapitsa-f6995c`, branch `claude/optimistic-kapitsa-f6995c`, baseline `968135d073e57c13512a8abb0749d5ef50f17064` (already pushed as `feat/ucupaint-material-studio`).
- BBS task: `bb-87db9803-3eb9-46ca-b30a-f1a7d04174cb`; Codex took over the expired Claude reservation. Work only in its six exact reserved paths; no main merge.
- Objective: diagnose why multiple Blender material slots cannot be layered; add an explicit conversion into one Ucupaint stack with a mask per source slot; expose layer opacity, blend and editable color effects; explain how to start when the selected material has no active Ucupaint stack.
- Preserve source materials and face assignments; do not mutate a user scene until they explicitly invoke conversion. QA uses synthetic isolated scenes only.
- Allowed verification: focused Blender 5.0 and 5.3 checks plus the existing simulated-GUI harness. No physical desktop input or production .blend file. Record which real paint interactions remain unverified.
- Acceptance: conversion and per-slot masks, layer/effect add-edit-remove, blend/opacity, missing-stack guidance, focused checks, source/install distinction, a BBS-audited commit and safe push to the feature branch. No work in the separate commit-queue repository unless that sibling objective is independently selected by the user.

## 2026-12-14 검증 후 수정 (아래 영문 기록보다 우선)
- 렌더 값을 베이크해 보니 259cb60은 위 슬롯의 메탈·러프니스를 잃었고, 색 효과와 불투명도가 렌더에 반영되지 않았다.
- 원인: Ucupaint는 불투명도·값을 레이어 노드 입력에 둔다. `intensity_value`·`override_value`에 직접 쓰면 숫자만 바뀐다 → `ams.value_target / set_value` 사용. 효과는 레이어가 아니라 채널 modifier에 넣고 노드를 다시 연결한다.
- 슬롯 마스크는 정점 색 대신 2048 이미지 마스크(칠해서 위 레이어를 넓힐 수 있음). UV가 겹치거나 0~1 밖이면 `AMS_Mask` UV를 추가하고 원래 UV는 그대로 둔다.
- 편집 모드에서도 변환되고, `원래 머티리얼 슬롯으로 되돌리기`로 슬롯과 면 배정을 되살린다.
- 검증: 헤드리스 5.0·5.2.5·5.3 통과(베이크 값 비교 포함), GUI 5.3(섭페 애드온 있음)·5.0(`AMS_NO_PAINTER=1`, "Painter" 화면) 통과.
- 남은 것: 실제 마우스·태블릿 칠하기, 사용자 파일 변환은 미확인. 방출·알파는 변환 때 옮기지 않음. 5.0에 설치된 섭페 애드온 화면에서는 2D 뷰가 생기지 않음(변환과 별개).

## Slot conversion continuation — implementation and verification
- In Material Studio, select the mesh and choose **슬롯을 겹치는 레이어로 변환** (or the Painter dock's same action). The operator asks for confirmation, requires Object Mode, folds the face-assigned source materials into one stack, and adds one editable vertex-color face mask per source material. It preserves source materials (including unused ones) and copies shared mesh data before changing it. Undo is available.
- Select a converted layer to edit channel blend and opacity. Use **레이어 색 효과** to add Hue/Saturation, Brightness/Contrast, Color Ramp, RGB Curve, or Invert; the Ucupaint modifier controls remain editable in the properties panel.
- Empty-stack UI explains that Blender material slots assign per-face materials and cannot overlap. Single-material setup still offers a fill-layer/stack action.
- Headless parity: Blender 5.0.1 and 5.3 passed `MATERIAL_STUDIO_OK` for slot masks, shared mesh preservation, invalid empty-slot rejection, blend/opacity, and effect editing/removal. Python compilation and `git diff --check` passed.
- Simulated GUI: Blender 5.3 passed `MATERIAL_STUDIO_GUI_OK`, including slot-conversion guidance, mask/content targeting, and effect add/remove. Captures are under `C:\Users\delig\.codex\visualizations\2026\12\12\01a26a49-1076-7ca2-a123-de6fac500ff7\painter-layer-qa`; `painter_layer_effect.png` shows editable Hue/Saturation controls.
- Blender 5.0/5.3 installed addon source hashes matched the tested workspace sources after BBS-audited installation. These are installed files; a running Blender session needs addon reload/restart before it loads the new source.
- Remaining manual coverage: physical tablet/brush interaction and real scene conversion on a user's project file were not exercised; conversion remains an explicit undoable operation.

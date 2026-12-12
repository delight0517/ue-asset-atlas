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

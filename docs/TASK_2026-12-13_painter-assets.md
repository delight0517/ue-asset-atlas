# Painter 화면: ASSETS 패널, 끌어 놓기, 블랙 마스크, 단축키 (2026-12-13)

대상: 사용자가 쓰는 Blender 5.3 + Ucupaint + Atlas Material Studio 화면.
`feat/ucupaint-material-studio` 의 네 커밋(384ac92..259cb60)을 이 브랜치로 cherry-pick 한 뒤 작업했다.

## 동작

- 왼쪽 ASSETS 패널(`atlas_painter_assets.py`): 직접 만든 기본 재질 11종 + 파일 안 머티리얼을 원형 미리보기로 표시.
- 레이어 목록으로 끌면 놓은 위치에, 3D 모델로 끌면 맨 위에 새 레이어가 생긴다. Esc/우클릭 취소, 더블클릭은 맨 위에 추가.
- 마스크는 기존 도크의 마스크 버튼/우클릭 메뉴(검정·흰색)를 그대로 쓴다.
- 새 파일 없이 기존 Painter 화면이면 3D 뷰 헤더의 `ASSETS` 버튼으로 패널을 연다.

## 확인

```
blender.exe --factory-startup --no-window-focus --enable-event-simulate --window-geometry 0 0 1900 1100 \
  --python Tools/painter_parity/verify_painter_assets.py -- <ucupaint 가 있는 addons> <출력 폴더>
```

2026-12-13, Blender 5.3.0: 새 검사 43개 통과, 기존 `verify_material_studio.py` 182개 / `_gui.py` 16개 통과.

## 조작 비교

| Painter 조작 | 상태 |
|---|---|
| `1` 붓, `2` 지우개 | 이번에 연결 (블렌더 면 선택 토글과 충돌 해결). 확인됨 |
| `4` 폴리곤 필 전환, `X` 흑백 반전, `[` `]` 크기 | 기존 기능, 이 화면에서 꺼져 있던 것을 켬. 확인됨 |
| `C` 채널, `M` 머티리얼 보기 | 위와 같음. 확인됨 |
| `5` 문지르기, `6` 복제, `Shift+C`, `B`, `Shift+B`, `F8`, `F9`, `Y/U/I` | 기존 키맵을 켬. 이 화면에서는 미확인 |
| `Alt`+왼/가운데/오른쪽 드래그 카메라, `F` 맞추기 | 신규. 확인됨 (2D 뷰 쪽은 미확인) |
| `Ctrl`+오른쪽 드래그 크기/경도 | 신규. 크기 확인, 경도 미확인 |
| `Delete`, `Ctrl+D`, `Ctrl+G` (레이어 목록 위) | 신규. 확인됨 |
| `Ctrl+Z`, `Ctrl+Y` | 확인됨 (`Ctrl+Y` 신규) |
| 레이어 바의 효과·마스크·붓·필·스마트·폴더·삭제 버튼 | 기존 도크에 있음 |
| `F1`~`F4` 화면 전환, `Tab` UI 숨김 | 없음 (화면 배치 단계) |
| `Ctrl`+왼쪽 드래그 흐름/회전, `Shift`+오른쪽 환경 회전, `Alt+Shift` 스냅 회전 | 없음 |
| `S` 스텐실, `L` 대칭, `3` 투영, `P` 재질 피커, `Ctrl+Shift+E` 내보내기 | 이 화면에는 없음 |

## 남은 단계

1. 화면 배치를 Painter 와 똑같이 (2D 뷰가 처음에 UV 전체를 보여주게 맞추기 포함. 지금은 2D 뷰 위에서 `F`)
2. 빠진 단축키 (아래 표)

## 마스크에 폴리곤 필 (확인 완료)

- `4` → 흰색, 3D 와 2D(UV) 에서 클릭은 한 면, 드래그는 사각형에 닿는 면 전부(버튼을 놓을 때 채움, 우클릭/Esc 취소).
- 오른쪽 속성 창 `POLYGON FILL`: 삼각형·폴리곤·메시·UV 조각, Color(그레이스케일), 흰색/검정/X, `보이는 면만`(기본 켬), Bleed.
- 폴더 마스크에도 같은 방식. 3D·UV 의 빨간 외곽선.

고친 것 (Blender 5.3.0 에서 확인):

- 폴리곤 필이 `Ctrl+Z` 로 되돌려지지 않았다. 채우기 전후 픽셀을 따로 기록해 Blender 실행 취소를 따라간다.
- 2D 뷰에서 클릭이 먹지 않았다. `4` 를 켜면 2D 뷰를 칠하기 모드로 바꾼다.
- 드래그가 지나간 면을 칠하던 것을 Painter 처럼 사각형 선택으로 바꿨다.
- 모드·흑백 값을 고를 곳이 화면에 없었다.
- 지우개(`2`) 뒤에 색 칸과 채우는 값이 달랐다.
- `1`/`2`/`4` 도구 전환이 실행 취소 단계를 만들었다.

검사: `Tools/painter_parity/verify_polygon_fill.py` (`verify_painter_assets.py` 와 같은 명령 형식).

Painter 와 다른 점: 루프 채우기, 사각형 판정 `Contained center` 옵션은 없다.

## 폴더 + 필 레이어 + 블랙 마스크 (확인 완료)

- 레이어 바 폴더 버튼, 폴더를 고른 채 필(양동이) 안에 생성(접힌 폴더는 펼쳐짐), 끌어 넣기·빼기, `Ctrl+G`.
- 마스크 버튼 → 검정/흰 마스크를 필 레이어와 폴더 각각에. 검정은 흰 붓, 흰은 검정 붓으로 바로 칠한다.
- `Shift`+썸네일 끄기/켜기, `Alt`+썸네일 마스크만 보기, 전체 보이기/숨기기, 반전, `Ctrl+Z`/`Ctrl+Y`.

고친 것 (Blender 5.3.0 에서 확인):

- `Alt`+클릭을 다시 해도 마스크만 보기가 안 꺼졌다.
- 마스크만 보기 중 다른 레이어를 고르면 Ucupaint 오류(`_Layer Viewer`)가 났다. 이제 재질 보기로 돌아간다.
- `M` 으로도 재질 보기로 돌아간다.
- 마스크 우클릭 메뉴에 `마스크 켜기` 추가.

검사: `Tools/painter_parity/verify_folder_mask.py` (`verify_painter_assets.py` 와 같은 명령 형식). 전체 보이기/숨기기·반전은 버튼 클릭 대신 같은 연산자를 호출해 확인했다.

Painter 와 다른 점(그대로 둠): 한 레이어에 마스크를 여러 장 쌓을 수 있다.

## 필 레이어 색 변경 (확인 완료, 코드 변경 없음)

레이어 바의 필(양동이) 버튼 → 속성 창 `Base Color` 칸 클릭 → 색 선택기. 모델과 레이어 썸네일이 바로 바뀌고
선택기는 바깥을 클릭하면 닫힌다. `Ctrl+Z`/`Ctrl+Y` 동작. 레이어마다 색이 따로 유지된다.
2026-12-13, Blender 5.3.0: `Tools/painter_parity/verify_fill_color.py`(같은 명령 형식) 13개 통과.

한계: 나무·녹·스틸 같은 텍스처 기본 재질은 이미지 레이어라 Base Color 칸이 없다.

## 되돌리기

설치본 이전 상태: `atlas_material_studio.py`, `atlas_painter_layers.py` 는 259cb60 의 파일
(`CATEGORY` 만 `"Painting"`). 새 파일 두 개는 지우면 된다.

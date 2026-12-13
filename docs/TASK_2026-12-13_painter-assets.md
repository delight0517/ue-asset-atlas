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

## 화면 배치 (확인 완료)

왼쪽 도구 모음(붓·지우개·투영·폴리곤 필·문지르기·복제·피커) + ASSETS, 가운데 3D | 2D, 오른쪽
TEXTURE SET LIST · LAYERS/TEXTURE SET SETTINGS · PROPERTIES, 뷰 위에 옵션 바(크기·흐름·경도·간격·채널,
대칭·Lazy·Stencil, 3D|2D 전환·Persp/Ortho·환경 회전·Export). 2D 뷰는 처음부터 UV 전체를 보여준다.
아이콘과 재질 그림은 직접 만든 것이다. 구현: `atlas_painter_toolbar.py`.

## 조작 비교

| Painter 조작 | 상태 (2026-12-14, Blender 5.3.0 화면 검사) |
|---|---|
| `1` `2` `4` `5` `6`, `3` 투영 | 확인됨. 왼쪽 도구 모음 버튼도 같음 |
| `X`, `[` `]`, `Ctrl+Z`, `Ctrl+Y` | 확인됨 |
| `C` / `Shift+C` / `M` | 확인됨 (레이어 채널 보기를 실제로 바꿈) |
| `B` / `Shift+B` | 모드 값이 바뀌는 것만 확인. 구운 메시 맵이 보이는지는 미확인 |
| `F8` 베이크 창, `F9`, `Y/U/I` | 확인됨 |
| `F1`~`F4`, `F5`/`F6`/`F10`, `Tab` | 확인됨. `Tab` 은 마우스 아래 뷰 하나만 크게 보이고 그 뷰의 옵션 바는 남는다 |
| `Alt`+드래그 카메라, `Alt+Shift` 90도 회전, `F` (3D·2D) | 확인됨. 2D 뷰는 회전이 없다 |
| `Ctrl`+오른쪽 크기/경도, `Ctrl`+왼쪽 흐름/회전 | 확인됨. 흐름은 Blender 의 Strength 이고 Stroke opacity 칸은 없다 |
| 환경 회전 | `Ctrl+Shift`+오른쪽. `Shift`+오른쪽은 기존 브러시 알파/간격을 그대로 둠 (충돌) |
| `Shift`+클릭 직선, `Ctrl+Shift` 15도 | 직선 확인. 15도 간격은 미확인 |
| `S` 스텐실 (회전·이동·크기, `Shift` 90도), `L`, `D`, `P`, `Ctrl+Shift+E` | 확인됨. `P` 는 색만 집는다 (재질 전체는 아님) |
| `Delete`, `Ctrl+D`, `Ctrl+G` | 확인됨 |
| `Q`/`W`/`E`/`R` 조작기, 파티클(`Ctrl+1..3`), `Ctrl+6`, DoF 지정 | 없음. Blender 텍스처 칠하기에 해당 기능이 없다 |
| `F10` Iray | Blender 렌더 보기(EEVEE)로 대신 |

## 내보내기

`Export`/`Ctrl+Shift+E`: 폴더와 크기(512~4096)를 고르면 채널별 PNG(`재질_채널.png`)를 Cycles 로 굽는다.
Ucupaint 3 에 채널 베이크 연산자가 없어서 직접 굽는다. 엔진별 프리셋과 채널 패킹(ORM)은 없다.

## 남은 것

- 계획한 단계는 끝. 위 표의 미확인·없음만 남음.
- `Tab` 복귀에서 Blender 5.3 이 가끔 비정상 종료(`area_actionzone_refresh_xy`)했다. 화면 전환을
  타이머로 옮긴 뒤 3회 반복에서는 없었지만, 원인이 Blender 쪽이라 없어졌다고 단정할 수 없다.
- 화면 배율이 크거나 창이 좁으면 2D 뷰 옵션 바의 오른쪽이 잘린다 (가운데 버튼 드래그로 넘긴다).

검사: `Tools/painter_parity/verify_painter_layout.py` 82개 (`verify_painter_assets.py` 와 같은 명령 형식).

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

배치·단축키 단계 이전 상태: `atlas_painter_assets.py`, `atlas_painter_layers.py` 는 116ba46 의 파일,
`atlas_painter_keys.py` 는 116ba46 에 `Shift`+오른쪽 드래그와 `atlas_procreate_brushes` 를 더한 것,
`atlas_painter_toolbar.py` 는 지우면 된다.

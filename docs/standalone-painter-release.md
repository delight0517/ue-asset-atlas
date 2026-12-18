# Atlas Painter Mode 1.0.0

Blender용 페인팅 작업 보조 애드온입니다. UE Asset Atlas 전체 앱 없이 설치할 수 있는 소스 포함 패키지입니다. Adobe의 공식 제품이나 Substance 3D Painter 자체를 포함하지 않으며, Adobe와 관련이 없습니다.

## 설치

1. Blender 5.2 이상에서 Preferences > Add-ons > Install from Disk를 열고 ZIP을 선택합니다.
2. Atlas Painter Mode를 활성화합니다. 3D View의 Seam & Painter 패널과 헤더에서 기능을 확인합니다. Ctrl+Alt+Shift+P로 Painter 모드를 켜고 끕니다. 작업 공간 이름은 Atlas Painter입니다. 끄면 Blender 기본 단축키로 돌아갑니다.
3. Open Painter 연동 기능은 호환되는 Open Painter 확장이 필요합니다. Ucupaint 전용 기능은 해당 애드온이 필요합니다. 각 확장은 별도로 설치하고 라이선스를 확인하세요.
4. 작업 파일을 저장한 뒤 복사본에서 먼저 시험하세요. 전체 GUI와 모든 베이크 기능은 이 패키지의 검증 범위에 포함되지 않습니다.

## Substance 3D Painter 호환

Painter가 없어도 Blender 안에서 레이어·마스크 페인팅, 메시 맵 베이크, 엔진용 내보내기를 할 수 있습니다. Substance 3D Painter를 함께 쓰면 작업을 서로 주고받을 수 있습니다.

- **Painter로 보내기:** 선택한 메시를 FBX로 내보내고 Painter를 열어 불러옵니다(Ctrl+Alt+Shift+E). Painter 설치 위치는 Windows의 Steam·설치 목록·Program Files에서 찾습니다.
- **Painter에서 가져오기:** .spp 파일을 고르면 Painter가 텍스처를 내보내고, Blender가 텍스처 세트별 재질로 연결합니다(Ctrl+Alt+Shift+I는 텍스처만 다시 가져오기).
- **Painter 내보내기 폴더 읽기:** Painter의 엔진 프리셋 결과를 이름으로 알아봅니다. Unreal Engine 패킹(OcclusionRoughnessMetallic), glTF ORM, Unity MetallicSmoothness와 HDRP MaskMap은 채널을 나눠 연결하고, Normal_DirectX는 녹색 채널을 뒤집어 씁니다.
- **Painter 쪽 플러그인:** ZIP 안의 painter_plugin/blender_live_link.py를 문서\Adobe\Adobe Substance 3D Painter\python\plugins 에 복사하고 Painter의 Python > Plugins에서 켜세요. Painter의 File 메뉴에 Blender로 보내기가 생깁니다.
- 연동은 이 컴퓨터 안(127.0.0.1)의 29876, 29877 포트만 씁니다.
- UE Asset Atlas 전체 앱을 이미 설치했다면 같은 기능이 들어 있으니 이 ZIP을 함께 설치하지 마세요.

## 알려진 제한

- Smart UV Mask from Faces는 UE Asset Atlas 앱(ue_asset_atlas.exe)이 설치되어 있어야 동작합니다. 앱이 없으면 오류 메시지를 띄우고 멈춥니다.
- Open Painter 베이크 목록의 Height, Bent Normal, Opacity 항목은 Atlas 저장소의 Open Painter 수정본(work/open-painter-fork)을 쓸 때만 나타납니다. 기본 Open Painter에서는 Atlas 패널의 베이크 버튼을 쓰세요.
- Height, Bent Normal, Opacity는 근사 계산이며 Painter의 베이크 결과와 같다고 보장하지 않습니다.

## 피드백

- Discord: 서버 초대 링크(배포 시 채워 넣기)의 #bug-report 포럼에 글을 올려 주세요.
- GitHub: https://github.com/delight0517/ue-asset-atlas/issues 에서 "Atlas Painter Mode bug" 양식을 쓰세요.

Blender 버전, 재현 단계, 기대 결과와 실제 결과를 적어 주세요. 비밀번호, 토큰, 개인 파일은 첨부하지 마세요. 피드백을 받아도 제작자 승인 전에 소스나 배포본을 수정하지 않습니다.

## 소스와 라이선스

패키지는 GPL-3.0-or-later로 배포합니다. Atlas 원본의 MIT 고지는 LICENSE-MIT.txt에 보존했습니다. Ravage Lite의 HSV 팔레트 방식에서 조정한 ID 맵 코드와 LKS_Baker의 UV 샘플링 방식에서 조정한 벤트 노멀 코드가 포함됩니다.

- Ravage Lite, Faux Rogue, https://thefauxrogue.com/ , GPL-3.0
- LKS_Baker, Liam Smyth, https://github.com/LiamSmyth/LKS_Baker , GPL-3.0-or-later

관련 코드와 전체 GPL 전문을 함께 제공합니다. 원본 파일 해시는 source-hashes.json에 기록됩니다. Open Painter와 Ucupaint 소스 및 타사 에셋은 이 ZIP에 포함하지 않습니다. 유료로 받은 경우에도 GPL에 따라 소스를 보고, 고치고, 다시 배포할 수 있습니다.

## 빌드

저장소 루트에서 python Tools/painter_parity/build_standalone_painter.py --output <ZIP 경로> 명령으로 생성합니다. 빌더는 패키지 내부 상대 import로 변환한 소스와 라이선스를 함께 담고, 개인 PC 경로가 남은 줄이 있으면 패키징을 멈춥니다.

---

# Atlas Painter Mode 1.0.0 (English)

A painting workflow add-on for Blender, packaged on its own so you don't need the full UE Asset Atlas app. It does not contain Adobe Substance 3D Painter or any Adobe product and is not affiliated with Adobe.

## Install

1. In Blender 5.2 or later, open Preferences > Add-ons > Install from Disk and pick the ZIP.
2. Enable Atlas Painter Mode. The tools are in the 3D View header and the Seam & Painter sidebar tab. Ctrl+Alt+Shift+P turns Painter mode on and off; turning it off restores Blender's own shortcuts.
3. Open Painter features need a compatible Open Painter extension, and Ucupaint features need Ucupaint. Install each separately and check its license.
4. Save your work and try the add-on on a copy first. The full GUI and every bake path are not covered by this package's checks.

## Substance 3D Painter compatibility

You can paint with layers and masks, bake mesh maps and export for game engines inside Blender without Painter. If you also use Substance 3D Painter, you can pass work back and forth.

- **Send to Painter:** exports the selected meshes as FBX and opens them in Painter (Ctrl+Alt+Shift+E). Painter is found through Steam, the Windows installed-apps list and Program Files.
- **Import from Painter:** pick an .spp and Painter exports its textures, which Blender wires into one material per texture set (Ctrl+Alt+Shift+I pulls textures only).
- **Read a Painter export folder:** recognises Painter's engine presets by name. Unreal Engine packed (OcclusionRoughnessMetallic), glTF ORM, Unity MetallicSmoothness and HDRP MaskMap are split into their channels, and Normal_DirectX maps get their green channel flipped.
- **Painter-side plugin:** copy painter_plugin/blender_live_link.py from the ZIP to Documents\Adobe\Adobe Substance 3D Painter\python\plugins and enable it under Python > Plugins in Painter. It adds an export-to-Blender command to Painter's File menu.
- The link only uses ports 29876 and 29877 on this computer (127.0.0.1).
- If you already installed the full UE Asset Atlas app, it includes these tools; don't install this ZIP alongside it.

## Known limits

- Smart UV Mask from Faces needs the UE Asset Atlas app (ue_asset_atlas.exe). Without it the operator stops with an error.
- Height, Bent Normal and Opacity appear in Open Painter's own bake list only with the patched Open Painter in this repository (work/open-painter-fork). With stock Open Painter, use the bake buttons in the Atlas panel.
- Height, Bent Normal and Opacity are approximations, not Painter's exact bake algorithms.

## Feedback

- Discord: post in the #bug-report forum (invite link added at release).
- GitHub: open an issue with the "Atlas Painter Mode bug" form at https://github.com/delight0517/ue-asset-atlas/issues

Include your Blender version, steps to reproduce, and what you expected versus what happened. Never attach passwords, tokens or private files. Reports are reviewed by the maintainer before any change is made.

## Source and license

Released under GPL-3.0-or-later. The original Atlas MIT notice is kept in LICENSE-MIT.txt. Includes ID-map code adapted from Ravage Lite's HSV palette approach and bent-normal code adapted from LKS_Baker's UV sampling approach (both GPL-3.0). Open Painter, Ucupaint and third-party assets are not included. Whether you got it free or paid, the GPL lets you read, change and share the source.

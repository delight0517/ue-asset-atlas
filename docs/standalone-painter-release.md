# Atlas Painter Mode 1.0.0

Blender용 페인팅 작업 보조 애드온입니다. UE Asset Atlas 전체 앱 없이 설치할 수 있는 소스 포함 패키지입니다. Adobe의 공식 제품이나 Substance 3D Painter 자체를 포함하지 않습니다.

## 설치

1. Blender 5.2 계열에서 Preferences > Add-ons > Install from Disk를 열고 ZIP을 선택합니다.
2. Atlas Painter Mode를 활성화합니다. 3D View의 Seam & Painter 패널과 헤더에서 기능을 확인합니다.
3. Open Painter 연동 기능은 호환되는 Open Painter 확장이 필요합니다. Ucupaint 전용 기능은 해당 애드온이 필요합니다. 각 확장은 별도로 설치하고 라이선스를 확인하세요.
4. 작업 파일을 저장한 뒤 복사본에서 먼저 시험하세요. 전체 GUI와 모든 베이크 기능은 이 패키지의 검증 범위에 포함되지 않습니다.

## 피드백

Blender 버전, 재현 단계, 기대 결과와 실제 결과를 적어 주세요. 비밀번호, 토큰, 개인 파일은 첨부하지 마세요. 피드백을 받아도 사용자 승인 전에 소스나 설치본을 수정하지 않습니다.

## 소스와 라이선스

패키지는 GPL-3.0-or-later로 배포합니다. Atlas 원본의 MIT 고지는 LICENSE-MIT.txt에 보존했습니다. Ravage Lite의 HSV 팔레트 방식에서 조정한 ID 맵 코드와 LKS_Baker의 UV 샘플링 방식에서 조정한 벤트 노멀 코드가 포함됩니다.

- Ravage Lite, Faux Rogue, https://thefauxrogue.com/ , GPL-3.0
- LKS_Baker, Liam Smyth, https://github.com/LiamSmyth/LKS_Baker , GPL-3.0-or-later

관련 코드와 전체 GPL 전문을 함께 제공합니다. 원본 파일 해시는 source-hashes.json에 기록됩니다. Open Painter와 Ucupaint 소스 및 타사 에셋은 이 ZIP에 포함하지 않습니다.

## 빌드

저장소 루트에서 python Tools/painter_parity/build_standalone_painter.py --output <ZIP 경로> 명령으로 생성합니다. 빌더는 패키지 내부 상대 import로 변환한 소스와 라이선스를 함께 담습니다.

# 텍스처 브리지: Blender → Painter → Blender → Unreal

머티리얼과 텍스처를 손으로 다시 연결하지 않고 넘기는 경로입니다. (2026-12-12)

## 사용법

1. **Blender → Painter**: 메시 선택 → `Seam & Painter` 패널의 **Send to Painter**.
   재질 슬롯 이름이 Painter의 Texture Set 이름이 되고, Open Painter에서 베이크한 맵은 각 Set의 Mesh map 칸에 배정됩니다.
2. **Painter → Blender**: Painter `File > Export to Blender` 또는 Blender의 **Pull from Painter**.
   원래 오브젝트의 같은 이름 슬롯에 BaseColor/Normal/Roughness/Metallic/AO/Height/Opacity/Emissive가 연결됩니다.
   BaseColor와 Emissive는 sRGB, 나머지는 Non-Color이고 노멀은 항상 OpenGL입니다.
3. **Blender → Unreal**: **Send to Unreal (.glb)** → 생긴 `Documents\AtlasPainterBridge\unreal\<이름>.glb`를
   Unreal 콘텐츠 브라우저에 끌어다 놓습니다. 프로젝트가 닫혀 있으면:

```powershell
.\Tools\import_to_unreal.ps1 -ProjectFile <프로젝트.uproject> -GlbFile <파일.glb>
```

같은 폴더에 다시 가져오면 자산이 늘지 않고 갱신됩니다.

## 구간별 상태

| 구간 | 이전 | 지금 | 확인 방법 |
|---|---|---|---|
| Blender → Painter | 베이크 맵이 텍스처로만 들어감, 여러 재질이면 서로 덮어씀, 열린 프로젝트 새로고침 호출에 인자 누락 | Set별 Mesh map 배정, 새로고침 수정 | **Painter에서 실행 확인 안 함** (설치본 API 문서 대조) |
| Painter → Blender | Set 이름이 튜플 문자열로 깨짐, `Metal_*` 재질의 Roughness를 Metallic으로 분류, 재전송 시 복제 오브젝트, Height 이중 적용 | 파일 이름을 직접 정하는 프리셋, 기존 오브젝트 갱신 | Blender 쪽 확인. **Painter 내보내기 자체는 실행 확인 안 함** |
| Blender → Unreal | 머티리얼 인스턴스를 만드는 일반 경로 없음 | GLB + Unreal 내장 Interchange | UE 5.8 헤드리스 가져오기 2회 확인 |

## 검증

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --background --factory-startup --python-exit-code 1 --python Tools\painter_parity\verify_texture_bridge.py -- <작업 폴더>
```

2026-12-12 결과(Blender 5.3, UE 5.8, 재질 슬롯 2개 큐브): 검사 전부 통과. Unreal에는 머티리얼 인스턴스 2개,
메시 슬롯 2개 연결, BaseColor/Emissive sRGB, Normal은 `TC_NORMALMAP` + G채널 반전, ORM 1장으로 자동 패킹.
두 번째 가져오기 뒤에도 자산 수는 11개로 같았습니다.

Painter 단계는 이 검증에서 플러그인의 파일 이름 규칙으로 만든 가짜 맵이 대신합니다.

## 한계

- 화면으로 보는 눈 검수(Unreal 뷰포트)는 하지 않았습니다.
- 에디터를 연 상태의 드래그 앤 드롭, 텍스처 내용을 바꾼 뒤의 갱신은 확인하지 않았습니다.
- Height/Displacement는 glTF에 없어서 Unreal로 가지 않습니다(Painter 노멀에는 이미 반영돼 있습니다).
- UDIM 재질은 glTF로 보낼 수 없어 오류를 냅니다.
- Opacity가 있는 재질의 Unreal 블렌드 모드는 확인하지 않았습니다.
- Blender 재질에 직접 연결해 둔 일반 텍스처는 Painter로 보내지 않습니다(Open Painter 베이크 맵만).
- 이 기능 이전에 가져온 재질은 **Import PBR**을 한 번 다시 실행해야 Unreal 내보내기가 저장된 맵을 씁니다.

## 오픈소스 후보 비교

| 후보 | 라이선스 | 지원 버전(페이지 기재) | 머티리얼 인스턴스 | 판단 |
|---|---|---|---|---|
| [glTF-Blender-IO](https://github.com/KhronosGroup/glTF-Blender-IO) (Blender 내장) | Apache-2.0 | README: 5.0 안정판 | 해당 없음(내보내기) | **채택**, 추가 설치 없음 |
| [EpicGames/BlenderTools](https://github.com/EpicGames/BlenderTools) Send to Unreal | MIT | 기재 없음 | 기재 없음 | 보류 |
| [poly-hammer/BlenderTools](https://github.com/poly-hammer/BlenderTools) (커뮤니티 포크) | 페이지에 이름 없음 | 기재 없음 | 기재 없음 | 보류 |
| Unreal Interchange (엔진 내장, 오픈소스 아님) | Unreal Engine EULA | UE 5.8에서 직접 확인 | 생성됨(직접 확인) | **채택** |

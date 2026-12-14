# Blender → Unreal 바로 보내기

## 사용법

1. Unreal 프로젝트를 열고 `Project Settings > Python > Enable Remote Execution`을 한 번 켠다.
2. Blender 사이드바(N) `Seam & Painter > Unreal Export`.
3. 필요하면 `Add Collision Box`(직접 만든 박스는 박스 선택 → 오브젝트 Shift 클릭 → `Link Collision to Active`).
4. 오브젝트를 고르고 `Fixed` / `Physics + Gravity` / `Physics, No Gravity`를 정한다.
5. 전부 선택하고 `Export Selected to Unreal`.

## 머티리얼

`<Folder>/<blend 이름>/Materials`, `Textures`에 만들어지고 메시에 자동으로 붙는다.

- Base Color / Metallic / Roughness / Normal에 이미지가 바로 연결돼 있으면 그 이미지를 쓴다
  (Separate Color로 뽑은 채널 포함).
- 노드로 만든 값(프로시저럴, Mix, 레이어 그룹, Mapping 타일링)은 `Bake Size` 해상도로 베이크한다. UV가 필요하다.
- 연결이 없는 값은 상수로 들어간다. OpenGL 노멀 맵은 Unreal에서 초록 채널을 뒤집는다.
- Emission, Alpha, AO는 보내지 않는다.

## 확인 방법 (개발용)

```powershell
blender --background --factory-startup --python Tools/run_unreal_editor_headless.py -- <임시.uproject> -unattended -nosplash
blender --background --factory-startup --python Tools/verify_unreal_export.py -- <프로젝트 이름>
blender --background --factory-startup --python Tools/verify_unreal_play.py -- <프로젝트 이름>
```

World Partition 레벨에서는 시뮬레이션 때 카메라 주변만 로드되므로, 검증 스크립트는 빈 레벨을 새로 만들어 쓴다.

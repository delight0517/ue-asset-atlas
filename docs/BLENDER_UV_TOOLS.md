# Blender UV 도구

`Integrations/Blender/uv_seam_autobake.py`. 위치: 3D 뷰 > N > **Seam & Painter**, 그리고 UV 에디터의 **UV** 메뉴.

## 선택 면 → 새 텍스처

Edit 모드에서 면을 고르고 실행한다.

- 고른 면에만 새 머티리얼 `M_<오브젝트>_Part` 를 만들고, 그 면만 다시 펴서 0–1 전체를 쓴다. 나머지 면의 UV는 그대로다.
- 기존 Base Color(텍스처 또는 색)를 새 텍스처로 옮겨 굽는다. Roughness, Metallic, Normal은 연결된 노드가 있을 때만 굽는다.
- Emission, Alpha 등 다른 채널은 새 머티리얼로 옮기지 않는다.
- 크기와 여백은 패널의 Atlas Size / Island Margin / Bake Margin을 쓴다.
- 저장한 .blend면 옆의 `split_textures/`에 PNG로 저장하고, 저장 전이면 .blend 안에 담는다.

## 선택 오브젝트 함께 펴기

두 개 이상의 메시를 고르고 실행한다. 같은 방식(Smart UV / Angle Based / Conformal, 작업 직후 왼쪽 아래 패널에서 변경)으로 펴고 하나의 0–1 공간에 겹치지 않게 배치한다. 월드 크기 비례로 텍셀 밀도를 맞춘다.

- 이미지 텍스처가 있는 오브젝트는 기존 UV를 두고 `UV_Shared` 맵을 새로 만든다. 없으면 현재 UV 맵을 덮어쓴다.
- 텍스처까지 한 장으로 합치려면 기존 **Pack N -> 1 Atlas** 버튼을 쓴다(이 도구와 별개).

## UV 에디터 화면 회전 (미구현)

Blender 5.2.5 / 5.3의 UV/Image 에디터에는 보기 회전 속성이나 연산자가 없다. `image.rotate_orthogonal`은 이미지 픽셀을 돌리는 것이다. UV 좌표를 돌리는 대체안은 사용자 동의 없이 넣지 않는다.

## 확인

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --background --factory-startup --python-exit-code 1 --python Tools/blender_uv_tools_test.py
```

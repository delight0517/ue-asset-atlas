# .spp 여러 개 드롭 → 이름 매칭 텍스처 적용

`Integrations/Blender/atlas_spp_batch_match.py`. 설치: Blender 버전별 `scripts/startup/`에 복사 (환경설정 변경 없음, Blender 재시작 후 적용).

## 사용
1. 텍스처를 새로 뽑아야 하면 Substance Painter를 저장 후 **완전히 닫는다**.
2. 오브젝트가 있는 씬을 열고 `.spp` 여러 개를 3D 뷰포트(또는 아웃라이너)에 끌어다 놓는다. (File > Import에도 있음)
3. 결과는 팝업과 Text Editor의 `SPP 매칭 결과`에 남는다. Ctrl+Z로 되돌릴 수 있다(Painter를 기다린 뒤 적용된 것은 제외될 수 있음).

## 동작
- 매칭: `.spp` 안의 오브젝트 이름과 씬 오브젝트 이름(`sp_project_path` 연결 > 정확히 일치 > `.001` 제거 후 일치). `Cube` 같은 기본 이름으로는 뭉뚱그려 맞추지 않는다.
- 링크 복제(Alt+D), 인스턴스 컬렉션 안의 메시, `.001` 사본까지 적용. 메시는 새로 들여오지 않는다.
- 재질은 `<spp이름>__<TextureSet>`으로 만들어 슬롯에 넣는다(공유 `Material`은 건드리지 않음).
- 텍스처: `.spp`보다 새로운 Painter 내보내기가 있으면 재사용, 없으면 Painter로 새로 내보낸다. 배치가 직접 켠 Painter에서만 파일을 차례로 전환한다. 이미 켜져 있던 Painter의 프로젝트는 닫지 않는다.
- Texture Set이 여러 개인데 재질 슬롯 이름이 안 맞으면 적용하지 않고 목록에 올린다.
- 기존 `substance_painter_export`의 `.spp` 드롭은 이 기능이 대신한다(그 애드온의 재질 생성 코드는 그대로 사용).

## 검증
`blender --background --factory-startup --python Tools/painter_parity/verify_spp_batch_match.py`
실제 바탕화면 `.spp` 6개의 이름 읽기와 person 실제 내보내기를 사용한다. 나머지 텍스처와 Painter 응답은 대역이다.

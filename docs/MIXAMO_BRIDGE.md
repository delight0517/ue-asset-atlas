# Substance Painter → Mixamo

## 사용법

1. Painter를 다시 켜고 T포즈(또는 A포즈) 캐릭터 `.spp`를 연다.
2. `Mixamo` 패널의 **Mixamo로 보내기** (또는 File > Mixamo로 보내기 (Atlas))를 누른다.
3. 점검 결과를 확인한다. mixamo.com과 탐색기가 열리고 FBX 경로가 복사되어 있다.
4. Mixamo에서 직접 Adobe 로그인 → **UPLOAD CHARACTER** → 파일 선택창에 Ctrl+V → 열기 → 관절 위치 지정.
5. 리깅된 FBX를 내려받아(With Skin) Blender `N 패널 > Atlas > Mixamo 결과 가져오기`를 누른다.

결과 파일: `Documents\AtlasMixamo\<프로젝트명>\<프로젝트명>_mixamo.fbx` (BaseColor 내장).

## 설치

`Tools\install_dcc_bridges.ps1`의 `atlas_mixamo_bridge` 항목이 설치한다.

- Painter: `python\startup\atlas_mixamo_send.py`, `python\modules\atlas_mixamo_bridge.py`
- Blender: `scripts\addons\atlas_mixamo_bridge.py`. 직접 넣으려면 Preferences > Add-ons > Install from Disk에서
  위의 `python\modules\atlas_mixamo_bridge.py`를 고른다.

## 자동으로 하는 것

- 메시를 하나로 합치고, 발바닥을 원점에 두고, 정면을 Mixamo 방향으로 돌린다(발끝 방향 추정, 패널에서 수동 지정 가능).
- 키가 0.5~2.5 m를 벗어나면 1.75 m로 맞춘다.
- T/A 포즈, 떨어진 메시 조각, 면 수(10만 초과), BaseColor 없는 재질을 알려 준다.

## 제한

- Mixamo는 공개 업로드 API가 없어 로그인·업로드·다운로드는 수동이다(2026-12-14 웹 검색 기준.
  Adobe 도움말 페이지는 자동 접근이 막혀 직접 확인하지 못했다).
- BaseColor만 함께 보낸다. UDIM은 첫 타일만 들어간다.

## 검증

```
blender -b --factory-startup --python Tools/verify_mixamo_send.py -- <Painter가 내보낸 폴더> [설치된 python 폴더]
```

Painter를 띄우지 않고 Painter API만 대역으로 바꿔 내보내기 → Blender 변환 → 재가져오기를 확인한다.

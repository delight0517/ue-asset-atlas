# 팡팡 Blender 왕복

Atlas의 `Tools/pangpang_roundtrip.py`는 저장한 Blender 파일에서 GLB를 내보내고 팡팡 모델 매핑을 버전별로 교체합니다. 원본 blend는 수정하지 않습니다.

## 편집 규약

Blender 컬렉션 이름을 `PP__crate`처럼 지정하고 같은 이름의 루트 오브젝트를 둡니다. 루트 위치가 게임 모델의 바닥 원점입니다. 컬렉션 안에 메시와 자식 오브젝트를 넣습니다. 지원 슬롯은 crate, barrel, rock, edgeRock, palm, flag, lantern입니다. 재질은 glTF가 지원하는 Principled BSDF와 이미지 텍스처를 사용합니다. Blender에서 저장한 뒤 실행합니다.

## 실행

```powershell
python Tools/pangpang_roundtrip.py export --blender <blender.exe> --blend <source.blend> --stage <empty-stage>
python Tools/pangpang_roundtrip.py plan --stage <empty-stage> --game <pangpang-directory>
python Tools/pangpang_roundtrip.py apply --stage <empty-stage> --game <pangpang-directory> --token <plan-token>
```

계획은 파일 해시와 현재 매핑을 확인합니다. 적용하면 버전 파일을 추가하고 매핑 백업을 남깁니다. 복구는 `restore --game <directory> --backup-sha <original-manifest-hash> --expected-sha <current-manifest-hash>`로 실행합니다. 기존 GLB와 원본은 보존합니다. 게임의 모델 로딩 시점과 실제 화면 검증은 후속 단계입니다.

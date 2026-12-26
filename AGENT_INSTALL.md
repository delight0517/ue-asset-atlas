# AI 에이전트로 UE Asset Atlas 설치하기 / Install with Any AI Agent

Git이나 GitHub 로그인이 없어도 누구나 공개 HTTPS 주소로 바로 다운로드·설치할 수 있습니다.

## 1. 한 줄 명령어 (Windows PowerShell)

```powershell
irm https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main/install-ue-asset-atlas-agent.ps1 | iex
```

## 2. AI 에이전트에 그대로 복사해서 붙여넣기

```text
https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main/llms.txt 를 읽고,
UE Asset Atlas v1.0.0과 Atlas Painter Mode 1.0.0, 그리고 번들 스킬을 내 Windows PC에 SHA256 검증 후 설치해 줘.
```

## 3. 포함된 파일 (저장소 루트에 배포)

- `agent-manifest.json` — 에이전트용 버전·URL·SHA256 매니페스트
- `llms.txt` — 에이전트용 빠른 안내 문서
- `install-ue-asset-atlas-agent.ps1` — 무의존성 원클릭 PowerShell 설치 스크립트 (JSON 결과 출력)

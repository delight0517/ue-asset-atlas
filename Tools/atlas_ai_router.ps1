<#
.SYNOPSIS
UE Asset Atlas dedicated AI Auto Router (compatible with OpenRouter Auto Router, local Ollama, Gemini/Groq, and built-in zero-token manual fallback).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$RequestFile
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path $RequestFile)) {
    Write-Output (@{ ok = $false; router = 'error'; reply = '요청 파일을 찾을 수 없습니다.' } | ConvertTo-Json -Compress)
    exit 1
}

$req = Get-Content -Path $RequestFile -Raw -Encoding UTF8 | ConvertFrom-Json
$userMsg = ([string]$req.message).Trim()
$mode = if ($req.mode) { ([string]$req.mode).ToLower() } else { 'auto' }
$apiKey = if ($req.api_key) { ([string]$req.api_key).Trim() } else { '' }

if (-not $userMsg) {
    Write-Output (@{ ok = $false; router = 'error'; reply = '질문을 입력해 주세요.' } | ConvertTo-Json -Compress)
    exit 0
}

$ManualContext = @"
You are the built-in AI assistant for "UE Asset Atlas" (Unified Rust + Unreal Engine 5.8 + Blender & Substance 3D Painter Bridge).
Answer concisely and accurately in the user's language (Korean by default). Only cite real features below:

1. 플러그인 설치/활성화 (Step 01):
   - 체크박스로 원하는 Blender 애드온만 선택해 [✅ 선택 설치/활성화] 또는 [📦 전체 일괄 설치] 가능.
2. Blender ↔ Substance 3D Painter 브릿지:
   - 블렌더 → 섭페: N 패널 > Seam & Painter > Send to Painter (단축키 Ctrl+Alt+Shift+E).
   - 섭페 → 블렌더: Painter File > Export to Blender (Add Object) 또는 PNG/.spp를 블렌더 뷰포트에 드래그 앤 드롭 (단축키 Ctrl+Alt+Shift+I).
3. Seam 수정 & 자동 리베이킹:
   - Edit Mode에서 Seam 수정 후 Re-Unwrap & Auto-Bake 클릭 (단축키 Ctrl+Alt+Shift+U). 기존 텍스처가 새 UV에 맞춰 자동 리베이킹되며 Ctrl+Z로 취소 가능.
4. 포토샵 Ctrl+T 4변 케이지 변형:
   - Edit Mode에서 Ctrl+Alt+Shift+T 실행. 모서리/변을 클릭·드래그하거나 G(이동)/S(크기)/R(회전) + X/Y/숫자 입력, V/X/Y/Z로 평면 전환, Enter 확정.
5. UV Editor 편의 기능 (Auto UV Texture Preview v1.2+):
   - UV Editor 상단 헤더: Auto Tex(Color/Normal/Roughness/Metallic 자동 전환), '면 색상 강조'(UV에서 고른 면을 3D Edit Mode에서 시안 색으로 실시간 강조), '3D 선택'(UV 선택점을 3D 모델에 선택·포커스), '점 녹이기'(Dissolve), '점 삭제'(Delete).
6. Edit Mode 4키 구멍(Hole) 선택 (3ds Max Border 스타일):
   - Edit Mode에서 1(점), 2(선), 3(면) 외에 '4' 키를 누르면 열린 구멍 경계 엣지(Boundary Edge)를 모두 선택. 바로 F키로 구멍 메우기 가능.
7. 블렌더 커스텀 플러그인 Export & 다른 PC 적용 (SYNC 카드):
   - [🔍 내 블렌더 스캔] -> 원하는 애드온/익스텐션/환경설정 선택 -> [📤 선택 항목 Export (.zip)] -> 다른 PC 앱에서 [📥 .zip 번들 바로 적용]으로 파일 선택 시 설치 및 자동 활성화. [🤖 AI 호환성 분석] 지원.
8. 앱 업데이트 & 네트워크 절약:
   - 6시간 텀(Term) 캐시로 불필요한 네트워크 호출을 막고, [🔄 업데이트 확인]으로 수동 즉시 확인 가능.
   - 업데이트 전 드롭다운에서 '신규 플러그인 선택 ON' 또는 '신규 포함 전부 자동 ON' 선택 가능.
9. Unreal Ocean 실행:
   - 상단 [🌊 Unreal Ocean 실행 (경량)] 버튼으로 필요할 때만 UE 5.8 쇼룸(/BlackLionAssetArchive/Maps/L_BlackLion_AssetArchive)을 실행.
"@

function Get-OfflineReply([string]$q) {
    $ql = $q.ToLower()
    if ($ql -match '4키|4번|hole|구멍|border|맥스') {
        return "🕳️ **Edit Mode 4키 구멍(Hole) 선택 사용법**\n• Blender Edit Mode에서 `1`(점), `2`(선), `3`(면) 외에 **`4` 키**를 누르면 3ds Max의 Border처럼 메쉬의 열린 구멍 경계 엣지(`Boundary Edge`)가 모두 선택됩니다.\n• 선택된 상태에서 **`F` 키**를 누르면 바로 구멍을 메울 수 있고, `Select > Select Holes / Borders (4)` 메뉴에서도 실행할 수 있습니다."
    }
    if ($ql -match 'uv|언랩|unwrap|점 녹이기|면 색상|강조|3d 선택|텍스처') {
        return "🎨 **UV Editor 연동 기능 (상단 헤더)**\n• **Auto Tex**: 오브젝트를 고르면 Base Color / Normal / Roughness / Metallic 텍스처를 자동으로 띄웁니다.\n• **면 색상 강조**: 켜두면 UV Editor에서 고른 면이 실제 3D Edit Mode에서도 시안(Cyan) 색상으로 실시간 강조됩니다.\n• **3D 선택 / 점 녹이기 / 점 삭제**: UV에서 선택한 이상한 점을 실제 3D 모델에서 선택·포커스하거나 바로 Dissolve/Delete 할 수 있습니다."
    }
    if ($ql -match 'export|import|번들|다른 컴|다른 pc|옮기|스캔|백업') {
        return "📦 **블렌더 커스텀 플러그인 Export & 다른 PC 적용 방법**\n1. 튜토리얼 하단 **SYNC** 카드에서 **[🔍 내 블렌더 스캔]**을 누릅니다.\n2. 내보낼 애드온·익스텐션과 환경설정 포함 여부를 고른 뒤 **[📤 선택 항목 Export (.zip)]**을 누릅니다. (`Documents\\UEAssetAtlas\\BlenderBundles`에 저장)\n3. 다른 PC의 UE Asset Atlas 앱에서 **[📥 .zip 번들 바로 적용]**을 눌러 해당 `.zip`을 선택하면 설치와 활성화가 자동으로 완료됩니다."
    }
    if ($ql -match '업데이트|update|버전|신규|자동 on') {
        return "🔄 **앱 업데이트 & 신규 플러그인 활성화 옵션**\n• 상단 **[🔄 업데이트 확인]** 옆 드롭다운에서 **`업데이트 시: 신규 플러그인 선택 ON`** 또는 **`신규 포함 전부 자동 ON`**을 먼저 고를 수 있습니다.\n• 평소 앱 실행 시에는 **6시간 텀 캐시**를 사용해 네트워크 리소스를 낭비하지 않으며, 버튼을 직접 누를 때만 즉시 최신 릴리즈를 확인합니다."
    }
    if ($ql -match '단축키|케이지|ctrl\+t|섭페|페인터|seam|리베이크|autobake') {
        return "⌨️ **핵심 단축키 요약**\n• `Ctrl + Alt + Shift + E` : 블렌더 → Substance Painter로 보내기\n• `Ctrl + Alt + Shift + I` : Substance Painter → 블렌더 가져오기 (또는 PNG/.spp 드래그 드롭)\n• `Ctrl + Alt + Shift + U` : Seam 수정 후 자동 재언랩 & 텍스처 리베이킹\n• `Ctrl + Alt + Shift + T` : Edit Mode 포토샵 Ctrl+T 4변 케이지 변형 (`G/S/R`, `V/X/Y/Z`, `Enter`)\n• `4` 키 (Edit Mode) : 열린 구멍(Hole/Border) 경계 엣지 선택"
    }
    if ($ql -match '설치|플러그인|활성화|ucupaint') {
        return "🧩 **플러그인 설치 및 활성화**\n• **Step 01** 체크리스트에서 원하는 애드온만 체크해 **[✅ 선택 설치/활성화]**를 누르거나, **[📦 전체 일괄 설치]**로 한 번에 설치할 수 있습니다."
    }
    return "👋 **UE Asset Atlas 도우미입니다!** 아래 주제에 대해 편하게 물어보세요:`n• **플러그인 설치/내보내기**: `"블렌더 플러그인 다른 PC로 옮기는 법`"`n• **UV / 3D 편집**: `"UV에서 선택한 점 3D에서 지우는 법`", `"면 색상 강조`", `"4키 구멍 선택`"`n• **브릿지 / 단축키**: `"섭페 브릿지 단축키`", `"Ctrl+T 케이지`", `"Seam 리베이킹`"`n• **업데이트**: `"업데이트 시 신규 플러그인 선택 방법`"`n*(참고: OpenRouter API Key를 입력하거나 로컬 Ollama를 켜두면 AI Auto Router가 자유 질문도 실시간으로 답변합니다.)*"
}

function Invoke-OpenRouterAuto([string]$key, [string]$q) {
    $payload = @{
        model    = 'openrouter/auto'
        messages = @(
            @{ role = 'system'; content = $ManualContext },
            @{ role = 'user'; content = $q }
        )
        max_tokens = 650
    } | ConvertTo-Json -Depth 6 -Compress
    $headers = @{
        'Authorization' = "Bearer $key"
        'Content-Type'  = 'application/json; charset=utf-8'
        'HTTP-Referer'  = 'https://delight0517.github.io/ue-asset-atlas/'
        'X-Title'       = 'UE Asset Atlas'
    }
    $resp = Invoke-RestMethod -Uri 'https://openrouter.ai/api/v1/chat/completions' -Method Post -Headers $headers -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -TimeoutSec 25 -ErrorAction Stop
    $text = $resp.choices[0].message.content
    $usedModel = if ($resp.model) { "openrouter/auto ($($resp.model))" } else { 'openrouter/auto' }
    return @{ ok = $true; router = $usedModel; reply = $text.Trim() }
}

function Invoke-OllamaLocal([string]$q) {
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 -ErrorAction Stop
    $modelName = $tags.models | Select-Object -First 1 -ExpandProperty name
    if (-not $modelName) { throw 'No Ollama models installed' }
    $body = @{
        model  = $modelName
        prompt = "$ManualContext`n`nUser Question: $q`nAssistant:"
        stream = $false
    } | ConvertTo-Json -Compress
    $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/generate' -Method Post -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 30 -ErrorAction Stop
    return @{ ok = $true; router = "ollama:$modelName"; reply = $resp.response.Trim() }
}

$orKey = if ($apiKey) { $apiKey } elseif ($env:OPENROUTER_API_KEY) { $env:OPENROUTER_API_KEY } else { '' }

try {
    if ($mode -eq 'offline') {
        $res = @{ ok = $true; router = 'offline-guide'; reply = (Get-OfflineReply $userMsg) }
        Write-Output ($res | ConvertTo-Json -Compress)
        exit 0
    }

    if ($mode -eq 'openrouter') {
        if (-not $orKey) {
            Write-Output (@{ ok = $false; router = 'openrouter/auto'; reply = 'OpenRouter API Key를 입력하거나 OPENROUTER_API_KEY 환경변수를 설정해 주세요.' } | ConvertTo-Json -Compress)
            exit 0
        }
        $res = Invoke-OpenRouterAuto -key $orKey -q $userMsg
        Write-Output ($res | ConvertTo-Json -Compress)
        exit 0
    }

    if ($mode -eq 'ollama') {
        $res = Invoke-OllamaLocal -q $userMsg
        Write-Output ($res | ConvertTo-Json -Compress)
        exit 0
    }

    # Auto Router mode: OpenRouter Auto -> Local Ollama -> Built-in Offline Guide
    if ($orKey) {
        try {
            $res = Invoke-OpenRouterAuto -key $orKey -q $userMsg
            Write-Output ($res | ConvertTo-Json -Compress)
            exit 0
        } catch { }
    }
    try {
        $res = Invoke-OllamaLocal -q $userMsg
        Write-Output ($res | ConvertTo-Json -Compress)
        exit 0
    } catch { }

    $fallback = @{ ok = $true; router = 'auto-router:offline-guide'; reply = (Get-OfflineReply $userMsg) }
    Write-Output ($fallback | ConvertTo-Json -Compress)
} catch {
    $fallback = @{ ok = $true; router = 'auto-router:offline-guide'; reply = (Get-OfflineReply $userMsg) }
    Write-Output ($fallback | ConvertTo-Json -Compress)
}

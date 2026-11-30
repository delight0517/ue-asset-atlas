<#
.SYNOPSIS
Scans, exports, imports, and AI-analyzes custom Blender addons, extensions, presets, and config.
#>
[CmdletBinding()]
param(
    [ValidateSet('scan', 'export', 'import', 'ai_analyze')]
    [string]$Action = 'scan',
    [string]$Version = '',
    [string]$Items = '',
    [string]$IncludeConfig = 'true',
    [string]$OutPath = '',
    [string]$BundlePath = ''
)

$useConfig = ($IncludeConfig -ne 'false' -and $IncludeConfig -ne '0' -and $IncludeConfig -ne '$false')

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Get-BlenderVersions {
    $root = Join-Path $env:APPDATA 'Blender Foundation\Blender'
    if (-not (Test-Path $root)) { return @() }
    return @(Get-ChildItem -Path $root -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d+\.\d+' } |
        Sort-Object Name -Descending |
        Select-Object -ExpandProperty Name)
}

function Find-BlenderExe([string]$PreferredVer = '') {
    $candidates = @()
    if ($PreferredVer) {
        $candidates += "C:\Program Files\Blender Foundation\Blender $PreferredVer\blender.exe"
    }
    $candidates += @(
        'C:\Program Files\Blender Foundation\Blender 5.0\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.4\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.3\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.2\blender.exe'
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    $found = Get-ChildItem 'C:\Program Files\Blender Foundation\Blender *\blender.exe' -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if ($found) { return $found.FullName }
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Parse-AddonMeta([string]$Path, [string]$Id, [string]$Kind) {
    $displayName = $Id
    $verStr = ''
    $blenderMin = ''
    $desc = ''
    $category = ''

    if ($Kind -eq 'extension') {
        $toml = Join-Path $Path 'blender_manifest.toml'
        if (Test-Path $toml) {
            $raw = Get-Content -Path $toml -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
            if ($raw -match '(?m)^name\s*=\s*"([^"]+)"') { $displayName = $Matches[1] }
            if ($raw -match '(?m)^version\s*=\s*"([^"]+)"') { $verStr = $Matches[1] }
            if ($raw -match '(?m)^blender_version_min\s*=\s*"([^"]+)"') { $blenderMin = $Matches[1] }
            if ($raw -match '(?m)^tagline\s*=\s*"([^"]+)"') { $desc = $Matches[1] }
        }
    } else {
        $pyFile = if (Test-Path $Path -PathType Container) { Join-Path $Path '__init__.py' } else { $Path }
        if (Test-Path $pyFile) {
            $head = (Get-Content -Path $pyFile -TotalCount 80 -Encoding UTF8 -ErrorAction SilentlyContinue) -join "`n"
            if ($head -match '"name"\s*:\s*"([^"]+)"') { $displayName = $Matches[1] }
            elseif ($head -match "'name'\s*:\s*'([^']+)'") { $displayName = $Matches[1] }
            if ($head -match '"version"\s*:\s*\(([^)]+)\)') { $verStr = ($Matches[1] -replace '\s+', '' -replace ',', '.') }
            if ($head -match '"blender"\s*:\s*\(([^)]+)\)') { $blenderMin = ($Matches[1] -replace '\s+', '' -replace ',', '.') }
            if ($head -match '"description"\s*:\s*"([^"]+)"') { $desc = $Matches[1] }
            if ($head -match '"category"\s*:\s*"([^"]+)"') { $category = $Matches[1] }
        }
    }

    $sizeBytes = 0
    if (Test-Path $Path -PathType Container) {
        $sizeBytes = (Get-ChildItem -Path $Path -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -notmatch '\\__pycache__\\' } |
            Measure-Object -Property Length -Sum).Sum
    } elseif (Test-Path $Path) {
        $sizeBytes = (Get-Item $Path).Length
    }

    return [ordered]@{
        id          = $Id
        key         = "${Kind}:${Id}"
        name        = $displayName
        kind        = $Kind
        version     = $verStr
        blender_min = $blenderMin
        category    = $category
        description = $desc
        size_kb     = [math]::Round(($sizeBytes / 1024.0), 1)
    }
}

function Get-ProfileItems([string]$Ver) {
    $verDir = Join-Path $env:APPDATA "Blender Foundation\Blender\$Ver"
    $items = @()

    $addonsDir = Join-Path $verDir 'scripts\addons'
    if (Test-Path $addonsDir) {
        Get-ChildItem -Path $addonsDir -ErrorAction SilentlyContinue | ForEach-Object {
            $n = $_.Name
            if ($n -eq '__pycache__' -or $n -like '*.backup-*' -or $n -like '*.bak' -or $n -like '*.pre-*') { return }
            if ($_.PSIsContainer) {
                if (Test-Path (Join-Path $_.FullName '__init__.py')) {
                    $items += Parse-AddonMeta -Path $_.FullName -Id $n -Kind 'addon'
                }
            } elseif ($_.Extension -eq '.py') {
                $items += Parse-AddonMeta -Path $_.FullName -Id $_.BaseName -Kind 'addon'
            }
        }
    }

    $extDir = Join-Path $verDir 'extensions\user_default'
    if (Test-Path $extDir) {
        Get-ChildItem -Path $extDir -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            $n = $_.Name
            if ($n -eq '__pycache__' -or $n.StartsWith('.')) { return }
            $items += Parse-AddonMeta -Path $_.FullName -Id $n -Kind 'extension'
        }
    }

    $cfgDir = Join-Path $verDir 'config'
    $presetsDir = Join-Path $verDir 'scripts\presets'
    return [ordered]@{
        version     = $Ver
        items       = @($items | Sort-Object kind, name)
        has_userpref = (Test-Path (Join-Path $cfgDir 'userpref.blend'))
        has_startup  = (Test-Path (Join-Path $cfgDir 'startup.blend'))
        has_presets  = (Test-Path $presetsDir)
    }
}

function Invoke-OptionalAIAnalysis($ProfileData, [string]$Mode = 'summary') {
    $itemLines = ($ProfileData.items | ForEach-Object {
        "- [$($_.kind)] $($_.id) (name: $($_.name), ver: $($_.version), blender_min: $($_.blender_min)) $($_.description)"
    }) -join "`n"

    $prompt = @"
Analyze this Blender $($ProfileData.version) custom plugin bundle and reply concisely in Korean (max 5 bullet points):
1. Overall workflow summary (what this artist setup is optimized for)
2. Any version compatibility risks (e.g. Blender 4.x vs 5.0 API changes or missing dependencies)
3. Recommended import tips on a new PC.

Plugins:
$itemLines
"@

    $aiUsed = $false
    $aiModel = 'local-heuristic'
    $analysis = ''

    # Try local Ollama first (zero external token cost)
    try {
        $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 -ErrorAction Stop
        $modelName = $tags.models | Select-Object -First 1 -ExpandProperty name
        if ($modelName) {
            $body = @{ model = $modelName; prompt = $prompt; stream = $false } | ConvertTo-Json -Compress
            $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/generate' -Method Post -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 20 -ErrorAction Stop
            if ($resp.response) {
                $analysis = $resp.response.Trim()
                $aiUsed = $true
                $aiModel = "ollama:$modelName"
            }
        }
    } catch { }

    if (-not $analysis) {
        $addonsCount = @($ProfileData.items | Where-Object { $_.kind -eq 'addon' }).Count
        $extsCount = @($ProfileData.items | Where-Object { $_.kind -eq 'extension' }).Count
        $heavy = @($ProfileData.items | Where-Object { $_.size_kb -gt 500 } | ForEach-Object { "$($_.name) ($($_.size_kb) KB)" })
        $notes = @()
        $notes += "총 ${addonsCount}개 커스텀 애드온 + ${extsCount}개 익스텐션(Blender $($ProfileData.version))이 감지되었습니다."
        if ($heavy.Count -gt 0) {
            $notes += "대용량/복합 패키지: $($heavy -join ', ') — 의존 바이너리·캐시를 제외하고 깔끔히 번들링됩니다."
        }
        if ($ProfileData.items.id -contains 'ucupaint' -or $ProfileData.items.id -contains 'substance_painter_export') {
            $notes += "텍스처링/쉐이딩 브릿지(Ucupaint, Substance Painter Export)가 포함되어 룩뎁·UE 파이프라인 호환성이 높습니다."
        }
        if ($ProfileData.items.id -contains 'Tripo3d_Blender_Bridge' -or $ProfileData.items.id -contains 'meshy') {
            $notes += "AI 3D 생성 브릿지(Tripo3D/Meshy)가 포함되어 있어 새 PC 적용 후 각 플러그인의 로그인/API 토큰만 재확인하면 됩니다."
        }
        $notes += "대상 PC에 Blender가 설치되어 있으면 적용 시 백그라운드에서 자동으로 애드온·익스텐션이 활성화됩니다."
        $analysis = $notes -join "`n• "
        $analysis = "• $analysis"
    }

    return [ordered]@{
        ai_used  = $aiUsed
        model    = $aiModel
        analysis = $analysis
    }
}

# --- MAIN ---
$allVersions = @(Get-BlenderVersions)
$activeVer = if ($Version -and ($allVersions -contains $Version)) { $Version } elseif ($allVersions.Count -gt 0) { $allVersions[0] } else { '5.0' }

if ($Action -eq 'scan') {
    $prof = Get-ProfileItems -Ver $activeVer
    $result = [ordered]@{
        ok           = $true
        versions     = @($allVersions)
        version      = $prof.version
        items        = @($prof.items)
        has_userpref = $prof.has_userpref
        has_startup  = $prof.has_startup
        has_presets  = $prof.has_presets
        blender_exe  = (Find-BlenderExe $activeVer)
    }
    Write-Output ($result | ConvertTo-Json -Depth 6 -Compress)
    exit 0
}

if ($Action -eq 'ai_analyze') {
    $prof = Get-ProfileItems -Ver $activeVer
    if ($Items) {
        $wanted = $Items.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ }
        $prof.items = @($prof.items | Where-Object { $_.key -in $wanted -or $_.id -in $wanted })
    }
    $ai = Invoke-OptionalAIAnalysis -ProfileData $prof
    $result = [ordered]@{
        ok       = $true
        version  = $prof.version
        count    = $prof.items.Count
        ai_used  = $ai.ai_used
        model    = $ai.model
        analysis = $ai.analysis
    }
    Write-Output ($result | ConvertTo-Json -Depth 5 -Compress)
    exit 0
}

if ($Action -eq 'export') {
    $prof = Get-ProfileItems -Ver $activeVer
    $selectedItems = if ([string]::IsNullOrWhiteSpace($Items) -or $Items -eq 'all') {
        $prof.items
    } else {
        $wanted = $Items.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ }
        @($prof.items | Where-Object { $_.key -in $wanted -or $_.id -in $wanted })
    }

    if (-not $OutPath) {
        $docs = [Environment]::GetFolderPath('MyDocuments')
        if ([string]::IsNullOrWhiteSpace($docs)) { $docs = Join-Path $env:USERPROFILE 'Documents' }
        $bundleDir = Join-Path $docs 'UEAssetAtlas\BlenderBundles'
        New-Item -ItemType Directory -Force -Path $bundleDir | Out-Null
        $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
        $OutPath = Join-Path $bundleDir "UEAssetAtlas_Blender_${activeVer}_${stamp}.zip"
    } else {
        $parent = Split-Path -Parent $OutPath
        if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    }

    $stage = Join-Path $env:TEMP ("ue_atlas_bexp_" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $stage | Out-Null

    try {
        $verDir = Join-Path $env:APPDATA "Blender Foundation\Blender\$activeVer"
        $stageAddons = Join-Path $stage 'scripts\addons'
        $stageExts = Join-Path $stage 'extensions\user_default'

        foreach ($it in $selectedItems) {
            if ($it.kind -eq 'addon') {
                New-Item -ItemType Directory -Force -Path $stageAddons | Out-Null
                $srcDir = Join-Path $verDir "scripts\addons\$($it.id)"
                $srcPy = Join-Path $verDir "scripts\addons\$($it.id).py"
                if (Test-Path $srcDir -PathType Container) {
                    $dst = Join-Path $stageAddons $it.id
                    Copy-Item -Recurse -Force $srcDir $dst
                } elseif (Test-Path $srcPy) {
                    Copy-Item -Force $srcPy (Join-Path $stageAddons "$($it.id).py")
                }
            } elseif ($it.kind -eq 'extension') {
                New-Item -ItemType Directory -Force -Path $stageExts | Out-Null
                $srcExt = Join-Path $verDir "extensions\user_default\$($it.id)"
                if (Test-Path $srcExt -PathType Container) {
                    Copy-Item -Recurse -Force $srcExt (Join-Path $stageExts $it.id)
                }
            }
        }

        if ($useConfig) {
            $cfgSrc = Join-Path $verDir 'config'
            if (Test-Path $cfgSrc) {
                $cfgDst = Join-Path $stage 'config'
                New-Item -ItemType Directory -Force -Path $cfgDst | Out-Null
                foreach ($cf in 'userpref.blend', 'startup.blend', 'bookmarks.txt') {
                    $p = Join-Path $cfgSrc $cf
                    if (Test-Path $p) { Copy-Item -Force $p (Join-Path $cfgDst $cf) }
                }
            }
            $preSrc = Join-Path $verDir 'scripts\presets'
            if (Test-Path $preSrc) {
                $preDst = Join-Path $stage 'scripts\presets'
                New-Item -ItemType Directory -Force -Path $preDst | Out-Null
                Copy-Item -Recurse -Force "$preSrc\*" $preDst -ErrorAction SilentlyContinue
            }
        }

        # Clean __pycache__, .git, *.bak inside stage
        Get-ChildItem -Path $stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem -Path $stage -Recurse -Directory -Filter '.git' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Get-ChildItem -Path $stage -Recurse -File -Include '*.bak', '*.backup-*', '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

        $ai = Invoke-OptionalAIAnalysis -ProfileData ([ordered]@{ version = $activeVer; items = $selectedItems })
        $manifest = [ordered]@{
            format         = 'ue-asset-atlas-blender-bundle-v1'
            exported_at    = (Get-Date).ToString('o')
            source_pc      = $env:COMPUTERNAME
            source_version = $activeVer
            include_config = $useConfig
            items          = $selectedItems
            ai_summary     = $ai.analysis
            ai_model       = $ai.model
        }
        $manifestJson = $manifest | ConvertTo-Json -Depth 6
        [System.IO.File]::WriteAllText((Join-Path $stage 'manifest.json'), $manifestJson, [System.Text.Encoding]::UTF8)

        if (Test-Path $OutPath) { Remove-Item -Force $OutPath }
        [System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $OutPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
        $sizeKb = [math]::Round(((Get-Item $OutPath).Length / 1024.0), 1)

        $res = [ordered]@{
            ok        = $true
            out_path  = $OutPath
            file_name = (Split-Path -Leaf $OutPath)
            count     = $selectedItems.Count
            size_kb   = $sizeKb
            ai_used   = $ai.ai_used
            ai_model  = $ai.model
            analysis  = $ai.analysis
        }
        Write-Output ($res | ConvertTo-Json -Depth 5 -Compress)
    } finally {
        Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
    }
    exit 0
}

if ($Action -eq 'import') {
    if (-not $BundlePath -or -not (Test-Path $BundlePath)) {
        Write-Output (@{ ok = $false; message = "번들 파일을 찾을 수 없습니다: $BundlePath" } | ConvertTo-Json -Compress)
        exit 1
    }

    $stage = Join-Path $env:TEMP ("ue_atlas_bimp_" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $stage | Out-Null

    try {
        [System.IO.Compression.ZipFile]::ExtractToDirectory($BundlePath, $stage)
        $manifestPath = Join-Path $stage 'manifest.json'
        $manifest = $null
        if (Test-Path $manifestPath) {
            $manifest = Get-Content -Path $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
        }

        $targetVer = if ($Version -and $Version -ne 'auto') { $Version }
                     elseif ($allVersions.Count -gt 0) { $allVersions[0] }
                     elseif ($manifest -and $manifest.source_version) { [string]$manifest.source_version }
                     else { '5.0' }

        $targetDir = Join-Path $env:APPDATA "Blender Foundation\Blender\$targetVer"
        $targetAddons = Join-Path $targetDir 'scripts\addons'
        $targetExts = Join-Path $targetDir 'extensions\user_default'
        New-Item -ItemType Directory -Force -Path $targetAddons | Out-Null
        New-Item -ItemType Directory -Force -Path $targetExts | Out-Null

        $enableModules = @()
        $appliedItems = @()

        $srcAddons = Join-Path $stage 'scripts\addons'
        if (Test-Path $srcAddons) {
            Get-ChildItem -Path $srcAddons -ErrorAction SilentlyContinue | ForEach-Object {
                if ($_.PSIsContainer) {
                    $dst = Join-Path $targetAddons $_.Name
                    New-Item -ItemType Directory -Force -Path $dst | Out-Null
                    Copy-Item -Recurse -Force "$($_.FullName)\*" $dst
                    $enableModules += $_.Name
                    $appliedItems += $_.Name
                } elseif ($_.Extension -eq '.py') {
                    Copy-Item -Force $_.FullName (Join-Path $targetAddons $_.Name)
                    $enableModules += $_.BaseName
                    $appliedItems += $_.BaseName
                }
            }
        }

        $srcExts = Join-Path $stage 'extensions\user_default'
        if (Test-Path $srcExts) {
            Get-ChildItem -Path $srcExts -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                $dst = Join-Path $targetExts $_.Name
                New-Item -ItemType Directory -Force -Path $dst | Out-Null
                Copy-Item -Recurse -Force "$($_.FullName)\*" $dst
                $enableModules += "bl_ext.user_default.$($_.Name)"
                $appliedItems += $_.Name
            }
        }

        if ($useConfig) {
            $srcCfg = Join-Path $stage 'config'
            if (Test-Path $srcCfg) {
                $dstCfg = Join-Path $targetDir 'config'
                New-Item -ItemType Directory -Force -Path $dstCfg | Out-Null
                Copy-Item -Recurse -Force "$srcCfg\*" $dstCfg -ErrorAction SilentlyContinue
            }
            $srcPre = Join-Path $stage 'scripts\presets'
            if (Test-Path $srcPre) {
                $dstPre = Join-Path $targetDir 'scripts\presets'
                New-Item -ItemType Directory -Force -Path $dstPre | Out-Null
                Copy-Item -Recurse -Force "$srcPre\*" $dstPre -ErrorAction SilentlyContinue
            }
        }

        $enabledCount = 0
        $blenderExe = Find-BlenderExe $targetVer
        if ($blenderExe -and $enableModules.Count -gt 0) {
            $pyList = ($enableModules | Select-Object -Unique | ForEach-Object { "'$_'" }) -join ','
            $pyExpr = "import bpy, addon_utils`nok=0`nfor m in [$pyList]:`n    try:`n        addon_utils.enable(m, default_set=True, persistent=True)`n        ok+=1`n    except Exception as e:`n        print('WARN_ENABLE', m, e)`nbpy.ops.wm.save_userpref()`nprint('APPLIED_OK', ok)"
            $prevPref = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                & $blenderExe -b --python-expr $pyExpr *> $null
                if ($LASTEXITCODE -eq 0) {
                    $enabledCount = $enableModules.Count
                }
            } catch {
            } finally {
                $ErrorActionPreference = $prevPref
            }
        }

        $res = [ordered]@{
            ok             = $true
            target_version = $targetVer
            applied_count  = $appliedItems.Count
            applied        = $appliedItems
            blender_exe    = $blenderExe
            auto_enabled   = [bool]($blenderExe -and $enabledCount -gt 0)
            ai_summary     = if ($manifest -and $manifest.ai_summary) { $manifest.ai_summary } else { "" }
        }
        Write-Output ($res | ConvertTo-Json -Depth 5 -Compress)
    } finally {
        Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
    }
    exit 0
}

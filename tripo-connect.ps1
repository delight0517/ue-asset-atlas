<#
.SYNOPSIS
Secure local credential helper for connecting Tripo 3D API to UE Asset Atlas & AI agents.
Never prints, logs, or commits the API key. Stores secrets via Windows DPAPI or optional User env var.

.EXAMPLE
.\tripo-connect.ps1 -Action status
.\tripo-connect.ps1 -Action set
.\tripo-connect.ps1 -Action set -SaveToUserEnv
.\tripo-connect.ps1 -Action test
.\tripo-connect.ps1 -Action clear
#>
[CmdletBinding()]
param(
    [ValidateSet('status', 'route', 'set', 'test', 'clear')]
    [string]$Action = 'status',
    [switch]$SaveToUserEnv,
    [string]$SecretsDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\secrets'),
    [string]$ApiBase = 'https://api.tripo3d.ai/v2/openapi',
    [string]$TripoWebUrl = 'https://studio.tripo3d.ai/',
    [string]$InboxDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\Assets\TripoInbox')
)

$ErrorActionPreference = 'Stop'
$DpapiFile = Join-Path $SecretsDir 'tripo-api-key.dpapi'

function Find-ThreeFBrowser {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA '3F.Browser\3F.Browser.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\3F.Browser\3F.Browser.exe'),
        (Join-Path $env:ProgramFiles '3F.Browser\3F.Browser.exe')
    )
    return ($candidates | Where-Object { Test-Path $_ } | Select-Object -First 1)
}

function Get-TripoKeyInfo {
    $envProc = [System.Environment]::GetEnvironmentVariable('TRIPO_API_KEY', 'Process')
    if (-not [string]::IsNullOrWhiteSpace($envProc)) {
        return [ordered]@{ configured = $true; source = 'env:Process'; key = $envProc.Trim() }
    }
    $envUser = [System.Environment]::GetEnvironmentVariable('TRIPO_API_KEY', 'User')
    if (-not [string]::IsNullOrWhiteSpace($envUser)) {
        return [ordered]@{ configured = $true; source = 'env:User'; key = $envUser.Trim() }
    }
    $envMach = [System.Environment]::GetEnvironmentVariable('TRIPO_API_KEY', 'Machine')
    if (-not [string]::IsNullOrWhiteSpace($envMach)) {
        return [ordered]@{ configured = $true; source = 'env:Machine'; key = $envMach.Trim() }
    }
    if (Test-Path $DpapiFile) {
        try {
            $enc = (Get-Content -Path $DpapiFile -Raw -Encoding UTF8).Trim()
            if (-not [string]::IsNullOrWhiteSpace($enc)) {
                $sec = ConvertTo-SecureString -String $enc
                $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
                try {
                    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
                } finally {
                    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
                }
                if (-not [string]::IsNullOrWhiteSpace($plain)) {
                    return [ordered]@{ configured = $true; source = 'dpapi:local'; key = $plain.Trim() }
                }
            }
        } catch {
            return [ordered]@{ configured = $false; source = 'dpapi:error'; key = $null; error = $_.Exception.Message }
        }
    }
    return [ordered]@{ configured = $false; source = 'none'; key = $null }
}

switch ($Action) {
    'status' {
        $info = Get-TripoKeyInfo
        $threeFPath = Find-ThreeFBrowser
        $recommendedMode = if ($info.configured) { 'api' } else { 'browser' }
        [ordered]@{
            ok = $true
            action = 'status'
            configured = $info.configured
            recommendedMode = $recommendedMode
            source = $info.source
            apiKeyRequired = $false
            blenderRequired = $false
            browserFallback = [ordered]@{
                preferredBrowser = if ($threeFPath) { '3F.Browser' } else { 'agent-or-system-browser' }
                threeFBrowserInstalled = ($null -ne $threeFPath)
                threeFBrowserPath = $threeFPath
                tripoWebUrl = $TripoWebUrl
                inboxDir = $InboxDir
            }
            dpapiFile = $DpapiFile
            envVar = 'TRIPO_API_KEY'
            apiBase = $ApiBase
            antigravityPluginId = 'antigravity-plugins-partners/plugin/tripo-3d'
            hint = if ($info.configured) {
                'Tripo API credential is ready (mode=api). Never print TRIPO_API_KEY in chat or logs.'
            } else {
                'No API token found — use mode=browser via 3F Browser / Tripo Web (no Blender connection required). Optionally add API key later via Antigravity Tripo 3D plugin or .\tripo-connect.ps1 -Action set.'
            }
        } | ConvertTo-Json -Depth 5
    }

    'route' {
        $info = Get-TripoKeyInfo
        $threeFPath = Find-ThreeFBrowser
        New-Item -ItemType Directory -Force -Path $InboxDir | Out-Null
        if ($info.configured) {
            [ordered]@{
                ok = $true
                action = 'route'
                mode = 'api'
                source = $info.source
                blenderRequired = $false
                apiBase = $ApiBase
                inboxDir = $InboxDir
                steps = @(
                    'Use TRIPO_API_KEY (or Antigravity Tripo 3D plugin) to generate/process 3D model.',
                    "Save downloaded GLB/FBX outputs to $InboxDir.",
                    'Register outputs in UE Asset Atlas.'
                )
            } | ConvertTo-Json -Depth 5
        } else {
            [ordered]@{
                ok = $true
                action = 'route'
                mode = 'browser'
                source = 'none'
                apiKeyRequired = $false
                blenderRequired = $false
                preferredBrowser = if ($threeFPath) { '3F.Browser' } else { 'agent-or-system-browser' }
                threeFBrowserInstalled = ($null -ne $threeFPath)
                threeFBrowserPath = $threeFPath
                tripoWebUrl = $TripoWebUrl
                inboxDir = $InboxDir
                steps = @(
                    'Skip API key check and do NOT require Blender connection.',
                    "Open $TripoWebUrl using $(if ($threeFPath) { '3F Browser' } else { 'the built-in browser agent / default browser' }).",
                    'Reuse the user logged-in Tripo web session to generate and download GLB/FBX.',
                    "Place downloaded files in $InboxDir and import/register in UE Asset Atlas."
                )
            } | ConvertTo-Json -Depth 5
        }
    }

    'set' {
        Write-Host 'Enter your Tripo API key (input is hidden, never sent to chat or git):' -ForegroundColor Cyan
        $secure = Read-Host -Prompt 'TRIPO_API_KEY' -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try {
            $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
        if ([string]::IsNullOrWhiteSpace($plain)) {
            throw 'Tripo API key cannot be empty.'
        }
        $plain = $plain.Trim()

        New-Item -ItemType Directory -Force -Path $SecretsDir | Out-Null
        $encrypted = ConvertFrom-SecureString -SecureString $secure
        Set-Content -Path $DpapiFile -Value $encrypted -Encoding UTF8 -NoNewline

        $savedTargets = @('dpapi:local')
        if ($SaveToUserEnv) {
            [System.Environment]::SetEnvironmentVariable('TRIPO_API_KEY', $plain, 'User')
            $savedTargets += 'env:User'
        }
        $plain = $null

        [ordered]@{
            ok = $true
            action = 'set'
            configured = $true
            savedTo = $savedTargets
            dpapiFile = $DpapiFile
            note = 'Key saved securely without echoing.'
        } | ConvertTo-Json -Depth 4
    }

    'test' {
        $info = Get-TripoKeyInfo
        if (-not $info.configured -or [string]::IsNullOrWhiteSpace($info.key)) {
            [ordered]@{
                ok = $false
                action = 'test'
                configured = $false
                error = 'No Tripo API key found. Run .\tripo-connect.ps1 -Action set first.'
            } | ConvertTo-Json -Depth 4
            exit 1
        }
        $uri = "$($ApiBase.TrimEnd('/'))/user/balance"
        try {
            $headers = @{ Authorization = "Bearer $($info.key)" }
            $resp = Invoke-RestMethod -Method Get -Uri $uri -Headers $headers -TimeoutSec 20
            $balance = $null
            if ($null -ne $resp.data -and $null -ne $resp.data.balance) {
                $balance = $resp.data.balance
            }
            [ordered]@{
                ok = $true
                action = 'test'
                configured = $true
                source = $info.source
                endpoint = $uri
                balance = $balance
            } | ConvertTo-Json -Depth 4
        } catch {
            [ordered]@{
                ok = $false
                action = 'test'
                configured = $true
                source = $info.source
                endpoint = $uri
                error = $_.Exception.Message
            } | ConvertTo-Json -Depth 4
            exit 1
        }
    }

    'clear' {
        $removed = @()
        if (Test-Path $DpapiFile) {
            Remove-Item -Force -Path $DpapiFile
            $removed += 'dpapi:local'
        }
        if ($SaveToUserEnv -or $null -ne [System.Environment]::GetEnvironmentVariable('TRIPO_API_KEY', 'User')) {
            [System.Environment]::SetEnvironmentVariable('TRIPO_API_KEY', $null, 'User')
            $removed += 'env:User'
        }
        [ordered]@{
            ok = $true
            action = 'clear'
            configured = $false
            removed = $removed
        } | ConvertTo-Json -Depth 4
    }
}

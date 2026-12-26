<#
.SYNOPSIS
Sync Key Harbor keyboard & mouse settings (%LOCALAPPDATA%\KeyHarbor) using the user's GitHub account (private Gist).
When a user installs Atlas and signs in to GitHub (`gh`), running `pull` restores their keyboard settings immediately.

.EXAMPLE
.\key-harbor-sync.ps1 -Action push
.\key-harbor-sync.ps1 -Action pull
.\key-harbor-sync.ps1 -Action status
#>
[CmdletBinding()]
param(
    [ValidateSet('push', 'pull', 'status')]
    [string]$Action = 'status',
    [string]$KeyHarborDir = (Join-Path $env:LOCALAPPDATA 'KeyHarbor'),
    [string]$ProfileFileName = 'atlas-keyharbor-profile.json',
    [string]$GistDescription = 'UE Asset Atlas — Key Harbor Keyboard Settings Sync (private)'
)

$ErrorActionPreference = 'Stop'

function Require-GhAuth {
    if (-not (Get-Command 'gh' -ErrorAction SilentlyContinue)) {
        throw 'GitHub CLI (gh) is not installed or not in PATH.'
    }
    $null = gh auth status 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw 'Not logged in to GitHub. Sign in via Antigravity Plugins > GitHub > Accounts (or gh auth login) first.'
    }
}

function Find-SyncGistId {
    $raw = gh api "gists?per_page=100"
    if (-not $raw) { return $null }
    $json = $raw | ConvertFrom-Json
    foreach ($g in $json) {
        $hasFile = $false
        if ($g.files -and $g.files.PSObject.Properties[$ProfileFileName]) {
            $hasFile = $true
        }
        if ($hasFile -or $g.description -eq $GistDescription) {
            return $g.id
        }
    }
    return $null
}

if ($Action -eq 'status') {
    $localExists = Test-Path $KeyHarborDir
    $localFiles = @()
    if ($localExists) {
        $localFiles = @(Get-ChildItem -Path $KeyHarborDir -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -notmatch '\\backups\\' } |
            ForEach-Object { $_.FullName.Substring($KeyHarborDir.Length).TrimStart('\', '/') })
    }
    $gistId = $null
    $ghAuthed = $false
    if (Get-Command 'gh' -ErrorAction SilentlyContinue) {
        $null = gh auth status 2>&1
        if ($LASTEXITCODE -eq 0) {
            $ghAuthed = $true
            $gistId = Find-SyncGistId
        }
    }
    [ordered]@{
        ok = $true
        action = 'status'
        keyHarborDir = $KeyHarborDir
        localExists = $localExists
        localFileCount = $localFiles.Count
        localFiles = $localFiles
        githubLoggedIn = $ghAuthed
        cloudGistId = $gistId
    } | ConvertTo-Json -Depth 4
    exit 0
}

Require-GhAuth

if ($Action -eq 'push') {
    if (-not (Test-Path $KeyHarborDir)) {
        throw "Key Harbor settings directory not found: $KeyHarborDir"
    }
    $files = Get-ChildItem -Path $KeyHarborDir -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\backups\\' -and $_.Length -le 1048576 }

    if (-not $files -or $files.Count -eq 0) {
        throw "No Key Harbor settings files found in: $KeyHarborDir"
    }

    $entries = @()
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($KeyHarborDir.Length).TrimStart('\', '/')
        $bytes = [System.IO.File]::ReadAllBytes($f.FullName)
        $entries += [ordered]@{
            path = $rel.Replace('\', '/')
            size = $bytes.Length
            base64 = [System.Convert]::ToBase64String($bytes)
            lastWriteUtc = $f.LastWriteTimeUtc.ToString('o')
        }
    }

    $bundle = [ordered]@{
        schema = 'atlas.keyharbor.profile/v1'
        exportedAtUtc = (Get-Date).ToUniversalTime().ToString('o')
        machineName = $env:COMPUTERNAME
        fileCount = $entries.Count
        files = $entries
    }

    $tmpFile = Join-Path $env:TEMP $ProfileFileName
    $bundle | ConvertTo-Json -Depth 6 | Set-Content -Path $tmpFile -Encoding UTF8

    try {
        $gistId = Find-SyncGistId
        if ($gistId) {
            gh gist edit $gistId --add $tmpFile | Out-Host
            $mode = 'updated'
        } else {
            $out = gh gist create $tmpFile --desc $GistDescription
            $gistId = ($out -split '/')[-1].Trim()
            $mode = 'created'
        }
        [ordered]@{
            ok = $true
            action = 'push'
            mode = $mode
            gistId = $gistId
            fileCount = $entries.Count
        } | ConvertTo-Json -Depth 4
    } finally {
        Remove-Item -Force $tmpFile -ErrorAction SilentlyContinue
    }
    exit 0
}

if ($Action -eq 'pull') {
    $gistId = Find-SyncGistId
    if (-not $gistId) {
        [ordered]@{
            ok = $false
            action = 'pull'
            reason = 'no_cloud_profile_found'
            message = "No '$ProfileFileName' private Gist found on the signed-in GitHub account. Run -Action push from your main PC first."
        } | ConvertTo-Json -Depth 4
        exit 0
    }

    $raw = gh gist view $gistId --filename $ProfileFileName
    $bundle = $raw | ConvertFrom-Json
    if ($bundle.schema -ne 'atlas.keyharbor.profile/v1') {
        throw "Unsupported Key Harbor profile schema: $($bundle.schema)"
    }

    New-Item -ItemType Directory -Force -Path $KeyHarborDir | Out-Null

    # Backup existing local settings before overwriting
    $existing = Get-ChildItem -Path $KeyHarborDir -File -ErrorAction SilentlyContinue
    $backupDir = $null
    if ($existing -and $existing.Count -gt 0) {
        $stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
        $backupDir = Join-Path $KeyHarborDir "backups\$stamp"
        New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
        foreach ($item in $existing) {
            Copy-Item -Force $item.FullName (Join-Path $backupDir $item.Name)
        }
    }

    $restored = @()
    foreach ($entry in $bundle.files) {
        $relWin = $entry.path.Replace('/', '\')
        if ($relWin -match '(^\.\.)|(\\\.\.)|(:)') {
            throw "Refusing unsafe relative path in profile: $($entry.path)"
        }
        $dstPath = Join-Path $KeyHarborDir $relWin
        $dstParent = Split-Path -Parent $dstPath
        if ($dstParent) { New-Item -ItemType Directory -Force -Path $dstParent | Out-Null }
        $bytes = [System.Convert]::FromBase64String($entry.base64)
        [System.IO.File]::WriteAllBytes($dstPath, $bytes)
        $restored += $entry.path
    }

    [ordered]@{
        ok = $true
        action = 'pull'
        gistId = $gistId
        sourceMachine = $bundle.machineName
        exportedAtUtc = $bundle.exportedAtUtc
        keyHarborDir = $KeyHarborDir
        backupDir = $backupDir
        restoredCount = $restored.Count
        restoredFiles = $restored
    } | ConvertTo-Json -Depth 4
    exit 0
}

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Preflight', 'Publish', 'Status')]
    [string]$Action,
    [string]$ExpectedTag = ''
)

$ErrorActionPreference = 'Stop'
$Repo = 'delight0517/ue-asset-atlas'
$ExpectedRemote = 'https://github.com/delight0517/ue-asset-atlas.git'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

function Write-Result([hashtable]$Value) {
    $Value | ConvertTo-Json -Compress -Depth 6
}
function Invoke-Gh([string[]]$Arguments) {
    $output = & gh @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw (($output | Out-String).Trim()) }
    return (($output | Out-String).Trim())
}
function Invoke-Git([string[]]$Arguments) {
    $output = & git -C $Root @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw (($output | Out-String).Trim()) }
    return (($output | Out-String).Trim())
}
function Confirm-GitHubRefAbsent([string]$Tag) {
    $output = & gh api "repos/$Repo/git/ref/tags/$Tag" 2>&1
    $code = $LASTEXITCODE
    if ($code -eq 0) { return $false }
    $detail = ($output | Out-String).Trim()
    if ($detail -match 'Not Found|HTTP 404') { return $true }
    throw "GitHub tag 상태를 확인할 수 없습니다: $detail"
}
function Get-Preflight {
    $gitRoot = Invoke-Git @('rev-parse', '--show-toplevel')
    if ([IO.Path]::GetFullPath($gitRoot) -ne [IO.Path]::GetFullPath($Root)) {
        return @{ ok=$false; ready=$false; message='현재 Atlas 저장소 루트를 확인할 수 없습니다.' }
    }
    $branch = Invoke-Git @('branch', '--show-current')
    $remote = Invoke-Git @('remote', 'get-url', 'origin')
    if ($remote -ne $ExpectedRemote -and $remote -ne 'git@github.com:delight0517/ue-asset-atlas.git') {
        return @{ ok=$false; ready=$false; message='origin이 delight0517/ue-asset-atlas 저장소가 아닙니다.' }
    }
    $dirty = Invoke-Git @('status', '--porcelain')
    if ($branch -ne 'main') {
        return @{ ok=$true; ready=$false; branch=$branch; message='main 브랜치에서만 릴리스를 시작할 수 있습니다.' }
    }
    if (-not [string]::IsNullOrWhiteSpace($dirty)) {
        return @{ ok=$true; ready=$false; branch=$branch; message='커밋되지 않은 변경이 있습니다. 검토 후 main에 커밋하고 다시 확인하세요.' }
    }
    $login = Invoke-Gh @('api', 'user', '--jq', '.login')
    if ($login -ne 'delight0517') {
        return @{ ok=$true; ready=$false; account=$login; message='GitHub CLI 로그인 계정이 delight0517이 아닙니다.' }
    }
    $head = Invoke-Git @('rev-parse', 'HEAD')
    $remoteHead = Invoke-Gh @('api', "repos/$Repo/commits/main", '--jq', '.sha')
    if ($head -ne $remoteHead) {
        return @{ ok=$true; ready=$false; account=$login; branch=$branch; source_commit=$head; message='로컬 main과 GitHub main이 다릅니다. 먼저 코드를 검토해 push한 뒤 다시 확인하세요.' }
    }
    $releaseJson = Invoke-Gh @('release', 'list', '--repo', $Repo, '--limit', '100', '--json', 'tagName')
    $releases = @()
    if ($releaseJson) { $releases = @($releaseJson | ConvertFrom-Json) }
    $versions = @($releases | ForEach-Object {
        if ($_.tagName -match '^v(\d+)\.(\d+)\.(\d+)$') { "$($Matches[1]).$($Matches[2]).$($Matches[3])" }
    } | Where-Object { $_ })
    $manifest = Get-Content (Join-Path $Root 'RustApp/Cargo.toml') -Raw
    if ($manifest -notmatch '(?m)^version\s*=\s*"(?<version>\d+\.\d+\.\d+)"') {
        return @{ ok=$false; ready=$false; message='Atlas 앱 버전 정보를 읽지 못했습니다.' }
    }
    $versions += $Matches.version
    $latest = $versions | ForEach-Object { [version]$_ } | Sort-Object -Descending | Select-Object -First 1
    if (-not $latest) { $latest = [version]'1.0.0' }
    $next = [version]::new($latest.Major, $latest.Minor, $latest.Build + 1)
    $tag = 'v' + $next.ToString()
    if (-not (Confirm-GitHubRefAbsent $tag)) {
        return @{ ok=$true; ready=$false; account=$login; branch=$branch; source_commit=$head; version=$tag; message='다음 버전 태그가 이미 있습니다. 버전을 확인한 뒤 관리자에게 문의하세요.' }
    }
    return @{ ok=$true; ready=$true; account=$login; repository=$Repo; branch=$branch; source_commit=$head; version=$tag; message='공개 준비가 완료됐습니다. 버튼을 누르면 GitHub Actions가 이 main 커밋을 빌드합니다.' }
}

try {
    if ($Action -eq 'Status') {
        $releases = Invoke-Gh @('release', 'list', '--repo', $Repo, '--limit', '1', '--json', 'tagName,publishedAt,url')
        $runs = Invoke-Gh @('run', 'list', '--repo', $Repo, '--workflow', 'release-installer.yml', '--branch', 'main', '--limit', '1', '--json', 'status,conclusion,url,displayTitle,headSha,event')
        Write-Result @{ ok=$true; releases=@($releases | ConvertFrom-Json); runs=@($runs | ConvertFrom-Json) }
        exit 0
    }

    $preflight = Get-Preflight
    if ($Action -eq 'Preflight' -or -not $preflight.ready) {
        Write-Result $preflight
        exit 0
    }

    if ($ExpectedTag -and $ExpectedTag -ne $preflight.version) {
        Write-Result @{ ok=$false; ready=$false; version=$preflight.version; message='공개할 다음 버전이 바뀌었습니다. 새 버전을 확인하고 다시 눌러 주세요.' }
        exit 0
    }

    $runs = Invoke-Gh @('run', 'list', '--repo', $Repo, '--workflow', 'release-installer.yml', '--branch', 'main', '--limit', '20', '--json', 'status,event,headSha,url')
    $pending = @($runs | ConvertFrom-Json | Where-Object {
        $_.event -eq 'workflow_dispatch' -and $_.headSha -eq $preflight.source_commit -and $_.status -in @('queued', 'in_progress')
    })
    if ($pending.Count -gt 0) {
        Write-Result @{ ok=$true; queued=$true; version=$preflight.version; run_url=$pending[0].url; message='같은 커밋의 릴리스 작업이 이미 진행 중입니다.' }
        exit 0
    }

    $null = Invoke-Gh @('workflow', 'run', 'release-installer.yml', '--repo', $Repo, '--ref', 'main', '--field', "tag=$($preflight.version)")
    Write-Result @{ ok=$true; queued=$true; version=$preflight.version; actions_url="https://github.com/$Repo/actions/workflows/release-installer.yml"; message="GitHub Actions에 $($preflight.version) 공개 작업을 요청했습니다. 완료 후 상태를 확인하세요." }
    exit 0
} catch {
    Write-Result @{ ok=$false; ready=$false; message=('릴리스 확인 실패: ' + $_.Exception.Message) }
    exit 0
}


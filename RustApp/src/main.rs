#![windows_subsystem = "windows"]

use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoop};
use tao::window::WindowBuilder;
use wry::WebViewBuilder;

const CREATE_NO_WINDOW: u32 = 0x08000000;
const PORT: u16 = 4178;
const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
const GITHUB_LATEST_API: &str = "https://api.github.com/repos/delight0517/ue-asset-atlas/releases/latest";

struct AppState {
    repo_root: PathBuf,
    ocean_proc: Option<Child>,
}

fn find_repo_root() -> PathBuf {
    if let Ok(exe) = std::env::current_exe() {
        for ancestor in exe.ancestors() {
            if ancestor.join("website").join("dist").join("index.html").is_file() {
                return ancestor.to_path_buf();
            }
        }
    }
    PathBuf::from(r"C:\Users\delig\Desktop\app dev\ue-asset-atlas")
}

fn mime_type(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase().as_str() {
        "html" => "text/html; charset=utf-8",
        "wasm" => "application/wasm",
        "js" | "mjs" => "application/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" => "application/json; charset=utf-8",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "svg" => "image/svg+xml",
        "ico" => "image/x-icon",
        _ => "application/octet-stream",
    }
}

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 8);
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => {}
            '\t' => out.push_str("\\t"),
            _ => out.push(c),
        }
    }
    out
}

fn write_http(stream: &mut TcpStream, status: &str, content_type: &str, body: &[u8]) {
    let header = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n",
        body.len()
    );
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body);
}

fn spawn_unreal_ocean(state: &Arc<Mutex<AppState>>, quality: &str) -> (bool, String) {
    let mut guard = state.lock().unwrap();
    if let Some(ref mut child) = guard.ocean_proc {
        if let Ok(None) = child.try_wait() {
            return (true, "Unreal 5.8 Ocean이 이미 실행 중입니다.".to_string());
        }
    }

    let ue_exe = Path::new(r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe");
    let uproject = guard.repo_root.join("UnrealHost").join("AssetAtlasDesktop.uproject");
    if !ue_exe.is_file() || !uproject.is_file() {
        return (false, "UE 5.8 또는 AssetAtlasDesktop.uproject를 찾을 수 없습니다.".to_string());
    }

    let quality_ps1 = guard.repo_root.join("Tools").join("Set_Atlas_Quality.ps1");
    if quality_ps1.is_file() {
        let _ = Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(&quality_ps1)
            .args(["-Quality", quality])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
    }

    let mut cmd = Command::new(ue_exe);
    cmd.arg(&uproject)
        .args(["/BlackLionAssetArchive/Maps/L_BlackLion_AssetArchive", "-game", "-windowed", "-nosplash"])
        .current_dir(guard.repo_root.join("UnrealHost"));
    if quality == "High" {
        cmd.args(["-ResX=1920", "-ResY=1080", "-dx12"]);
    } else {
        cmd.args(["-ResX=960", "-ResY=540", "-dx11"]);
    }

    match cmd.spawn() {
        Ok(child) => {
            guard.ocean_proc = Some(child);
            (true, format!("Unreal 5.8 Ocean ({quality}) 실행됨"))
        }
        Err(e) => (false, format!("Unreal 실행 실패: {e}")),
    }
}

fn run_install_plugins(repo_root: &Path, plugins_csv: &str) -> (bool, String) {
    let script = repo_root.join("Tools").join("install_dcc_bridges.ps1");
    if !script.is_file() {
        return (false, "install_dcc_bridges.ps1 파일을 찾을 수 없습니다.".to_string());
    }
    let clean_plugins: String = plugins_csv
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == ',')
        .collect();
    let mut cmd = Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe");
    cmd.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&script);
    if !clean_plugins.is_empty() {
        cmd.args(["-Plugins", &clean_plugins]);
    }
    match cmd
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) if out.status.success() => (
            true,
            if clean_plugins.is_empty() || clean_plugins == "all" {
                "전체 Blender & Substance Painter 플러그인 설치·활성화 완료!".to_string()
            } else {
                format!("선택한 플러그인 설치·활성화 완료: {clean_plugins}")
            },
        ),
        Ok(out) => {
            let err = String::from_utf8_lossy(&out.stderr);
            (false, format!("설치 오류: {}", err.trim()))
        }
        Err(e) => (false, format!("실행 실패: {e}")),
    }
}

const UPDATE_TERM_SECS: u64 = 6 * 3600;

fn update_cache_path() -> PathBuf {
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    base.join("UEAssetAtlas").join("update_cache.json")
}

fn check_github_update(force: bool) -> String {
    let cache = update_cache_path();
    if !force {
        if let Ok(meta) = fs::metadata(&cache) {
            if let Ok(modified) = meta.modified() {
                if let Ok(elapsed) = modified.elapsed() {
                    if elapsed.as_secs() < UPDATE_TERM_SECS {
                        if let Ok(cached) = fs::read_to_string(&cache) {
                            if cached.trim().starts_with('{') {
                                return cached.trim().to_string();
                            }
                        }
                    }
                }
            }
        }
    }

    let exe_path = std::env::current_exe()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_default()
        .replace('\'', "''");
    let ps = format!(
        "$r = Invoke-RestMethod -Uri '{GITHUB_LATEST_API}' -Headers @{{'User-Agent'='UEAssetAtlas'}} -TimeoutSec 8; \
         $tag = ($r.tag_name -replace '^v',''); \
         $asset = ($r.assets | Where-Object {{ $_.name -like '*.zip' }} | Select-Object -First 1); \
         $zip = if ($asset) {{ $asset.browser_download_url }} else {{ '' }}; \
         $ts = if ($asset -and $asset.updated_at) {{ [string]$asset.updated_at }} else {{ '' }}; \
         $instFile = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\\installed_release.json'; \
         $instTs = ''; \
         if (Test-Path $instFile) {{ try {{ $instTs = [string](Get-Content $instFile -Raw | ConvertFrom-Json).asset_ts }} catch {{}} }}; \
         $newerPatch = $false; \
         if ($ts -and $ts -ne $instTs) {{ \
           if ($instTs) {{ $newerPatch = $true }} \
           elseif ('{exe_path}' -and (Test-Path '{exe_path}')) {{ \
             $exeUtc = (Get-Item '{exe_path}').LastWriteTimeUtc; \
             $assetUtc = [DateTime]::Parse($ts).ToUniversalTime(); \
             if ($assetUtc -gt $exeUtc.AddMinutes(2)) {{ $newerPatch = $true }} \
           }} \
         }}; \
         $hasUpd = (($tag -ne '{APP_VERSION}' -and $tag -ne '') -or $newerPatch); \
         @{{ok=$true; current='{APP_VERSION}'; latest=$tag; latest_ts=$ts; has_update=$hasUpd; download_url=$zip; release_url=$r.html_url; cached=$false}} | ConvertTo-Json -Compress"
    );
    match Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-Command", &ps])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
    {
        Ok(out) if out.status.success() => {
            let txt = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if txt.starts_with('{') {
                if let Some(parent) = cache.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                let _ = fs::write(&cache, &txt);
                return txt;
            }
            format!("{{\"ok\":false,\"current\":\"{APP_VERSION}\",\"has_update\":false}}")
        }
        _ => format!("{{\"ok\":false,\"current\":\"{APP_VERSION}\",\"has_update\":false}}"),
    }
}

fn url_decode(s: &str) -> String {
    let mut out = Vec::with_capacity(s.len());
    let b = s.as_bytes();
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Ok(hex) = std::str::from_utf8(&b[i + 1..i + 3]) {
                if let Ok(val) = u8::from_str_radix(hex, 16) {
                    out.push(val);
                    i += 3;
                    continue;
                }
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn pending_plugin_review_path() -> PathBuf {
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    base.join("UEAssetAtlas").join("pending_plugin_review.json")
}

fn apply_github_update(download_url: &str, plugin_mode: &str, asset_ts: &str) -> (bool, String) {
    let mut decoded = url_decode(download_url);
    if decoded.is_empty() {
        decoded = format!("https://github.com/delight0517/ue-asset-atlas/releases/download/v{APP_VERSION}/UE-Asset-Atlas-v{APP_VERSION}-Windows.zip");
    }
    if !decoded.starts_with("https://github.com/delight0517/ue-asset-atlas/") {
        return (false, "허용되지 않은 업데이트 URL입니다.".to_string());
    }
    let selective = plugin_mode == "selective";
    let inst_args = if selective { "-SkipDccAutoEnable" } else { "" };
    let marker = pending_plugin_review_path();
    if selective {
        if let Some(p) = marker.parent() {
            let _ = fs::create_dir_all(p);
        }
        let _ = fs::write(&marker, "{\"pending\":true,\"mode\":\"selective\"}");
    } else {
        let _ = fs::remove_file(&marker);
    }

    // Spawn detached updater so Install-UEAssetAtlas.ps1 does not kill its parent mid-download
    let ps_script = format!(
        "Start-Sleep -Milliseconds 700; \
         $zip = Join-Path $env:TEMP 'UE-Asset-Atlas-Update.zip'; \
         $ext = Join-Path $env:TEMP 'UE-Asset-Atlas-Update'; \
         if (Test-Path $ext) {{ Remove-Item -Recurse -Force $ext -EA SilentlyContinue }}; \
         Invoke-WebRequest -Uri '{decoded}' -OutFile $zip -UseBasicParsing; \
         Expand-Archive -Path $zip -DestinationPath $ext -Force; \
         $inst = Join-Path $ext 'Installer\\Install-UEAssetAtlas.ps1'; \
         if (Test-Path $inst) {{ & $inst {inst_args} }}; \
         Remove-Item -Force $zip -EA SilentlyContinue; \
         $stateDir = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas'; \
         New-Item -ItemType Directory -Force -Path $stateDir | Out-Null; \
         @{{asset_ts='{asset_ts}'}} | ConvertTo-Json -Compress | Set-Content -Path (Join-Path $stateDir 'installed_release.json') -Encoding UTF8; \
         Remove-Item -Force (Join-Path $stateDir 'update_cache.json') -EA SilentlyContinue; \
         $newExe = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\\App\\ue_asset_atlas.exe'; \
         if (Test-Path $newExe) {{ Start-Process -FilePath $newExe -WorkingDirectory (Split-Path -Parent $newExe) }}"
    );
    let updater_ps1 = std::env::temp_dir().join("ue_atlas_self_update.ps1");
    if let Err(e) = fs::write(&updater_ps1, &ps_script) {
        return (false, format!("업데이터 스크립트 생성 실패: {e}"));
    }

    match Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&updater_ps1)
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
    {
        Ok(_) => (
            true,
            if selective {
                "업데이트 다운로드 시작! 잠시 후 새 창이 열리면 플러그인을 선택하세요.".to_string()
            } else {
                "업데이트 다운로드 시작! 잠시 후 최신 버전이 자동으로 열립니다.".to_string()
            },
        ),
        Err(e) => (false, format!("업데이터 실행 실패: {e}")),
    }
}

fn query_param(query: &str, key: &str) -> String {
    for pair in query.split('&') {
        if let Some((k, v)) = pair.split_once('=') {
            if k == key {
                return url_decode(v);
            }
        }
    }
    String::new()
}

fn sanitize_arg(val: &str) -> String {
    val.chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | ',' | '.' | ':'))
        .collect()
}

fn run_blender_profile_script(repo_root: &Path, args: &[&str]) -> String {
    let script = repo_root.join("Tools").join("blender_profile_bundle.ps1");
    if !script.is_file() {
        return "{\"ok\":false,\"message\":\"blender_profile_bundle.ps1 파일을 찾지 못했습니다.\"}".to_string();
    }
    let ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe";
    let mut cmd = Command::new(ps_exe);
    cmd.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&script)
        .args(args);
    match cmd
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) if out.status.success() => {
            let txt = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if txt.starts_with('{') {
                txt
            } else {
                format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&txt))
            }
        }
        Ok(out) => {
            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
            let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if stdout.starts_with('{') {
                return stdout;
            }
            let detail = if !err.is_empty() { err } else { stdout };
            format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&detail))
        }
        Err(e) => format!("{{\"ok\":false,\"message\":\"실행 실패: {}\"}}", json_escape(&e.to_string())),
    }
}

fn read_http_request(stream: &mut TcpStream) -> Option<(String, Vec<u8>)> {
    let mut raw = Vec::with_capacity(8192);
    let mut chunk = [0u8; 8192];
    let header_end;
    loop {
        let n = stream.read(&mut chunk).ok()?;
        if n == 0 {
            return None;
        }
        raw.extend_from_slice(&chunk[..n]);
        if let Some(pos) = raw.windows(4).position(|w| w == b"\r\n\r\n") {
            header_end = pos + 4;
            break;
        }
        if raw.len() > 65536 {
            return None;
        }
    }
    let headers_str = String::from_utf8_lossy(&raw[..header_end]).into_owned();
    let mut content_len: usize = 0;
    for line in headers_str.lines() {
        if let Some((k, v)) = line.split_once(':') {
            if k.trim().eq_ignore_ascii_case("content-length") {
                content_len = v.trim().parse::<usize>().unwrap_or(0).min(134_217_728);
            }
        }
    }
    let mut body = raw[header_end..].to_vec();
    while body.len() < content_len {
        let to_read = (content_len - body.len()).min(65536);
        let mut bbuf = vec![0u8; to_read];
        let n = stream.read(&mut bbuf).ok()?;
        if n == 0 {
            break;
        }
        body.extend_from_slice(&bbuf[..n]);
    }
    body.truncate(content_len);
    Some((headers_str, body))
}

fn handle_client(mut stream: TcpStream, state: Arc<Mutex<AppState>>) {
    let (req, req_body) = match read_http_request(&mut stream) {
        Some(v) => v,
        None => return,
    };
    let first_line = req.lines().next().unwrap_or("");
    let raw_target = first_line.split_whitespace().nth(1).unwrap_or("/");
    let (path_only, query) = raw_target.split_once('?').unwrap_or((raw_target, ""));

    if path_only == "/__api/blender_profile/scan" {
        let root = state.lock().unwrap().repo_root.clone();
        let ver = sanitize_arg(&query_param(query, "version"));
        let body = if ver.is_empty() {
            run_blender_profile_script(&root, &["-Action", "scan"])
        } else {
            run_blender_profile_script(&root, &["-Action", "scan", "-Version", &ver])
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_profile/ai_analyze" {
        let root = state.lock().unwrap().repo_root.clone();
        let ver = sanitize_arg(&query_param(query, "version"));
        let items = sanitize_arg(&query_param(query, "items"));
        let mut args = vec!["-Action", "ai_analyze"];
        if !ver.is_empty() {
            args.push("-Version");
            args.push(&ver);
        }
        if !items.is_empty() {
            args.push("-Items");
            args.push(&items);
        }
        let body = run_blender_profile_script(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_profile/export" {
        let root = state.lock().unwrap().repo_root.clone();
        let ver = sanitize_arg(&query_param(query, "version"));
        let items = sanitize_arg(&query_param(query, "items"));
        let cfg = query_param(query, "config") != "false";
        let cfg_flag = if cfg { "true" } else { "false" };
        let mut args = vec!["-Action", "export", "-IncludeConfig", cfg_flag];
        if !ver.is_empty() {
            args.push("-Version");
            args.push(&ver);
        }
        if !items.is_empty() {
            args.push("-Items");
            args.push(&items);
        }
        let body = run_blender_profile_script(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_profile/import" {
        let root = state.lock().unwrap().repo_root.clone();
        let ver = sanitize_arg(&query_param(query, "version"));
        let cfg = query_param(query, "config") != "false";
        let cfg_flag = if cfg { "true" } else { "false" };
        let mut temp_zip: Option<PathBuf> = None;
        let bundle_path = if !req_body.is_empty() {
            let p = std::env::temp_dir().join(format!(
                "ue_atlas_bimp_{}.zip",
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_millis())
                    .unwrap_or(0)
            ));
            if let Err(e) = fs::write(&p, &req_body) {
                let msg = format!("{{\"ok\":false,\"message\":\"임시 번들 저장 실패: {}\"}}", json_escape(&e.to_string()));
                write_http(&mut stream, "200 OK", "application/json; charset=utf-8", msg.as_bytes());
                return;
            }
            temp_zip = Some(p.clone());
            p.to_string_lossy().into_owned()
        } else {
            query_param(query, "path")
        };
        let mut args = vec!["-Action", "import", "-BundlePath", &bundle_path, "-IncludeConfig", cfg_flag];
        if !ver.is_empty() {
            args.push("-Version");
            args.push(&ver);
        }
        let body = run_blender_profile_script(&root, &args);
        if let Some(p) = temp_zip {
            let _ = fs::remove_file(p);
        }
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_profile/open_folder" {
        let ps = "$docs = [Environment]::GetFolderPath('MyDocuments'); if (-not $docs) { $docs = Join-Path $env:USERPROFILE 'Documents' }; $dir = Join-Path $docs 'UEAssetAtlas\\BlenderBundles'; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Start-Process explorer.exe $dir";
        let _ = Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
            .args(["-NoProfile", "-Command", ps])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn();
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", b"{\"ok\":true}");
        return;
    }

    if path_only == "/__api/assistant_chat" {
        let root = state.lock().unwrap().repo_root.clone();
        let script = root.join("Tools").join("atlas_ai_router.ps1");
        if !script.is_file() {
            write_http(&mut stream, "200 OK", "application/json; charset=utf-8", "{\"ok\":false,\"router\":\"error\",\"reply\":\"atlas_ai_router.ps1 파일을 찾지 못했습니다.\"}".as_bytes());
            return;
        }
        let tmp_req = std::env::temp_dir().join(format!(
            "ue_atlas_chat_{}.json",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        if let Err(e) = fs::write(&tmp_req, &req_body) {
            let msg = format!("{{\"ok\":false,\"router\":\"error\",\"reply\":\"요청 저장 실패: {}\"}}", json_escape(&e.to_string()));
            write_http(&mut stream, "200 OK", "application/json; charset=utf-8", msg.as_bytes());
            return;
        }
        let req_str = tmp_req.to_string_lossy().into_owned();
        let ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe";
        let out = Command::new(ps_exe)
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(&script)
            .args(["-RequestFile", &req_str])
            .current_dir(&root)
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .output();
        let _ = fs::remove_file(&tmp_req);
        let body = match out {
            Ok(o) if o.status.success() => {
                let s = String::from_utf8_lossy(&o.stdout).trim().to_string();
                if s.starts_with('{') { s } else { format!("{{\"ok\":false,\"router\":\"error\",\"reply\":\"{}\"}}", json_escape(&s)) }
            }
            Ok(o) => {
                let err = String::from_utf8_lossy(&o.stderr).trim().to_string();
                format!("{{\"ok\":false,\"router\":\"error\",\"reply\":\"{}\"}}", json_escape(&err))
            }
            Err(e) => format!("{{\"ok\":false,\"router\":\"error\",\"reply\":\"{}\"}}", json_escape(&e.to_string())),
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/install_plugins" {
        let root = state.lock().unwrap().repo_root.clone();
        let plugins_q = query.strip_prefix("plugins=").unwrap_or("");
        let (ok, msg) = run_install_plugins(&root, plugins_q);
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/launch_ocean" {
        let quality = if query.contains("High") { "High" } else { "Low" };
        let (ok, msg) = spawn_unreal_ocean(&state, quality);
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/check_update" {
        let force = query.contains("force=1") || query.contains("force=true");
        let body = check_github_update(force);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/apply_update" {
        let url = query_param(query, "url");
        let mode = query_param(query, "plugin_mode");
        let ts = sanitize_arg(&query_param(query, "ts"));
        let (ok, msg) = apply_github_update(&url, &mode, &ts);
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/pending_plugin_review" {
        let marker = pending_plugin_review_path();
        if query.contains("clear=1") {
            let _ = fs::remove_file(&marker);
            write_http(&mut stream, "200 OK", "application/json; charset=utf-8", b"{\"pending\":false}");
            return;
        }
        let pending = marker.is_file();
        let body = format!("{{\"pending\":{pending}}}");
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    let dist_root = state.lock().unwrap().repo_root.join("website").join("dist");
    let rel = if path_only == "/" { "index.html" } else { path_only.trim_start_matches('/') };
    let candidate = dist_root.join(rel);
    if let (Ok(canon_root), Ok(canon_file)) = (dist_root.canonicalize(), candidate.canonicalize()) {
        if canon_file.starts_with(&canon_root) && canon_file.is_file() {
            if let Ok(bytes) = fs::read(&canon_file) {
                write_http(&mut stream, "200 OK", mime_type(&canon_file), &bytes);
                return;
            }
        }
    }
    write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"Not Found");
}

fn run_uv_mask_bake(job_path: &str) -> i32 {
    let text = match fs::read_to_string(job_path) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("Failed to read job file: {e}");
            return 1;
        }
    };
    let mut width: usize = 1024;
    let mut height: usize = 1024;
    let mut mode = String::from("REPLACE_WHITE");
    let mut out_path = String::new();
    let mut in_path = String::new();
    let mut pad_px: i32 = 2;
    let mut tris: Vec<[f32; 6]> = Vec::new();

    for line in text.lines() {
        let line = line.trim();
        if let Some((k, v)) = line.split_once('=') {
            match k {
                "width" => width = v.parse().unwrap_or(1024).clamp(64, 4096),
                "height" => height = v.parse().unwrap_or(1024).clamp(64, 4096),
                "mode" => mode = v.to_string(),
                "out" => out_path = v.to_string(),
                "in" => in_path = v.to_string(),
                "pad" => pad_px = v.parse().unwrap_or(2).clamp(0, 8),
                "tri" => {
                    let nums: Vec<f32> = v.split(',').filter_map(|s| s.trim().parse::<f32>().ok()).collect();
                    if nums.len() == 6 {
                        tris.push([nums[0], nums[1], nums[2], nums[3], nums[4], nums[5]]);
                    }
                }
                _ => {}
            }
        }
    }

    if out_path.is_empty() {
        eprintln!("Missing out= path");
        return 1;
    }

    let pixel_count = width * height;
    let mut mask: Vec<u8> = if (mode == "ADD_WHITE" || mode == "SUB_BLACK") && !in_path.is_empty() {
        if let Ok(raw) = fs::read(&in_path) {
            if raw.len() == pixel_count * 16 {
                (0..pixel_count)
                    .map(|i| {
                        let b = &raw[i * 16..i * 16 + 4];
                        let r = f32::from_le_bytes([b[0], b[1], b[2], b[3]]);
                        if r > 0.5 { 1 } else { 0 }
                    })
                    .collect()
            } else {
                vec![0u8; pixel_count]
            }
        } else {
            vec![0u8; pixel_count]
        }
    } else {
        vec![0u8; pixel_count]
    };

    let fill_val: u8 = if mode == "SUB_BLACK" { 0 } else { 1 };
    let wf = width as f32;
    let hf = height as f32;
    let wi = width as i32;
    let hi = height as i32;

    let mut tri_mask = vec![0u8; pixel_count];
    for t in &tris {
        let (x0, y0, x1, y1, x2, y2) = (t[0] * wf, t[1] * hf, t[2] * wf, t[3] * hf, t[4] * wf, t[5] * hf);
        let min_x = x0.min(x1).min(x2).floor().max(0.0) as i32;
        let max_x = x0.max(x1).max(x2).ceil().min(wf - 1.0) as i32;
        let min_y = y0.min(y1).min(y2).floor().max(0.0) as i32;
        let max_y = y0.max(y1).max(y2).ceil().min(hf - 1.0) as i32;
        let denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
        if denom.abs() < 1e-8 {
            continue;
        }
        let inv_d = 1.0 / denom;
        for py in min_y..=max_y {
            let cy = py as f32 + 0.5;
            for px in min_x..=max_x {
                let cx = px as f32 + 0.5;
                let w0 = ((y1 - y2) * (cx - x2) + (x2 - x1) * (cy - y2)) * inv_d;
                let w1 = ((y2 - y0) * (cx - x2) + (x0 - x2) * (cy - y2)) * inv_d;
                let w2 = 1.0 - w0 - w1;
                if w0 >= -1e-4 && w1 >= -1e-4 && w2 >= -1e-4 {
                    tri_mask[(py as usize) * width + (px as usize)] = 1;
                }
            }
        }
    }

    // Apply UV island dilation padding (anti-seam bleeding)
    if pad_px > 0 && mode != "SUB_BLACK" {
        let mut dilated = tri_mask.clone();
        for py in 0..hi {
            for px in 0..wi {
                if tri_mask[(py as usize) * width + (px as usize)] == 1 {
                    for dy in -pad_px..=pad_px {
                        let ny = py + dy;
                        if ny < 0 || ny >= hi { continue; }
                        for dx in -pad_px..=pad_px {
                            let nx = px + dx;
                            if nx < 0 || nx >= wi { continue; }
                            dilated[(ny as usize) * width + (nx as usize)] = 1;
                        }
                    }
                }
            }
        }
        tri_mask = dilated;
    }

    for i in 0..pixel_count {
        if tri_mask[i] == 1 {
            mask[i] = fill_val;
        }
    }

    let mut out_bytes = Vec::with_capacity(pixel_count * 16);
    let one = 1.0f32.to_le_bytes();
    let zero = 0.0f32.to_le_bytes();
    for &m in &mask {
        let v = if m == 1 { one } else { zero };
        out_bytes.extend_from_slice(&v);
        out_bytes.extend_from_slice(&v);
        out_bytes.extend_from_slice(&v);
        out_bytes.extend_from_slice(&one);
    }

    if let Err(e) = fs::write(&out_path, &out_bytes) {
        eprintln!("Failed to write mask output: {e}");
        return 1;
    }
    println!("UV_MASK_BAKED_OK tris={} px={}", tris.len(), pixel_count);
    0
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() >= 3 && args[1] == "--bake-uv-mask" {
        let code = run_uv_mask_bake(&args[2]);
        std::process::exit(code);
    }

    let repo_root = find_repo_root();
    let state = Arc::new(Mutex::new(AppState {
        repo_root: repo_root.clone(),
        ocean_proc: None,
    }));

    // Start built-in Rust HTTP + API server
    let srv_state = Arc::clone(&state);
    thread::spawn(move || {
        if let Ok(listener) = TcpListener::bind(("127.0.0.1", PORT)) {
            for stream in listener.incoming().flatten() {
                let st = Arc::clone(&srv_state);
                thread::spawn(move || handle_client(stream, st));
            }
        }
    });

    // Wait briefly for server ready (Unreal Ocean launches on-demand via UI button)
    thread::sleep(Duration::from_millis(120));

    let event_loop = EventLoop::new();
    let window = WindowBuilder::new()
        .with_title("UE Asset Atlas — Unified Rust & Unreal 5.8 Studio")
        .with_inner_size(tao::dpi::LogicalSize::new(1280.0, 820.0))
        .build(&event_loop)
        .expect("Failed to create window");

    let url = format!("http://127.0.0.1:{PORT}");
    let _webview = WebViewBuilder::new()
        .with_url(&url)
        .build(&window)
        .expect("Failed to create WebView2");

    let exit_state = Arc::clone(&state);
    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        if let Event::WindowEvent { event: WindowEvent::CloseRequested, .. } = event {
            if let Ok(mut guard) = exit_state.lock() {
                if let Some(ref mut child) = guard.ocean_proc {
                    let _ = child.kill();
                }
            }
            *control_flow = ControlFlow::Exit;
        }
    });
}

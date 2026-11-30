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
        .args(["-game", "-windowed", "-nosplash"])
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

fn run_install_plugins(repo_root: &Path) -> (bool, String) {
    let script = repo_root.join("Tools").join("install_dcc_bridges.ps1");
    if !script.is_file() {
        return (false, "install_dcc_bridges.ps1 파일을 찾을 수 없습니다.".to_string());
    }
    match Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&script)
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) if out.status.success() => (
            true,
            "Blender & Substance Painter 플러그인 연결 완료! (섭페에서 Python > Plugins > blender_live_link 1회 체크)".to_string(),
        ),
        Ok(out) => {
            let err = String::from_utf8_lossy(&out.stderr);
            (false, format!("설치 오류: {}", err.trim()))
        }
        Err(e) => (false, format!("실행 실패: {e}")),
    }
}

fn check_github_update() -> String {
    let ps = format!(
        "$r = Invoke-RestMethod -Uri '{GITHUB_LATEST_API}' -Headers @{{'User-Agent'='UEAssetAtlas'}} -TimeoutSec 8; \
         $tag = ($r.tag_name -replace '^v',''); \
         $zip = ($r.assets | Where-Object {{ $_.name -like '*.zip' }} | Select-Object -First 1 -ExpandProperty browser_download_url); \
         @{{ok=$true; current='{APP_VERSION}'; latest=$tag; has_update=($tag -ne '{APP_VERSION}' -and $tag -ne ''); download_url=$zip; release_url=$r.html_url}} | ConvertTo-Json -Compress"
    );
    match Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-Command", &ps])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
    {
        Ok(out) if out.status.success() => {
            let txt = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if txt.starts_with('{') {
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

fn apply_github_update(download_url: &str) -> (bool, String) {
    let decoded = url_decode(download_url);
    if !decoded.starts_with("https://github.com/delight0517/ue-asset-atlas/") {
        return (false, "허용되지 않은 업데이트 URL입니다.".to_string());
    }
    let ps = format!(
        "$zip = Join-Path $env:TEMP 'UE-Asset-Atlas-Update.zip'; \
         $ext = Join-Path $env:TEMP 'UE-Asset-Atlas-Update'; \
         if (Test-Path $ext) {{ Remove-Item -Recurse -Force $ext }}; \
         Invoke-WebRequest -Uri '{decoded}' -OutFile $zip -UseBasicParsing; \
         Expand-Archive -Path $zip -DestinationPath $ext -Force; \
         $inst = Join-Path $ext 'Installer\\Install-UEAssetAtlas.ps1'; \
         if (Test-Path $inst) {{ & $inst }}; \
         Remove-Item -Force $zip -EA SilentlyContinue"
    );
    match Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
    {
        Ok(out) if out.status.success() => (true, "최신 버전 업데이트 설치 완료! 앱을 다시 열어주세요.".to_string()),
        Ok(out) => (false, format!("업데이트 실패: {}", String::from_utf8_lossy(&out.stderr).trim())),
        Err(e) => (false, format!("업데이트 오류: {e}")),
    }
}

fn handle_client(mut stream: TcpStream, state: Arc<Mutex<AppState>>) {
    let mut buf = [0u8; 8192];
    let n = match stream.read(&mut buf) {
        Ok(n) if n > 0 => n,
        _ => return,
    };
    let req = String::from_utf8_lossy(&buf[..n]);
    let first_line = req.lines().next().unwrap_or("");
    let raw_target = first_line.split_whitespace().nth(1).unwrap_or("/");
    let (path_only, query) = raw_target.split_once('?').unwrap_or((raw_target, ""));

    if path_only == "/__api/install_plugins" {
        let root = state.lock().unwrap().repo_root.clone();
        let (ok, msg) = run_install_plugins(&root);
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
        let body = check_github_update();
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/apply_update" {
        let url = query.strip_prefix("url=").unwrap_or("");
        let (ok, msg) = apply_github_update(url);
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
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

fn main() {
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

    // Wait briefly for server ready, and auto-launch Unreal 5.8 Ocean unified with this app
    thread::sleep(Duration::from_millis(120));
    let ocean_state = Arc::clone(&state);
    thread::spawn(move || {
        let _ = spawn_unreal_ocean(&ocean_state, "Low");
    });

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

#![windows_subsystem = "windows"]

use std::collections::{HashMap, VecDeque};
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoop};
use tao::window::WindowBuilder;
use wry::WebViewBuilder;

const CREATE_NO_WINDOW: u32 = 0x08000000;
const PORT: u16 = 4178;
const ROBLOX_BRIDGE_PORT: u16 = 28860;
const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
const GITHUB_LATEST_API: &str = "https://api.github.com/repos/delight0517/ue-asset-atlas/releases/latest";

struct RobloxBridgeState {
    queue: VecDeque<String>,
    results: HashMap<String, (String, Instant)>,
    last_poll_at: Option<Instant>,
    place_name: String,
    hub_listening: bool,
}

impl RobloxBridgeState {
    fn new() -> Self {
        Self {
            queue: VecDeque::new(),
            results: HashMap::new(),
            last_poll_at: None,
            place_name: String::new(),
            hub_listening: false,
        }
    }

    fn status_json(&self, plugin_installed: bool) -> String {
        let age_opt = self.last_poll_at.map(|t| t.elapsed().as_secs_f64());
        let studio_connected = age_opt.map(|a| a < 5.0).unwrap_or(false);
        let age_json = match age_opt {
            Some(a) => format!("{a:.2}"),
            None => "null".to_string(),
        };
        format!(
            "{{\"ok\":true,\"hub\":\"ue_asset_atlas\",\"http_listening\":{},\"port\":{ROBLOX_BRIDGE_PORT},\"studio_connected\":{studio_connected},\"last_poll_age_sec\":{age_json},\"place\":\"{}\",\"pending_commands\":{},\"plugin_installed\":{plugin_installed}}}",
            self.hub_listening,
            json_escape(&self.place_name),
            self.queue.len()
        )
    }
}

struct AppState {
    repo_root: PathBuf,
    ocean_proc: Option<Child>,
    roblox: Arc<Mutex<RobloxBridgeState>>,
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
        "webp" => "image/webp",
        "bmp" => "image/bmp",
        "tga" => "image/x-tga",
        "svg" => "image/svg+xml",
        "ico" => "image/x-icon",
        "zip" => "application/zip",
        "ps1" => "text/plain; charset=utf-8",
        "py" => "text/x-python; charset=utf-8",
        _ => "application/octet-stream",
    }
}

fn extract_json_i32_field(json_text: &str, key: &str) -> Option<i32> {
    let bytes = json_text.as_bytes();
    let needle = format!("\"{key}\"");
    let mut idx = 0;
    while idx < bytes.len() {
        let rel = json_text[idx..].find(&needle)?;
        let pos = idx + rel;
        let mut cursor = pos + needle.len();
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        if cursor >= bytes.len() || bytes[cursor] != b':' {
            idx = pos + needle.len();
            continue;
        }
        cursor += 1;
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        let start = cursor;
        if cursor < bytes.len() && bytes[cursor] == b'-' {
            cursor += 1;
        }
        let digits_start = cursor;
        while cursor < bytes.len() && bytes[cursor].is_ascii_digit() {
            cursor += 1;
        }
        if cursor > digits_start {
            if let Ok(val) = json_text[start..cursor].parse::<i32>() {
                return Some(val);
            }
        }
        idx = pos + needle.len();
    }
    None
}

fn extract_json_bool_field(json_text: &str, key: &str) -> Option<bool> {
    let bytes = json_text.as_bytes();
    let needle = format!("\"{key}\"");
    let mut idx = 0;
    while idx < bytes.len() {
        let rel = json_text[idx..].find(&needle)?;
        let pos = idx + rel;
        let mut cursor = pos + needle.len();
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        if cursor >= bytes.len() || bytes[cursor] != b':' {
            idx = pos + needle.len();
            continue;
        }
        cursor += 1;
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        if json_text[cursor..].starts_with("true") {
            return Some(true);
        }
        if json_text[cursor..].starts_with("false") {
            return Some(false);
        }
        idx = pos + needle.len();
    }
    None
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

fn extract_json_string_field(json_text: &str, key: &str) -> Option<String> {
    let bytes = json_text.as_bytes();
    let needle = format!("\"{key}\"");
    let mut idx = 0;
    while idx < bytes.len() {
        let rel = json_text[idx..].find(&needle)?;
        let pos = idx + rel;
        let mut cursor = pos + needle.len();
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        if cursor >= bytes.len() || bytes[cursor] != b':' {
            idx = pos + needle.len();
            continue;
        }
        cursor += 1;
        while cursor < bytes.len() && bytes[cursor].is_ascii_whitespace() {
            cursor += 1;
        }
        if cursor >= bytes.len() || bytes[cursor] != b'"' {
            idx = pos + needle.len();
            continue;
        }
        cursor += 1;
        let mut out = String::new();
        while cursor < bytes.len() {
            let b = bytes[cursor];
            if b == b'\\' && cursor + 1 < bytes.len() {
                out.push(bytes[cursor + 1] as char);
                cursor += 2;
                continue;
            }
            if b == b'"' {
                return Some(out);
            }
            out.push(b as char);
            cursor += 1;
        }
        return None;
    }
    None
}

fn roblox_plugin_installed() -> bool {
    let Ok(local_app) = std::env::var("LOCALAPPDATA") else {
        return false;
    };
    PathBuf::from(local_app)
        .join("Roblox")
        .join("Plugins")
        .join("BlenderRobloxMCPBridge.lua")
        .is_file()
}

fn sync_roblox_plugin(repo_root: &Path) {
    let Ok(local_app) = std::env::var("LOCALAPPDATA") else {
        return;
    };
    let src = repo_root
        .join("Tools")
        .join("game_engine_mcp")
        .join("roblox_plugin")
        .join("BlenderRobloxMCPBridge.lua");
    if !src.is_file() {
        return;
    }
    let dst_dir = PathBuf::from(local_app).join("Roblox").join("Plugins");
    let dst = dst_dir.join("BlenderRobloxMCPBridge.lua");
    if file_needs_sync(&src, &dst) {
        let _ = fs::create_dir_all(&dst_dir);
        let _ = fs::copy(&src, &dst);
    }
}

fn fetch_external_roblox_hub_status() -> Option<String> {
    let addr = SocketAddr::from(([127, 0, 0, 1], ROBLOX_BRIDGE_PORT));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(400)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(400)));
    stream
        .write_all(b"GET /status HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .ok()?;
    let mut buf = Vec::new();
    let _ = stream.read_to_end(&mut buf);
    let text = String::from_utf8_lossy(&buf);
    let (_, body) = text.split_once("\r\n\r\n")?;
    let trimmed = body.trim();
    if trimmed.starts_with('{') {
        Some(trimmed.to_string())
    } else {
        None
    }
}

fn handle_roblox_bridge_client(mut stream: TcpStream, roblox_state: Arc<Mutex<RobloxBridgeState>>) {
    let (req, req_body) = match read_http_request(&mut stream) {
        Some(v) => v,
        None => return,
    };
    let first_line = req.lines().next().unwrap_or("");
    let mut parts = first_line.split_whitespace();
    let _method = parts.next().unwrap_or("GET");
    let raw_target = parts.next().unwrap_or("/");
    let (path_only, query) = raw_target.split_once('?').unwrap_or((raw_target, ""));

    if path_only == "/poll" {
        let place = query_param(query, "place");
        let cmd_json = {
            let mut st = roblox_state.lock().unwrap();
            st.last_poll_at = Some(Instant::now());
            if !place.is_empty() {
                st.place_name = place;
            }
            st.queue.pop_front()
        };
        let body = cmd_json.unwrap_or_else(|| "null".to_string());
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/result" {
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        if let Some(cmd_id) = extract_json_string_field(&body_str, "id") {
            if !cmd_id.is_empty() {
                let mut st = roblox_state.lock().unwrap();
                let now = Instant::now();
                st.results.retain(|_, (_, ts)| now.duration_since(*ts) < Duration::from_secs(120));
                st.results.insert(cmd_id, (body_str, now));
            }
        }
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", b"{\"ok\":true}");
        return;
    }

    if path_only == "/status" {
        let plugin_ok = roblox_plugin_installed();
        let body = roblox_state.lock().unwrap().status_json(plugin_ok);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/dispatch" {
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let cmd_id = match extract_json_string_field(&body_str, "id") {
            Some(id) if !id.is_empty() => id,
            _ => {
                write_http(
                    &mut stream,
                    "400 Bad Request",
                    "application/json; charset=utf-8",
                    b"{\"ok\":false,\"error\":\"Missing command id\"}",
                );
                return;
            }
        };
        let wait_ms = query_param(query, "wait_ms")
            .parse::<u64>()
            .unwrap_or(8000)
            .clamp(500, 30_000);
        {
            let mut st = roblox_state.lock().unwrap();
            st.queue.push_back(body_str);
        }
        let deadline = Instant::now() + Duration::from_millis(wait_ms);
        while Instant::now() < deadline {
            if let Some((result_json, _)) = roblox_state.lock().unwrap().results.remove(&cmd_id) {
                write_http(
                    &mut stream,
                    "200 OK",
                    "application/json; charset=utf-8",
                    result_json.as_bytes(),
                );
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        write_http(
            &mut stream,
            "200 OK",
            "application/json; charset=utf-8",
            b"{\"ok\":false,\"queued\":true,\"hub\":\"ue_asset_atlas\",\"note\":\"Roblox Studio plugin did not reply within timeout (ensure Studio is open with Blender MCP Bridge enabled).\"}",
        );
        return;
    }

    write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"Not Found");
}

fn request_roblox_bridge_handover() {
    let addr = SocketAddr::from(([127, 0, 0, 1], ROBLOX_BRIDGE_PORT));
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(400)) {
        let _ = stream.set_read_timeout(Some(Duration::from_millis(400)));
        let _ = stream.set_write_timeout(Some(Duration::from_millis(400)));
        let _ = stream.write_all(
            b"POST /handover HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        );
        let _ = stream.flush();
        let mut buf = [0u8; 256];
        let _ = stream.read(&mut buf);
    }
}

fn spawn_roblox_bridge_hub(repo_root: PathBuf, roblox_state: Arc<Mutex<RobloxBridgeState>>) {
    thread::spawn(move || {
        sync_roblox_plugin(&repo_root);
        loop {
            match TcpListener::bind(("127.0.0.1", ROBLOX_BRIDGE_PORT)) {
                Ok(listener) => {
                    roblox_state.lock().unwrap().hub_listening = true;
                    for stream in listener.incoming().flatten() {
                        let st = Arc::clone(&roblox_state);
                        thread::spawn(move || handle_roblox_bridge_client(stream, st));
                    }
                    roblox_state.lock().unwrap().hub_listening = false;
                }
                Err(_) => {
                    roblox_state.lock().unwrap().hub_listening = false;
                    request_roblox_bridge_handover();
                    thread::sleep(Duration::from_millis(300));
                    if let Ok(listener) = TcpListener::bind(("127.0.0.1", ROBLOX_BRIDGE_PORT)) {
                        roblox_state.lock().unwrap().hub_listening = true;
                        for stream in listener.incoming().flatten() {
                            let st = Arc::clone(&roblox_state);
                            thread::spawn(move || handle_roblox_bridge_client(stream, st));
                        }
                        roblox_state.lock().unwrap().hub_listening = false;
                        continue;
                    }
                    thread::sleep(Duration::from_secs(2));
                }
            }
        }
    });
}

fn write_http(stream: &mut TcpStream, status: &str, content_type: &str, body: &[u8]) {
    let header = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n",
        body.len()
    );
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body);
}

fn write_http_download(stream: &mut TcpStream, filename: &str, content_type: &str, body: &[u8]) {
    let header = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: {content_type}\r\nContent-Disposition: attachment; filename=\"{filename}\"\r\nCache-Control: no-store\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n",
        body.len()
    );
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body);
}

fn resolve_pov_history_image(entry_id: &str) -> Option<PathBuf> {
    let clean: String = entry_id
        .trim()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.'))
        .take(128)
        .collect();
    if clean.is_empty() || clean.contains("..") {
        return None;
    }
    let local_app = std::env::var("LOCALAPPDATA").unwrap_or_default();
    let hist_dir = PathBuf::from(local_app).join("UEAssetAtlas").join("history");
    let canon_root = hist_dir.canonicalize().ok()?;
    let idx_file = hist_dir.join("history_index.json");
    if let Ok(idx_text) = fs::read_to_string(&idx_file) {
        let id_needle = format!("\"id\":\"{clean}\"");
        let id_needle_sp = format!("\"id\": \"{clean}\"");
        let pos = idx_text.find(&id_needle).or_else(|| idx_text.find(&id_needle_sp));
        if let Some(p) = pos {
            let slice_end = (p + 600).min(idx_text.len());
            let start = p.saturating_sub(250);
            if let Some(fname) = extract_json_string_field(&idx_text[start..slice_end], "filename") {
                if let Ok(canon) = hist_dir.join(&fname).canonicalize() {
                    if canon.is_file() && canon.starts_with(&canon_root) {
                        return Some(canon);
                    }
                }
            }
        }
    }
    for ext in ["", ".webp", ".jpg", ".jpeg", ".png"] {
        let candidate_name = if ext.is_empty() || clean.to_ascii_lowercase().ends_with(ext) {
            clean.clone()
        } else {
            format!("{clean}{ext}")
        };
        if let Ok(canon) = hist_dir.join(candidate_name).canonicalize() {
            if canon.is_file() && canon.starts_with(&canon_root) {
                let low = canon.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
                if matches!(low.as_str(), "webp" | "jpg" | "jpeg" | "png") {
                    return Some(canon);
                }
            }
        }
    }
    None
}

fn run_ai_pov_hud(repo_root: &Path, args: &[&str]) -> String {
    let script = repo_root.join("Tools").join("ai_pov_hud.py");
    if !script.is_file() {
        return "{\"ok\":false,\"message\":\"Tools/ai_pov_hud.py 파일을 찾지 못했습니다.\"}".to_string();
    }
    let mut cmd = Command::new("python");
    cmd.arg(&script).args(args);
    match cmd
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if stdout.starts_with('{') {
                stdout
            } else {
                let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
                let detail = if !stderr.is_empty() { stderr } else { stdout };
                format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&detail))
            }
        }
        Err(e) => format!("{{\"ok\":false,\"message\":\"Python 실행 실패: {}\"}}", json_escape(&e.to_string())),
    }
}

fn run_presentation_hub(repo_root: &Path, args: &[&str]) -> String {
    let script = repo_root.join("Tools").join("presentation_hub.py");
    if !script.is_file() {
        return "{\"ok\":false,\"message\":\"Tools/presentation_hub.py 파일을 찾지 못했습니다.\"}".to_string();
    }
    let mut cmd = Command::new("python");
    cmd.arg(&script).args(args);
    match cmd
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if stdout.starts_with('{') {
                stdout
            } else {
                let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
                let detail = if !stderr.is_empty() { stderr } else { stdout };
                format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&detail))
            }
        }
        Err(e) => format!("{{\"ok\":false,\"message\":\"Python 실행 실패: {}\"}}", json_escape(&e.to_string())),
    }
}

fn validate_presentation_preview_path(raw_path: &str) -> Option<PathBuf> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return None;
    }
    let candidate = PathBuf::from(trimmed);
    let ext = candidate
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !matches!(ext.as_str(), "png" | "jpg" | "jpeg" | "webp") {
        return None;
    }
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from(r"C:\Users\delig"));
    let allowed_roots = [
        home.join("Documents").join("Unreal Projects").join("AtlasThirdPerson").join("Presentation"),
        home.join("Documents").join("Codex"),
        home.join("Documents").join("AtlasPresentations"),
    ];
    let canon_file = candidate.canonicalize().ok()?;
    if !canon_file.is_file() {
        return None;
    }
    for root in &allowed_roots {
        if let Ok(canon_root) = root.canonicalize() {
            if canon_file.starts_with(&canon_root) {
                return Some(canon_file);
            }
        }
    }
    None
}

fn run_side_panel_ctl(repo_root: &Path, args: &[&str]) -> String {
    let script = repo_root.join("Tools").join("WindowsSidePanel").join("side_panel_ctl.ps1");
    if !script.is_file() {
        return "{\"ok\":false,\"message\":\"side_panel_ctl.ps1 파일을 찾지 못했습니다.\"}".to_string();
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
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if stdout.starts_with('{') {
                stdout
            } else {
                let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
                let detail = if !stderr.is_empty() { stderr } else { stdout };
                format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&detail))
            }
        }
        Err(e) => format!("{{\"ok\":false,\"message\":\"실행 실패: {}\"}}", json_escape(&e.to_string())),
    }
}

fn ensure_side_panel_zip(repo_root: &Path, rebuild: bool) -> Result<PathBuf, String> {
    let zip_path = repo_root
        .join("website")
        .join("dist")
        .join("downloads")
        .join("UE-Asset-Atlas-SidePanel-Windows.zip");
    if zip_path.is_file() && !rebuild {
        return Ok(zip_path);
    }
    let ctl_out = run_side_panel_ctl(repo_root, &["-Action", "build_zip"]);
    if zip_path.is_file() {
        Ok(zip_path)
    } else {
        Err(ctl_out)
    }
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
        Ok(out) if out.status.success() => {
            let stdout_str = String::from_utf8_lossy(&out.stdout);
            let live_note = if stdout_str.contains("BLENDER_RUNNING_LIVE_HOT_RELOAD") {
                " (실행 중인 Blender는 닫지 않고 라이브 핫 리로드로 즉시 반영됩니다)"
            } else {
                ""
            };
            (
                true,
                if clean_plugins.is_empty() || clean_plugins == "all" {
                    format!("전체 Blender & Substance Painter 플러그인 설치·활성화 완료!{live_note}")
                } else {
                    format!("선택한 플러그인 설치·활성화 완료: {clean_plugins}{live_note}")
                },
            )
        }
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

fn is_atlas_release_tag(tag: &str) -> bool {
    let Some(version) = tag.strip_prefix('v') else { return false; };
    let parts: Vec<&str> = version.split('.').collect();
    parts.len() == 3 && parts.iter().all(|part| {
        !part.is_empty()
            && part.bytes().all(|byte| byte.is_ascii_digit())
            && part.parse::<u64>().is_ok()
            && (*part == "0" || !part.starts_with('0'))
    })
}

fn run_atlas_release_control(repo_root: &Path, action: &str, expected_tag: Option<&str>) -> String {
    if !matches!(action, "Preflight" | "Publish" | "Status") {
        return "{\"ok\":false,\"message\":\"지원하지 않는 릴리스 작업입니다.\"}".to_string();
    }
    let script = repo_root.join("Tools").join("atlas_release_control.ps1");
    if !script.is_file() {
        return "{\"ok\":false,\"message\":\"Atlas 릴리스 도구를 찾을 수 없습니다.\"}".to_string();
    }
    let ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe";
    match Command::new(ps_exe)
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(&script)
        .arg("-Action")
        .arg(action)
        .args(expected_tag.map(|tag| vec!["-ExpectedTag", tag]).unwrap_or_default())
        .current_dir(repo_root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
    {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if stdout.starts_with('{') {
                stdout
            } else {
                let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
                let detail = if !stderr.is_empty() { stderr } else { stdout };
                format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&detail))
            }
        }
        Err(e) => format!("{{\"ok\":false,\"message\":\"릴리스 도구 실행 실패: {}\"}}", json_escape(&e.to_string())),
    }
}

fn has_local_release_origin(request: &str) -> bool {
    request.lines().find_map(|line| {
        let (key, value) = line.split_once(':')?;
        if key.trim().eq_ignore_ascii_case("origin") {
            Some(matches!(value.trim(), "http://127.0.0.1:4178" | "http://localhost:4178"))
        } else {
            None
        }
    }).unwrap_or(false)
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
    let method = first_line.split_whitespace().next().unwrap_or("");
    let raw_target = first_line.split_whitespace().nth(1).unwrap_or("/");
    let (path_only, query) = raw_target.split_once('?').unwrap_or((raw_target, ""));

    if path_only == "/__api/roblox_bridge_status" {
        let rbx = Arc::clone(&state.lock().unwrap().roblox);
        let (listening, local_json) = {
            let guard = rbx.lock().unwrap();
            (guard.hub_listening, guard.status_json(roblox_plugin_installed()))
        };
        let body = if listening {
            local_json
        } else {
            fetch_external_roblox_hub_status().unwrap_or(local_json)
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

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

    if path_only == "/__api/release_preflight" || path_only == "/__api/release_status" {
        if method != "GET" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", "{\"ok\":false,\"message\":\"GET 요청만 허용됩니다.\"}".as_bytes());
            return;
        }
        let action = if path_only.ends_with("_status") { "Status" } else { "Preflight" };
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_atlas_release_control(&root, action, None);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/publish_release" {
        if method != "POST" || !has_local_release_origin(&req) {
            write_http(&mut stream, "403 Forbidden", "application/json; charset=utf-8", "{\"ok\":false,\"message\":\"Atlas 앱 안에서만 공개 요청을 시작할 수 있습니다.\"}".as_bytes());
            return;
        }
        let expected_tag = String::from_utf8_lossy(&req_body).trim().to_string();
        if !is_atlas_release_tag(&expected_tag) {
            write_http(&mut stream, "400 Bad Request", "application/json; charset=utf-8", "{\"ok\":false,\"message\":\"버전 확인 값이 올바르지 않습니다. 먼저 공개 준비를 다시 확인하세요.\"}".as_bytes());
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_atlas_release_control(&root, "Publish", Some(&expected_tag));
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

    if path_only == "/__api/sync_bridges" {
        let repo_root = state.lock().unwrap().repo_root.clone();
        let (ok, msg) = run_install_plugins(&repo_root, "all");
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

const BLENDER_RECEIVER_PORT: u16 = 29877;
const PAINTER_LIVE_LINK_PORT: u16 = 29876;

fn user_home_dir() -> PathBuf {
    std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from(r"C:\Users\delig"))
}

fn atlas_bridge_dir() -> PathBuf {
    let cfg = user_home_dir().join(".atlas_painter_bridge.json");
    if let Ok(txt) = fs::read_to_string(&cfg) {
        if let Some(dir) = extract_json_string_field(&txt, "export_dir") {
            let p = PathBuf::from(dir.trim());
            if !dir.trim().is_empty() {
                return p;
            }
        }
    }
    user_home_dir().join("Documents").join("AtlasPainterBridge")
}

fn tcp_port_open(port: u16, timeout_ms: u64) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(timeout_ms)).is_ok()
}

fn query_blender_bridge_line(payload_line: &str, timeout_ms: u64) -> Result<String, String> {
    let addr = SocketAddr::from(([127, 0, 0, 1], BLENDER_RECEIVER_PORT));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(250))
        .map_err(|e| format!("Blender bridge offline: {e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_millis(timeout_ms)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let mut msg = payload_line.trim().to_string();
    msg.push('\n');
    stream
        .write_all(msg.as_bytes())
        .map_err(|e| format!("Write failed: {e}"))?;
    let _ = stream.flush();
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buf.extend_from_slice(&chunk[..n]);
                if chunk[..n].contains(&b'\n') || buf.len() > 2_097_152 {
                    break;
                }
            }
            Err(e) => {
                if buf.is_empty() {
                    return Err(format!("Read failed: {e}"));
                }
                break;
            }
        }
    }
    let text = String::from_utf8_lossy(&buf).trim().to_string();
    if text.starts_with('{') {
        Ok(text)
    } else {
        Err("Invalid response from Blender bridge".to_string())
    }
}

fn read_json_object_file(path: &Path) -> String {
    if !path.is_file() {
        return "null".to_string();
    }
    match fs::read_to_string(path) {
        Ok(s) => {
            let trimmed = s.trim();
            if trimmed.starts_with('{') && trimmed.ends_with('}') {
                trimmed.to_string()
            } else {
                "null".to_string()
            }
        }
        Err(_) => "null".to_string(),
    }
}

fn discover_offline_bridge_artifacts(export_dir: &Path) -> (String, String, Vec<String>) {
    let atlas_manifest = read_json_object_file(&export_dir.join("atlas_roundtrip_manifest.json"));
    let mut newest_sp_path: Option<(std::time::SystemTime, PathBuf)> = None;
    let tex_root = export_dir.join("textures_from_painter");
    if let Ok(entries) = fs::read_dir(&tex_root) {
        for entry in entries.flatten() {
            let cand = entry.path().join("sp_roundtrip_manifest.json");
            if cand.is_file() {
                let mt = fs::metadata(&cand)
                    .and_then(|m| m.modified())
                    .unwrap_or(std::time::SystemTime::UNIX_EPOCH);
                if newest_sp_path.as_ref().map(|(t, _)| mt > *t).unwrap_or(true) {
                    newest_sp_path = Some((mt, cand));
                }
            }
        }
    }
    let sp_manifest = newest_sp_path
        .as_ref()
        .map(|(_, p)| read_json_object_file(p))
        .unwrap_or_else(|| "null".to_string());

    let mut images = Vec::new();
    let scan_dir = newest_sp_path
        .as_ref()
        .and_then(|(_, p)| p.parent().map(PathBuf::from))
        .unwrap_or_else(|| tex_root.clone());
    if let Ok(entries) = fs::read_dir(&scan_dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_file() {
                let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
                if matches!(ext.as_str(), "png" | "jpg" | "jpeg" | "webp" | "tga" | "bmp") {
                    images.push(p.to_string_lossy().into_owned());
                    if images.len() >= 16 {
                        break;
                    }
                }
            }
        }
    }
    (atlas_manifest, sp_manifest, images)
}

fn detect_installed_blenders() -> Vec<(String, PathBuf)> {
    let mut found = Vec::new();
    let pf = std::env::var("ProgramFiles").unwrap_or_else(|_| r"C:\Program Files".to_string());
    let pf_blender = PathBuf::from(pf).join("Blender Foundation");
    if let Ok(entries) = fs::read_dir(&pf_blender) {
        for entry in entries.flatten() {
            let p = entry.path().join("blender.exe");
            if p.is_file() {
                found.push((entry.file_name().to_string_lossy().into_owned(), p));
            }
        }
    }
    if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
        let p525 = PathBuf::from(local_app)
            .join("Programs")
            .join("Blender Foundation")
            .join("Blender 5.2.5")
            .join("blender-5.2.5-windows-x64")
            .join("blender.exe");
        if p525.is_file() {
            found.push(("Blender 5.2.5 Portable".to_string(), p525));
        }
    }
    found.sort_by(|a, b| b.0.cmp(&a.0));
    found
}

fn blender_bridge_status_json() -> String {
    let export_dir = atlas_bridge_dir();
    let painter_live = tcp_port_open(PAINTER_LIVE_LINK_PORT, 90);
    let installed = detect_installed_blenders();
    let installed_json: Vec<String> = installed
        .iter()
        .map(|(label, path)| {
            format!(
                "{{\"label\":\"{}\",\"exe\":\"{}\"}}",
                json_escape(label),
                json_escape(&path.to_string_lossy())
            )
        })
        .collect();

    if let Ok(live_json) = query_blender_bridge_line("{\"action\":\"get_atlas_state\"}", 1800) {
        return format!(
            "{{\"ok\":true,\"blender_connected\":true,\"painter_live_link\":{painter_live},\"export_dir\":\"{}\",\"installed_blenders\":[{}],\"blender_state\":{live_json}}}",
            json_escape(&export_dir.to_string_lossy()),
            installed_json.join(",")
        );
    }

    let (atlas_manifest, sp_manifest, images) = discover_offline_bridge_artifacts(&export_dir);
    let images_json: Vec<String> = images
        .iter()
        .map(|p| format!("\"{}\"", json_escape(p)))
        .collect();
    format!(
        "{{\"ok\":true,\"blender_connected\":false,\"painter_live_link\":{painter_live},\"export_dir\":\"{}\",\"installed_blenders\":[{}],\"atlas_manifest\":{atlas_manifest},\"sp_manifest\":{sp_manifest},\"discovered_images\":[{}]}}",
        json_escape(&export_dir.to_string_lossy()),
        installed_json.join(","),
        images_json.join(",")
    )
}

fn is_allowed_bridge_command(cmd: &str) -> bool {
    matches!(
        cmd,
        "send_to_painter"
            | "bake_and_send"
            | "pull_textures"
            | "replace_instances"
            | "select_all_instances"
            | "send_to_unreal"
            | "set_pref"
            | "set_preview_channel"
            | "focus_object"
            | "open_pipeline_studio"
    )
}

fn run_python_sync_addons(repo_root: &Path) -> (bool, String) {
    let script = repo_root.join("Tools").join("painter_parity").join("sync_and_verify_hashes.py");
    if script.is_file() {
        let mut cmd = Command::new("python");
        cmd.arg(&script);
        if let Ok(out) = cmd
            .current_dir(repo_root)
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .output()
        {
            if out.status.success() {
                let txt = String::from_utf8_lossy(&out.stdout).trim().to_string();
                return (true, format!("Blender 5.0/5.2/5.3/5.2.5 Portable 애드온 동기화 및 해시 검증 완료\n{txt}"));
            }
            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
            return (false, format!("동기화 오류: {err}"));
        }
    }
    run_install_plugins(repo_root, "substance_painter_export")
}

    if path_only == "/__api/blender_bridge/status" {
        let body = blender_bridge_status_json();
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_bridge/exec" {
        if method != "POST" {
            write_http(
                &mut stream,
                "405 Method Not Allowed",
                "application/json; charset=utf-8",
                "{\"ok\":false,\"error\":\"POST only\"}".as_bytes(),
            );
            return;
        }
        let body_str = String::from_utf8_lossy(&req_body).trim().to_string();
        let cmd_name = extract_json_string_field(&body_str, "command").unwrap_or_default();
        if body_str.contains('\n') || body_str.contains('\r') || !body_str.starts_with('{') || !is_allowed_bridge_command(&cmd_name) {
            write_http(
                &mut stream,
                "400 Bad Request",
                "application/json; charset=utf-8",
                "{\"ok\":false,\"error\":\"유효하지 않은 Blender 브릿지 명령입니다.\"}".as_bytes(),
            );
            return;
        }
        let forwarded = if extract_json_string_field(&body_str, "action").as_deref() == Some("exec_atlas_command") {
            body_str
        } else {
            format!("{{\"action\":\"exec_atlas_command\",{}", &body_str[1..])
        };
        let resp = match query_blender_bridge_line(&forwarded, 45_000) {
            Ok(json_resp) => json_resp,
            Err(err) => format!(
                "{{\"ok\":false,\"blender_connected\":false,\"error\":\"{}\"}}",
                json_escape(&err)
            ),
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", resp.as_bytes());
        return;
    }

    if path_only == "/__api/blender_bridge/image" {
        let raw_path = query_param(query, "path");
        let export_dir = atlas_bridge_dir();
        let candidate = PathBuf::from(&raw_path);
        let ext = candidate
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if matches!(ext.as_str(), "png" | "jpg" | "jpeg" | "webp" | "bmp" | "tga") {
            if let (Ok(canon_root), Ok(canon_file)) = (export_dir.canonicalize(), candidate.canonicalize()) {
                if canon_file.starts_with(&canon_root) && canon_file.is_file() {
                    if let Ok(bytes) = fs::read(&canon_file) {
                        write_http(&mut stream, "200 OK", mime_type(&canon_file), &bytes);
                        return;
                    }
                }
            }
        }
        write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"Image not found");
        return;
    }

    if path_only == "/__api/blender_bridge/open_export_dir" {
        let export_dir = atlas_bridge_dir();
        let _ = fs::create_dir_all(&export_dir);
        let _ = Command::new("explorer.exe").arg(&export_dir).spawn();
        let body = format!(
            "{{\"ok\":true,\"export_dir\":\"{}\"}}",
            json_escape(&export_dir.to_string_lossy())
        );
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_bridge/sync_addons" {
        let root = state.lock().unwrap().repo_root.clone();
        let (ok, msg) = run_python_sync_addons(&root);
        let body = format!("{{\"ok\":{ok},\"message\":\"{}\"}}", json_escape(&msg));
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/blender_bridge/launch_blender" {
        let requested = query_param(query, "exe");
        let installed = detect_installed_blenders();
        let target = installed
            .iter()
            .find(|(_, p)| p.to_string_lossy().eq_ignore_ascii_case(&requested))
            .or_else(|| installed.first())
            .map(|(lbl, p)| (lbl.clone(), p.clone()));
        let body = match target {
            Some((lbl, exe)) => match Command::new(&exe).spawn() {
                Ok(_) => format!("{{\"ok\":true,\"message\":\"{} 실행 요청됨\"}}", json_escape(&lbl)),
                Err(e) => format!("{{\"ok\":false,\"message\":\"실행 실패: {}\"}}", json_escape(&e.to_string())),
            },
            None => "{\"ok\":false,\"message\":\"설치된 Blender를 찾지 못했습니다.\"}".to_string(),
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/status" {
        let root = state.lock().unwrap().repo_root.clone();
        let sid_raw = query_param(query, "session_id");
        let sid: String = sid_raw
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let body = if !sid.is_empty() && !sid.eq_ignore_ascii_case("auto") {
            run_ai_pov_hud(&root, &["--status", "--session-id", &sid])
        } else {
            run_ai_pov_hud(&root, &["--status"])
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/history" {
        let root = state.lock().unwrap().repo_root.clone();
        let include_all = query.contains("all=1") || query.contains("all=true");
        let body = if include_all {
            run_ai_pov_hud(&root, &["--history", "--history-all"])
        } else {
            run_ai_pov_hud(&root, &["--history"])
        };
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/history_preview" {
        let raw_id = query_param(query, "id");
        let entry_id = if raw_id.is_empty() { query_param(query, "file") } else { raw_id };
        if let Some(img_path) = resolve_pov_history_image(&entry_id) {
            if let Ok(bytes) = fs::read(&img_path) {
                write_http(&mut stream, "200 OK", mime_type(&img_path), &bytes);
                return;
            }
        }
        write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"AI POV history image not found");
        return;
    }

    if path_only == "/__api/ai_pov_hud/preview" {
        let local_app = std::env::var("LOCALAPPDATA").unwrap_or_default();
        let sid_raw = query_param(query, "session_id");
        let sid: String = sid_raw
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let base_dir = PathBuf::from(local_app).join("UEAssetAtlas");
        let img_path = if !sid.is_empty() && !sid.eq_ignore_ascii_case("auto") {
            let p = base_dir.join("sessions").join(format!("{sid}.latest.png"));
            if !p.is_file() {
                let root = state.lock().unwrap().repo_root.clone();
                let _ = run_ai_pov_hud(&root, &["--status", "--session-id", &sid]);
            }
            p
        } else {
            base_dir.join("ai_pov_hud_latest.png")
        };
        if img_path.is_file() {
            if let Ok(bytes) = fs::read(&img_path) {
                write_http(&mut stream, "200 OK", "image/png", &bytes);
                return;
            }
        }
        write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"No AI POV preview image yet");
        return;
    }

    if path_only == "/__api/ai_pov_hud/launch" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let pin = extract_json_bool_field(&body_str, "pin").unwrap_or(false) || query.contains("pin=1");
        let minimized = extract_json_bool_field(&body_str, "minimized").unwrap_or(false);
        let sid: String = extract_json_string_field(&body_str, "session_id")
            .unwrap_or_default()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let target_sid: String = extract_json_string_field(&body_str, "target_session_id")
            .unwrap_or_default()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let watch_mode = extract_json_string_field(&body_str, "watch_mode").unwrap_or_default();
        let preset = extract_json_string_field(&body_str, "preset").unwrap_or_default();
        let x_opt = extract_json_i32_field(&body_str, "x").map(|v| v.to_string());
        let y_opt = extract_json_i32_field(&body_str, "y").map(|v| v.to_string());

        let mut args: Vec<&str> = vec!["--launch"];
        if !sid.is_empty() && !sid.eq_ignore_ascii_case("auto") {
            args.push("--session-id");
            args.push(&sid);
        }
        if !target_sid.is_empty() && !target_sid.eq_ignore_ascii_case("auto") {
            args.push("--target-session-id");
            args.push(&target_sid);
        }
        if matches!(watch_mode.as_str(), "auto" | "single" | "multi") {
            args.push("--mode");
            args.push(&watch_mode);
        }
        if pin {
            args.push("--pin");
        }
        if minimized {
            args.push("--minimized");
        }
        if matches!(preset.as_str(), "bottom-left" | "bottom-right" | "top-left" | "top-right" | "cascade" | "custom") {
            args.push("--preset");
            args.push(&preset);
        }
        if let (Some(ref xv), Some(ref yv)) = (&x_opt, &y_opt) {
            args.push("--x");
            args.push(xv);
            args.push("--y");
            args.push(yv);
        }
        let body = run_ai_pov_hud(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/stop" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let sid: String = extract_json_string_field(&body_str, "session_id")
            .unwrap_or_default()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let stop_all = extract_json_bool_field(&body_str, "all").unwrap_or(false);
        let mut args: Vec<&str> = vec!["--stop"];
        if !sid.is_empty() && !sid.eq_ignore_ascii_case("auto") {
            args.push("--session-id");
            args.push(&sid);
        } else if stop_all {
            args.push("--all");
        }
        let body = run_ai_pov_hud(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/launch_multi" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_ai_pov_hud(&root, &["--launch-multi"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/history_cleanup" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_ai_pov_hud(&root, &["--cleanup-history"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/history_clear" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_ai_pov_hud(&root, &["--clear-history"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/ai_pov_hud/control" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let action = extract_json_string_field(&body_str, "action").unwrap_or_default();
        let flag = match action.as_str() {
            "hide" => "--hide",
            "show" => "--show",
            "minimize" => "--minimize",
            "restore" => "--restore",
            "toggle_minimize" => "--toggle-minimize",
            "pin" | "unpin" | "set_mode" | "configure" | "move" => "--configure",
            _ => {
                write_http(&mut stream, "400 Bad Request", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"Invalid HUD control action\"}");
                return;
            }
        };
        let sid: String = extract_json_string_field(&body_str, "session_id")
            .unwrap_or_default()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let target_sid: String = extract_json_string_field(&body_str, "target_session_id")
            .unwrap_or_default()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .take(72)
            .collect();
        let watch_mode = extract_json_string_field(&body_str, "watch_mode").unwrap_or_default();
        let pin_opt = if action == "pin" {
            Some(true)
        } else if action == "unpin" {
            Some(false)
        } else {
            extract_json_bool_field(&body_str, "pin")
        };
        let minimized_opt = extract_json_bool_field(&body_str, "minimized");
        let preset = extract_json_string_field(&body_str, "preset").unwrap_or_default();
        let x_opt = extract_json_i32_field(&body_str, "x").map(|v| v.to_string());
        let y_opt = extract_json_i32_field(&body_str, "y").map(|v| v.to_string());

        let mut args: Vec<&str> = vec![flag];
        if !sid.is_empty() && !sid.eq_ignore_ascii_case("auto") {
            args.push("--session-id");
            args.push(&sid);
        }
        if !target_sid.is_empty() && !target_sid.eq_ignore_ascii_case("auto") {
            args.push("--target-session-id");
            args.push(&target_sid);
        }
        if matches!(watch_mode.as_str(), "auto" | "single" | "multi") {
            args.push("--mode");
            args.push(&watch_mode);
        }
        match pin_opt {
            Some(true) => args.push("--pin"),
            Some(false) => args.push("--unpin"),
            None => {}
        }
        match minimized_opt {
            Some(true) => args.push("--minimized"),
            Some(false) => args.push("--no-minimized"),
            None => {}
        }
        if matches!(preset.as_str(), "bottom-left" | "bottom-right" | "top-left" | "top-right" | "cascade" | "custom") {
            args.push("--preset");
            args.push(&preset);
        }
        if let (Some(ref xv), Some(ref yv)) = (&x_opt, &y_opt) {
            args.push("--x");
            args.push(xv);
            args.push("--y");
            args.push(yv);
        }
        let body = run_ai_pov_hud(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/presentation/status" {
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_presentation_hub(&root, &["--action", "status"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/presentation/preview" {
        let raw_path = query_param(query, "path");
        if let Some(canon_file) = validate_presentation_preview_path(&raw_path) {
            if let Ok(bytes) = fs::read(&canon_file) {
                write_http(&mut stream, "200 OK", mime_type(&canon_file), &bytes);
                return;
            }
        }
        write_http(&mut stream, "404 Not Found", "text/plain; charset=utf-8", b"Presentation preview not found");
        return;
    }

    if path_only == "/__api/presentation/generate" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let tmp_req = std::env::temp_dir().join(format!(
            "ue_atlas_pres_{}.json",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        if let Err(e) = fs::write(&tmp_req, &req_body) {
            let msg = format!("{{\"ok\":false,\"message\":\"요청 저장 실패: {}\"}}", json_escape(&e.to_string()));
            write_http(&mut stream, "200 OK", "application/json; charset=utf-8", msg.as_bytes());
            return;
        }
        let req_str = tmp_req.to_string_lossy().into_owned();
        let body = run_presentation_hub(&root, &["--action", "generate", "--request-file", &req_str]);
        let _ = fs::remove_file(&tmp_req);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/presentation/open" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let target = extract_json_string_field(&body_str, "target").unwrap_or_default();
        let body = run_presentation_hub(&root, &["--action", "open", "--target", &target]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/side_panel/status" {
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_side_panel_ctl(&root, &["-Action", "status"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/side_panel/download" {
        let root = state.lock().unwrap().repo_root.clone();
        let rebuild = query.contains("rebuild=1") || query.contains("rebuild=true");
        match ensure_side_panel_zip(&root, rebuild) {
            Ok(zip_path) => match fs::read(&zip_path) {
                Ok(bytes) => {
                    write_http_download(
                        &mut stream,
                        "UE-Asset-Atlas-SidePanel-Windows.zip",
                        "application/zip",
                        &bytes,
                    );
                    return;
                }
                Err(e) => {
                    let msg = format!("{{\"ok\":false,\"message\":\"{}\"}}", json_escape(&e.to_string()));
                    write_http(&mut stream, "500 Internal Server Error", "application/json; charset=utf-8", msg.as_bytes());
                    return;
                }
            },
            Err(err_json) => {
                write_http(&mut stream, "500 Internal Server Error", "application/json; charset=utf-8", err_json.as_bytes());
                return;
            }
        }
    }

    if path_only == "/__api/side_panel/install" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let mode = extract_json_string_field(&body_str, "mode").unwrap_or_default();
        let edge = extract_json_string_field(&body_str, "edge").unwrap_or_default();
        let side_ah = extract_json_bool_field(&body_str, "side_autohide");
        let install_yasb = extract_json_bool_field(&body_str, "install_yasb").unwrap_or(false);
        let start_yasb = extract_json_bool_field(&body_str, "start_yasb").unwrap_or(false);
        let start_daemon = extract_json_bool_field(&body_str, "start_daemon").unwrap_or(true);
        let mut args: Vec<&str> = vec!["-Action", "install"];
        if matches!(mode.as_str(), "always_visible" | "dock_autohide" | "stardesk_guard") {
            args.push("-Mode");
            args.push(mode.as_str());
        }
        if matches!(edge.as_str(), "left" | "right" | "top" | "bottom") {
            args.push("-Edge");
            args.push(edge.as_str());
        }
        if let Some(sa) = side_ah {
            args.push("-SideAutoHide");
            args.push(if sa { "true" } else { "false" });
        }
        if install_yasb {
            args.push("-InstallYasb");
        }
        if start_yasb {
            args.push("-StartYasb");
        }
        if start_daemon {
            args.push("-StartDaemon");
        }
        let body = run_side_panel_ctl(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/side_panel/configure" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body_str = String::from_utf8_lossy(&req_body).into_owned();
        let mode = extract_json_string_field(&body_str, "mode").unwrap_or_default();
        let edge = extract_json_string_field(&body_str, "edge").unwrap_or_default();
        let yasb_action = extract_json_string_field(&body_str, "yasb_action").unwrap_or_default();
        let daemon_action = extract_json_string_field(&body_str, "daemon_action").unwrap_or_default();
        let side_ah = extract_json_bool_field(&body_str, "side_autohide");
        let tb_ah = extract_json_bool_field(&body_str, "taskbar_autohide");
        let mut args: Vec<&str> = vec!["-Action", "configure"];
        if matches!(mode.as_str(), "always_visible" | "dock_autohide" | "stardesk_guard") {
            args.push("-Mode");
            args.push(mode.as_str());
        }
        if matches!(edge.as_str(), "left" | "right" | "top" | "bottom") {
            args.push("-Edge");
            args.push(edge.as_str());
        }
        if let Some(sa) = side_ah {
            args.push("-SideAutoHide");
            args.push(if sa { "true" } else { "false" });
        }
        if let Some(ta) = tb_ah {
            args.push("-TaskbarAutoHide");
            args.push(if ta { "true" } else { "false" });
        }
        if matches!(yasb_action.as_str(), "install" | "start" | "stop" | "reload" | "enable-autostart" | "disable-autostart") {
            args.push("-YasbAction");
            args.push(yasb_action.as_str());
        }
        if matches!(daemon_action.as_str(), "start" | "stop" | "restart") {
            args.push("-DaemonAction");
            args.push(daemon_action.as_str());
        }
        let body = run_side_panel_ctl(&root, &args);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/side_panel/uninstall" {
        if method != "POST" {
            write_http(&mut stream, "405 Method Not Allowed", "application/json; charset=utf-8", b"{\"ok\":false,\"message\":\"POST only\"}");
            return;
        }
        let root = state.lock().unwrap().repo_root.clone();
        let body = run_side_panel_ctl(&root, &["-Action", "uninstall"]);
        write_http(&mut stream, "200 OK", "application/json; charset=utf-8", body.as_bytes());
        return;
    }

    if path_only == "/__api/auto_update_setting" {
        if query.contains("enabled=1") || query.contains("enabled=true") {
            set_auto_update_enabled(true);
            let repo_root = state.lock().unwrap().repo_root.clone();
            spawn_blender_bridge_self_heal(repo_root);
        } else if query.contains("enabled=0") || query.contains("enabled=false") {
            set_auto_update_enabled(false);
        }
        let enabled = is_auto_update_enabled();
        let body = format!("{{\"ok\":true,\"auto_update\":{enabled}}}");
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
                vec![0; pixel_count]
            }
        } else {
            vec![0; pixel_count]
        }
    } else {
        vec![0; pixel_count]
    };

    let mut tri_mask = vec![0u8; pixel_count];
    let wf = width as f32;
    let hf = height as f32;
    for t in &tris {
        let ax = t[0] * wf;
        let ay = (1.0 - t[1]) * hf;
        let bx = t[2] * wf;
        let by = (1.0 - t[3]) * hf;
        let cx = t[4] * wf;
        let cy = (1.0 - t[5]) * hf;

        let min_x = ax.min(bx).min(cx).floor().max(0.0) as usize;
        let max_x = ax.max(bx).max(cx).ceil().min(wf - 1.0) as usize;
        let min_y = ay.min(by).min(cy).floor().max(0.0) as usize;
        let max_y = ay.max(by).max(cy).ceil().min(hf - 1.0) as usize;

        let area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
        if area.abs() < 1e-6 {
            continue;
        }
        let inv_area = 1.0 / area;

        for py in min_y..=max_y {
            let ppy = py as f32 + 0.5;
            for px in min_x..=max_x {
                let ppx = px as f32 + 0.5;
                let w0 = ((bx - ppx) * (cy - ppy) - (by - ppy) * (cx - ppx)) * inv_area;
                let w1 = ((cx - ppx) * (ay - ppy) - (cy - ppy) * (ax - ppx)) * inv_area;
                let w2 = 1.0 - w0 - w1;
                if w0 >= -1e-4 && w1 >= -1e-4 && w2 >= -1e-4 {
                    tri_mask[py * width + px] = 1;
                }
            }
        }
    }

    if pad_px > 0 {
        let mut padded = tri_mask.clone();
        for _ in 0..pad_px {
            let prev = padded.clone();
            for y in 0..height {
                for x in 0..width {
                    let idx = y * width + x;
                    if prev[idx] == 1 {
                        continue;
                    }
                    let mut hit = false;
                    for dy in -1i32..=1 {
                        for dx in -1i32..=1 {
                            let nx = x as i32 + dx;
                            let ny = y as i32 + dy;
                            if nx >= 0 && ny >= 0 && (nx as usize) < width && (ny as usize) < height {
                                if prev[(ny as usize) * width + (nx as usize)] == 1 {
                                    hit = true;
                                    break;
                                }
                            }
                        }
                        if hit {
                            break;
                        }
                    }
                    if hit {
                        padded[idx] = 1;
                    }
                }
            }
        }
        tri_mask = padded;
    }

    match mode.as_str() {
        "ADD_WHITE" => {
            for i in 0..pixel_count {
                if tri_mask[i] == 1 {
                    mask[i] = 1;
                }
            }
        }
        "SUB_BLACK" => {
            for i in 0..pixel_count {
                if tri_mask[i] == 1 {
                    mask[i] = 0;
                }
            }
        }
        _ => {
            mask = tri_mask;
        }
    }

    let mut out_bytes = vec![0u8; pixel_count * 16];
    let white_px: [u8; 16] = [
        0x00, 0x00, 0x80, 0x3F,
        0x00, 0x00, 0x80, 0x3F,
        0x00, 0x00, 0x80, 0x3F,
        0x00, 0x00, 0x80, 0x3F,
    ];
    let black_px: [u8; 16] = [
        0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x80, 0x3F,
    ];
    for (i, &m) in mask.iter().enumerate() {
        let src = if m == 1 { &white_px } else { &black_px };
        out_bytes[i * 16..(i + 1) * 16].copy_from_slice(src);
    }

    if let Err(e) = fs::write(&out_path, &out_bytes) {
        eprintln!("Failed to write mask output: {e}");
        return 1;
    }
    0
}

fn auto_update_settings_path() -> PathBuf {
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    base.join("UEAssetAtlas").join("auto_update.json")
}

fn is_auto_update_enabled() -> bool {
    let p = auto_update_settings_path();
    if let Ok(txt) = fs::read_to_string(&p) {
        if txt.contains("\"enabled\":false") || txt.contains("\"enabled\": false") {
            return false;
        }
    }
    true
}

fn set_auto_update_enabled(enabled: bool) {
    let p = auto_update_settings_path();
    if let Some(parent) = p.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let _ = fs::write(&p, format!("{{\"enabled\":{enabled}}}"));
}

fn file_needs_sync(src: &Path, dst: &Path) -> bool {
    if !src.is_file() {
        return false;
    }
    if !dst.is_file() {
        return true;
    }
    let (Ok(sm), Ok(dm)) = (fs::metadata(src), fs::metadata(dst)) else {
        return true;
    };
    if sm.len() != dm.len() {
        return true;
    }
    if let (Ok(st), Ok(dt)) = (sm.modified(), dm.modified()) {
        return st > dt;
    }
    false
}

fn spawn_blender_bridge_self_heal(repo_root: PathBuf) {
    thread::spawn(move || {
        let appdata = match std::env::var("APPDATA") {
            Ok(v) if !v.is_empty() => PathBuf::from(v),
            _ => return,
        };
        let pf = std::env::var("ProgramFiles").unwrap_or_else(|_| r"C:\Program Files".to_string());
        let blender_pf = PathBuf::from(pf).join("Blender Foundation");
        let src_blender = repo_root.join("Integrations").join("Blender");
        let src_sp_mode = src_blender.join("substance_painter_mode.py");
        let src_mcp = src_blender.join("blender_game_mcp_bridge.py");
        let src_export = src_blender.join("substance_painter_export.py");

        let mut needs_sync = false;
        if let Ok(entries) = fs::read_dir(&blender_pf) {
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().to_string();
                if let Some(ver) = name.strip_prefix("Blender ") {
                    let ver_dir = appdata.join("Blender Foundation").join("Blender").join(ver);
                    let addons_dir = ver_dir.join("scripts").join("addons");
                    let sp_mode = addons_dir.join("substance_painter_mode.py");
                    let mcp_bridge = addons_dir.join("blender_game_mcp_bridge.py");
                    let sp_export = addons_dir.join("substance_painter_export.py");
                    let bootstrap = ver_dir.join("scripts").join("startup").join("ue_atlas_auto_bootstrap.py");
                    let watch_missing = fs::read_to_string(&bootstrap)
                        .map(|s| !s.contains("_ue_atlas_watch_hot_reload"))
                        .unwrap_or(true);
                    if file_needs_sync(&src_sp_mode, &sp_mode)
                        || file_needs_sync(&src_mcp, &mcp_bridge)
                        || file_needs_sync(&src_export, &sp_export)
                        || watch_missing
                    {
                        needs_sync = true;
                        break;
                    }
                }
            }
        }
        if needs_sync || is_auto_update_enabled() {
            let _ = run_install_plugins(&repo_root, "all");
        }
    });
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() >= 3 && args[1] == "--bake-uv-mask" {
        let code = run_uv_mask_bake(&args[2]);
        std::process::exit(code);
    }

    let repo_root = find_repo_root();
    let roblox_state = Arc::new(Mutex::new(RobloxBridgeState::new()));
    spawn_roblox_bridge_hub(repo_root.clone(), Arc::clone(&roblox_state));
    spawn_blender_bridge_self_heal(repo_root.clone());
    let state = Arc::new(Mutex::new(AppState {
        repo_root: repo_root.clone(),
        ocean_proc: None,
        roblox: Arc::clone(&roblox_state),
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




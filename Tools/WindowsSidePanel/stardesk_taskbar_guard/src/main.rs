#![cfg_attr(not(test), windows_subsystem = "windows")]

use std::ffi::c_void;
use std::path::PathBuf;
use std::ptr;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

type HWND = *mut c_void;
type HDESK = *mut c_void;
type HANDLE = *mut c_void;
type HKEY = *mut c_void;
type HINSTANCE = *mut c_void;
type LRESULT = isize;
type WPARAM = usize;
type LPARAM = isize;
type BOOL = i32;

const ABS_AUTOHIDE: isize = 1;
const ABS_NORMAL: isize = 0;
const DWMWA_CLOAKED: u32 = 14;
const ABM_GETSTATE: u32 = 4;
const ABM_SETSTATE: u32 = 10;
const AF_INET: u32 = 2;
const UDP_TABLE_OWNER_PID: i32 = 1;
const ERROR_INSUFFICIENT_BUFFER: u32 = 122;
const SWP_NOSIZE: u32 = 0x0001;
const SWP_NOMOVE: u32 = 0x0002;
const SWP_NOACTIVATE: u32 = 0x0010;
const MONITOR_DEFAULTTONEAREST: u32 = 2;

#[repr(C)]
#[derive(Copy, Clone, Debug)]
pub struct RECT {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

#[repr(C)]
struct MONITORINFO {
    cb_size: u32,
    rc_monitor: RECT,
    rc_work: RECT,
    dw_flags: u32,
}

#[repr(C)]
struct APPBARDATA {
    cb_size: u32,
    hwnd: HWND,
    u_callback_message: u32,
    u_edge: u32,
    rc: RECT,
    l_param: isize,
}

#[repr(C)]
struct MSG {
    hwnd: HWND,
    message: u32,
    w_param: WPARAM,
    l_param: LPARAM,
    time: u32,
    pt: POINT,
}

#[repr(C)]
#[derive(Copy, Clone, Debug)]
pub struct POINT {
    pub x: i32,
    pub y: i32,
}

#[repr(C)]
struct WNDCLASSEXW {
    cb_size: u32,
    style: u32,
    lpfn_wnd_proc: unsafe extern "system" fn(HWND, u32, WPARAM, LPARAM) -> LRESULT,
    cb_cls_extra: i32,
    cb_wnd_extra: i32,
    h_instance: HINSTANCE,
    h_icon: *mut c_void,
    h_cursor: *mut c_void,
    hbr_background: *mut c_void,
    lpsz_menu_name: *const u16,
    lpsz_class_name: *const u16,
    h_icon_sm: *mut c_void,
}

#[repr(C)]
struct PROCESSENTRY32W {
    dw_size: u32,
    cnt_usage: u32,
    th32_process_id: u32,
    th32_default_heap_id: usize,
    th32_module_id: u32,
    cnt_threads: u32,
    th32_parent_process_id: u32,
    pc_pri_class_base: i32,
    dw_flags: u32,
    sz_exe_file: [u16; 260],
}

#[repr(C)]
struct EnumWindowContext<'a> {
    pids: &'a [u32],
    found_visible: bool,
}

#[repr(C)]
#[derive(Copy, Clone)]
struct MIB_UDPROW_OWNER_PID {
    dw_local_addr: u32,
    dw_local_port: u32,
    dw_owning_pid: u32,
}

#[link(name = "iphlpapi")]
extern "system" {
    fn GetExtendedUdpTable(
        p_udp_table: *mut c_void,
        pdw_size: *mut u32,
        b_order: BOOL,
        ul_af: u32,
        table_class: i32,
        reserved: u32,
    ) -> u32;
}

#[link(name = "gdi32")]
extern "system" {
    fn CreateRectRgn(x1: i32, y1: i32, x2: i32, y2: i32) -> *mut c_void;
    fn DeleteObject(ho: *mut c_void) -> BOOL;
}

#[link(name = "user32")]
extern "system" {
    fn OpenDesktopW(lpsz_desktop: *const u16, dw_flags: u32, f_inherit: BOOL, dw_desired_access: u32) -> HDESK;
    fn SetThreadDesktop(h_desktop: HDESK) -> BOOL;
    fn CloseDesktop(h_desktop: HDESK) -> BOOL;
    fn FindWindowW(lp_class_name: *const u16, lp_window_name: *const u16) -> HWND;
    fn GetWindowRect(hwnd: HWND, lp_rect: *mut RECT) -> BOOL;
    fn IsWindowVisible(hwnd: HWND) -> BOOL;
    fn EnumWindows(lp_enum_func: unsafe extern "system" fn(HWND, LPARAM) -> BOOL, l_param: LPARAM) -> BOOL;
    fn GetWindowThreadProcessId(hwnd: HWND, lpdw_process_id: *mut u32) -> u32;
    fn GetClassNameW(hwnd: HWND, lp_class_name: *mut u16, n_max_count: i32) -> i32;
    fn SetProcessDpiAwarenessContext(value: isize) -> isize;
    fn SetWindowRgn(hwnd: HWND, hrgn: *mut c_void, b_redraw: BOOL) -> i32;
    fn SetTimer(hwnd: HWND, n_id_event: usize, u_elapse: u32, lp_timer_func: *const c_void) -> usize;
    fn KillTimer(hwnd: HWND, u_id_event: usize) -> BOOL;
    fn DefWindowProcW(hwnd: HWND, msg: u32, w_param: WPARAM, l_param: LPARAM) -> LRESULT;
    fn RegisterClassExW(lp_wnd_class: *const WNDCLASSEXW) -> u16;
    fn CreateWindowExW(
        dw_ex_style: u32,
        lp_class_name: *const u16,
        lp_window_name: *const u16,
        dw_style: u32,
        x: i32,
        y: i32,
        n_width: i32,
        n_height: i32,
        hwnd_parent: HWND,
        h_menu: *mut c_void,
        h_instance: HINSTANCE,
        lp_param: *mut c_void,
    ) -> HWND;
    fn GetMessageW(lp_msg: *mut MSG, hwnd: HWND, w_msg_filter_min: u32, w_msg_filter_max: u32) -> BOOL;
    fn TranslateMessage(lp_msg: *const MSG) -> BOOL;
    fn DispatchMessageW(lp_msg: *const MSG) -> LRESULT;
    fn PostQuitMessage(n_exit_code: i32);
    fn GetCursorPos(lp_point: *mut POINT) -> BOOL;
    fn ShowWindow(hwnd: HWND, n_cmd_show: i32) -> BOOL;
    fn SetWindowPos(hwnd: HWND, hwnd_insert_after: HWND, x: i32, y: i32, cx: i32, cy: i32, u_flags: u32) -> BOOL;
    fn GetForegroundWindow() -> HWND;
    fn MonitorFromWindow(hwnd: HWND, dw_flags: u32) -> HANDLE;
    fn GetMonitorInfoW(h_monitor: HANDLE, lpmi: *mut MONITORINFO) -> BOOL;
}

#[link(name = "dwmapi")]
extern "system" {
    fn DwmGetWindowAttribute(hwnd: HWND, dw_attribute: u32, pv_attribute: *mut c_void, cb_attribute: u32) -> i32;
}

#[link(name = "shell32")]
extern "system" {
    fn SHAppBarMessage(dw_message: u32, p_data: *mut APPBARDATA) -> usize;
}

#[link(name = "kernel32")]
extern "system" {
    fn CreateMutexW(lp_mutex_attributes: *mut c_void, b_initial_owner: BOOL, lp_name: *const u16) -> HANDLE;
    fn GetLastError() -> u32;
    fn CloseHandle(h_object: HANDLE) -> BOOL;
    fn CreateToolhelp32Snapshot(dw_flags: u32, th32_process_id: u32) -> HANDLE;
    fn Process32FirstW(h_snapshot: HANDLE, lppe: *mut PROCESSENTRY32W) -> BOOL;
    fn Process32NextW(h_snapshot: HANDLE, lppe: *mut PROCESSENTRY32W) -> BOOL;
    fn GetModuleFileNameW(h_module: HINSTANCE, lp_filename: *mut u16, n_size: u32) -> u32;
    fn AttachConsole(dw_process_id: u32) -> BOOL;
    fn GetStdHandle(n_std_handle: u32) -> HANDLE;
    fn WriteFile(
        h_file: HANDLE,
        lp_buffer: *const u8,
        n_number_of_bytes_to_write: u32,
        lp_number_of_bytes_written: *mut u32,
        lp_overlapped: *mut c_void,
    ) -> BOOL;
}

#[link(name = "advapi32")]
extern "system" {
    fn RegOpenKeyExW(h_key: HKEY, lp_sub_key: *const u16, ul_options: u32, sam_desired: u32, phk_result: *mut HKEY) -> i32;
    fn RegSetValueExW(h_key: HKEY, lp_value_name: *const u16, reserved: u32, dw_type: u32, lp_data: *const u8, cb_data: u32) -> i32;
    fn RegQueryValueExW(h_key: HKEY, lp_value_name: *const u16, lp_reserved: *mut u32, lp_type: *mut u32, lp_data: *mut u8, lpcb_data: *mut u32) -> i32;
    fn RegCloseKey(h_key: HKEY) -> i32;
}

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn write_stdout(text: &str) {
    unsafe {
        let mut handle = GetStdHandle(0xFFFFFFF5); // STD_OUTPUT_HANDLE = ((DWORD)-11)
        if handle.is_null() || handle as usize == usize::MAX {
            let _ = AttachConsole(0xFFFFFFFF); // ATTACH_PARENT_PROCESS
            handle = GetStdHandle(0xFFFFFFF5);
        }
        if !handle.is_null() && handle as usize != usize::MAX {
            let bytes = text.as_bytes();
            let mut written: u32 = 0;
            WriteFile(handle, bytes.as_ptr(), bytes.len() as u32, &mut written, ptr::null_mut());
        }
    }
}

pub fn is_stardesk_target_exe(exe_name: &str) -> bool {
    let lower = exe_name.trim().to_ascii_lowercase();
    lower.contains("stardesk") && lower != "stardesk_taskbar_guard.exe"
}

/// Identifies helper processes that only run during an active StarDesk streaming/terminal session,
/// distinguishing them from 24/7 idle background daemons (StarDeskService, StarDeskServer, StarDeskHealthd, tray-only StarDesk).
pub fn is_active_streaming_exe(exe_name: &str) -> bool {
    let lower = exe_name.trim().to_ascii_lowercase();
    lower == "stardesk-mux.exe" || lower == "stardesk-ptybridge.exe"
}

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
pub enum GuardMode {
    StarDeskGuard,
    AlwaysVisible,
    DockAutoHide,
}

impl GuardMode {
    pub fn parse(raw: &str) -> Self {
        match raw.trim().to_ascii_lowercase().as_str() {
            "always_visible" => GuardMode::AlwaysVisible,
            "dock_autohide" => GuardMode::DockAutoHide,
            _ => GuardMode::StarDeskGuard,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            GuardMode::StarDeskGuard => "stardesk_guard",
            GuardMode::AlwaysVisible => "always_visible",
            GuardMode::DockAutoHide => "dock_autohide",
        }
    }
}

/// Desired taskbar auto-hide policy:
/// - `stardesk_guard`: auto-hide when StarDesk is inactive, always-visible when active
/// - `always_visible`: always-visible
/// - `dock_autohide`: always auto-hide
pub fn desired_autohide_for_mode(mode: GuardMode, session_active: bool) -> bool {
    match mode {
        GuardMode::AlwaysVisible => false,
        GuardMode::DockAutoHide => true,
        GuardMode::StarDeskGuard => !session_active,
    }
}

pub fn desired_autohide(session_active: bool) -> bool {
    desired_autohide_for_mode(GuardMode::StarDeskGuard, session_active)
}

pub fn parse_policy_mode(json_text: &str) -> GuardMode {
    let lower = json_text.to_ascii_lowercase();
    if lower.contains("\"always_visible\"") {
        GuardMode::AlwaysVisible
    } else if lower.contains("\"dock_autohide\"") {
        GuardMode::DockAutoHide
    } else {
        GuardMode::StarDeskGuard
    }
}

pub fn parse_policy_settings(json_text: &str) -> (GuardMode, bool) {
    let mode = parse_policy_mode(json_text);
    let compact: String = json_text.chars().filter(|c| !c.is_whitespace()).collect();
    let lower = compact.to_ascii_lowercase();
    let side_autohide = !lower.contains("\"sideautohide\":false");
    (mode, side_autohide)
}

pub fn parse_policy_skip_ai_limit(json_text: &str) -> bool {
    let compact: String = json_text.chars().filter(|c| !c.is_whitespace()).collect();
    let lower = compact.to_ascii_lowercase();
    !lower.contains("\"stardeskskipailimit\":false")
}

fn policy_file_path() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    base.join("StarDeskTaskbarGuard").join("policy.json")
}

fn read_policy_settings() -> (GuardMode, bool) {
    let path = policy_file_path();
    match std::fs::read_to_string(&path) {
        Ok(raw) => parse_policy_settings(&raw),
        Err(_) => (GuardMode::StarDeskGuard, true),
    }
}

fn write_policy_settings(mode: GuardMode, side_autohide: Option<bool>) -> Result<(GuardMode, bool), String> {
    let path = policy_file_path();
    let existing = std::fs::read_to_string(&path).unwrap_or_default();
    let (_, cur_side) = if existing.is_empty() {
        (GuardMode::StarDeskGuard, true)
    } else {
        parse_policy_settings(&existing)
    };
    let skip_ai = if existing.is_empty() {
        true
    } else {
        parse_policy_skip_ai_limit(&existing)
    };
    let next_side = side_autohide.unwrap_or(cur_side);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let payload = format!(
        "{{\n  \"mode\": \"{}\",\n  \"starDeskSkipAiLimit\": {},\n  \"sideAutoHide\": {}\n}}\n",
        mode.as_str(),
        skip_ai,
        next_side
    );
    let tmp = path.with_extension("json.tmp");
    std::fs::write(&tmp, payload.as_bytes()).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &path).map_err(|e| e.to_string())?;
    Ok((mode, next_side))
}

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
pub enum TaskbarEdge {
    Left,
    Top,
    Right,
    Bottom,
}

impl TaskbarEdge {
    pub fn as_str(self) -> &'static str {
        match self {
            TaskbarEdge::Left => "left",
            TaskbarEdge::Top => "top",
            TaskbarEdge::Right => "right",
            TaskbarEdge::Bottom => "bottom",
        }
    }

    pub fn from_settings_byte(val: u8) -> Option<Self> {
        match val {
            0 => Some(TaskbarEdge::Left),
            1 => Some(TaskbarEdge::Top),
            2 => Some(TaskbarEdge::Right),
            3 => Some(TaskbarEdge::Bottom),
            _ => None,
        }
    }
}

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
pub struct ReconcileInput {
    pub mode: GuardMode,
    pub side_autohide: bool,
    pub session_active: bool,
    pub edge: TaskbarEdge,
    pub current_autohide: bool,
    pub raw_state: i32,
    pub reg_autohide_matches: bool,
    pub force: bool,
    pub already_synced_same_target: bool,
    pub in_settingchange_cooldown: bool,
    pub external_override_paused: bool,
}

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
pub struct ReconcilePlan {
    pub effective_want_autohide: bool,
    pub enforce_state: bool,
    pub sync_registry: bool,
    pub call_abm_setstate: bool,
    pub enable_side_rgn_autohide: bool,
}

/// Computes an idempotent reconciliation plan that never loops `ABM_SETSTATE` on Windows 11
/// side taskbars (`Settings[12] != 3` where `ABM_GETSTATE == 0`) and avoids overwriting user/YASB
/// side-taskbar visibility when `sideAutoHide` is disabled.
pub fn plan_reconcile(input: ReconcileInput) -> ReconcilePlan {
    let is_side_edge = input.edge != TaskbarEdge::Bottom;
    let (effective_want_autohide, enforce_state) = match input.mode {
        GuardMode::AlwaysVisible => (false, true),
        GuardMode::DockAutoHide => {
            if is_side_edge && !input.side_autohide {
                (false, false)
            } else {
                (true, true)
            }
        }
        GuardMode::StarDeskGuard => {
            if input.session_active {
                (false, true)
            } else if is_side_edge && !input.side_autohide {
                (false, false)
            } else if input.external_override_paused && !input.force {
                // Respect manual/YASB taskbar visibility change during this idle StarDesk window.
                (false, false)
            } else {
                (true, true)
            }
        }
    };

    let enable_side_rgn_autohide = input.side_autohide
        && effective_want_autohide
        && (is_side_edge || input.raw_state == 0);

    if !enforce_state {
        return ReconcilePlan {
            effective_want_autohide,
            enforce_state: false,
            sync_registry: false,
            call_abm_setstate: false,
            enable_side_rgn_autohide,
        };
    }

    if input.in_settingchange_cooldown && !input.force {
        return ReconcilePlan {
            effective_want_autohide,
            enforce_state: true,
            sync_registry: false,
            call_abm_setstate: false,
            enable_side_rgn_autohide,
        };
    }

    if is_side_edge {
        let sync_registry = input.force || !input.reg_autohide_matches;
        // Windows 11 returns ABM_GETSTATE == 0 on side taskbars regardless of Settings[8];
        // never invoke ABM_SETSTATE in a retry loop on side edges.
        let call_abm_setstate = !effective_want_autohide
            && input.current_autohide
            && !input.already_synced_same_target;
        return ReconcilePlan {
            effective_want_autohide,
            enforce_state: true,
            sync_registry,
            call_abm_setstate,
            enable_side_rgn_autohide,
        };
    }

    let sync_registry = input.force || !input.reg_autohide_matches;
    let state_mismatch = input.current_autohide != effective_want_autohide;
    let call_abm_setstate = if input.force || !input.reg_autohide_matches {
        true
    } else if state_mismatch {
        !input.already_synced_same_target
    } else {
        false
    };

    ReconcilePlan {
        effective_want_autohide,
        enforce_state: true,
        sync_registry,
        call_abm_setstate,
        enable_side_rgn_autohide,
    }
}

pub fn detect_edge_from_rects(tray: &RECT, monitor: &RECT) -> TaskbarEdge {
    let w = (tray.right - tray.left).abs();
    let h = (tray.bottom - tray.top).abs();
    if w < h {
        let dist_left = (tray.left - monitor.left).abs();
        let dist_right = (monitor.right - tray.right).abs();
        if dist_left <= dist_right {
            TaskbarEdge::Left
        } else {
            TaskbarEdge::Right
        }
    } else {
        let dist_top = (tray.top - monitor.top).abs();
        let dist_bottom = (monitor.bottom - tray.bottom).abs();
        if dist_top <= dist_bottom {
            TaskbarEdge::Top
        } else {
            TaskbarEdge::Bottom
        }
    }
}

pub fn should_reveal_side_taskbar(
    cursor: &POINT,
    tray: &RECT,
    monitor: &RECT,
    edge: TaskbarEdge,
    currently_visible: bool,
    threshold_px: i32,
) -> bool {
    let near_edge = match edge {
        TaskbarEdge::Left => {
            cursor.x <= monitor.left + threshold_px
                && cursor.y >= monitor.top
                && cursor.y <= monitor.bottom
        }
        TaskbarEdge::Right => {
            cursor.x >= monitor.right - 1 - threshold_px
                && cursor.y >= monitor.top
                && cursor.y <= monitor.bottom
        }
        TaskbarEdge::Top => {
            cursor.y <= monitor.top + threshold_px
                && cursor.x >= monitor.left
                && cursor.x <= monitor.right
        }
        TaskbarEdge::Bottom => {
            cursor.y >= monitor.bottom - 1 - threshold_px
                && cursor.x >= monitor.left
                && cursor.x <= monitor.right
        }
    };
    if near_edge {
        return true;
    }
    if currently_visible {
        return cursor.x >= tray.left
            && cursor.x <= tray.right
            && cursor.y >= tray.top
            && cursor.y <= tray.bottom;
    }
    false
}

/// StarDesk active UDP video/input streaming binds multiple UDP endpoints (>= 2) on the server/client host.
pub fn is_udp_stream_active(udp_endpoint_count: usize) -> bool {
    udp_endpoint_count >= 2
}

fn count_stardesk_udp_endpoints(pids: &[u32]) -> usize {
    if pids.is_empty() {
        return 0;
    }
    unsafe {
        let mut size: u32 = 0;
        let first = GetExtendedUdpTable(
            ptr::null_mut(),
            &mut size,
            0,
            AF_INET,
            UDP_TABLE_OWNER_PID,
            0,
        );
        if (first != ERROR_INSUFFICIENT_BUFFER && first != 0) || size < 4 {
            return 0;
        }
        let mut buf = vec![0u8; size as usize + 64];
        let mut buf_size = buf.len() as u32;
        let rc = GetExtendedUdpTable(
            buf.as_mut_ptr() as *mut c_void,
            &mut buf_size,
            0,
            AF_INET,
            UDP_TABLE_OWNER_PID,
            0,
        );
        if rc != 0 || (buf_size as usize) < 4 {
            return 0;
        }
        let used_len = (buf_size as usize).min(buf.len());
        let num_entries = u32::from_ne_bytes([buf[0], buf[1], buf[2], buf[3]]) as usize;
        let row_size = std::mem::size_of::<MIB_UDPROW_OWNER_PID>();
        let max_rows = (used_len.saturating_sub(4)) / row_size;
        let count_rows = num_entries.min(max_rows);
        let base_ptr = buf.as_ptr().add(4) as *const MIB_UDPROW_OWNER_PID;
        let mut matched = 0usize;
        for i in 0..count_rows {
            let row = ptr::read_unaligned(base_ptr.add(i));
            if pids.contains(&row.dw_owning_pid) {
                matched += 1;
            }
        }
        matched
    }
}

struct StarDeskInspection {
    all_pids: Vec<u32>,
    has_streaming_helper: bool,
}

fn inspect_stardesk_processes() -> StarDeskInspection {
    let mut all_pids = Vec::new();
    let mut has_streaming_helper = false;
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(0x00000002, 0); // TH32CS_SNAPPROCESS
        if !snapshot.is_null() && snapshot as usize != usize::MAX {
            let mut entry = PROCESSENTRY32W {
                dw_size: std::mem::size_of::<PROCESSENTRY32W>() as u32,
                cnt_usage: 0,
                th32_process_id: 0,
                th32_default_heap_id: 0,
                th32_module_id: 0,
                cnt_threads: 0,
                th32_parent_process_id: 0,
                pc_pri_class_base: 0,
                dw_flags: 0,
                sz_exe_file: [0; 260],
            };

            if Process32FirstW(snapshot, &mut entry) != 0 {
                loop {
                    let len = entry.sz_exe_file.iter().position(|&c| c == 0).unwrap_or(260);
                    let exe_name = String::from_utf16_lossy(&entry.sz_exe_file[..len]);
                    if is_stardesk_target_exe(&exe_name) {
                        all_pids.push(entry.th32_process_id);
                        if is_active_streaming_exe(&exe_name) {
                            has_streaming_helper = true;
                        }
                    }
                    if Process32NextW(snapshot, &mut entry) == 0 {
                        break;
                    }
                }
            }
            CloseHandle(snapshot);
        }
    }
    StarDeskInspection {
        all_pids,
        has_streaming_helper,
    }
}

unsafe extern "system" fn enum_stardesk_window_proc(hwnd: HWND, l_param: LPARAM) -> BOOL {
    if IsWindowVisible(hwnd) == 0 {
        return 1;
    }
    let ctx = &mut *(l_param as *mut EnumWindowContext<'_>);
    let mut pid: u32 = 0;
    GetWindowThreadProcessId(hwnd, &mut pid);
    if !ctx.pids.contains(&pid) {
        return 1;
    }

    let mut cloaked: u32 = 0;
    let hr = DwmGetWindowAttribute(
        hwnd,
        DWMWA_CLOAKED,
        &mut cloaked as *mut u32 as *mut c_void,
        std::mem::size_of::<u32>() as u32,
    );
    if hr == 0 && cloaked != 0 {
        return 1;
    }

    let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
    if GetWindowRect(hwnd, &mut r) != 0 {
        let w = r.right - r.left;
        let h = r.bottom - r.top;
        if w >= 100 && h >= 30 {
            ctx.found_visible = true;
            return 0; // Stop enumerating once an active visible window is found
        }
    }
    1
}

fn has_visible_stardesk_window(pids: &[u32]) -> bool {
    if pids.is_empty() {
        return false;
    }
    unsafe {
        let mut ctx = EnumWindowContext {
            pids,
            found_visible: false,
        };
        let desktop_w = to_wide("default");
        let h_desk = OpenDesktopW(desktop_w.as_ptr(), 0, 0, 0x01FF);
        if !h_desk.is_null() {
            let _ = SetThreadDesktop(h_desk);
        }
        EnumWindows(enum_stardesk_window_proc, &mut ctx as *mut EnumWindowContext<'_> as LPARAM);
        if !h_desk.is_null() {
            CloseDesktop(h_desk);
        }
        ctx.found_visible
    }
}

fn get_stardesk_pids() -> Vec<u32> {
    inspect_stardesk_processes().all_pids
}

static LAST_SESSION_STATE_WRITE: Mutex<Option<(bool, usize, Instant)>> = Mutex::new(None);

fn inspect_session_state() -> (bool, usize) {
    let info = inspect_stardesk_processes();
    let udp_count = count_stardesk_udp_endpoints(&info.all_pids);
    let active = info.has_streaming_helper
        || has_visible_stardesk_window(&info.all_pids)
        || is_udp_stream_active(udp_count);
    (active, udp_count)
}

fn is_stardesk_session_active() -> bool {
    inspect_session_state().0
}

fn write_session_state(active: bool, udp_count: usize) {
    let should_write = if let Ok(guard) = LAST_SESSION_STATE_WRITE.lock() {
        match *guard {
            Some((prev_active, prev_udp, last_at)) => {
                prev_active != active
                    || prev_udp != udp_count
                    || last_at.elapsed() >= Duration::from_secs(30)
            }
            None => true,
        }
    } else {
        true
    };
    if !should_write {
        return;
    }

    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    let dir = base.join("StarDeskTaskbarGuard");
    let _ = std::fs::create_dir_all(&dir);
    let target = dir.join("session_state.json");
    let tmp = dir.join("session_state.json.tmp");
    let now_ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let payload = format!(
        r#"{{"active":{},"udp":{},"updatedAtMs":{}}}"#,
        active, udp_count, now_ms
    );
    if std::fs::write(&tmp, payload.as_bytes()).is_ok() {
        let _ = std::fs::rename(&tmp, &target);
        if let Ok(mut guard) = LAST_SESSION_STATE_WRITE.lock() {
            *guard = Some((active, udp_count, Instant::now()));
        }
    }
}

fn is_daemon_running() -> bool {
    unsafe {
        let mutex_name_w = to_wide(r"Global\StarDeskTaskbarGuardDaemonMutex");
        let h_mutex = CreateMutexW(ptr::null_mut(), 0, mutex_name_w.as_ptr());
        if !h_mutex.is_null() {
            let exists = GetLastError() == 183; // ERROR_ALREADY_EXISTS
            CloseHandle(h_mutex);
            exists
        } else {
            false
        }
    }
}

fn sync_registry_taskbar(autohide: bool) -> bool {
    let mut changed = false;
    unsafe {
        let hkey_current_user = 0x80000001 as HKEY;
        let adv_key_w = to_wide(r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced");
        let mut h_adv = ptr::null_mut();
        if RegOpenKeyExW(hkey_current_user, adv_key_w.as_ptr(), 0, 0x0002 | 0x0001, &mut h_adv) == 0 {
            let val_name = to_wide("TaskbarAutoHide");
            let expected: u32 = if autohide { 1 } else { 0 };
            let mut cur_val: u32 = u32::MAX;
            let mut cb_adv: u32 = 4;
            let mut dw_type_adv: u32 = 0;
            let q_rc = RegQueryValueExW(
                h_adv,
                val_name.as_ptr(),
                ptr::null_mut(),
                &mut dw_type_adv,
                &mut cur_val as *mut u32 as *mut u8,
                &mut cb_adv,
            );
            if q_rc != 0 || cur_val != expected {
                if RegSetValueExW(h_adv, val_name.as_ptr(), 0, 4 /* REG_DWORD */, &expected as *const _ as *const u8, 4) == 0 {
                    changed = true;
                }
            }
            RegCloseKey(h_adv);
        }

        let stuck_key_w = to_wide(r"Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3");
        let mut h_stuck = ptr::null_mut();
        if RegOpenKeyExW(hkey_current_user, stuck_key_w.as_ptr(), 0, 0x0002 | 0x0001, &mut h_stuck) == 0 {
            let settings_w = to_wide("Settings");
            let mut buf = [0u8; 128];
            let mut cb = buf.len() as u32;
            let mut dw_type = 0u32;
            if RegQueryValueExW(h_stuck, settings_w.as_ptr(), ptr::null_mut(), &mut dw_type, buf.as_mut_ptr(), &mut cb) == 0 {
                if cb >= 9 {
                    let target_byte: u8 = if autohide { buf[8] | 1 } else { buf[8] & !1 };
                    if buf[8] != target_byte {
                        buf[8] = target_byte;
                        if RegSetValueExW(h_stuck, settings_w.as_ptr(), 0, dw_type, buf.as_ptr(), cb) == 0 {
                            changed = true;
                        }
                    }
                }
            }
            RegCloseKey(h_stuck);
        }
    }
    changed
}

static LAST_SELF_SET_AT: Mutex<Option<Instant>> = Mutex::new(None);

fn mark_self_set_now() {
    if let Ok(mut guard) = LAST_SELF_SET_AT.lock() {
        *guard = Some(Instant::now());
    }
}

fn is_in_settingchange_cooldown() -> bool {
    if let Ok(guard) = LAST_SELF_SET_AT.lock() {
        if let Some(t) = *guard {
            return t.elapsed() < Duration::from_millis(2_500);
        }
    }
    false
}

fn apply_appbar_state(autohide: bool) -> bool {
    unsafe {
        let desktop_w = to_wide("default");
        let h_desk = OpenDesktopW(desktop_w.as_ptr(), 0, 0, 0x01FF);
        if h_desk.is_null() {
            return false;
        }
        if SetThreadDesktop(h_desk) == 0 {
            CloseDesktop(h_desk);
            return false;
        }

        let tray_class_w = to_wide("Shell_TrayWnd");
        let hwnd = FindWindowW(tray_class_w.as_ptr(), ptr::null());
        let mut applied = false;
        if !hwnd.is_null() {
            let mut abd = APPBARDATA {
                cb_size: std::mem::size_of::<APPBARDATA>() as u32,
                hwnd,
                u_callback_message: 0,
                u_edge: 0,
                rc: RECT { left: 0, top: 0, right: 0, bottom: 0 },
                l_param: if autohide { ABS_AUTOHIDE } else { ABS_NORMAL },
            };
            mark_self_set_now();
            SHAppBarMessage(ABM_SETSTATE, &mut abd);
            applied = true;
        }
        CloseDesktop(h_desk);
        applied
    }
}

fn set_taskbar_state(autohide: bool) -> bool {
    let _ = sync_registry_taskbar(autohide);
    apply_appbar_state(autohide)
}

fn get_taskbar_state() -> (bool, i32) {
    unsafe {
        let desktop_w = to_wide("default");
        let h_desk = OpenDesktopW(desktop_w.as_ptr(), 0, 0, 0x01FF);
        if h_desk.is_null() {
            return (false, -1);
        }
        let _ = SetThreadDesktop(h_desk);
        let tray_class_w = to_wide("Shell_TrayWnd");
        let hwnd = FindWindowW(tray_class_w.as_ptr(), ptr::null());
        let mut auto_hide = false;
        let mut state = -1;
        if !hwnd.is_null() {
            let mut abd = APPBARDATA {
                cb_size: std::mem::size_of::<APPBARDATA>() as u32,
                hwnd,
                u_callback_message: 0,
                u_edge: 0,
                rc: RECT { left: 0, top: 0, right: 0, bottom: 0 },
                l_param: 0,
            };
            state = SHAppBarMessage(ABM_GETSTATE, &mut abd) as i32;
            auto_hide = (state & 1) != 0;
        }
        CloseDesktop(h_desk);
        (auto_hide, state)
    }
}

#[derive(Copy, Clone, Debug)]
struct RegistryTaskbarInfo {
    adv_autohide: Option<bool>,
    settings_byte8: Option<u8>,
    settings_byte12: Option<u8>,
}

fn read_registry_taskbar_info() -> RegistryTaskbarInfo {
    let mut info = RegistryTaskbarInfo {
        adv_autohide: None,
        settings_byte8: None,
        settings_byte12: None,
    };
    unsafe {
        let hkey_current_user = 0x80000001 as HKEY;
        let adv_key_w = to_wide(r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced");
        let mut h_adv = ptr::null_mut();
        if RegOpenKeyExW(hkey_current_user, adv_key_w.as_ptr(), 0, 0x0001 /* KEY_QUERY_VALUE */, &mut h_adv) == 0 {
            let val_name = to_wide("TaskbarAutoHide");
            let mut val: u32 = 0;
            let mut cb: u32 = 4;
            let mut dw_type: u32 = 0;
            if RegQueryValueExW(h_adv, val_name.as_ptr(), ptr::null_mut(), &mut dw_type, &mut val as *mut u32 as *mut u8, &mut cb) == 0 {
                info.adv_autohide = Some(val != 0);
            }
            RegCloseKey(h_adv);
        }

        let stuck_key_w = to_wide(r"Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3");
        let mut h_stuck = ptr::null_mut();
        if RegOpenKeyExW(hkey_current_user, stuck_key_w.as_ptr(), 0, 0x0001 /* KEY_QUERY_VALUE */, &mut h_stuck) == 0 {
            let settings_w = to_wide("Settings");
            let mut buf = [0u8; 128];
            let mut cb = buf.len() as u32;
            let mut dw_type = 0u32;
            if RegQueryValueExW(h_stuck, settings_w.as_ptr(), ptr::null_mut(), &mut dw_type, buf.as_mut_ptr(), &mut cb) == 0 {
                if cb >= 9 {
                    info.settings_byte8 = Some(buf[8]);
                }
                if cb >= 13 {
                    info.settings_byte12 = Some(buf[12]);
                }
            }
            RegCloseKey(h_stuck);
        }
    }
    info
}

fn is_registry_autohide_matching_info(info: &RegistryTaskbarInfo, autohide: bool) -> bool {
    let adv_ok = info.adv_autohide == Some(autohide);
    let stuck_ok = info
        .settings_byte8
        .map(|b| (b & 1) != 0)
        == Some(autohide);
    adv_ok && stuck_ok
}

fn resolve_current_taskbar_edge(reg_info: &RegistryTaskbarInfo) -> TaskbarEdge {
    if let Some(b12) = reg_info.settings_byte12 {
        if let Some(edge) = TaskbarEdge::from_settings_byte(b12) {
            return edge;
        }
    }
    unsafe {
        let tray_class_w = to_wide("Shell_TrayWnd");
        let tray_hwnd = FindWindowW(tray_class_w.as_ptr(), ptr::null());
        if !tray_hwnd.is_null() {
            if let Some((edge, _, _)) = get_tray_edge_and_rects(tray_hwnd) {
                return edge;
            }
        }
    }
    TaskbarEdge::Bottom
}

struct SideAutoHideTracker {
    last_hover_at: Option<Instant>,
    fast_timer: bool,
}

static SIDE_TRACKER: Mutex<SideAutoHideTracker> = Mutex::new(SideAutoHideTracker {
    last_hover_at: None,
    fast_timer: false,
});

fn get_tray_edge_and_rects(tray_hwnd: HWND) -> Option<(TaskbarEdge, RECT, RECT)> {
    unsafe {
        let mut tray = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        if GetWindowRect(tray_hwnd, &mut tray) == 0 {
            return None;
        }
        let hmon = MonitorFromWindow(tray_hwnd, MONITOR_DEFAULTTONEAREST);
        let mut mi = MONITORINFO {
            cb_size: std::mem::size_of::<MONITORINFO>() as u32,
            rc_monitor: RECT { left: 0, top: 0, right: 0, bottom: 0 },
            rc_work: RECT { left: 0, top: 0, right: 0, bottom: 0 },
            dw_flags: 0,
        };
        if hmon.is_null() || GetMonitorInfoW(hmon, &mut mi) == 0 {
            return None;
        }
        let edge = detect_edge_from_rects(&tray, &mi.rc_monitor);
        Some((edge, tray, mi.rc_monitor))
    }
}

fn is_taskbar_popup_class_name(cls: &str) -> bool {
    matches!(
        cls,
        "Shell_TrayWnd"
            | "Shell_SecondaryTrayWnd"
            | "NotifyIconOverflowWindow"
            | "TopLevelWindowForOverflowXamlIsland"
            | "Windows.UI.Core.CoreWindow"
            | "XamlExplorerHostPopupWindow"
            | "TaskListThumbnailWnd"
            | "#32768"
    )
}

fn is_shell_menu_focused(tray_hwnd: HWND) -> bool {
    unsafe {
        let fg = GetForegroundWindow();
        if fg.is_null() {
            return false;
        }
        if fg == tray_hwnd {
            return true;
        }
        let mut buf = [0u16; 128];
        let len = GetClassNameW(fg, buf.as_mut_ptr(), buf.len() as i32);
        if len <= 0 {
            return false;
        }
        let cls = String::from_utf16_lossy(&buf[..len as usize]);
        // Windows 11 Start Menu / Search / Quick Settings live in separate host processes
        if matches!(
            cls.as_str(),
            "Shell_TrayWnd"
                | "Shell_SecondaryTrayWnd"
                | "NotifyIconOverflowWindow"
                | "TopLevelWindowForOverflowXamlIsland"
                | "Windows.UI.Core.CoreWindow"
                | "XamlExplorerHostPopupWindow"
                | "TaskListThumbnailWnd"
        ) {
            return true;
        }
        let mut tray_pid: u32 = 0;
        let mut fg_pid: u32 = 0;
        GetWindowThreadProcessId(tray_hwnd, &mut tray_pid);
        GetWindowThreadProcessId(fg, &mut fg_pid);
        fg_pid != 0 && fg_pid == tray_pid && is_taskbar_popup_class_name(&cls)
    }
}

static SIDE_HIDDEN_BY_RGN: AtomicBool = AtomicBool::new(false);
static INITIAL_RGN_RESET: AtomicBool = AtomicBool::new(false);

unsafe fn log_side_event(msg: &str) {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA").map(PathBuf::from) {
        let p = dir.join("StarDeskTaskbarGuard").join("side_reveal.log");
        if let Ok(meta) = std::fs::metadata(&p) {
            if meta.len() > 131_072 {
                let _ = std::fs::write(&p, b"");
            }
        }
        let _ = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(p)
            .and_then(|mut f| {
                use std::io::Write;
                writeln!(f, "{}", msg)
            });
    }
}

unsafe fn set_tray_rgn_hidden(tray_hwnd: HWND, hide: bool) {
    if IsWindowVisible(tray_hwnd) == 0 {
        ShowWindow(tray_hwnd, 8 /* SW_SHOWNA */);
    }
    if hide {
        let rgn = CreateRectRgn(0, 0, 0, 0);
        let rc = if !rgn.is_null() {
            let r = SetWindowRgn(tray_hwnd, rgn, 1);
            if r == 0 { DeleteObject(rgn); } else { SIDE_HIDDEN_BY_RGN.store(true, Ordering::SeqCst); }
            r
        } else { -1 };
        log_side_event(&format!("HIDE rgn_rc={} vis={}", rc, IsWindowVisible(tray_hwnd)));
    } else {
        let rc = SetWindowRgn(tray_hwnd, ptr::null_mut(), 1);
        let sw = ShowWindow(tray_hwnd, 8 /* SW_SHOWNA */);
        let swp = SetWindowPos(
            tray_hwnd,
            -1isize as HWND,
            0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | 0x0040 /* SWP_SHOWWINDOW */,
        );
        SIDE_HIDDEN_BY_RGN.store(false, Ordering::SeqCst);
        log_side_event(&format!("SHOW rgn_rc={} sw={} swp={} vis={}", rc, sw, swp, IsWindowVisible(tray_hwnd)));
    }
}

fn tick_side_autohide(enable_side_rgn_autohide: bool, msg_hwnd: HWND) {
    unsafe {
        let tray_class_w = to_wide("Shell_TrayWnd");
        let tray_hwnd = FindWindowW(tray_class_w.as_ptr(), ptr::null());
        if tray_hwnd.is_null() {
            return;
        }

        let Some((edge, tray_rect, mon_rect)) = get_tray_edge_and_rects(tray_hwnd) else {
            return;
        };

        let currently_hidden = SIDE_HIDDEN_BY_RGN.load(Ordering::SeqCst);

        if !enable_side_rgn_autohide {
            let need_initial_clear = !INITIAL_RGN_RESET.swap(true, Ordering::SeqCst);
            if currently_hidden || IsWindowVisible(tray_hwnd) == 0 || need_initial_clear {
                set_tray_rgn_hidden(tray_hwnd, false);
            }
            if let Ok(mut tr) = SIDE_TRACKER.lock() {
                tr.last_hover_at = None;
                if tr.fast_timer && !msg_hwnd.is_null() {
                    SetTimer(msg_hwnd, 1, 3_000, ptr::null());
                    tr.fast_timer = false;
                }
            }
            return;
        }
        INITIAL_RGN_RESET.store(true, Ordering::SeqCst);

        if let Ok(mut tr) = SIDE_TRACKER.lock() {
            if !tr.fast_timer && !msg_hwnd.is_null() {
                SetTimer(msg_hwnd, 1, 120, ptr::null());
                tr.fast_timer = true;
            }
        }

        let mut pt = POINT { x: 0, y: 0 };
        let has_cursor = GetCursorPos(&mut pt) != 0;
        let menu_focused = is_shell_menu_focused(tray_hwnd);
        let currently_visible = !currently_hidden && IsWindowVisible(tray_hwnd) != 0;
        let hovered = menu_focused
            || (has_cursor && should_reveal_side_taskbar(&pt, &tray_rect, &mon_rect, edge, currently_visible, 10));

        if hovered {
            if let Ok(mut tr) = SIDE_TRACKER.lock() {
                tr.last_hover_at = Some(Instant::now());
            }
            if !currently_visible {
                set_tray_rgn_hidden(tray_hwnd, false);
            }
        } else if currently_visible {
            let grace_elapsed = if let Ok(tr) = SIDE_TRACKER.lock() {
                match tr.last_hover_at {
                    Some(t) => t.elapsed() >= Duration::from_millis(450),
                    None => true,
                }
            } else {
                true
            };
            if grace_elapsed {
                set_tray_rgn_hidden(tray_hwnd, true);
            }
        }
    }
}

struct ReconcileGuardState {
    last_context: Option<(GuardMode, bool, bool, TaskbarEdge)>,
    attempted_target: Option<(bool, TaskbarEdge)>,
    last_seen_reg_autohide: Option<bool>,
    external_override_paused: bool,
}

static RECONCILE_GUARD: Mutex<ReconcileGuardState> = Mutex::new(ReconcileGuardState {
    last_context: None,
    attempted_target: None,
    last_seen_reg_autohide: None,
    external_override_paused: false,
});

fn reset_reconcile_guard() {
    if let Ok(mut g) = RECONCILE_GUARD.lock() {
        g.attempted_target = None;
        g.external_override_paused = false;
    }
}

/// Enforces overlay AutoHide whenever StarDesk is inactive (under `stardesk_guard` mode) and
/// Always-Visible while an active StarDesk remote window/streaming session is present.
/// Prevents infinite `ABM_SETSTATE` loops on Windows 11 side taskbars and respects `sideAutoHide: false`.
fn reconcile_taskbar(force: bool) -> bool {
    reconcile_taskbar_with_msg(force, ptr::null_mut(), false)
}

fn reconcile_taskbar_with_msg(force: bool, msg_hwnd: HWND, from_settingchange: bool) -> bool {
    let (mode, side_autohide) = read_policy_settings();
    let (session_active, udp_count) = inspect_session_state();
    write_session_state(session_active, udp_count);
    let (current_autohide, raw_state) = get_taskbar_state();
    if raw_state < 0 {
        return false;
    }
    let reg_info = read_registry_taskbar_info();
    let edge = resolve_current_taskbar_edge(&reg_info);
    let reg_autohide_opt = reg_info.settings_byte8.map(|b| (b & 1) != 0);
    let context_key = (mode, side_autohide, session_active, edge);

    let (already_synced_same_target, external_override_paused) = if let Ok(mut g) = RECONCILE_GUARD.lock() {
        let context_changed = g.last_context != Some(context_key);
        if context_changed {
            g.last_context = Some(context_key);
            g.attempted_target = None;
            g.external_override_paused = false;
        } else if !force
            && mode == GuardMode::StarDeskGuard
            && !session_active
            && g.attempted_target.is_some()
            && !is_in_settingchange_cooldown()
        {
            if let (Some(prev), Some(curr)) = (g.last_seen_reg_autohide, reg_autohide_opt) {
                if prev && !curr {
                    g.external_override_paused = true;
                } else if !prev && curr {
                    g.external_override_paused = false;
                }
            }
        }
        if force {
            g.attempted_target = None;
            g.external_override_paused = false;
        }
        (g.attempted_target, g.external_override_paused)
    } else {
        (None, false)
    };

    let preliminary = plan_reconcile(ReconcileInput {
        mode,
        side_autohide,
        session_active,
        edge,
        current_autohide,
        raw_state,
        reg_autohide_matches: true,
        force,
        already_synced_same_target: false,
        in_settingchange_cooldown: false,
        external_override_paused,
    });
    let final_reg_matches = is_registry_autohide_matching_info(&reg_info, preliminary.effective_want_autohide);
    let same_target = already_synced_same_target == Some((preliminary.effective_want_autohide, edge));
    let in_cooldown = from_settingchange && is_in_settingchange_cooldown();

    let plan = plan_reconcile(ReconcileInput {
        mode,
        side_autohide,
        session_active,
        edge,
        current_autohide,
        raw_state,
        reg_autohide_matches: final_reg_matches,
        force,
        already_synced_same_target: same_target,
        in_settingchange_cooldown: in_cooldown,
        external_override_paused,
    });

    let mut changed = false;
    if plan.sync_registry {
        if sync_registry_taskbar(plan.effective_want_autohide) {
            changed = true;
        }
    }
    if plan.call_abm_setstate {
        if apply_appbar_state(plan.effective_want_autohide) {
            changed = true;
        }
        if let Ok(mut g) = RECONCILE_GUARD.lock() {
            g.attempted_target = Some((plan.effective_want_autohide, edge));
        }
    }
    if let Ok(mut g) = RECONCILE_GUARD.lock() {
        let updated_reg = if plan.sync_registry {
            Some(plan.effective_want_autohide)
        } else {
            reg_autohide_opt
        };
        g.last_seen_reg_autohide = updated_reg;
    }
    tick_side_autohide(plan.enable_side_rgn_autohide, msg_hwnd);
    changed
}

fn register_startup() {
    unsafe {
        let hkey_current_user = 0x80000001 as HKEY;
        let run_key_w = to_wide(r"Software\Microsoft\Windows\CurrentVersion\Run");
        let mut h_run = ptr::null_mut();
        if RegOpenKeyExW(hkey_current_user, run_key_w.as_ptr(), 0, 0x0002, &mut h_run) == 0 {
            let mut exe_path = [0u16; 1024];
            let len = GetModuleFileNameW(ptr::null_mut(), exe_path.as_mut_ptr(), 1024);
            if len > 0 {
                let val_name = to_wide("StarDeskTaskbarGuard");
                let byte_len = ((len + 1) * 2) as u32;
                RegSetValueExW(h_run, val_name.as_ptr(), 0, 1 /* REG_SZ */, exe_path.as_ptr() as *const u8, byte_len);
            }
            RegCloseKey(h_run);
        }
    }
}

unsafe extern "system" fn wnd_proc(hwnd: HWND, msg: u32, w_param: WPARAM, l_param: LPARAM) -> LRESULT {
    match msg {
        0x007E /* WM_DISPLAYCHANGE */ => {
            reset_reconcile_guard();
            reconcile_taskbar_with_msg(false, hwnd, false);
            0
        }
        0x001A /* WM_SETTINGCHANGE */ => {
            reconcile_taskbar_with_msg(false, hwnd, true);
            0
        }
        0x0113 /* WM_TIMER */ => {
            reconcile_taskbar_with_msg(false, hwnd, false);
            0
        }
        0x0010 /* WM_CLOSE */ => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w_param, l_param),
    }
}

#[link(name = "user32")]
extern "system" {
    fn PostMessageW(hwnd: HWND, msg: u32, w_param: WPARAM, l_param: LPARAM) -> BOOL;
}

fn stop_existing_daemon() -> bool {
    unsafe {
        let desktop_w = to_wide("default");
        let h_desk = OpenDesktopW(desktop_w.as_ptr(), 0, 0, 0x01FF);
        if !h_desk.is_null() {
            let _ = SetThreadDesktop(h_desk);
        }
        let class_name_w = to_wide("StarDeskGuardMessageClass");
        let title_w = to_wide("StarDeskGuardMessageWindow");
        let hwnd = FindWindowW(class_name_w.as_ptr(), title_w.as_ptr());
        let sent = if !hwnd.is_null() {
            PostMessageW(hwnd, 0x0010 /* WM_CLOSE */, 0, 0) != 0
        } else {
            false
        };
        if !h_desk.is_null() {
            CloseDesktop(h_desk);
        }
        sent
    }
}

fn is_yasb_installed_and_running() -> (bool, bool) {
    let pf = std::env::var_os("ProgramFiles")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\Program Files"));
    let la = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    let installed = pf.join("YASB").join("yasb.exe").is_file()
        || la.join("Programs").join("YASB").join("yasb.exe").is_file();
    let mut running = false;
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(0x00000002, 0);
        if !snapshot.is_null() && snapshot as usize != usize::MAX {
            let mut entry = PROCESSENTRY32W {
                dw_size: std::mem::size_of::<PROCESSENTRY32W>() as u32,
                cnt_usage: 0,
                th32_process_id: 0,
                th32_default_heap_id: 0,
                th32_module_id: 0,
                cnt_threads: 0,
                th32_parent_process_id: 0,
                pc_pri_class_base: 0,
                dw_flags: 0,
                sz_exe_file: [0; 260],
            };
            if Process32FirstW(snapshot, &mut entry) != 0 {
                loop {
                    let len = entry.sz_exe_file.iter().position(|&c| c == 0).unwrap_or(260);
                    let exe_name = String::from_utf16_lossy(&entry.sz_exe_file[..len]);
                    if exe_name.eq_ignore_ascii_case("yasb.exe") {
                        running = true;
                        break;
                    }
                    if Process32NextW(snapshot, &mut entry) == 0 {
                        break;
                    }
                }
            }
            CloseHandle(snapshot);
        }
    }
    (installed, running)
}

fn run_daemon() {
    unsafe {
        // Opt into Per-Monitor V2 DPI awareness so GetCursorPos and GetMonitorInfoW share physical coordinates
        let _ = SetProcessDpiAwarenessContext(-4isize);
        let desktop_w = to_wide("default");
        let h_desk = OpenDesktopW(desktop_w.as_ptr(), 0, 0, 0x01FF);
        if !h_desk.is_null() {
            let _ = SetThreadDesktop(h_desk);
        }
        // 1. Single instance mutex
        let mutex_name_w = to_wide(r"Global\StarDeskTaskbarGuardDaemonMutex");
        let h_mutex = CreateMutexW(ptr::null_mut(), 0, mutex_name_w.as_ptr());
        if !h_mutex.is_null() && GetLastError() == 183 /* ERROR_ALREADY_EXISTS */ {
            CloseHandle(h_mutex);
            return;
        }

        // 2. Register startup in registry (HKCU\...\Run)
        register_startup();

        // 3. Create hidden message-only window for OS broadcast messages and lightweight 3s timer
        let class_name_w = to_wide("StarDeskGuardMessageClass");
        let wnd_class = WNDCLASSEXW {
            cb_size: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: 0,
            lpfn_wnd_proc: wnd_proc,
            cb_cls_extra: 0,
            cb_wnd_extra: 0,
            h_instance: ptr::null_mut(),
            h_icon: ptr::null_mut(),
            h_cursor: ptr::null_mut(),
            hbr_background: ptr::null_mut(),
            lpsz_menu_name: ptr::null(),
            lpsz_class_name: class_name_w.as_ptr(),
            h_icon_sm: ptr::null_mut(),
        };

        RegisterClassExW(&wnd_class);

        let hwnd_message = -3isize as HWND;
        let window_title_w = to_wide("StarDeskGuardMessageWindow");
        let hwnd = CreateWindowExW(
            0,
            class_name_w.as_ptr(),
            window_title_w.as_ptr(),
            0,
            0, 0, 0, 0,
            hwnd_message,
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
        );

        // 5. Lightweight heartbeat timer (120ms when side-autohide active, else 3s)
        if !hwnd.is_null() {
            SetTimer(hwnd, 1, 3_000, ptr::null());
            reconcile_taskbar_with_msg(true, hwnd, false);
        }

        // 6. Message loop: idle ~0.00% CPU
        let mut msg = MSG {
            hwnd: ptr::null_mut(),
            message: 0,
            w_param: 0,
            l_param: 0,
            time: 0,
            pt: POINT { x: 0, y: 0 },
        };

        log_side_event(&format!("DAEMON_ENTER pid={}", std::process::id()));
        while GetMessageW(&mut msg, ptr::null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        log_side_event("DAEMON_EXIT");

        if !hwnd.is_null() {
            KillTimer(hwnd, 1);
        }
        if !h_mutex.is_null() {
            CloseHandle(h_mutex);
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() > 1 {
        let cmd = args[1].as_str();
        match cmd {
            "--status" => {
                let pids = get_stardesk_pids();
                let running = !pids.is_empty();
                let udp_count = count_stardesk_udp_endpoints(&pids);
                let session_active = is_stardesk_session_active();
                let (mode, side_autohide) = read_policy_settings();
                let (auto_hide, state) = get_taskbar_state();
                let reg_info = read_registry_taskbar_info();
                let edge = resolve_current_taskbar_edge(&reg_info);
                let daemon = is_daemon_running();
                let (yasb_installed, yasb_running) = is_yasb_installed_and_running();
                let pids_json: Vec<String> = pids.iter().map(|p| p.to_string()).collect();
                let b8 = reg_info.settings_byte8.map(|v| v.to_string()).unwrap_or_else(|| "null".to_string());
                let b12 = reg_info.settings_byte12.map(|v| v.to_string()).unwrap_or_else(|| "null".to_string());
                let reg_ah = reg_info.settings_byte8.map(|v| ((v & 1) != 0).to_string()).unwrap_or_else(|| "null".to_string());
                let json = format!(
                    r#"{{"ok":true,"mode":"{}","sideAutoHide":{},"edge":"{}","starDeskRunning":{},"starDeskSessionActive":{},"starDeskUdpEndpoints":{},"starDeskPids":[{}],"taskbarAutoHide":{},"taskbarRawState":{},"registryAutoHide":{},"settingsByte8":{},"settingsByte12":{},"daemonRunning":{},"yasbInstalled":{},"yasbRunning":{}}}"#,
                    mode.as_str(),
                    side_autohide,
                    edge.as_str(),
                    running,
                    session_active,
                    udp_count,
                    pids_json.join(","),
                    auto_hide,
                    state,
                    reg_ah,
                    b8,
                    b12,
                    daemon,
                    yasb_installed,
                    yasb_running
                );
                write_stdout(&json);
                return;
            }
            "--set-policy" => {
                let mode_arg = args.get(2).map(|s| s.as_str()).unwrap_or("always_visible");
                let mut side_opt: Option<bool> = None;
                let mut i = 3;
                while i < args.len() {
                    if args[i] == "--side-autohide" {
                        if let Some(val) = args.get(i + 1) {
                            let lv = val.trim().to_ascii_lowercase();
                            if matches!(lv.as_str(), "true" | "1" | "on" | "yes") {
                                side_opt = Some(true);
                            } else if matches!(lv.as_str(), "false" | "0" | "off" | "no") {
                                side_opt = Some(false);
                            }
                            i += 2;
                            continue;
                        }
                    }
                    i += 1;
                }
                let parsed_mode = GuardMode::parse(mode_arg);
                match write_policy_settings(parsed_mode, side_opt) {
                    Ok((m, sa)) => {
                        let modified = reconcile_taskbar(true);
                        let (auto_hide, state) = get_taskbar_state();
                        let json = format!(
                            r#"{{"ok":true,"action":"set_policy","mode":"{}","sideAutoHide":{},"modified":{},"autoHide":{},"state":{}}}"#,
                            m.as_str(),
                            sa,
                            modified,
                            auto_hide,
                            state
                        );
                        write_stdout(&json);
                    }
                    Err(e) => {
                        let json = format!(r#"{{"ok":false,"error":"{}"}}"#, e.replace('"', "\\\""));
                        write_stdout(&json);
                    }
                }
                return;
            }
            "--stop-daemon" => {
                let signaled = stop_existing_daemon();
                let json = format!(r#"{{"ok":true,"action":"stop_daemon","signaled":{}}}"#, signaled);
                write_stdout(&json);
                return;
            }
            "--enforce" => {
                let modified = reconcile_taskbar(true);
                let session_active = is_stardesk_session_active();
                let (auto_hide, state) = get_taskbar_state();
                let json = format!(
                    r#"{{"ok":true,"action":"enforce","modified":{},"starDeskSessionActive":{},"autoHide":{},"state":{}}}"#,
                    modified, session_active, auto_hide, state
                );
                write_stdout(&json);
                return;
            }
            "--autohide" => {
                let success = set_taskbar_state(true);
                let (auto_hide, state) = get_taskbar_state();
                let json = format!(
                    r#"{{"ok":true,"action":"autohide","success":{},"autoHide":{},"state":{}}}"#,
                    success, auto_hide, state
                );
                write_stdout(&json);
                return;
            }
            "--always-visible" => {
                let success = set_taskbar_state(false);
                let (auto_hide, state) = get_taskbar_state();
                let json = format!(
                    r#"{{"ok":true,"action":"always_visible","success":{},"autoHide":{},"state":{}}}"#,
                    success, auto_hide, state
                );
                write_stdout(&json);
                return;
            }
            "--daemon" => {
                run_daemon();
                return;
            }
            _ => {}
        }
    }

    run_daemon();
}

#[cfg(test)]
mod tests {
    use super::{
        desired_autohide, desired_autohide_for_mode, detect_edge_from_rects,
        is_active_streaming_exe, is_stardesk_target_exe, is_udp_stream_active, parse_policy_mode,
        parse_policy_settings, parse_policy_skip_ai_limit, plan_reconcile,
        should_reveal_side_taskbar, GuardMode, ReconcileInput, TaskbarEdge, POINT, RECT,
    };

    #[test]
    fn guard_executable_itself_is_excluded_from_stardesk_targets() {
        assert!(!is_stardesk_target_exe("stardesk_taskbar_guard.exe"));
        assert!(!is_stardesk_target_exe("StarDesk_Taskbar_Guard.exe"));
        assert!(is_stardesk_target_exe("StarDesk.exe"));
        assert!(is_stardesk_target_exe("stardesk-mux.exe"));
    }

    #[test]
    fn streaming_helpers_count_as_active_while_background_services_do_not() {
        assert!(is_active_streaming_exe("stardesk-mux.exe"));
        assert!(is_active_streaming_exe("StarDesk-PTYBridge.exe"));
        assert!(!is_active_streaming_exe("StarDeskService.exe"));
        assert!(!is_active_streaming_exe("StarDeskServer.exe"));
        assert!(!is_active_streaming_exe("StarDeskHealthd.exe"));
        assert!(!is_active_streaming_exe("StarDesk.exe"));
    }

    #[test]
    fn autohide_is_enabled_when_stardesk_session_is_inactive() {
        assert!(desired_autohide(false));
        assert!(!desired_autohide(true));
    }

    #[test]
    fn udp_stream_requires_multiple_endpoints() {
        assert!(!is_udp_stream_active(0));
        assert!(!is_udp_stream_active(1));
        assert!(is_udp_stream_active(2));
        assert!(is_udp_stream_active(3));
    }

    #[test]
    fn policy_modes_control_taskbar_autohide() {
        assert_eq!(parse_policy_mode(r#"{"mode":"stardesk_guard"}"#), GuardMode::StarDeskGuard);
        assert_eq!(parse_policy_mode(r#"{"mode":"always_visible"}"#), GuardMode::AlwaysVisible);
        assert_eq!(parse_policy_mode(r#"{"mode":"dock_autohide"}"#), GuardMode::DockAutoHide);
        assert!(desired_autohide_for_mode(GuardMode::StarDeskGuard, false));
        assert!(!desired_autohide_for_mode(GuardMode::StarDeskGuard, true));
        assert!(!desired_autohide_for_mode(GuardMode::AlwaysVisible, false));
        assert!(desired_autohide_for_mode(GuardMode::DockAutoHide, true));
    }

    #[test]
    fn side_edge_detection_and_hover_reveal_work() {
        let mon = RECT { left: 0, top: 0, right: 2560, bottom: 1440 };
        let right_tray = RECT { left: 2500, top: 0, right: 2560, bottom: 1440 };
        let left_tray = RECT { left: 0, top: 0, right: 60, bottom: 1440 };
        assert_eq!(detect_edge_from_rects(&right_tray, &mon), TaskbarEdge::Right);
        assert_eq!(detect_edge_from_rects(&left_tray, &mon), TaskbarEdge::Left);

        assert!(!should_reveal_side_taskbar(
            &POINT { x: 1200, y: 700 },
            &right_tray,
            &mon,
            TaskbarEdge::Right,
            false,
            4
        ));
        assert!(should_reveal_side_taskbar(
            &POINT { x: 2558, y: 700 },
            &right_tray,
            &mon,
            TaskbarEdge::Right,
            false,
            4
        ));
        assert!(should_reveal_side_taskbar(
            &POINT { x: 2520, y: 700 },
            &right_tray,
            &mon,
            TaskbarEdge::Right,
            true,
            4
        ));
        assert_eq!(
            parse_policy_settings(r#"{"mode":"stardesk_guard","sideAutoHide":false}"#),
            (GuardMode::StarDeskGuard, false)
        );
        assert_eq!(
            parse_policy_settings(r#"{"mode":"stardesk_guard"}"#),
            (GuardMode::StarDeskGuard, true)
        );
        assert!(crate::is_taskbar_popup_class_name("Shell_TrayWnd"));
        assert!(crate::is_taskbar_popup_class_name("NotifyIconOverflowWindow"));
        assert!(!crate::is_taskbar_popup_class_name("Progman"));
        assert!(!crate::is_taskbar_popup_class_name("WorkerW"));
        assert!(!crate::is_taskbar_popup_class_name("CabinetWClass"));
    }

    #[test]
    fn right_taskbar_with_side_autohide_false_never_loops_abm_setstate() {
        // Exact bug reproduction: policy.json has sideAutoHide=false, Windows 11 right taskbar
        // (Settings[12]=2) returns ABM_GETSTATE=0 (current_autohide=false).
        // Previously reconcile_taskbar_with_msg called SHAppBarMessage(ABM_SETSTATE) every 3s forever.
        let plan = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Right,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: true,
            force: false,
            already_synced_same_target: false,
            in_settingchange_cooldown: false,
            external_override_paused: false,
        });
        assert!(!plan.enforce_state);
        assert!(!plan.call_abm_setstate);
        assert!(!plan.sync_registry);
        assert!(!plan.enable_side_rgn_autohide);

        // Even with force=true or dock_autohide, sideAutoHide=false on right edge must not call ABM_SETSTATE
        let plan_dock = plan_reconcile(ReconcileInput {
            mode: GuardMode::DockAutoHide,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Right,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: false,
            force: true,
            already_synced_same_target: false,
            in_settingchange_cooldown: false,
            external_override_paused: false,
        });
        assert!(!plan_dock.enforce_state);
        assert!(!plan_dock.call_abm_setstate);
        assert!(!plan_dock.sync_registry);
        assert!(!plan_dock.enable_side_rgn_autohide);
    }

    #[test]
    fn side_autohide_true_uses_rgn_without_abm_setstate_loop() {
        let plan = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: true,
            session_active: false,
            edge: TaskbarEdge::Right,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: true,
            force: false,
            already_synced_same_target: false,
            in_settingchange_cooldown: false,
            external_override_paused: false,
        });
        assert!(plan.enforce_state);
        assert!(plan.effective_want_autohide);
        assert!(plan.enable_side_rgn_autohide);
        assert!(!plan.call_abm_setstate);
        assert!(!plan.sync_registry);
    }

    #[test]
    fn bottom_taskbar_backs_off_after_abm_attempt_and_ignores_settingchange_echo() {
        let first = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Bottom,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: true,
            force: false,
            already_synced_same_target: false,
            in_settingchange_cooldown: false,
            external_override_paused: false,
        });
        assert!(first.call_abm_setstate);

        // Next 3s timer tick if Windows still returns raw_state=0 must NOT loop ABM_SETSTATE
        let retry = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Bottom,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: true,
            force: false,
            already_synced_same_target: true,
            in_settingchange_cooldown: false,
            external_override_paused: false,
        });
        assert!(!retry.call_abm_setstate);
        assert!(!retry.sync_registry);

        // Self-emitted WM_SETTINGCHANGE within cooldown must not re-sync
        let echo = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Bottom,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: false,
            force: false,
            already_synced_same_target: false,
            in_settingchange_cooldown: true,
            external_override_paused: false,
        });
        assert!(!echo.call_abm_setstate);
        assert!(!echo.sync_registry);

        // External override during idle stardesk_guard is respected until session change or force
        let paused = plan_reconcile(ReconcileInput {
            mode: GuardMode::StarDeskGuard,
            side_autohide: false,
            session_active: false,
            edge: TaskbarEdge::Bottom,
            current_autohide: false,
            raw_state: 0,
            reg_autohide_matches: false,
            force: false,
            already_synced_same_target: false,
            in_settingchange_cooldown: false,
            external_override_paused: true,
        });
        assert!(!paused.enforce_state);
        assert!(!paused.sync_registry);
        assert!(!paused.call_abm_setstate);

        assert_eq!(parse_policy_skip_ai_limit(r#"{"mode":"always_visible","starDeskSkipAiLimit":false}"#), false);
        assert_eq!(parse_policy_skip_ai_limit(r#"{"mode":"always_visible"}"#), true);
        assert_eq!(TaskbarEdge::from_settings_byte(2), Some(TaskbarEdge::Right));
        assert_eq!(TaskbarEdge::from_settings_byte(3), Some(TaskbarEdge::Bottom));
    }
}

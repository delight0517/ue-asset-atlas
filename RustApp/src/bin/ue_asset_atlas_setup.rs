#![windows_subsystem = "windows"]

use std::fs;
use std::os::windows::process::CommandExt;
use std::process::Command;

const PAYLOAD_ZIP: &[u8] = include_bytes!("../../payload.zip");
const CREATE_NO_WINDOW: u32 = 0x08000000;

fn show_error_box(msg: &str) {
    let safe = msg.replace('\'', "''");
    let _ = Command::new(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        .args(["-NoProfile", "-Command"])
        .arg(format!(
            "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('{safe}', 'UE Asset Atlas Setup')"
        ))
        .creation_flags(CREATE_NO_WINDOW)
        .status();
}

fn ps_quote(path: &std::path::Path) -> String {
    path.display().to_string().replace('\'', "''")
}

fn main() {
    let temp_root = std::env::temp_dir().join("UEAssetAtlasSetup");
    let _ = fs::remove_dir_all(&temp_root);
    if let Err(e) = fs::create_dir_all(&temp_root) {
        show_error_box(&format!("임시 폴더 생성 실패: {e}"));
        return;
    }

    let zip_path = temp_root.join("payload.zip");
    if let Err(e) = fs::write(&zip_path, PAYLOAD_ZIP) {
        show_error_box(&format!("설치 파일 쓰기 실패: {e}"));
        return;
    }

    let extract_dir = temp_root.join("extracted");
    let install_ps1 = extract_dir.join("Installer").join("Install-UEAssetAtlas.ps1");
    let ps_cmd = format!(
        "$ErrorActionPreference = 'Stop'; Expand-Archive -Path '{}' -DestinationPath '{}' -Force; if (-not (Test-Path '{}')) {{ throw 'Install-UEAssetAtlas.ps1 not found after extraction' }}; & '{}'",
        ps_quote(&zip_path),
        ps_quote(&extract_dir),
        ps_quote(&install_ps1),
        ps_quote(&install_ps1),
    );

    let ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe";
    let out = Command::new(ps_exe)
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps_cmd])
        .creation_flags(CREATE_NO_WINDOW)
        .output();

    let _ = fs::remove_dir_all(&temp_root);

    match out {
        Ok(o) if o.status.success() => {
            if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
                let exe = std::path::PathBuf::from(local_app)
                    .join("UEAssetAtlas")
                    .join("App")
                    .join("ue_asset_atlas.exe");
                if exe.is_file() {
                    let _ = Command::new(exe).spawn();
                    return;
                }
            }
            show_error_box("설치는 완료되었으나 앱 실행 파일을 찾지 못했습니다.");
        }
        Ok(o) => {
            let err = String::from_utf8_lossy(&o.stderr).trim().to_string();
            let stdout = String::from_utf8_lossy(&o.stdout).trim().to_string();
            let detail = if !err.is_empty() {
                err
            } else if !stdout.is_empty() {
                stdout
            } else {
                format!("종료 코드: {:?}", o.status.code())
            };
            show_error_box(&format!("설치 중 오류가 발생했습니다:\n{}", detail));
        }
        Err(e) => show_error_box(&format!("인스톨러 실행 실패: {e}")),
    }
}

use std::fs;
use std::os::windows::process::CommandExt;
use std::process::Command;

const PAYLOAD_ZIP: &[u8] = include_bytes!("../../payload.zip");
const CREATE_NO_WINDOW: u32 = 0x08000000;

fn main() {
    println!("==========================================");
    println!("  UE Asset Atlas v1.0.0 Windows Setup");
    println!("==========================================");
    println!("Extracting installer package...");

    let temp_root = std::env::temp_dir().join("UEAssetAtlasSetup");
    let _ = fs::remove_dir_all(&temp_root);
    if let Err(e) = fs::create_dir_all(&temp_root) {
        eprintln!("Failed to create temp dir: {e}");
        return;
    }

    let zip_path = temp_root.join("payload.zip");
    if let Err(e) = fs::write(&zip_path, PAYLOAD_ZIP) {
        eprintln!("Failed to write payload: {e}");
        return;
    }

    let extract_dir = temp_root.join("extracted");
    let ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe";
    let status = Command::new(ps_exe)
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command"])
        .arg(format!(
            "Expand-Archive -Path '{}' -DestinationPath '{}' -Force; & '{}'",
            zip_path.display(),
            extract_dir.display(),
            extract_dir.join("Installer").join("Install-UEAssetAtlas.ps1").display()
        ))
        .status();

    let _ = fs::remove_dir_all(&temp_root);

    match status {
        Ok(s) if s.success() => {
            println!("\nInstallation complete! Launching UE Asset Atlas...");
            if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
                let exe = std::path::PathBuf::from(local_app)
                    .join("UEAssetAtlas")
                    .join("App")
                    .join("ue_asset_atlas.exe");
                if exe.is_file() {
                    let _ = Command::new(exe).creation_flags(CREATE_NO_WINDOW).spawn();
                }
            }
        }
        Ok(s) => eprintln!("Installer exited with status: {s}"),
        Err(e) => eprintln!("Failed to run installer: {e}"),
    }
}

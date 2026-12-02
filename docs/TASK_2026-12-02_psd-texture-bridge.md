# Task card — conflict-safe Blender/Photoshop PSD texture bridge

- Project: `ue-asset-atlas`, Blender integration/tooling. Canonical source: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`, baseline `6a28bb96350a73fdf841c12f1286b08913904050`.
- Objective: let a Blender texture be created as a new flattened PSD, opened in Photoshop, and reloaded into Blender after Photoshop saves; never overwrite an existing PSD, and block incoming Photoshop changes if the Blender image changed since export.
- Owner: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`; BBS task `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`.
- Owned paths: `Integrations/Blender/atlas_psd_texture_bridge.py`, `Tools/painter_parity/atlas_psd_texture_bridge.py`, `Tools/painter_parity/verify_atlas_psd_bridge.py`, and this card. Installed copies are reserved in Blender 5.0/5.2 Roaming and 5.2.5 Portable add-on folders.
- QA target: disposable background Blender images and temporary PSDs only, on Blender 5.0.1 and 5.2.5. No saved project or physical UI automation.
- Acceptance: valid PSD write/read, Blender-only edits do not create a false conflict, changed Blender pixels block Photoshop reload without changing the PSD, and clean Blender pixels accept a changed Photoshop PSD composite.
- Current contract/limits: flattened 8-bit RGBA PSD with selectable sRGB color-map or raw Non-Color data-map encoding; Blender receives Photoshop's merged image, not its editable layers. A Blender change never writes to the PSD; on conflict, save Blender to a separate PSD. The add-on is installed but must be enabled in Blender Preferences before its Atlas PSD sidebar appears. Painter parity remains active and this slice does not claim complete parity.
- Evidence: Blender 5.0.1 and 5.2.5 LTS acceptance prints `PSD_BRIDGE_ACCEPTANCE_OK`; installed file hashes are read back separately. Photoshop GUI opening and save behavior have not been visually verified.


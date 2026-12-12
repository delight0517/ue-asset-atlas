# Atlas in-app release publishing workflow

- Project: UE Asset Atlas Windows desktop application, repository `delight0517/ue-asset-atlas`.
- Canonical source for this request: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, Git root verified by `git rev-parse`; remote is `https://github.com/delight0517/ue-asset-atlas.git`, branch `main`, starting HEAD `dc95a41655c0dea41f311fb6ac5469efba09f302`.
- Objective: Add an explicit in-app flow to publish a new Atlas release to the user's `delight0517` GitHub repository, using GitHub authentication without embedding credentials.
- Reservation: BBS task `bb-9dad6ac5-397b-4d2b-be24-092aed6c873b`; exact paths: this card, `RustApp/src/main.rs`, `website/dist/index.html`, `.github/workflows/release-installer.yml`, `Tools/release_installer.ps1`, and `Tools/atlas_release_control.ps1`.
- Starting state: `RustApp/src/main.rs` and `website/dist/index.html` already contained unrelated working-tree edits. Preserved those existing hunks. Other repository paths are also dirty; the release preflight refuses dirty or out-of-sync source, so those files cannot be swept into a public package from the button.
- Existing app registry evidence: legacy Atlas catalog entry points to a missing source root and has no verified active release. This checkout is tied to the requested GitHub remote and contains the Rust Windows app/update client; no installed-source identity or promoted binary is claimed.
- Existing GitHub evidence: read-only `gh api user` returned `delight0517`; current public release list contains `v1.0.0`. No release, tag, workflow run or source push was created by this task.
- Implemented:
  - Local app panel displays the next release version after preflight, requires an explicit confirmation, and exposes a release status check.
  - Rust loopback APIs provide read-only preflight/status and accept publish only as a same-origin POST from the Atlas app. The chosen version is rechecked before queuing.
  - The PowerShell adapter requires the canonical Git root, clean `main`, exact GitHub remote, authenticated account `delight0517`, local main equal to GitHub main, a free next version and an unused tag. It queues the repository workflow without storing credentials.
  - GitHub Actions updates the Cargo/app, installer and static app version labels; commits that version bump to `main`; builds version-matched Windows files; and creates a new immutable public release at that commit. Existing tags/releases are rejected.
  - The package builder no longer force-stops running Atlas processes or overwrites the source-root executable; it packages the built binary from Cargo's output directory.
- Acceptance/checkpoint: source edits are complete. No build, automated test, live app reload or GitHub publication was run. The current working tree is intentionally dirty, so preflight will refuse a release until reviewed changes are committed and pushed. The Atlas application catalog's legacy source binding remains unreconciled, so no installed/runtime parity claim is made.
- Next acceptance check: after these edits are reviewed and pushed to `main`, open the Atlas app and run the release preflight. Confirm the new version appears, then use the explicit public-release confirmation to queue the workflow; verify the run and release status from the app.

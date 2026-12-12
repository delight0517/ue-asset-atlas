# Execution card — Auto UV in Painter mode

- Project: `ue-asset-atlas`, Blender integration / Painter-like authoring.
- Canonical source: `C:\Users\delig\Desktop\app dev\ue-asset-atlas`, branch `main`, HEAD `dc95a41655c0dea41f311fb6ac5469efba09f302`.
- Existing BBS owner/task: Codex session `01a22ba3-f09f-73c0-9dd7-6159aeb28b5e`, `bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd`; active lease; no pendingApply at task start.
- Starting source hash: `19ca875d2c65fe2513246395c2e800a0dfed82825b744552ae2326c1dfa78084`. Existing unrelated dirty paths are preserved and excluded.
- Objective: expose the installed Zeeks Auto UV Unwrap action inside Atlas's Substance Painter mode, with Blender Smart UV Project as a clear fallback when Zeeks is unavailable.
- Exact owned paths for this slice: this execution card and `Integrations/Blender/substance_painter_mode.py`. No Open Painter source or other user/project files.
- QA: headless Blender 5.0.1 and 5.2.5 tests must verify the Zeeks route, built-in fallback, UV map creation, and restoration of the original object mode/selection. Then run the existing Painter parity suite if practical.
- Limits: these tests do not prove production UV quality for arbitrary assets or complete Substance Painter parity. The active goal remains open.

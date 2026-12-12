# Atlas Painter workspace UI parity — 2026-12-03

- Project ID/type: ue-asset-atlas, Blender Painter-mode integration.
- Canonical root/source: C:\\Users\\delig\\Desktop\\app dev\\ue-asset-atlas, branch main, baseline HEAD dc95a41655c0dea41f311fb6ac5469efba09f302.
- Objective: make Atlas Painter mode behave and look like Painter's unified workspace, not merely expose equivalent features. Keep work inside Blender's existing window and workspace system.
- Current task/owner: BBS bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd, Codex session 01a22ba3-f09f-73c0-9dd7-6159aeb28b5e; live authorization checked.
- Exact slice: Open Painter native view switching, bake-view task switching, Atlas workspace/sidebar/shelf orchestration, GUI acceptance and this review folder.
- Baseline: existing task-owned worktree modifications preserved. Full porcelain inventory at this turn was read; unrelated WebView2 profile/cache changes, website/dist/texture-paint, user assets, PSD outputs, installed Blender copies and other app sources are excluded.
- Evidence at start: isolated Blender 5.2.5 transition trace built one 3D view, one 2D view and the integrated Properties Painter dock, but the N-panel and generic bottom brush shelf reopened after Open Painter mounted. The source path is Open Painter's native_view operator forcing those regions visible.
- Acceptance: verify Atlas mode keeps one right Painter dock and hides duplicate 3D sidebar/Asset Shelf after all delayed workspace mount callbacks; standalone Open Painter still keeps its normal controls. Run existing parity acceptance and inspect a fresh isolated capture if available. Do not claim 100% parity from this slice.
- Next: gate native-view and Bake/Export/Assistant task-view visibility on Atlas mode plus registered dock presence; update GUI acceptance to check after delayed mount; sync/install only after source and isolated visual acceptance pass.

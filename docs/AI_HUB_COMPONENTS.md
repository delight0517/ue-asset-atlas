# AI Hub components (pick what you need)

Cloning Atlas does not install every AI Hub feature. Choose per component:

```powershell
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 list
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 install bbs
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 install presentation-hub ai-pov-cam
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 remove bbs
```

- Registry: `AIHub/components.json` (pointers only; component code is never copied here).
- Install creates launcher shims in `%LocalAppData%\UEAssetAtlas\AIHub\bin` and records state in `installed.json`. Remove deletes only those shims; the source is untouched. Nothing is installed by default.
- Add the `bin` folder to PATH if you want `bbs-commit`, `ai-pov-cam`, etc. as commands.

## BBS (BigBrother System)
AI write-guard (file reservations, commit turns, git hooks, MCP gate). The BBS source lives in its own project (default `../OnlyChat`, override with env `ATLAS_BBS_ROOT`). Install fails with a clear message if the source is missing. Installing git hooks into a repo stays an explicit step: run `bbs-install-git-hooks` yourself.

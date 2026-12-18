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

## story-bank

Chapter-based story store for game/app stories (`Tools/story_bank.py`, skill `skills/story-bank/SKILL.md`). Agents read `INDEX.md`, then only the chapters they need; `author=user` blocks (what the user typed, for example in AIEB) are kept apart from `author=ai` blocks so new user text is found with `story-bank new --reader <name>` without rereading everything.

```powershell
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 install story-bank
setx ATLAS_STORY_ROOT "G:\내 드라이브\AI-Educational-Book\Story Bank"
story-bank list
story-bank read lobby-04-orc-bank-siege
story-bank new --reader codex --mark
```

The bank itself is data (not copied into this repo). Python 3 standard library only.

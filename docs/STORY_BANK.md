# story-bank (AI Hub component)

Chapter-based story store for game/app stories (`Tools/story_bank.py`, skill `skills/story-bank/SKILL.md`). Agents read `INDEX.md`, then only the chapters they need; `author=user` blocks (what the user typed, for example in AIEB) are kept apart from `author=ai` blocks so new user text is found with `story-bank new --reader <name>` without rereading everything.

```powershell
powershell -ExecutionPolicy Bypass -File Tools\atlas_aihub.ps1 install story-bank
setx ATLAS_STORY_ROOT "G:\내 드라이브\AI-Educational-Book\Story Bank"
story-bank list
story-bank read lobby-04-orc-bank-siege
story-bank new --reader codex --mark
```

The bank itself is data (not copied into this repo). Python 3 standard library only.

---
name: story-bank
description: Use whenever a task involves game or app stories, scenes, narration or lore. Read the Story Bank INDEX first, then only the chapters the task needs; never reread whole chat histories. Tool - Tools/story_bank.py (AI Hub command `story-bank`).
---
# Story Bank: index first, chapter only

Bank root: `$ATLAS_STORY_ROOT` (usually the Google Drive folder `AI-Educational-Book/Story Bank`, which AIEB's 스토리 view edits). Format: `FORMAT.md` in the bank.

1. `story-bank list` (or read `INDEX.md`): one line per chapter. Pick the ids your task needs.
2. `story-bank read <id>`: open only those chapters. Do not open others "for context". Open a concept image only when the task is about it.
3. `story-bank new --reader <your-agent-name> --mark`: shows only `author=user` text added since your last read. Do this at the start of every session on a story.
4. Never edit or reword an `author=user` block. Add your notes as a new block: `story-bank add <id> --file note.md` (author=ai, refreshes INDEX).
5. New story from the user: new chapter file, their words verbatim in an `author=user` block, a one-line `summary`, then `story-bank index` and `story-bank check`.
6. In briefs, TODOs and code comments, cite chapter ids (for example `lobby-04-orc-bank-siege`) instead of pasting story text.

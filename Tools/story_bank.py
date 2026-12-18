#!/usr/bin/env python3
"""Story Bank: keep long game stories in one place, split into chapters, so AI
agents read the short INDEX first and then only the chapter they need.

Chapter file (markdown):

    ---
    id: lobby-03-job-office
    title: 할 일 찾기 사무소
    game: lobby
    status: idea
    summary: one line, under ~25 words
    updated: 2026-12-18T10:35:46Z
    ---

    <!-- block author=user at=2026-12-18T10:35:46Z src=cmsg_... -->
    The user's own words, verbatim.

    <!-- block author=ai at=2026-12-18T12:30:00Z -->
    AI notes. A block runs until the next block marker.

Rules: never rewrite an author=user block; add AI text as a new author=ai block.
An app (AIEB) that lets the user edit an AI block re-marks it author=user with a
new `at`, so `new` picks it up.

Commands (stdlib only):
    story_bank.py index                      rebuild INDEX.md and print it
    story_bank.py list [--game G]            print index rows only
    story_bank.py read ID [--user-only] [--since ISO]
    story_bank.py new --reader NAME [--game G] [--mark]
                                             user blocks newer than NAME's last read
    story_bank.py add ID (--text T | --file F) [--author ai]
    story_bank.py check                      validate ids, fields and block markers

Bank root: --root, else $ATLAS_STORY_ROOT, else the folder above this script when it
holds INDEX.md or FORMAT.md, else the current folder.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SKIP_NAMES = {"INDEX.md", "README.md", "FORMAT.md"}
SKIP_DIRS = {"tools", ".reads", "atlas-component", "assets"}
REQUIRED = ("id", "title", "game", "status", "summary")
AUTHORS = {"user", "ai"}
BLOCK_RE = re.compile(r"^<!--\s*block\s+(.*?)\s*-->\s*$")
ATTR_RE = re.compile(r'(\w[\w-]*)=("[^"]*"|\S+)')


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_root(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    env = os.environ.get("ATLAS_STORY_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parent.parent
    if (here / "INDEX.md").exists() or (here / "FORMAT.md").exists():
        return here
    return Path.cwd().resolve()


def parse_chapter(text: str) -> tuple[dict, list[dict]]:
    meta: dict = {}
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    if lines and lines[0].strip() == "---":
        i = 1
        while i < len(lines) and lines[i].strip() != "---":
            key, sep, value = lines[i].partition(":")
            if sep:
                meta[key.strip()] = value.strip()
            i += 1
        i += 1
    blocks: list[dict] = []
    current: dict | None = None
    for line in lines[i:]:
        m = BLOCK_RE.match(line)
        if m:
            attrs = {k: v.strip('"') for k, v in ATTR_RE.findall(m.group(1))}
            current = {"attrs": attrs, "lines": []}
            blocks.append(current)
        elif current is not None:
            current["lines"].append(line)
        elif line.strip():
            # Text before any marker counts as an unmarked AI block.
            current = {"attrs": {"author": "ai", "unmarked": "1"}, "lines": [line]}
            blocks.append(current)
    for b in blocks:
        b["text"] = "\n".join(b.pop("lines")).strip("\n")
    return meta, blocks


def render_chapter(meta: dict, blocks: list[dict]) -> str:
    out = ["---"] + [f"{k}: {v}" for k, v in meta.items()] + ["---", ""]
    for b in blocks:
        attrs = " ".join(f"{k}={v}" for k, v in b["attrs"].items() if k != "unmarked")
        out += [f"<!-- block {attrs} -->", b["text"], ""]
    return "\n".join(out).rstrip("\n") + "\n"


def chapters(root: Path):
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if path.name in SKIP_NAMES or any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts[:-1]):
            continue
        meta, blocks = parse_chapter(path.read_text(encoding="utf-8"))
        if "id" in meta:
            yield path, meta, blocks


def last_user_edit(blocks: list[dict]) -> str:
    stamps = [b["attrs"].get("at", "") for b in blocks if b["attrs"].get("author") == "user"]
    return max(stamps) if stamps else ""


def index_rows(root: Path, game: str | None = None) -> list[dict]:
    rows = []
    for path, meta, blocks in chapters(root):
        if game and meta.get("game") != game:
            continue
        rows.append({
            "id": meta.get("id", ""),
            "game": meta.get("game", ""),
            "title": meta.get("title", ""),
            "status": meta.get("status", ""),
            "user_edit": last_user_edit(blocks)[:16],
            "summary": meta.get("summary", ""),
            "path": path.relative_to(root).as_posix(),
        })
    rows.sort(key=lambda r: (r["game"], r["id"]))
    return rows


def cell(s: str) -> str:
    return s.replace("|", "/").replace("\n", " ")


def render_index(rows: list[dict]) -> str:
    out = [
        "# Story Bank index",
        "",
        "Read this first, then open only the chapter files you need (`story_bank.py read ID`).",
        "Generated by `story_bank.py index`; edit chapter files, not this table.",
        "",
        "| id | game | title | status | last user edit (UTC) | summary | file |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        out.append("| " + " | ".join(cell(r[k]) for k in ("id", "game", "title", "status", "user_edit", "summary", "path")) + " |")
    return "\n".join(out) + "\n"


def find_chapter(root: Path, chapter_id: str):
    for path, meta, blocks in chapters(root):
        if meta.get("id") == chapter_id:
            return path, meta, blocks
    sys.exit(f"no chapter with id '{chapter_id}' (run: story_bank.py list)")


def reads_path(root: Path, reader: str) -> Path:
    safe = re.sub(r"[^\w.-]", "_", reader)
    return root / ".reads" / f"{safe}.json"


def cmd_index(root: Path, args) -> None:
    text = render_index(index_rows(root))
    (root / "INDEX.md").write_text(text, encoding="utf-8")
    print(text, end="")


def cmd_list(root: Path, args) -> None:
    for r in index_rows(root, args.game):
        print(f"{r['id']}\t{r['game']}\t{r['status']}\t{r['title']}\t{r['summary']}")


def cmd_read(root: Path, args) -> None:
    path, meta, blocks = find_chapter(root, args.id)
    if args.user_only:
        blocks = [b for b in blocks if b["attrs"].get("author") == "user"]
    if args.since:
        blocks = [b for b in blocks if b["attrs"].get("at", "") > args.since]
    print(render_chapter(meta, blocks), end="")


def cmd_new(root: Path, args) -> None:
    rp = reads_path(root, args.reader)
    seen = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    found = 0
    for path, meta, blocks in chapters(root):
        cid = meta["id"]
        if args.game and meta.get("game") != args.game:
            continue
        fresh = [b for b in blocks if b["attrs"].get("author") == "user" and b["attrs"].get("at", "") > seen.get(cid, "")]
        if fresh:
            found += len(fresh)
            print(f"## {cid} — {meta.get('title', '')} ({path.relative_to(root).as_posix()})")
            for b in fresh:
                print(f"<!-- block {' '.join(f'{k}={v}' for k, v in b['attrs'].items())} -->\n{b['text']}\n")
        if args.mark:
            seen[cid] = max([seen.get(cid, "")] + [b["attrs"].get("at", "") for b in blocks])
    if not found:
        print("no new user text")
    if args.mark:
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(seen, indent=2, ensure_ascii=False), encoding="utf-8")


def cmd_add(root: Path, args) -> None:
    if args.author not in AUTHORS:
        sys.exit("author must be user or ai")
    text = Path(args.file).read_text(encoding="utf-8") if args.file else args.text
    if not text or not text.strip():
        sys.exit("nothing to add")
    path, meta, blocks = find_chapter(root, args.id)
    stamp = now_iso()
    blocks.append({"attrs": {"author": args.author, "at": stamp}, "text": text.strip("\n")})
    meta["updated"] = stamp
    path.write_text(render_chapter(meta, blocks), encoding="utf-8")
    (root / "INDEX.md").write_text(render_index(index_rows(root)), encoding="utf-8")
    print(f"added {args.author} block to {args.id}")


def cmd_check(root: Path, args) -> None:
    problems, ids = [], {}
    for path, meta, blocks in chapters(root):
        rel = path.relative_to(root).as_posix()
        for key in REQUIRED:
            if not meta.get(key):
                problems.append(f"{rel}: missing '{key}'")
        if meta.get("id") in ids:
            problems.append(f"{rel}: id '{meta['id']}' also in {ids[meta['id']]}")
        ids[meta.get("id")] = rel
        if len(meta.get("summary", "").split()) > 40:
            problems.append(f"{rel}: summary is long; keep it to one short line")
        for n, b in enumerate(blocks, 1):
            a = b["attrs"]
            if a.get("unmarked"):
                problems.append(f"{rel}: text before the first block marker")
            elif a.get("author") not in AUTHORS or not a.get("at"):
                problems.append(f"{rel}: block {n} needs author=user|ai and at=")
    print("\n".join(problems) if problems else f"ok: {len(ids)} chapters")
    sys.exit(1 if problems else 0)


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Story Bank: index-first, chapter-only story reads.")
    p.add_argument("--root", help="story bank folder (default: $ATLAS_STORY_ROOT)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    s = sub.add_parser("list"); s.add_argument("--game")
    s = sub.add_parser("read"); s.add_argument("id"); s.add_argument("--user-only", action="store_true"); s.add_argument("--since")
    s = sub.add_parser("new"); s.add_argument("--reader", required=True); s.add_argument("--game"); s.add_argument("--mark", action="store_true")
    s = sub.add_parser("add"); s.add_argument("id"); g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--text"); g.add_argument("--file"); s.add_argument("--author", default="ai")
    sub.add_parser("check")
    args = p.parse_args(argv)
    root = find_root(args.root)
    {"index": cmd_index, "list": cmd_list, "read": cmd_read, "new": cmd_new, "add": cmd_add, "check": cmd_check}[args.cmd](root, args)


if __name__ == "__main__":
    main()

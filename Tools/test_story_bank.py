import tempfile
import unittest
from pathlib import Path

import story_bank as sb

CHAPTER = """---
id: demo-01
title: Demo
game: demo
status: idea
summary: a demo chapter
updated: 2026-12-18T00:00:00Z
---

<!-- block author=user at=2026-12-18T00:00:00Z src=cmsg_x -->
사용자 원문

<!-- block author=ai at=2026-12-18T01:00:00Z -->
AI 메모
"""


class StoryBankTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "demo").mkdir()
        (self.root / "demo" / "demo-01.md").write_text(CHAPTER, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_round_trip(self):
        meta, blocks = sb.parse_chapter(CHAPTER)
        self.assertEqual(meta["id"], "demo-01")
        self.assertEqual([b["attrs"]["author"] for b in blocks], ["user", "ai"])
        self.assertEqual(sb.parse_chapter(sb.render_chapter(meta, blocks)), (meta, blocks))

    def test_index_lists_chapter(self):
        rows = sb.index_rows(self.root)
        self.assertEqual(rows[0]["id"], "demo-01")
        self.assertEqual(rows[0]["user_edit"], "2026-12-18T00:00")

    def test_new_then_mark(self):
        sb.main(["--root", str(self.root), "new", "--reader", "t", "--mark"])
        seen = (self.root / ".reads" / "t.json").read_text(encoding="utf-8")
        self.assertIn("2026-12-18T01:00:00Z", seen)

    def test_add_keeps_user_block(self):
        sb.main(["--root", str(self.root), "add", "demo-01", "--text", "추가"])
        meta, blocks = sb.parse_chapter((self.root / "demo" / "demo-01.md").read_text(encoding="utf-8"))
        self.assertEqual(blocks[0]["text"], "사용자 원문")
        self.assertEqual(blocks[-1]["attrs"]["author"], "ai")
        self.assertTrue((self.root / "INDEX.md").exists())


if __name__ == "__main__":
    unittest.main()

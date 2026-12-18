import tempfile
import unittest
from pathlib import Path

from types import SimpleNamespace

from painter_feedback import (receive, get_item, propose, decide, mark_notified, list_items,
                              in_feedback_channel, feedback_text)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "test.sqlite3"

    def test_deduplicate_and_notification(self):
        self.assertTrue(receive(self.db, 101, 42, "first"))
        self.assertFalse(receive(self.db, 101, 42, "duplicate"))
        mark_notified(self.db, 101)
        self.assertEqual(get_item(self.db, 101)["body"], "first")
        self.assertEqual(get_item(self.db, 101)["notified"], 1)

    def test_approval_is_bound_to_exact_proposal(self):
        receive(self.db, 101, 42, "issue")
        old = propose(self.db, 101, "first diff")
        new = propose(self.db, 101, "second diff")
        self.assertFalse(decide(self.db, 101, old, True))
        self.assertTrue(decide(self.db, 101, new, True))
        self.assertFalse(decide(self.db, 101, new, False))
        self.assertEqual(len(list_items(self.db, "approved")), 1)

    def test_rejection_and_invalid_input(self):
        receive(self.db, 101, 42, "issue")
        digest = propose(self.db, 101, "diff")
        self.assertTrue(decide(self.db, 101, digest, False))
        self.assertEqual(get_item(self.db, 101)["state"], "rejected")
        with self.assertRaises(ValueError):
            propose(self.db, 101, "")
        with self.assertRaises(ValueError):
            propose(self.db, 999, "diff")
        self.assertIsNone(get_item(self.db, 999))

    def test_forum_posts_and_attachment_only_reports(self):
        self.assertTrue(in_feedback_channel(SimpleNamespace(id=7), 7))
        self.assertTrue(in_feedback_channel(SimpleNamespace(id=99, parent_id=7), 7))
        self.assertFalse(in_feedback_channel(SimpleNamespace(id=99, parent_id=8), 7))
        self.assertFalse(in_feedback_channel(SimpleNamespace(id=99), 7))
        self.assertEqual(feedback_text("", ["shot.png"]), "[attachments] shot.png")
        self.assertEqual(feedback_text(" bake fails ", []), "bake fails")
        self.assertEqual(feedback_text("", []), "")


if __name__ == "__main__":
    unittest.main()

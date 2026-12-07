import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from queue_store import Queue
from scheduler import tick

class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = Queue(":memory:")
        self.addCleanup(self.queue.db.close)
        self.job = self.queue.add("Example")
        self.queue.review(self.job, True)
        self.queue.schedule(self.job, 0)
        folder = self.root / str(self.job)
        folder.mkdir()
        (folder / "video.mp4").write_bytes(b"test fixture")
        (folder / "publish.json").write_text(json.dumps({"platforms":["youtube"]}))
        self.youtube = Mock(return_value={"id":"example"})
        self.instagram = Mock()

    def test_disabled_does_not_claim(self):
        with patch.dict(os.environ, {"ENABLE_PUBLISHING":"false"}):
            self.assertFalse(tick(self.queue,self.root,self.youtube,self.instagram))
        self.youtube.assert_not_called()
        self.assertEqual(self.queue.claim(), (self.job,"Example"))

    def test_success_and_no_duplicate(self):
        with patch.dict(os.environ, {"ENABLE_PUBLISHING":"true"}):
            self.assertTrue(tick(self.queue,self.root,self.youtube,self.instagram))
            self.assertFalse(tick(self.queue,self.root,self.youtube,self.instagram))
        self.youtube.assert_called_once()
        self.assertEqual(self.youtube.call_args.args[-1],"private")
        self.assertEqual(self.queue.db.execute("SELECT status FROM jobs WHERE id=?", (self.job,)).fetchone()[0],"posted")

    def test_ambiguous_failure_requires_review(self):
        self.youtube.side_effect = TimeoutError()
        with patch.dict(os.environ, {"ENABLE_PUBLISHING":"true"}):
            self.assertTrue(tick(self.queue,self.root,self.youtube,self.instagram))
            self.assertFalse(tick(self.queue,self.root,self.youtube,self.instagram))
        self.youtube.assert_called_once()
        self.assertEqual(self.queue.db.execute("SELECT status FROM jobs WHERE id=?", (self.job,)).fetchone()[0],"needs_review")

if __name__ == "__main__":
    unittest.main()

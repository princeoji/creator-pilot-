import unittest
from queue_store import Queue
class TestQueue(unittest.TestCase):
    def test_review_and_schedule(self):
        q=Queue(":memory:")
        i=q.add("test")
        with self.assertRaises(ValueError): q.schedule(i,0)
        with self.assertRaises(ValueError): q.autopilot(True)
        q.review(i,True);q.schedule(i,0)
        self.assertEqual(q.claim(),(i,"test"))
        self.assertIsNone(q.claim())
        q.finish(i,"test",True)
    def test_streak(self):
        q=Queue(":memory:")
        for _ in range(10): q.review(q.add("x"),True)
        q.autopilot(True)
        q.review(q.add("x"),False)
        with self.assertRaises(ValueError): q.autopilot(True)
if __name__=="__main__": unittest.main()

"""Durable single-instance SQLite queue. No implicit publishing."""
import sqlite3, time
class Queue:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, topic TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft', due INTEGER, result TEXT);
        CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1), streak INTEGER DEFAULT 0, autopilot INTEGER DEFAULT 0);
        INSERT OR IGNORE INTO settings(id) VALUES(1);
        """)
    def add(self,topic):
        with self.db: return self.db.execute("INSERT INTO jobs(topic) VALUES(?)",(topic,)).lastrowid
    def review(self,id,approve):
        with self.db:
            c=self.db.execute("UPDATE jobs SET status=? WHERE id=? AND status='draft'",("approved" if approve else "rejected",id))
            if c.rowcount!=1: raise ValueError("Draft already reviewed or missing")
            self.db.execute("UPDATE settings SET streak="+("streak+1" if approve else "0, autopilot=0")+" WHERE id=1")
    def autopilot(self,enabled):
        with self.db:
            streak=self.db.execute("SELECT streak FROM settings WHERE id=1").fetchone()[0]
            if enabled and streak<10: raise ValueError("Ten consecutive approvals required")
            self.db.execute("UPDATE settings SET autopilot=? WHERE id=1",(int(enabled),))
    def schedule(self,id,due):
        with self.db:
            if self.db.execute("UPDATE jobs SET status='scheduled',due=? WHERE id=? AND status='approved'",(due,id)).rowcount!=1: raise ValueError("Approval required")
    def claim(self):
        with self.db:
            return self.db.execute("UPDATE jobs SET status='running' WHERE id=(SELECT id FROM jobs WHERE status='scheduled' AND due<=? ORDER BY due,id LIMIT 1) RETURNING id,topic",(int(time.time()),)).fetchone()
    def finish(self,id,result,success):
        with self.db:
            if self.db.execute("UPDATE jobs SET status=?,result=? WHERE id=? AND status='running'",("posted" if success else "needs_review",result,id)).rowcount!=1: raise ValueError("Job not running")

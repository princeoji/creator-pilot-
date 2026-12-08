"""Persistent single-operator state shared by the web and worker processes."""
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager

from queue_store import Queue


def open_store(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def migrate_deliveries(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(deliveries)")}
    if "permalink" not in columns:
        db.execute("ALTER TABLE deliveries ADD COLUMN permalink TEXT")
    if "posted_at" not in columns:
        db.execute("ALTER TABLE deliveries ADD COLUMN posted_at INTEGER")


def migrate(path):
    legacy = Queue(path)
    legacy.db.execute("PRAGMA journal_mode=WAL")
    legacy.db.close()
    db = open_store(path)
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS studio_drafts(
            id INTEGER PRIMARY KEY REFERENCES jobs(id),
            source TEXT NOT NULL,
            source_key TEXT UNIQUE,
            spec TEXT NOT NULL,
            media_state TEXT NOT NULL DEFAULT 'queued',
            media_hash TEXT,
            error TEXT,
            created INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS deliveries(
            draft_id INTEGER NOT NULL REFERENCES studio_drafts(id),
            platform TEXT NOT NULL CHECK(platform IN ('youtube','instagram')),
            account TEXT NOT NULL,
            media_hash TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'reserved',
            remote_id TEXT,
            PRIMARY KEY(draft_id,platform),
            UNIQUE(platform,account,media_hash)
        );
        CREATE TABLE IF NOT EXISTS connections(
            platform TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            label TEXT NOT NULL,
            secret BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS preferences(
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS usage(
            key TEXT NOT NULL, bucket INTEGER NOT NULL,
            used INTEGER NOT NULL, PRIMARY KEY(key,bucket)
        );
        CREATE TABLE IF NOT EXISTS access_requests(
            id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE,
            niche TEXT NOT NULL, created INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS studio_sessions(
            digest TEXT PRIMARY KEY, expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS privacy_requests(
            digest TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, created INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS studio_events(
            id INTEGER PRIMARY KEY, created INTEGER NOT NULL, message TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS oauth_states(
            digest TEXT PRIMARY KEY, session_digest TEXT NOT NULL, expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS posting_slots(
            due INTEGER PRIMARY KEY, draft_id INTEGER REFERENCES studio_drafts(id)
        );
        CREATE INDEX IF NOT EXISTS studio_media_queue ON studio_drafts(media_state,id);
        CREATE INDEX IF NOT EXISTS studio_publish_queue ON jobs(status,due,id);
        """)
        with transaction(db):
            migrate_deliveries(db)
    finally:
        db.close()


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


def increment(db, key, period, limit):
    bucket = int(time.time()) // period
    with transaction(db):
        db.execute("DELETE FROM usage WHERE key=? AND bucket<?", (key, bucket - 1))
        row = db.execute("""
            INSERT INTO usage VALUES(?,?,1)
            ON CONFLICT(key,bucket) DO UPDATE SET used=used+1
            WHERE used < ? RETURNING used
        """, (key, bucket, limit)).fetchone()
    return row is not None


def session_digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def settings(db):
    defaults = {
        "niche": "", "timezone": "Asia/Kolkata", "times": [],
        "platforms": [], "daily_limit": 2, "paused": False, "drive_folder": "",
        "drive_auto": False,
    }
    row = db.execute("SELECT value FROM preferences WHERE key='studio'").fetchone()
    if row:
        defaults.update(json.loads(row[0]))
    approval = db.execute("SELECT streak,autopilot FROM settings WHERE id=1").fetchone()
    return {**defaults, "streak": approval[0], "autopilot": bool(approval[1])}


def cancel_automatic(db):
    rows = db.execute("""
        SELECT id FROM jobs WHERE status='scheduled' AND id IN (SELECT draft_id FROM posting_slots)
        AND NOT EXISTS (SELECT 1 FROM deliveries WHERE draft_id=jobs.id AND state!='reserved')
    """).fetchall()
    for row in rows:
        db.execute("DELETE FROM deliveries WHERE draft_id=?", (row[0],))
        db.execute("UPDATE jobs SET status='draft',due=NULL WHERE id=?", (row[0],))
        db.execute("UPDATE posting_slots SET draft_id=NULL WHERE draft_id=?", (row[0],))


def save_settings(db, values, autopilot=None):
    with transaction(db):
        current = settings(db)
        if autopilot and (current["streak"] < 10 or not values["times"] or not values["platforms"]):
            raise ValueError("Autopilot requires ten approvals, posting times and connected platforms")
        if values["paused"] or not values["times"] or not values["platforms"]:
            autopilot = False
        if autopilot is not None:
            db.execute("UPDATE settings SET autopilot=? WHERE id=1", (int(autopilot),))
            if not autopilot:
                cancel_automatic(db)
        db.execute("""
            INSERT INTO preferences VALUES('studio',?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """, (json.dumps(values),))


def create_draft(db, spec, source="stock", source_key=None):
    with transaction(db):
        if source_key and db.execute("SELECT 1 FROM studio_drafts WHERE source_key=?", (source_key,)).fetchone():
            raise ValueError("This Drive clip is already in the workspace")
        if db.execute("SELECT COUNT(*) FROM studio_drafts WHERE media_state IN ('queued','rendering','ready')").fetchone()[0] >= 100:
            raise ValueError("Media workspace limit reached. Delete old drafts to free space.")
        draft_id = db.execute("INSERT INTO jobs(topic) VALUES(?)", (spec["title"],)).lastrowid
        db.execute("""
            INSERT INTO studio_drafts(id,source,source_key,spec,created) VALUES(?,?,?,?,?)
        """, (draft_id, source, source_key, json.dumps(spec), int(time.time())))
    return draft_id


def drafts(db):
    delivery = {}
    for row in db.execute("SELECT draft_id,platform,state,remote_id,permalink,posted_at FROM deliveries"):
        delivery.setdefault(row["draft_id"], []).append(dict(row))
    rows = db.execute("""
        SELECT j.id,j.topic,j.status,j.due,j.result,s.source,s.spec,s.media_state,s.error,s.created
        FROM jobs j JOIN studio_drafts s ON s.id=j.id ORDER BY j.id DESC
    """)
    return [{**dict(row), "spec": json.loads(row["spec"]), "deliveries": delivery.get(row["id"], [])}
            for row in rows]


def review(db, draft_id, approve):
    with transaction(db):
        changed = db.execute("""
            UPDATE jobs SET status=? WHERE id=? AND status='draft' AND EXISTS (
                SELECT 1 FROM studio_drafts WHERE id=? AND (?=0 OR media_state='ready')
            )
        """, ("approved" if approve else "rejected", draft_id, draft_id, int(approve)))
        if changed.rowcount != 1:
            raise ValueError("Review requires an unreviewed draft. Approval requires a ready video.")
        if approve:
            db.execute("UPDATE settings SET streak=streak+1 WHERE id=1")
        else:
            db.execute("UPDATE settings SET streak=0,autopilot=0 WHERE id=1")
            cancel_automatic(db)


def posting_count(db, draft_id, day_start, day_end):
    return db.execute("""
        SELECT COUNT(*) FROM jobs j JOIN studio_drafts s ON s.id=j.id
        WHERE j.id<>? AND (
            (j.due>=? AND j.due<? AND j.status IN ('scheduled','running','posted','needs_review'))
            OR EXISTS (
                SELECT 1 FROM deliveries d WHERE d.draft_id=j.id
                AND d.state='posted' AND d.posted_at>=? AND d.posted_at<?
            )
        )
    """, (draft_id, day_start, day_end, day_start, day_end)).fetchone()[0]



def check_posting_limit(db, draft_id, day_start, day_end, daily_limit):
    if posting_count(db, draft_id, day_start, day_end) >= daily_limit:
        raise ValueError("Daily posting limit reached")


def slot_available(db, due):
    return db.execute("""
        SELECT 1 FROM posting_slots WHERE due=?
        UNION ALL
        SELECT 1 FROM jobs WHERE due>=? AND due<? AND status IN ('scheduled','running','posted','needs_review')
        AND EXISTS (SELECT 1 FROM studio_drafts WHERE id=jobs.id)
        LIMIT 1
    """, (due, due, due + 60)).fetchone() is None


def reserve_publication(db, draft_id, due, platforms, day_start, day_end, daily_limit, from_draft=False):
    row = db.execute("""
        SELECT j.status,s.media_hash FROM jobs j JOIN studio_drafts s ON j.id=s.id
        WHERE j.id=? AND s.media_state='ready'
    """, (draft_id,)).fetchone()
    if row is None or row["status"] != ("draft" if from_draft else "approved"):
        raise ValueError("The draft must have a ready video and the required approval")
    check_posting_limit(db, draft_id, day_start, day_end, daily_limit)
    for platform in platforms:
        account = db.execute("SELECT account FROM connections WHERE platform=?", (platform,)).fetchone()
        if account is None:
            raise ValueError(f"Connect {platform} before scheduling")
        if db.execute("SELECT 1 FROM deliveries WHERE platform=? AND account=? AND media_hash=?",
                      (platform, account[0], row["media_hash"])).fetchone():
            raise ValueError(f"This video already has a {platform} delivery")
        db.execute("INSERT INTO deliveries(draft_id,platform,account,media_hash) VALUES(?,?,?,?)",
                   (draft_id, platform, account[0], row["media_hash"]))
    db.execute("UPDATE jobs SET due=?,status='scheduled' WHERE id=?", (due, draft_id))


def schedule(db, draft_id, due, platforms, day_start, day_end):
    with transaction(db):
        config = settings(db)
        if config["paused"]:
            raise ValueError("Publishing is paused")
        reserve_publication(db, draft_id, due, platforms, day_start, day_end, config["daily_limit"])


def retry_unsubmitted(db, draft_id, due, bounds_for_timezone):
    with transaction(db):
        config = settings(db)
        if config["paused"]:
            raise ValueError("Publishing is paused")
        draft = db.execute("""
            SELECT 1 FROM jobs j JOIN studio_drafts s ON s.id=j.id
            WHERE j.id=? AND j.status='needs_review' AND s.media_state='ready'
        """, (draft_id,)).fetchone()
        if not draft:
            raise ValueError("Only a ready draft that needs review can be retried")
        eligible = db.execute("""
            SELECT d.platform FROM deliveries d
            JOIN connections c ON c.platform=d.platform AND c.account=d.account
            WHERE d.draft_id=? AND d.state IN ('reserved','blocked')
        """, (draft_id,)).fetchall()
        if not eligible:
            raise ValueError("Reconnect the original account for a delivery that was never submitted")
        check_posting_limit(db, draft_id, *bounds_for_timezone(config["timezone"]), config["daily_limit"])
        db.execute("""
            UPDATE deliveries SET state=CASE WHEN EXISTS (
                SELECT 1 FROM connections c
                WHERE c.platform=deliveries.platform AND c.account=deliveries.account
            ) THEN 'reserved' ELSE 'blocked' END
            WHERE draft_id=? AND state IN ('reserved','blocked')
        """, (draft_id,))
        db.execute("UPDATE posting_slots SET draft_id=NULL WHERE draft_id=?", (draft_id,))
        db.execute("UPDATE jobs SET status='scheduled',due=?,result=NULL WHERE id=?", (due, draft_id))
        return [row["platform"] for row in eligible]


def disconnect(db, platform):
    with transaction(db):
        row = db.execute("DELETE FROM connections WHERE platform=? RETURNING secret", (platform,)).fetchone()
        db.execute("DELETE FROM preferences WHERE key=?", ("integration-check:" + platform,))
        if platform in ("youtube", "instagram"):
            db.execute("UPDATE settings SET autopilot=0 WHERE id=1")
            cancel_automatic(db)
    return row[0] if row else None

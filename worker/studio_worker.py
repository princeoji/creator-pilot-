"""Process media and dispatch approved deliveries from a persistent worker host."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import time
from tempfile import TemporaryDirectory
from threading import Event, Thread
from zoneinfo import ZoneInfo

import requests

import accounts
import artifact_storage
from integrations import youtube_upload
from providers import ProviderError, generate, response_json, trends
from studio import data_directory, day_range, draft_spec, external_origin, media_signer
from studio_media import render_job, voice_catalog
import studio_store as store


def enabled():
    return os.environ.get("ENABLE_PUBLISHING") == "true"


def recover(db):
    with store.transaction(db):
        db.execute("UPDATE studio_drafts SET media_state='queued' WHERE media_state='rendering'")
        db.execute("""
            UPDATE deliveries SET state='unknown' WHERE state='submitting'
            AND draft_id IN (SELECT id FROM jobs WHERE status='running')
        """)
        db.execute("""
            UPDATE jobs SET status='posted',result='All platform IDs recorded'
            WHERE status='running'
            AND EXISTS (SELECT 1 FROM deliveries WHERE draft_id=jobs.id)
            AND NOT EXISTS (SELECT 1 FROM deliveries WHERE draft_id=jobs.id AND state!='posted')
        """)
        db.execute("""
            UPDATE jobs SET status='needs_review',result='Worker interrupted. Verify platform history.'
            WHERE status='running' AND id IN (SELECT id FROM studio_drafts)
        """)


def step_render(db, directory):
    with store.transaction(db):
        job = db.execute("""
            UPDATE studio_drafts SET media_state='rendering'
            WHERE id=(SELECT s.id FROM studio_drafts s JOIN jobs j ON s.id=j.id
                      WHERE s.media_state='queued' AND j.status='draft' ORDER BY s.id LIMIT 1)
            RETURNING *
        """).fetchone()
    if not job:
        return False
    spec = json.loads(job["spec"])
    try:
        media_hash, sources = render_job(db, job, spec, directory)
    except Exception as exc:
        message = str(exc) if isinstance(exc, ProviderError) else f"Media processing failed ({type(exc).__name__})"
        with db:
            db.execute("UPDATE studio_drafts SET media_state='failed',error=? WHERE id=?", (message, job["id"]))
    else:
        spec["attribution"] = sources
        with db:
            db.execute("UPDATE studio_drafts SET media_state='ready',media_hash=?,spec=? WHERE id=?",
                       (media_hash, json.dumps(spec), job["id"]))
    return True


def active_delivery(db, job, delivery):
    if not enabled() or store.settings(db)["paused"]:
        raise ProviderError("Publishing is paused")
    if job["automatic"] and not store.settings(db)["autopilot"]:
        raise ProviderError("Autopilot was disabled")
    row = db.execute("SELECT account FROM connections WHERE platform=?", (delivery["platform"],)).fetchone()
    if not row or row[0] != delivery["account"]:
        raise ProviderError("Scheduled account was disconnected or changed")


def instagram_upload(db, job, delivery, token, caption):
    origin = external_origin()
    if not origin.startswith("https://"):
        raise ProviderError("Instagram requires a publicly reachable HTTPS media origin")
    base = accounts.graph_base()
    account = delivery["account"]
    auth = {"Authorization": f"Bearer {token}"}
    ticket = media_signer().dumps(job["id"])
    container = response_json(requests.post(base + f"/{account}/media", headers=auth, data={
        "media_type": "REELS", "video_url": f"{origin}/media/fetch/{ticket}", "caption": caption,
    }, timeout=30, allow_redirects=False))["id"]
    if not str(container).isdigit():
        raise ProviderError("Instagram returned an invalid container")
    for _ in range(30):
        active_delivery(db, job, delivery)
        status = accounts.instagram_get(str(container), token, "status_code").get("status_code")
        if status == "FINISHED":
            return response_json(requests.post(base + f"/{account}/media_publish", headers=auth,
                                               data={"creation_id": container}, timeout=30,
                                               allow_redirects=False))["id"]
        if status in {"ERROR", "EXPIRED", "PUBLISHED"}:
            break
        time.sleep(10)
    raise ProviderError("Instagram processing did not confirm readiness")


def step_publish(db, directory, now):
    if not enabled():
        return False
    with store.transaction(db):
        config = store.settings(db)
        if config["paused"]:
            return False
        db.execute("""
            UPDATE jobs SET status='needs_review',result='Posting time expired. Check the planned delivery.'
            WHERE status='scheduled' AND due<? AND id IN (SELECT id FROM studio_drafts)
        """, (now - 86400,))
        job = db.execute("""
            SELECT j.id,s.spec,EXISTS(SELECT 1 FROM posting_slots WHERE draft_id=j.id) automatic
            FROM jobs j JOIN studio_drafts s ON s.id=j.id WHERE j.status='scheduled' AND j.due<=?
            ORDER BY j.due,j.id LIMIT 1
        """, (now,)).fetchone()
        if not job:
            return False
        db.execute("UPDATE jobs SET status='running' WHERE id=?", (job["id"],))
    spec = json.loads(job["spec"])
    caption = (spec["caption"] + "\n\n" + " ".join(spec["hashtags"])).strip()
    deliveries = db.execute("SELECT * FROM deliveries WHERE draft_id=? ORDER BY platform DESC",
                            (job["id"],)).fetchall()
    for delivery in deliveries:
        platform = delivery["platform"]
        if delivery["state"] != "reserved":
            continue
        submitting = False
        try:
            active_delivery(db, job, delivery)
            token = accounts.access_token(db, platform, delivery["account"])
            with ExitStack() as stack:
                if platform == "youtube":
                    video = directory / "media" / str(job["id"]) / "video.mp4"
                    if not video.is_file():
                        temporary = stack.enter_context(TemporaryDirectory(dir=directory))
                        video = Path(temporary) / "video.mp4"
                        artifact_storage.restore(job["id"], "video.mp4", video)
                with store.transaction(db):
                    active_delivery(db, job, delivery)
                    reserved = db.execute("""
                        UPDATE deliveries SET state='submitting' WHERE draft_id=? AND platform=?
                        AND state='reserved' AND account=?
                        AND EXISTS (SELECT 1 FROM jobs WHERE id=? AND status='running')
                    """, (job["id"], platform, delivery["account"], job["id"]))
                    if reserved.rowcount != 1:
                        raise ProviderError("The delivery reservation changed")
                submitting = True
                if platform == "youtube":
                    remote = youtube_upload(video, spec["title"], caption, spec["privacy"], access_token=token)["id"]
                else:
                    remote = instagram_upload(db, job, delivery, token, caption[:2200])
            remote_id = str(remote)
            if not remote_id or not all(char.isalnum() or char in "_-" for char in remote_id):
                raise ProviderError("Platform returned an invalid media ID")
        except Exception as exc:
            message = ("Verify the platform before taking any action" if submitting
                       else (str(exc) if isinstance(exc, ProviderError) else "Could not prepare delivery"))
            with store.transaction(db):
                db.execute("UPDATE deliveries SET state=? WHERE draft_id=? AND platform=? AND state!='removed'",
                           ("unknown" if submitting else "blocked", job["id"], platform))
                db.execute("UPDATE jobs SET status='needs_review',result=? WHERE id=? AND status='running'",
                           (f"{platform.title()}: {message}", job["id"]))
            return True
        with db:
            saved = db.execute("""
                UPDATE deliveries SET state='posted',remote_id=?,posted_at=?
                WHERE draft_id=? AND platform=? AND state='submitting'
            """, (remote_id, int(time.time()), job["id"], platform))
        if not saved.rowcount:
            return True
        if platform == "instagram" and remote_id.isdigit():
            try:
                permalink = accounts.instagram_get(remote_id, token, "permalink").get("permalink")
            except (ProviderError, requests.RequestException):
                permalink = None
            if permalink:
                with db:
                    db.execute("UPDATE deliveries SET permalink=? WHERE draft_id=? AND platform=? AND state='posted'",
                               (permalink, job["id"], platform))
    with db:
        total = db.execute("SELECT COUNT(*) FROM deliveries WHERE draft_id=? AND state='posted'",
                           (job["id"],)).fetchone()[0]
        complete = bool(deliveries) and total == len(deliveries)
        db.execute("UPDATE jobs SET status=?,result=? WHERE id=? AND status='running'",
                   ("posted" if complete else "needs_review",
                    "All platform IDs recorded" if complete else "Delivery record requires review", job["id"]))
    return True


def activate_slot(db, config, now):
    if not (enabled() and config["autopilot"] and not config["paused"]):
        return
    zone = ZoneInfo(config["timezone"])
    current = datetime.fromtimestamp(now, zone)
    for schedule in config["times"]:
        hh, mm = map(int, schedule.split(":"))
        slot = current.replace(hour=hh, minute=mm, second=0, microsecond=0, fold=0)
        minute = int(slot.timestamp())
        if not 0 <= now - minute < 600 or datetime.fromtimestamp(minute, zone).hour != hh:
            continue
        with store.transaction(db):
            if not store.settings(db)["autopilot"] or db.execute(
                "SELECT 1 FROM posting_slots WHERE due=?", (minute,)
            ).fetchone():
                continue
            next_draft = db.execute("""
                SELECT j.id FROM jobs j JOIN studio_drafts s ON s.id=j.id
                WHERE j.status IN ('approved','draft') AND s.media_state='ready'
                ORDER BY j.status='approved' DESC,j.id LIMIT 1
            """).fetchone()
            if not next_draft:
                continue
            try:
                db.execute("SAVEPOINT auto_delivery")
                status = db.execute("SELECT status FROM jobs WHERE id=?", (next_draft[0],)).fetchone()[0]
                store.reserve_publication(db, next_draft[0], minute, config["platforms"],
                                          *day_range(minute, zone), config["daily_limit"],
                                          from_draft=status == "draft")
            except ValueError as exc:
                db.execute("ROLLBACK TO auto_delivery")
                db.execute("RELEASE auto_delivery")
                db.execute("INSERT INTO posting_slots(due) VALUES(?)", (minute,))
                worker_event(db, "automation", str(exc))
            else:
                db.execute("RELEASE auto_delivery")
                db.execute("INSERT INTO posting_slots VALUES(?,?)", (minute, next_draft[0]))


def worker_event(db, key, message):
    if key == "automation":
        db.execute("INSERT INTO studio_events(created,message) VALUES(?,?)", (int(time.time()), message))
        db.execute("DELETE FROM studio_events WHERE id <= (SELECT MAX(id)-100 FROM studio_events)")
    db.execute("""
        INSERT INTO preferences VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value
    """, (key, message))


def populate(db, config):
    if config["paused"] or not (config.get("drive_auto") or config.get("stock_auto")):
        return
    waiting = db.execute("""
        SELECT COUNT(*) FROM studio_drafts s JOIN jobs j ON j.id=s.id
        WHERE s.media_state IN ('queued','rendering','ready') AND j.status IN ('draft','approved')
    """).fetchone()[0]
    if waiting >= config["daily_limit"] or not store.increment(db, "auto-ingestion", 1800, 1):
        return
    try:
        if config.get("drive_auto"):
            connected = db.execute("SELECT account FROM connections WHERE platform='drive'").fetchone()
            if not connected:
                raise ProviderError("Reconnect Drive to resume automatic ingestion")
            token = accounts.access_token(db, "drive", connected[0])
            cursor_key = f"drive-cursor:{connected[0]}:{config['drive_folder']}"
            cursor = db.execute("SELECT value FROM preferences WHERE key=?", (cursor_key,)).fetchone()
            page = cursor[0] if cursor else None
            for _ in range(5):
                listing = accounts.drive_files(token, config["drive_folder"], page)
                for clip in listing.get("files", []):
                    key = connected[0] + ":" + clip["id"]
                    if db.execute("SELECT 1 FROM studio_drafts WHERE source_key=?", (key,)).fetchone():
                        continue
                    title = Path(clip["name"]).stem[:100] or "Drive video"
                    spec = draft_spec({"title": title, "subtitles": "classic" if os.environ.get(
                        "STUDIO_WHISPER_MODEL") else "off"}, "drive")
                    if os.environ.get("ENABLE_AI") == "true":
                        # AI works from the clip name and niche. It never sees the user's media.
                        metadata = generate(db, title, config["niche"], spec["language"], style=config.get("style", ""))
                        spec = draft_spec({**spec, **metadata}, "drive")
                    store.create_draft(db, spec, "drive", key)
                    return
                page = listing.get("nextPageToken")
                with db:
                    worker_event(db, cursor_key, page or "")
                if not page:
                    break
        if config.get("stock_auto") and store.increment(db, "automatic-stock", 86400, config["daily_limit"]):
            voice = voice_catalog()[config["auto_voice"]]
            ideas = trends("IN", config["niche"], [], db) if os.environ.get("ENABLE_TRENDS") == "true" else []
            recent = {row[0] for row in db.execute("SELECT source_key FROM studio_drafts WHERE source_key IS NOT NULL")}
            idea = next((item for item in ideas if "trend:" + item["id"] not in recent), None)
            if idea is None:
                raise ProviderError("Automatic stock drafts require an unused matching YouTube topic")
            script = generate(db, idea["title"], config["niche"], voice["language"], style=config.get("style", ""))
            spec = draft_spec({**script, "voice": config["auto_voice"], "language": voice["language"]}, "stock")
            store.create_draft(db, spec, source_key="trend:" + idea["id"])
    except (KeyError, ValueError, ProviderError, requests.RequestException) as exc:
        detail = str(exc) if isinstance(exc, ProviderError) else "Check automatic ingestion configuration"
        with db:
            worker_event(db, "automation", detail)


def run_media(path, directory, stop):
    db = store.open_store(path)
    try:
        while not stop.is_set():
            populate(db, store.settings(db))
            step_render(db, directory)
            stop.wait(10)
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / "studio.sqlite3"
    with (directory / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("A worker already owns this data volume") from None
        store.migrate(path)
        db = store.open_store(path)
        stop = Event()
        media = Thread(target=run_media, args=(path, directory, stop), name="media", daemon=True)
        try:
            recover(db)
            if not args.once:
                media.start()
            while True:
                now = int(time.time())
                with db:
                    worker_event(db, "heartbeat", str(now))
                    if now % 3600 < 10:
                        db.execute("DELETE FROM access_requests WHERE created<?", (now - 90 * 86400,))
                config = store.settings(db)
                activate_slot(db, config, now)
                dispatched = step_publish(db, directory, now)
                if args.once:
                    if not dispatched:
                        populate(db, config)
                        step_render(db, directory)
                    break
                if not media.is_alive():
                    raise RuntimeError("Media worker stopped unexpectedly")
                stop.wait(10)
        finally:
            stop.set()
            db.close()


if __name__ == "__main__":
    main()

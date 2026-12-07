"""Creator Pilot's single-operator web app and same-origin API."""
import base64
import hashlib
import hmac
import json
import os
from contextlib import closing
from datetime import datetime, time as wall_time, timedelta
from pathlib import Path
import re
import secrets
import shutil
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from cryptography.fernet import InvalidToken
from flask import Flask, abort, g, jsonify, redirect, request, send_file, session
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash

import accounts
from providers import ProviderError, generate, pexels, trends
import studio_store as store
from studio_media import music_catalog, synthesize, voice_catalog


PLATFORMS = {"youtube", "instagram"}
CONNECTIONS = PLATFORMS | {"drive"}
SESSION_AGE = 12 * 3600
ID = re.compile(r"[A-Za-z0-9_-]{1,200}")


def data_directory():
    return Path(os.environ.get("STUDIO_DATA", ".creator-data")).resolve()


def external_origin():
    origin = os.environ.get("STUDIO_ORIGIN", "http://localhost:3000")
    url = urlsplit(origin)
    if not url.hostname or origin != f"{url.scheme}://{url.netloc}" or url.username or (
        url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"})
    ):
        raise RuntimeError("Set STUDIO_ORIGIN to an HTTPS origin or a local loopback URL")
    return origin


def media_signer():
    return URLSafeTimedSerializer(accounts.key("STUDIO", "SESSION_KEY"), salt="instagram-media-v1")


def day_range(timestamp, zone):
    day = datetime.fromtimestamp(timestamp, zone).date()
    start = datetime.combine(day, wall_time(), zone)
    end = datetime.combine(day + timedelta(days=1), wall_time(), zone)
    return int(start.timestamp()), int(end.timestamp())


def string(data, field, maximum, default="", required=False):
    value = data.get(field, default)
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise ValueError(f"Invalid {field}")
    return value.strip()


def choices(value, allowed):
    if not isinstance(value, list) or any(not isinstance(item, str) or item not in allowed for item in value):
        raise ValueError("Invalid platform selection")
    return list(dict.fromkeys(value))


def draft_spec(data, source):
    title = string(data, "title", 100, required=True)
    language = string(data, "language", 2, "en")
    subtitles = string(data, "subtitles", 8, "classic")
    privacy = string(data, "privacy", 8, "private")
    if language not in {"hi", "en"} or subtitles not in {"classic", "yellow", "boxed", "off"}:
        raise ValueError("Invalid language or subtitles")
    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError("Invalid YouTube privacy setting")
    caption = string(data, "caption", 2000)
    hashtags = data.get("hashtags", [])
    if not isinstance(hashtags, list) or len(hashtags) > 8 or any(
        not isinstance(item, str) or not re.fullmatch(r"#?[\w]{1,40}", item) for item in hashtags
    ):
        raise ValueError("Invalid hashtags")
    spec = {"title": title, "language": language, "caption": caption, "subtitles": subtitles,
            "hashtags": ["#" + tag.lstrip("#") for tag in hashtags], "privacy": privacy}
    if source == "stock":
        voice = string(data, "voice", 80, required=True)
        speed = data.get("speed", 1)
        shots = data.get("shots", [])
        voice_entry = voice_catalog().get(voice)
        if voice_entry is None or language != voice_entry["language"]:
            raise ValueError("Choose an installed voice for the selected language")
        if type(speed) not in (float, int) or not 0.7 <= speed <= 1.4:
            raise ValueError("Voice speed must be between 0.7 and 1.4")
        if not isinstance(shots, list) or not 1 <= len(shots) <= 4 or any(
            not isinstance(shot, str) or not 1 <= len(shot.strip()) <= 80 for shot in shots
        ):
            raise ValueError("Supply one to four stock search phrases")
        spec.update(voice=voice, speed=speed, shots=[shot.strip() for shot in shots],
                    narration=string(data, "narration", 1200, required=True))
    else:
        start, length = data.get("trim_start", 0), data.get("trim_length", 60)
        if type(start) not in (int, float) or not 0 <= start <= 86400 or (
            type(length) not in (int, float) or not 1 <= length <= 60
        ):
            raise ValueError("Choose a trim start and a duration between 1 and 60 seconds")
        spec.update(trim_start=start, trim_length=length)
    music = string(data, "music", 80)
    if music and music not in music_catalog():
        raise ValueError("Choose a configured licensed soundtrack")
    if music:
        spec["music"] = music
    return spec


def create_app():
    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    db_path = directory / "studio.sqlite3"
    store.migrate(db_path)
    origin = external_origin()
    secret = accounts.key("STUDIO", "SESSION_KEY")
    accounts.seal({})
    password_hash = accounts.key("STUDIO", "PASSWORD_HASH")
    if len(secret) < 32 or not password_hash.startswith("scrypt:"):
        raise RuntimeError("Configure a random session key and a scrypt password hash")
    app = Flask(__name__, static_folder="studio_web", static_url_path="/static")
    app.config.update(SECRET_KEY=secret, MAX_CONTENT_LENGTH=16384,
                      SESSION_COOKIE_SECURE=origin.startswith("https:"),
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(seconds=SESSION_AGE))

    @app.before_request
    def security():
        if request.path.startswith(("/static/", "/media/fetch/")) or request.path in {"/", "/health"}:
            return
        g.db = store.open_store(db_path)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("Origin") != origin or not request.is_json:
                abort(403)
        if request.path == "/api/login":
            return
        sid = session.get("id")
        if not isinstance(sid, str) or not g.db.execute(
            "SELECT 1 FROM studio_sessions WHERE digest=? AND expires>?",
            (store.session_digest(sid), int(time.time())),
        ).fetchone():
            abort(401)
        if request.path.startswith("/api/") and not store.increment(g.db, "session-api", 60, 120):
            abort(429)

    @app.teardown_request
    def close(_error):
        if "db" in g:
            g.db.close()

    @app.after_request
    def headers(response):
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
                                       "frame-ancestors 'none'; media-src 'self' blob:; form-action 'self'",
        })
        if origin.startswith("https:"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(ProviderError)
    @app.errorhandler(ValueError)
    @app.errorhandler(InvalidToken)
    @app.errorhandler(requests.RequestException)
    def service_error(error):
        if isinstance(error, (requests.RequestException, InvalidToken)):
            return jsonify(error="The provider or encrypted connection is unavailable"), 502
        if isinstance(error, ProviderError):
            return jsonify(error=str(error)), 502
        return jsonify(error=str(error)), 400

    def http_error(error):
        return jsonify(error=error.description), error.code

    for code in (400, 401, 403, 404, 405, 413, 415, 429, 503):
        app.register_error_handler(code, http_error)

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data

    @app.get("/")
    def home():
        return app.send_static_file("index.html")

    @app.get("/health")
    def health():
        with closing(store.open_store(db_path)) as db:
            db.execute("SELECT 1 FROM studio_drafts LIMIT 1").fetchone()
            heartbeat = db.execute("SELECT value FROM preferences WHERE key='heartbeat'").fetchone()
            return jsonify(web="ok", worker=bool(heartbeat and time.time() - int(heartbeat[0]) < 120))

    @app.post("/api/login")
    def login():
        if not store.increment(g.db, "login", 60, 12):
            abort(429)
        value = string(body(), "password", 250, required=True)
        if not check_password_hash(password_hash, value):
            abort(401)
        old = session.get("id")
        session.clear()
        sid = secrets.token_urlsafe(32)
        with g.db:
            g.db.execute("DELETE FROM studio_sessions WHERE expires<=? OR digest=?",
                         (int(time.time()), store.session_digest(old or "")))
            g.db.execute("INSERT INTO studio_sessions VALUES(?,?)",
                         (store.session_digest(sid), int(time.time()) + SESSION_AGE))
        session.permanent = True
        session["id"] = sid
        return jsonify(ok=True)

    @app.post("/api/logout")
    def logout():
        with g.db:
            g.db.execute("DELETE FROM studio_sessions WHERE digest=?", (store.session_digest(session["id"]),))
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/studio")
    def dashboard():
        connections = [dict(row) for row in g.db.execute("SELECT platform,account,label FROM connections")]
        error = g.db.execute("SELECT value FROM preferences WHERE key='automation'").fetchone()
        return jsonify(automation=error[0] if error else None, settings=store.settings(g.db), drafts=store.drafts(g.db), accounts=connections,
                       publishing=os.environ.get("ENABLE_PUBLISHING") == "true",
                       providers={name: os.environ.get(flag) == "true" for name, flag in (
                           ("ai", "ENABLE_AI"), ("stock", "ENABLE_ASSETS"), ("trends", "ENABLE_TRENDS"))},
                       voices=[{name: v[name] for name in ("id", "label", "language", "license")}
                               for v in voice_catalog().values()],
                       music=[{name: v[name] for name in ("id", "label", "license")}
                              for v in music_catalog().values()])

    @app.post("/api/settings")
    def preferences():
        data = body()
        timezone = string(data, "timezone", 80, "Asia/Kolkata")
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Choose a valid IANA timezone") from None
        times = data.get("times", [])
        if not isinstance(times, list) or len(times) > 6 or any(
            not isinstance(t, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t)
            for t in times
        ):
            raise ValueError("Supply up to six posting times in HH:MM format")
        platforms = choices(data.get("platforms", []), PLATFORMS)
        connected = {row[0] for row in g.db.execute("SELECT platform FROM connections")}
        if set(platforms) - connected:
            raise ValueError("Connect the selected platforms first")
        limit = data.get("daily_limit", 2)
        folder = string(data, "drive_folder", 200)
        if type(limit) is not int or not 1 <= limit <= 6 or (folder and not ID.fullmatch(folder)):
            raise ValueError("Invalid daily limit or Drive folder")
        flags = {name: data.get(name, False) for name in ("paused", "drive_auto", "stock_auto")}
        activation = data.get("autopilot")
        voice = string(data, "auto_voice", 80)
        if any(type(flag) is not bool for flag in flags.values()) or (
            activation is not None and type(activation) is not bool
        ):
            raise ValueError("Invalid settings flags")
        if activation and not os.environ.get("ENABLE_PUBLISHING") == "true":
            raise ValueError("Enable publishing on the worker before opting into autopilot")
        if flags["drive_auto"] and (not folder or "drive" not in connected):
            raise ValueError("Connect Drive and choose a folder first")
        niche = string(data, "niche", 100)
        if flags["stock_auto"] and (not niche or voice not in voice_catalog()):
            raise ValueError("Set a niche and choose an installed voice for automatic stock drafts")
        store.save_settings(g.db, dict(niche=niche, timezone=timezone, times=sorted(set(times)),
                                       platforms=platforms, daily_limit=limit, drive_folder=folder,
                                       auto_voice=voice, **flags), activation)
        return jsonify(settings=store.settings(g.db))

    @app.post("/api/script")
    def script():
        data = body()
        language = string(data, "language", 2, "en")
        if language not in {"en", "hi"}:
            raise ValueError("Choose English or Hindi")
        mode = string(data, "mode", 6, "script")
        if mode not in {"script", "hooks"}:
            raise ValueError("Choose script or hooks")
        return jsonify(generate(g.db, string(data, "topic", 500, required=True),
                                store.settings(g.db)["niche"], language, hooks=mode == "hooks"))

    @app.get("/api/trends")
    def find_trends():
        region = request.args.get("region", "IN")
        channels = list(filter(None, request.args.get("channels", "").split(",")))
        if not re.fullmatch(r"[A-Z]{2}", region) or len(channels) > 5 or any(
            not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel) for channel in channels
        ):
            raise ValueError("Specify a country code and up to five YouTube channel IDs")
        if not store.increment(g.db, "trends", 86400, 20):
            abort(429)
        niche = request.args.get("niche", store.settings(g.db)["niche"])[:100]
        return jsonify(items=trends(region, niche, channels), source="YouTube Data API")

    @app.get("/api/stock")
    def stock():
        if not store.increment(g.db, "pexels-search", 86400, 20):
            abort(429)
        query = string(request.args, "q", 80, required=True)
        return jsonify(items=[{"id": v["id"], "creator": v.get("user", {}).get("name"),
                               "source": v["url"]} for v in pexels(query)])

    @app.post("/api/voice")
    def preview_voice():
        data = body()
        speed = data.get("speed", 1)
        if type(speed) not in (int, float) or not 0.7 <= speed <= 1.4:
            raise ValueError("Invalid voice speed")
        if not store.increment(g.db, "voice-preview", 60, 3):
            abort(429)
        import io
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "sample.wav"
            synthesize(string(data, "text", 220, required=True),
                       string(data, "voice", 80, required=True), speed, output)
            return send_file(io.BytesIO(output.read_bytes()), mimetype="audio/wav")

    @app.post("/api/drafts")
    def add_draft():
        data = body()
        source = string(data, "source", 5, "stock")
        if source not in {"drive", "stock"}:
            raise ValueError("Invalid draft source")
        source_key = None
        if source == "drive":
            file_id = string(data, "file_id", 200, required=True)
            row = g.db.execute("SELECT account FROM connections WHERE platform='drive'").fetchone()
            if row is None or not ID.fullmatch(file_id):
                raise ValueError("Connect Drive and select a valid video")
            source_key = row[0] + ":" + file_id
        draft_id = store.create_draft(g.db, draft_spec(data, source), source, source_key)
        return jsonify(id=draft_id), 201

    @app.post("/api/drafts/<int:draft_id>/review")
    def review(draft_id):
        choice = body().get("approve")
        if type(choice) is not bool:
            raise ValueError("Choose approve or reject")
        store.review(g.db, draft_id, choice)
        return jsonify(ok=True)

    @app.post("/api/drafts/<int:draft_id>/schedule")
    def schedule(draft_id):
        if os.environ.get("ENABLE_PUBLISHING") != "true":
            abort(503, "Publishing is disabled")
        data = body()
        platforms = choices(data.get("platforms"), PLATFORMS)
        due = data.get("due")
        zone = ZoneInfo(store.settings(g.db)["timezone"])
        if data.get("local_time"):
            local = string(data, "local_time", 16, required=True)
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", local):
                raise ValueError("Choose a date and time")
            nominal = datetime.fromisoformat(local)
            due = int(nominal.replace(tzinfo=zone, fold=0).timestamp())
            if datetime.fromtimestamp(due, zone).replace(tzinfo=None) != nominal:
                raise ValueError("That time does not exist in the workspace timezone")
        now = int(time.time())
        if not platforms or type(due) is not int or not now - 60 <= due <= now + 90 * 86400:
            raise ValueError("Select platforms and a time within ninety days")
        bounds = day_range(due, zone)
        store.schedule(g.db, draft_id, due, platforms, *bounds)
        return jsonify(ok=True)


    @app.post("/api/pause")
    def emergency_pause():
        body()
        with store.transaction(g.db):
            values = store.settings(g.db)
            values.pop("autopilot")
            values.pop("streak")
            values["paused"] = True
            g.db.execute("UPDATE settings SET autopilot=0 WHERE id=1")
            store.cancel_automatic(g.db)
            g.db.execute("""
                INSERT INTO preferences VALUES('studio',?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """, (json.dumps(values),))
        return jsonify(ok=True)

    @app.post("/api/drafts/<int:draft_id>/cancel")
    def unschedule(draft_id):
        body()
        with store.transaction(g.db):
            updated = g.db.execute("""
                UPDATE jobs SET status='approved',due=NULL
                WHERE id=? AND status='scheduled' AND id IN (SELECT id FROM studio_drafts)
                AND NOT EXISTS (SELECT 1 FROM deliveries WHERE draft_id=? AND state!='reserved')
            """, (draft_id, draft_id))
            if updated.rowcount != 1:
                raise ValueError("This delivery has already started or is unavailable")
            g.db.execute("DELETE FROM deliveries WHERE draft_id=?", (draft_id,))
            g.db.execute("UPDATE posting_slots SET draft_id=NULL WHERE draft_id=?", (draft_id,))
        return jsonify(ok=True)

    @app.post("/api/drafts/<int:draft_id>/delete")
    def remove_media(draft_id):
        body()
        with store.transaction(g.db):
            row = g.db.execute("""
                UPDATE studio_drafts SET media_state='deleted',spec=CASE WHEN
                    id IN (SELECT id FROM jobs WHERE status IN ('posted','needs_review'))
                    THEN spec ELSE '{}' END
                WHERE id=? AND media_state IN ('ready','failed','queued')
                AND id IN (SELECT id FROM jobs WHERE status NOT IN ('scheduled','running'))
                RETURNING id
            """, (draft_id,)).fetchone()
            if not row:
                raise ValueError("This video is unavailable or is being processed")
            g.db.execute("UPDATE jobs SET status='archived' WHERE id=? AND status IN ('draft','approved','rejected')",
                         (draft_id,))
        path = directory / "media" / str(draft_id)
        if path.exists():
            shutil.rmtree(path)
        return jsonify(ok=True)

    @app.get("/api/drafts/<int:draft_id>/<kind>")
    def private_media(draft_id, kind):
        path = {"video": "video.mp4", "subtitles": "captions.srt"}.get(kind)
        row = g.db.execute("SELECT media_state FROM studio_drafts WHERE id=?", (draft_id,)).fetchone()
        if not path or not row or row[0] != "ready":
            abort(404)
        media = directory / "media" / str(draft_id) / path
        if not media.is_file():
            abort(404)
        return send_file(media, conditional=True, mimetype="video/mp4" if kind == "video" else "application/x-subrip")

    @app.get("/media/fetch/<ticket>")
    def temporary_media(ticket):
        try:
            draft_id = media_signer().loads(ticket, max_age=1800)
        except BadSignature:
            abort(404)
        if type(draft_id) is not int:
            abort(404)
        db = store.open_store(db_path)
        try:
            posting = db.execute("""
                SELECT 1 FROM jobs j JOIN deliveries d ON d.draft_id=j.id
                WHERE j.id=? AND j.status='running' AND d.platform='instagram' AND d.state='submitting'
            """, (draft_id,)).fetchone()
        finally:
            db.close()
        media = directory / "media" / str(draft_id) / "video.mp4"
        if not posting or not media.is_file():
            abort(404)
        return send_file(media, mimetype="video/mp4", conditional=True)

    @app.post("/api/connections/<platform>/authorize")
    def authorize(platform):
        body()
        if platform not in CONNECTIONS:
            abort(404)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        url = accounts.consent_url(platform, f"{origin}/oauth/{platform}", state, challenge)
        now = int(time.time())
        sid = store.session_digest(session["id"])
        with store.transaction(g.db):
            g.db.execute("DELETE FROM oauth_states WHERE expires<=? OR session_digest=?", (now, sid))
            g.db.execute("INSERT INTO oauth_states VALUES(?,?,?)", (store.session_digest(state), sid, now + 600))
        session["oauth"] = [platform, state, verifier, now]
        return jsonify(url=url)

    @app.get("/oauth/<platform>")
    def callback(platform):
        pending = session.pop("oauth", None)
        state, code = request.args.get("state", ""), request.args.get("code", "")
        if (not pending or platform not in CONNECTIONS or pending[0] != platform
                or time.time() - pending[3] > 600 or not hmac.compare_digest(pending[1], state)):
            abort(403)
        with store.transaction(g.db):
            consumed = g.db.execute("""
                DELETE FROM oauth_states WHERE digest=? AND session_digest=? AND expires>? RETURNING digest
            """, (store.session_digest(state), store.session_digest(session["id"]), int(time.time()))).fetchone()
        if not consumed:
            abort(403)
        if not code:
            return redirect("/?connection=denied")
        try:
            account, label, credentials = accounts.exchange(
                platform, code, f"{origin}/oauth/{platform}", pending[2]
            )
        except (ProviderError, requests.RequestException, KeyError, ValueError):
            return redirect("/?connection=failed")
        with store.transaction(g.db):
            previous = g.db.execute("SELECT account FROM connections WHERE platform=?", (platform,)).fetchone()
            if previous and previous[0] != account:
                return redirect("/?connection=disconnect-first")
            g.db.execute("""
                INSERT INTO connections VALUES(?,?,?,?)
                ON CONFLICT(platform) DO UPDATE SET account=excluded.account,label=excluded.label,secret=excluded.secret
            """, (platform, account, label, accounts.seal(credentials)))
        return redirect("/?connection=connected")

    @app.post("/api/connections/<platform>/disconnect")
    def remove_connection(platform):
        body()
        if platform not in CONNECTIONS:
            abort(404)
        secret = store.disconnect(g.db, platform)
        if secret and platform != "instagram":
            try:
                accounts.revoke(platform, secret)
            except (ProviderError, requests.RequestException, InvalidToken, ValueError):
                return jsonify(ok=True, revoke="Use Google account settings to revoke the provider grant")
        return jsonify(ok=True, revoke="Remove Creator Pilot in Instagram settings to revoke the provider grant"
                       if platform == "instagram" and secret else None)

    @app.get("/api/connections/<platform>/recent")
    def recent(platform):
        if platform not in PLATFORMS:
            abort(404)
        if not store.increment(g.db, platform + "-recent", 3600, 12):
            abort(429)
        token = accounts.access_token(g.db, platform)
        if platform == "instagram":
            row = g.db.execute("SELECT account FROM connections WHERE platform='instagram'").fetchone()
            items = accounts.instagram_get(row[0] + "/media", token,
                                           "id,caption,permalink,media_type,timestamp,like_count,comments_count")
            return jsonify(items=items.get("data", [])[:12])
        result = accounts.youtube_data("channels", {"part": "contentDetails", "mine": "true"}, token)
        channels = result.get("items", [])
        if not channels:
            return jsonify(items=[])
        playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        result = accounts.youtube_data("playlistItems", {"part": "contentDetails", "playlistId": playlist,
                                                        "maxResults": 12}, token)
        ids = [item["contentDetails"]["videoId"] for item in result.get("items", [])]
        if not ids:
            return jsonify(items=[])
        result = accounts.youtube_data("videos", {"part": "snippet,statistics", "id": ",".join(ids)}, token)
        return jsonify(items=[{"id": item["id"], "caption": item["snippet"]["title"],
                               "permalink": "https://www.youtube.com/watch?v=" + item["id"],
                               **item.get("statistics", {})} for item in result.get("items", [])])

    @app.get("/api/drive")
    def drive():
        if not store.increment(g.db, "drive-list", 60, 15):
            abort(429)
        connected = g.db.execute("SELECT account FROM connections WHERE platform='drive'").fetchone()
        if not connected:
            raise ProviderError("Connect Google Drive first")
        listing = accounts.drive_files(accounts.access_token(g.db, "drive", connected[0]),
                                       request.args.get("folder", "root"),
                                       request.args.get("page", "")[:1000],
                                       request.args.get("kind") == "folders")
        used = {row[0] for row in g.db.execute("SELECT source_key FROM studio_drafts WHERE source='drive'")}
        for file in listing.get("files", []):
            file["used"] = connected[0] + ":" + file["id"] in used
        return jsonify(listing)

    return app

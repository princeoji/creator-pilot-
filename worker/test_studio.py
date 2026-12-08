"""Exercise the studio through login, review, scheduling and delivery recording."""
import base64
import hmac
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

from studio import create_app, day_range, media_signer, next_posting_slot
import studio_store as store
import studio_worker as worker

ORIGIN = "http://localhost:3000"
PASSWORD = "a generated development test password"


class StudioTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            "STUDIO_DATA": self.temp.name,
            "STUDIO_ORIGIN": ORIGIN,
            "STUDIO_SESSION_KEY": "test-only-session-key-with-more-than-32-characters",
            "STUDIO_PASSWORD_HASH": generate_password_hash(PASSWORD),
            "STUDIO_TOKEN_KEY": Fernet.generate_key().decode(),
            "ENABLE_PUBLISHING": "true",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app()
        app.config["TESTING"] = True
        self.client = app.test_client()
        self.db = store.open_store(self.directory / "studio.sqlite3")
        self.addCleanup(self.db.close)

    def post(self, path, data):
        return self.client.post(path, json=data, headers={"Origin": ORIGIN})

    def login(self):
        result = self.post("/api/login", {"password": PASSWORD})
        self.assertEqual(result.status_code, 200)
        self.assertIn("HttpOnly", result.headers["Set-Cookie"])

    def seed(self, digest="source-content"):
        draft = store.create_draft(self.db, {"title": "Creator Pilot", "caption": "Hello",
                                            "hashtags": ["#shorts"], "privacy": "private"})
        with self.db:
            self.db.execute("UPDATE studio_drafts SET media_state='ready',media_hash=? WHERE id=?",
                            (digest, draft))
        return draft

    def connect(self, platforms=("youtube", "instagram")):
        with self.db:
            self.db.executemany("INSERT INTO connections VALUES(?,?,?,?)",
                                [(p, "account-" + p, p.title(), b"test fixture") for p in platforms])

    def prepare(self, draft, platforms):
        self.assertEqual(self.post(f"/api/drafts/{draft}/review", {"approve": True}).status_code, 200)
        return self.post(f"/api/drafts/{draft}/schedule", {"platforms": platforms, "due": int(time.time())})

    def test_authentication_csrf_and_logout(self):
        self.assertEqual(self.client.get("/api/studio").status_code, 401)
        self.assertEqual(self.client.post("/api/login", json={"password": PASSWORD}).status_code, 403)
        self.assertEqual(self.post("/api/login", {"password": "wrong"}).status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/api/studio").status_code, 200)
        self.assertEqual(self.client.get("/api/drafts/1/video").status_code, 404)
        self.assertEqual(self.post("/api/logout", {}).status_code, 200)
        self.assertEqual(self.client.get("/api/studio").status_code, 401)

    def test_pause_cancel_and_duplicate_reservation(self):
        self.login()
        self.connect(("youtube",))
        first, duplicate = self.seed(), self.seed()
        self.assertEqual(self.prepare(first, ["youtube"]).status_code, 200)
        self.assertEqual(self.prepare(duplicate, ["youtube"]).status_code, 400)
        self.assertEqual(self.post(f"/api/drafts/{first}/cancel", {}).status_code, 200)
        self.assertEqual(self.post("/api/pause", {}).status_code, 200)
        self.assertFalse(worker.step_publish(self.db, self.directory, int(time.time())))
        self.assertTrue(store.settings(self.db)["paused"])

    def test_partial_success_is_kept_and_ambiguous_delivery_never_repeats(self):
        self.login()
        self.connect()
        draft = self.seed()
        self.assertEqual(self.prepare(draft, ["youtube", "instagram"]).status_code, 200)
        now = int(time.time())
        artifact = self.directory / "media" / str(draft) / "video.mp4"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"local artifact fixture")
        with patch.object(worker.accounts, "access_token", return_value="mock"), patch.object(
            worker, "youtube_upload", return_value={"id": "yt_example"}
        ) as youtube, patch.object(worker, "instagram_upload", side_effect=TimeoutError) as instagram:
            self.assertTrue(worker.step_publish(self.db, self.directory, now))
            self.assertFalse(worker.step_publish(self.db, self.directory, now))
            youtube.assert_called_once()
            instagram.assert_called_once()
        result = self.client.get("/api/studio").json["drafts"][0]
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual({d["platform"]: (d["state"], d["remote_id"]) for d in result["deliveries"]},
                         {"youtube": ("posted", "yt_example"), "instagram": ("unknown", None)})

    def test_recovery_never_requeues_interrupted_publication(self):
        self.login()
        self.connect(("youtube",))
        draft = self.seed()
        self.assertEqual(self.prepare(draft, ["youtube"]).status_code, 200)
        with self.db:
            self.db.execute("UPDATE jobs SET status='running' WHERE id=?", (draft,))
            self.db.execute("UPDATE deliveries SET state='submitting' WHERE draft_id=?", (draft,))
        worker.recover(self.db)
        self.assertEqual(store.drafts(self.db)[0]["deliveries"][0]["state"], "unknown")
        self.assertFalse(worker.step_publish(self.db, self.directory, int(time.time())))

    def test_retry_only_submits_unattempted_platforms(self):
        self.login()
        self.connect()
        draft = self.seed()
        self.assertEqual(self.prepare(draft, ["youtube", "instagram"]).status_code, 200)
        artifact = self.directory / "media" / str(draft) / "video.mp4"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"local artifact fixture")
        with self.db:
            self.db.execute("UPDATE jobs SET status='needs_review' WHERE id=?", (draft,))
            self.db.execute("UPDATE deliveries SET state='unknown' WHERE platform='instagram'")
            self.db.execute("UPDATE deliveries SET state='blocked' WHERE platform='youtube'")
        retry = f"/api/drafts/{draft}/retry-delivery"
        self.assertEqual(self.post(retry, {}).json, {"platforms": ["youtube"]})
        self.assertEqual(self.post(retry, {}).status_code, 400)
        with patch.object(worker.accounts, "access_token", return_value="mock"), patch.object(
            worker, "youtube_upload", return_value={"id": "recovered_short"}
        ) as youtube, patch.object(worker, "instagram_upload") as instagram:
            self.assertTrue(worker.step_publish(self.db, self.directory, int(time.time())))
            youtube.assert_called_once()
            instagram.assert_not_called()
        result = store.drafts(self.db)[0]
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual({d["platform"]: d["state"] for d in result["deliveries"]},
                         {"instagram": "unknown", "youtube": "posted"})
        self.assertEqual(self.post(retry, {}).status_code, 400)

    def test_recovery_recognizes_a_delivery_already_recorded(self):
        self.login()
        self.connect(("youtube",))
        draft = self.seed()
        self.assertEqual(self.prepare(draft, ["youtube"]).status_code, 200)
        with self.db:
            self.db.execute("UPDATE jobs SET status='running' WHERE id=?", (draft,))
            self.db.execute("UPDATE deliveries SET state='posted',remote_id='saved_clip' WHERE draft_id=?", (draft,))
        worker.recover(self.db)
        self.assertEqual(store.drafts(self.db)[0]["status"], "posted")
        self.assertFalse(worker.step_publish(self.db, self.directory, int(time.time())))

    def test_drive_oauth_saves_encrypted_token_and_checks_read_access(self):
        from accounts import unseal
        self.assertEqual(self.client.get("/api/integrations").status_code, 401)
        self.login()
        self.assertEqual(self.post("/api/connections/drive/authorize", {}).status_code, 503)
        with patch.dict(os.environ, {"DRIVE_CLIENT_ID": "fixture-drive-id", "DRIVE_CLIENT_SECRET": "fixture-secret"}):
            status = self.client.get("/api/integrations").json
            self.assertTrue(status["oauth"]["drive"])
            self.assertNotIn("fixture-secret", json.dumps(status))
            consent = self.post("/api/connections/drive/authorize", {}).json["url"]
            params = parse_qs(urlsplit(consent).query)
            self.assertEqual(params["redirect_uri"], [ORIGIN + "/oauth/drive"])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            callback = "/oauth/drive?state=" + params["state"][0] + "&code=fixture-grant"
            with patch("studio.accounts.exchange", return_value=("account-drive", "Drive", {"refresh": "fixture-token"})):
                self.assertEqual(self.client.get(callback).location, "/?connection=connected")
            self.assertEqual(self.client.get(callback).status_code, 403)
            token = self.db.execute("SELECT secret FROM connections WHERE platform='drive'").fetchone()[0]
            self.assertNotIn(b"fixture-token", token)
            self.assertEqual(unseal(token), {"refresh": "fixture-token"})
            with patch("studio.accounts.access_token", return_value="mock"), patch(
                "studio.accounts.drive_files", return_value={"files": []}
            ) as list_files:
                verified = self.post("/api/integrations/drive/check", {})
                list_files.assert_called_once_with("mock", "root", None)
            self.assertEqual(verified.status_code, 200)
            self.assertIn("read-only", verified.json["detail"])
            self.assertEqual(self.client.get("/api/integrations").json["checks"]["drive"], verified.json)

    def test_approve_next_slot_respects_timezone_daily_limit_and_reserved_slots(self):
        from datetime import datetime

        self.login()
        self.connect(("youtube",))
        timezone = ZoneInfo("Asia/Kolkata")
        self.assertEqual(self.post("/api/settings", {"platforms": ["youtube"], "times": ["19:30", "21:30"],
                                                      "daily_limit": 1}).status_code, 200)
        first, second = self.seed("first"), self.seed("second")
        now = int(datetime(2026, 12, 8, 18, tzinfo=timezone).timestamp())
        expected = datetime(2026, 12, 8, 19, 30, tzinfo=timezone)
        def fixed_slot(db, draft_id, _now, config):
            return next_posting_slot(db, draft_id, now, config)

        with patch("studio.next_posting_slot", side_effect=fixed_slot):
            response = self.post(f"/api/drafts/{first}/next-slot", {})
            other = self.post(f"/api/drafts/{second}/next-slot", {})
        self.assertEqual(response.json, {"platforms": ["youtube"], "due": int(expected.timestamp())})
        tomorrow = datetime(2026, 12, 9, 19, 30, tzinfo=timezone)
        self.assertEqual(other.json["due"], int(tomorrow.timestamp()))
        self.assertEqual(store.settings(self.db)["streak"], 2)
        with self.db:
            self.db.execute("UPDATE settings SET autopilot=1 WHERE id=1")
        self.seed("automatic")
        worker.activate_slot(self.db, store.settings(self.db), int(expected.timestamp()))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs WHERE status='scheduled'").fetchone()[0], 2)

    def test_next_slot_conflict_does_not_approve_the_draft(self):
        self.login()
        self.connect(("youtube",))
        self.assertEqual(self.post("/api/settings", {"platforms": ["youtube"], "times": ["19:30"]}).status_code, 200)
        first, duplicate = self.seed(), self.seed()
        self.assertEqual(self.post(f"/api/drafts/{first}/next-slot", {}).status_code, 200)
        failure = self.post(f"/api/drafts/{duplicate}/next-slot", {})
        self.assertEqual(failure.status_code, 400)
        self.assertEqual(store.drafts(self.db)[0]["status"], "draft")
        self.assertEqual(store.settings(self.db)["streak"], 1)

    def test_stock_choices_are_validated_and_selected_by_provider_id(self):
        from providers import ProviderError, stock_download

        self.login()
        draft = {"title": "A garden", "narration": "Welcome to the garden.", "source": "stock",
                 "voice": "fixture", "shots": ["flowers", "grass"], "stock_ids": [321, None]}
        with patch("studio.voice_catalog", return_value={"fixture": {"language": "en"}}):
            self.assertEqual(self.post("/api/drafts", {**draft, "stock_ids": [321, 321]}).status_code, 400)
            self.assertEqual(self.post("/api/drafts", {**draft, "stock_ids": ["https://example.test", None]}).status_code, 400)
            self.assertEqual(self.post("/api/drafts", draft).status_code, 201)
        self.assertEqual(store.drafts(self.db)[0]["spec"]["stock_ids"], [321, None])
        with patch("providers.pexels_request", return_value={"id": 322}) as request:
            with self.assertRaisesRegex(ProviderError, "selected Pexels clip"):
                stock_download("flowers", self.directory / "video", set(), self.db, selected=321)
            request.assert_called_once_with("videos/321", self.db)

    def test_instagram_signals_compare_connected_reels_with_visible_metrics(self):
        self.login()
        self.connect(("instagram",))
        media = [
            {"id": "12345", "media_product_type": "REELS", "caption": "Garden tip", "like_count": 100,
             "comments_count": 10},
            {"id": "12346", "media_product_type": "REELS", "caption": "Garden layout",
             "comments_count": 1},
            {"id": "12347", "media_product_type": "FEED", "caption": "Garden photo", "like_count": 1000,
             "comments_count": 12},
        ]
        media += [{"id": "peer" + str(index), "media_product_type": "REELS", "caption": "Other topic",
                   "like_count": 9, "comments_count": 1} for index in range(3)]
        with patch("studio.accounts.access_token", return_value="test-token") as token, patch(
            "studio.accounts.instagram_get", return_value={"data": media}
        ) as instagram:
            result = self.client.get("/api/trends/instagram?niche=garden")
            self.assertEqual(result.status_code, 200)
            token.assert_called_once()
            self.assertEqual(instagram.call_args.args[0], "account-instagram/media")
        items = result.json["items"]
        self.assertEqual([item["id"] for item in items], ["12345", "12346"])
        self.assertEqual(items[0]["multiple"], 11)
        self.assertIsNone(items[1]["engagement"])

    def test_ai_accepts_five_unique_ideas_and_extracts_opt_in_style(self):
        import requests

        self.login()
        with patch.dict(os.environ, {"ENABLE_AI": "true", "GROQ_API_KEY": "fixture", "GROQ_MODEL": "llama-3.1-8b-instant"}):
            def respond(_url, **request):
                prompt = request["json"]["messages"][0]["content"]
                result = {"style": "Use short, upbeat sentences."} if "Analyze the supplied" in prompt else {
                    "ideas": ["Idea " + str(index) for index in range(5)]
                }
                response = requests.Response()
                response.status_code = 200
                response._content = json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()
                return response

            with patch("providers.requests.post", side_effect=respond) as request:
                ideas = self.post("/api/script", {"topic": "Gardening", "mode": "ideas", "language": "en"})
                style = self.post("/api/style", {"samples": ["Water thoroughly!", "Check the soil each morning."]})
                self.assertEqual(self.post("/api/style", {"samples": ["only one"]}).status_code, 400)
                self.assertEqual(request.call_count, 2)
        self.assertEqual(ideas.json["ideas"], ["Idea " + str(index) for index in range(5)])
        self.assertEqual(style.json["style"], "Use short, upbeat sentences.")
        self.assertFalse(store.settings(self.db).get("style"))

    def test_autopilot_requires_explicit_opt_in_and_reject_resets(self):
        self.login()
        self.connect(("youtube",))
        data = {"platforms": ["youtube"], "times": ["19:30"], "autopilot": True}
        self.assertEqual(self.post("/api/settings", data).status_code, 400)
        for index in range(10):
            store.review(self.db, self.seed(str(index)), True)
        self.assertFalse(store.settings(self.db)["autopilot"])
        self.assertEqual(self.post("/api/settings", data).status_code, 200)
        self.assertTrue(store.settings(self.db)["autopilot"])
        draft = self.seed()
        self.assertEqual(self.post(f"/api/drafts/{draft}/review", {"approve": False}).status_code, 200)
        self.assertEqual(store.settings(self.db)["streak"], 0)
        self.assertFalse(store.settings(self.db)["autopilot"])

    def test_recurring_slot_is_claimed_once_and_honors_daily_limit(self):
        self.login()
        self.connect(("youtube",))
        config = store.settings(self.db)
        with self.db:
            self.db.execute("UPDATE settings SET streak=10 WHERE id=1")
        data = {**config, "platforms": ["youtube"], "times": ["19:30"], "autopilot": True, "daily_limit": 1}
        self.assertEqual(self.post("/api/settings", data).status_code, 200)
        config = store.settings(self.db)
        self.seed("first")
        self.seed("second")
        from datetime import datetime
        slot = int(datetime(2026, 12, 7, 19, 30, tzinfo=ZoneInfo("Asia/Kolkata")).timestamp())
        worker.activate_slot(self.db, config, slot)
        worker.activate_slot(self.db, config, slot + 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM posting_slots").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs WHERE status='scheduled'").fetchone()[0], 1)
        start, end = day_range(1773018000, ZoneInfo("America/New_York"))
        self.assertEqual(end - start, 23 * 3600)

    def test_oauth_rejects_unbound_callback(self):
        self.login()
        self.assertEqual(self.client.get("/oauth/drive?state=forged&code=test").status_code, 403)


    def test_media_requires_session_or_active_instagram_delivery(self):
        self.login()
        self.connect(("instagram",))
        draft = self.seed()
        folder = self.directory / "media" / str(draft)
        folder.mkdir(parents=True)
        (folder / "video.mp4").write_bytes(b"test media response")
        self.assertEqual(self.prepare(draft, ["instagram"]).status_code, 200)
        ticket = media_signer().dumps(draft)
        public = "/media/fetch/" + ticket
        self.assertEqual(self.client.get(public).status_code, 404)
        with self.db:
            self.db.execute("UPDATE jobs SET status='running' WHERE id=?", (draft,))
            self.db.execute("UPDATE deliveries SET state='submitting' WHERE draft_id=?", (draft,))
        with self.client.get(public, headers={"Range": "bytes=0-3"}) as response:
            self.assertEqual(response.status_code, 206)
        self.assertEqual(self.client.get(public + "changed").status_code, 404)
        self.post("/api/logout", {})
        self.assertEqual(self.client.get(f"/api/drafts/{draft}/video").status_code, 401)

    def test_drive_id_is_included_in_duplicate_protection(self):
        self.login()
        self.connect(("drive",))
        data = {"source": "drive", "file_id": "sample_171", "title": "Phone footage", "subtitles": "off"}
        self.assertEqual(self.post("/api/drafts", data).status_code, 201)
        self.assertEqual(self.post("/api/drafts", data).status_code, 400)
        self.assertEqual(store.drafts(self.db)[0]["source"], "drive")

    def test_ai_falls_back_on_provider_quota(self):
        self.login()
        with patch.dict(os.environ, {"ENABLE_AI": "true", "GEMINI_API_KEY": "fixture",
                                    "GROQ_API_KEY": "fixture", "GEMINI_MODEL": "gemini-2.5-flash-lite",
                                    "GROQ_MODEL": "llama-3.1-8b-instant"}):
            import requests
            primary = requests.Response()
            primary.status_code = 429
            secondary = requests.Response()
            secondary.status_code = 200
            script = {"title": "Title", "narration": "Narration", "caption": "Caption",
                      "hashtags": ["#topic"], "shots": ["sky"]}
            secondary._content = json.dumps({"choices": [{"message": {"content": json.dumps(script)}}]}).encode()
            with patch("providers.requests.post", side_effect=[primary, secondary]) as call:
                result = self.post("/api/script", {"topic": "Studio test", "language": "en"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["provider"], "Groq")
        self.assertEqual(call.call_count, 2)


    def test_media_can_stream_private_storage_with_byte_range(self):
        self.login()
        draft = self.seed()
        body = io.BytesIO(b"1234")
        body.iter_chunks = lambda: iter((b"1234",))
        with patch("studio.artifact_storage.get", return_value={
            "Body": body, "ContentLength": 4, "ContentRange": "bytes 0-3/16",
        }) as get:
            with self.client.get(f"/api/drafts/{draft}/video", headers={"Range": "bytes=0-3"}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, b"1234")
                self.assertEqual(response.headers["Content-Range"], "bytes 0-3/16")
            get.assert_called_once_with(draft, "video.mp4", "bytes=0-3", False)
        self.assertTrue(body.closed)

    def test_preapproval_metadata_and_failed_render_controls(self):
        self.login()
        draft = self.seed()
        self.assertEqual(self.post(f"/api/drafts/{draft}/metadata", {"title": "Revised"}).status_code, 200)
        self.assertEqual(store.drafts(self.db)[0]["topic"], "Revised")
        self.assertEqual(self.post(f"/api/drafts/{draft}/review", {"approve": True}).status_code, 200)
        self.assertEqual(self.post(f"/api/drafts/{draft}/metadata", {"title": "Too late"}).status_code, 400)
        pending = store.create_draft(self.db, {"title": "Failed example"})
        with self.db:
            self.db.execute("UPDATE studio_drafts SET media_state='failed',error='fixture' WHERE id=?", (pending,))
        self.assertEqual(self.post(f"/api/drafts/{pending}/retry-render", {}).status_code, 200)
        self.assertEqual(store.drafts(self.db)[0]["media_state"], "queued")

    def test_instagram_deletion_requires_signature_and_redacts_identifiers(self):
        self.login()
        draft = self.seed()
        with self.db:
            self.db.execute("INSERT INTO connections VALUES('instagram','12345','Example',?)", (b"fixture",))
        self.assertEqual(self.prepare(draft, ["instagram"]).status_code, 200)
        callback = "/privacy/instagram-deletion"
        secret = b"test-meta-callback-secret"
        def encoded(value):
            return base64.urlsafe_b64encode(value).decode().rstrip("=")
        payload = encoded(json.dumps({"user_id": "12345", "algorithm": "HMAC-SHA256"}).encode())
        signature = encoded(hmac.digest(secret, payload.encode(), "sha256"))
        with patch.dict(os.environ, {"META_CALLBACK_SECRET": secret.decode()}):
            invalid = self.client.post(callback, data={"signed_request": "forged." + payload})
            self.assertEqual(invalid.status_code, 403)
            response = self.client.post(callback, data={"signed_request": signature + "." + payload})
            repeated = self.client.post(callback, data={"signed_request": signature + "." + payload})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, repeated.json)
        self.assertEqual(self.client.get(response.json["url"]).json, {"status": "completed"})
        self.assertIsNone(self.db.execute("SELECT 1 FROM connections WHERE platform='instagram'").fetchone())
        delivery = self.db.execute("SELECT account,state,remote_id FROM deliveries").fetchone()
        self.assertNotEqual(delivery["account"], "12345")
        self.assertEqual((delivery["state"], delivery["remote_id"]), ("removed", None))

    def test_ambiguous_youtube_delivery_can_record_verified_platform_id(self):
        self.login()
        self.connect(("youtube",))
        draft = self.seed()
        self.assertEqual(self.prepare(draft, ["youtube"]).status_code, 200)
        with self.db:
            self.db.execute("UPDATE jobs SET status='needs_review' WHERE id=?", (draft,))
            self.db.execute("UPDATE deliveries SET state='unknown' WHERE draft_id=?", (draft,))
        data = {"platform": "youtube", "remote_id": "verified_short"}
        with patch("studio.accounts.access_token", return_value="fixture"), patch(
            "studio.accounts.youtube_data", return_value={"items": [
                {"id": "verified_short", "snippet": {"channelId": "account-youtube"}},
            ]}
        ):
            result = self.post(f"/api/drafts/{draft}/reconcile", data)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(store.drafts(self.db)[0]["status"], "posted")


    def test_stock_search_reports_shared_daily_request_limit(self):
        self.login()
        import requests
        from providers import ProviderError, pexels
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"videos":[]}'
        with patch.dict(os.environ, {"ENABLE_ASSETS": "true", "PEXELS_API_KEY": "fixture",
                                    "PEXELS_DAILY_REQUESTS": "1"}), patch(
            "providers.requests.get", return_value=response
        ) as call:
            self.assertEqual(self.client.get("/api/stock?q=sky").status_code, 200)
            with self.assertRaisesRegex(ProviderError, "daily request limit"):
                pexels("second query", self.db)
            counter = next(item for item in self.client.get("/api/studio").json["quota"] if item["name"] == "Pexels")
        self.assertEqual(counter, {"name": "Pexels", "used": 1, "limit": 1})
        call.assert_called_once()
        self.assertEqual(call.call_args.args[0], "https://api.pexels.com/v1/videos/search")

    def test_access_requests_are_opt_in_and_private(self):
        route = "/api/access-requests"
        data = {"email": "creator@example.test", "niche": "Gardening"}
        self.assertEqual(self.client.get("/signup").status_code, 404)
        self.assertEqual(self.post(route, data).status_code, 404)
        with patch.dict(os.environ, {"STUDIO_ENABLE_ACCESS_REQUESTS": "true"}):
            with self.client.get("/signup") as response:
                self.assertEqual(response.status_code, 200)
            self.assertEqual(self.client.post(route, json=data).status_code, 403)
            self.assertEqual(self.post(route, data).status_code, 202)
            self.assertEqual(self.post(route, {**data, "email": "Creator@example.test"}).status_code, 202)
            self.assertEqual(self.client.get(route).status_code, 401)
            self.assertEqual(self.client.get("/api/studio").status_code, 401)
            self.login()
            items = self.client.get(route).json["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["email"], data["email"])
            self.assertEqual(self.post(f"{route}/{items[0]['id']}/remove", {}).status_code, 200)
            self.assertEqual(self.client.get(route).json["items"], [])

    def test_persistent_schema_can_reopen_existing_queue(self):
        old = self.directory / "legacy.sqlite3"
        import queue_store
        legacy = queue_store.Queue(old)
        draft = legacy.add("Existing prototype job")
        legacy.review(draft, True)
        legacy.db.close()
        store.migrate(old)
        with sqlite3.connect(old) as check:
            self.assertEqual(check.execute("SELECT status FROM jobs").fetchone()[0], "approved")


class CaptionAlignmentTest(unittest.TestCase):
    def test_recognition_substitution_uses_script_and_preserves_timing(self):
        from captions import align_narration

        recognized = [(0, 0.4, " Creator"), (0.4, 0.8, " Pilot"),
                      (0.8, 1.4, " video"), (1.4, 2, " passions.")]
        corrected = align_narration(recognized, "Creator Pilot video captions.")
        self.assertEqual(corrected, [(0, 0.4, "Creator"), (0.4, 0.8, "Pilot"),
                                     (0.8, 1.4, "video"), (1.4, 2, "captions.")])
        self.assertEqual(align_narration(recognized, "Entirely different words here"), recognized)
        self.assertEqual(align_narration(recognized, "A short phrase"), recognized)


@unittest.skipUnless(os.environ.get("STUDIO_MEDIA_TEST") == "true", "requires installed voice and Whisper models")
class MediaTest(unittest.TestCase):
    def test_vertical_voice_caption_and_multiscene_render(self):
        from studio_media import probe, render_job, voice_catalog
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            fixture = directory / "fixture.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                            "-i", "testsrc2=size=360x640:rate=24", "-t", "1", "-c:v",
                            "libx264", "-threads", "2", str(fixture)], check=True)
            def stock(query, destination, _seen, _db, selected=None):
                destination.write_bytes(fixture.read_bytes())
                return {"id": selected or 123, "source": "local test pattern", "creator": "FFmpeg", "query": query}
            voices = [model for model in voice_catalog().values() if model["language"] == "en"]
            voice = sorted(voices, key=lambda model: "path" not in model)[0]["id"]
            spec = {"narration": "Creator Pilot is ready. This test checks synchronized video captions.",
                    "voice": voice, "speed": 1, "language": "en", "subtitles": "classic",
                    "shots": ["first scene", "second scene"], "stock_ids": [456, None]}
            with patch("studio_media.stock_download", side_effect=stock):
                identity, attribution = render_job(None, {"id": 1, "source": "stock"}, spec, directory)
            result = directory / "media" / "1"
            self.assertEqual(len(identity), 64)
            self.assertEqual([item["id"] for item in attribution], [456, 123])
            streams = probe(result / "video.mp4")["streams"]
            self.assertEqual((streams[0]["width"], streams[0]["height"], streams[0]["codec_name"]),
                             (1080, 1920, "h264"))
            self.assertEqual(streams[1]["codec_name"], "aac")
            srt = (result / "captions.srt").read_text()
            cues = [cue.splitlines() for cue in srt.strip().split("\n\n")]
            time_ranges = [cue[1].split(" --> ") for cue in cues]
            for start, end in time_ranges:
                self.assertLess(start, end)
            self.assertEqual([start for start, _ in time_ranges], sorted(start for start, _ in time_ranges))
            expected = set(re.findall(r"\w+", spec["narration"].casefold()))
            actual = set(re.findall(r"\w+", " ".join(cue[2] for cue in cues).casefold()))
            self.assertGreaterEqual(len(expected & actual), 8)

    def test_silent_drive_clip_trims_and_receives_aac(self):
        from studio_media import digest, probe, render_job
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            fixture = directory / "silent.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                            "-i", "testsrc2=size=360x640:rate=24", "-t", "3", "-c:v",
                            "libx264", "-threads", "2", str(fixture)], check=True)
            spec = {"subtitles": "off", "language": "en", "trim_start": 1, "trim_length": 1.5}
            with patch("studio_media.access_token", return_value="fixture-token"), patch(
                "studio_media.download", return_value=fixture
            ):
                identity, _ = render_job(None, {"id": 1, "source": "drive", "source_key": "account:clip"},
                                         spec, directory)
            result = probe(directory / "media" / "1" / "video.mp4")
            self.assertEqual(identity, digest(fixture))
            self.assertAlmostEqual(float(result["format"]["duration"]), 1.5, delta=0.1)
            self.assertEqual(result["streams"][1]["codec_name"], "aac")

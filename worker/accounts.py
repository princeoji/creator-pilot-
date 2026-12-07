"""OAuth helpers. Store refresh credentials encrypted, scoped to the selected account."""
import json
import os
import re
import time
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet

from providers import ProviderError, response_json, youtube_data

GOOGLE_SCOPE = {
    "drive": "https://www.googleapis.com/auth/drive.readonly",
    "youtube": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
}


def graph_base():
    version = os.environ.get("META_GRAPH_VERSION", "")
    if not re.fullmatch(r"v[0-9]+\.0", version):
        raise ProviderError("Configure a supported Meta Graph API version")
    return "https://graph.instagram.com/" + version


def key(platform, field):
    value = os.environ.get(platform.upper() + "_" + field)
    if not value:
        raise ProviderError(f"{platform.title()} OAuth is not configured")
    return value


def seal(data):
    return Fernet(key("STUDIO", "TOKEN_KEY").encode()).encrypt(json.dumps(data).encode())


def unseal(data):
    return json.loads(Fernet(key("STUDIO", "TOKEN_KEY").encode()).decrypt(data))


def consent_url(platform, redirect, state, challenge):
    parameters = {"client_id": key(platform, "CLIENT_ID"), "redirect_uri": redirect,
                  "state": state, "response_type": "code"}
    if platform == "instagram":
        return "https://www.instagram.com/oauth/authorize?" + urlencode({
            **parameters, "scope": "instagram_business_basic,instagram_business_content_publish",
            "enable_fb_login": "0", "force_authentication": "1",
        })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        **parameters, "scope": GOOGLE_SCOPE[platform], "access_type": "offline",
        "prompt": "consent select_account", "code_challenge": challenge, "code_challenge_method": "S256",
    })


def google_token(platform, **fields):
    return response_json(requests.post("https://oauth2.googleapis.com/token",
                                       data={"client_id": key(platform, "CLIENT_ID"),
                                             "client_secret": key(platform, "CLIENT_SECRET"), **fields},
                                       timeout=20, allow_redirects=False))


def exchange(platform, code, redirect, verifier):
    if platform == "instagram":
        short = response_json(requests.post("https://api.instagram.com/oauth/access_token", data={
            "client_id": key(platform, "CLIENT_ID"), "client_secret": key(platform, "CLIENT_SECRET"),
            "grant_type": "authorization_code", "redirect_uri": redirect, "code": code,
        }, timeout=20, allow_redirects=False))
        long_token = response_json(requests.get("https://graph.instagram.com/access_token", params={
            "grant_type": "ig_exchange_token", "client_secret": key(platform, "CLIENT_SECRET"),
            "access_token": short["access_token"],
        }, timeout=20, allow_redirects=False))
        profile = instagram_get("me", long_token["access_token"], "user_id,username,account_type")
        if profile.get("account_type") not in {"BUSINESS", "MEDIA_CREATOR", "CREATOR"}:
            raise ProviderError("Instagram requires a professional account")
        return str(profile["user_id"]), profile["username"], {
            "token": long_token["access_token"], "created": int(time.time()),
            "expires": int(time.time()) + long_token["expires_in"],
        }
    token = google_token(platform, grant_type="authorization_code", code=code,
                         redirect_uri=redirect, code_verifier=verifier)
    if not token.get("refresh_token") or not set(GOOGLE_SCOPE[platform].split()) <= set(token.get("scope", "").split()):
        raise ProviderError("Grant all requested permissions and offline access")
    access = token["access_token"]
    if platform == "youtube":
        items = youtube_data("channels", {"part": "snippet", "mine": "true"}, access).get("items", [])
        if len(items) != 1:
            raise ProviderError("Select a Google identity with one authorized YouTube channel")
        account, label = items[0]["id"], items[0]["snippet"]["title"]
    else:
        profile = response_json(requests.get("https://www.googleapis.com/drive/v3/about",
                                              params={"fields": "user(displayName,permissionId)"},
                                              headers={"Authorization": f"Bearer {access}"},
                                              timeout=15, allow_redirects=False))["user"]
        account, label = profile["permissionId"], profile["displayName"]
    return account, label, {"refresh": token["refresh_token"]}


def access_token(db, platform, expected_account=None):
    row = db.execute("SELECT account,secret FROM connections WHERE platform=?", (platform,)).fetchone()
    if row is None or (expected_account is not None and expected_account != row["account"]):
        raise ProviderError(f"{platform.title()} account disconnected or changed")
    creds = unseal(row["secret"])
    if platform != "instagram":
        return google_token(platform, grant_type="refresh_token", refresh_token=creds["refresh"])["access_token"]
    now = int(time.time())
    if creds["expires"] <= now:
        raise ProviderError("Reconnect the expired Instagram account")
    if creds["expires"] - now < 14 * 86400 and now - creds["created"] >= 86400:
        refreshed = response_json(requests.get("https://graph.instagram.com/refresh_access_token",
                                               params={"grant_type": "ig_refresh_token",
                                                       "access_token": creds["token"]},
                                               timeout=15, allow_redirects=False))
        creds = {"token": refreshed["access_token"], "created": now,
                 "expires": now + refreshed["expires_in"]}
        with db:
            db.execute("UPDATE connections SET secret=? WHERE platform=? AND secret=?",
                       (seal(creds), platform, row["secret"]))
    return creds["token"]


def revoke(platform, secret):
    if platform == "instagram":
        return
    data = unseal(secret)
    response = requests.post("https://oauth2.googleapis.com/revoke", data={"token": data["refresh"]},
                             timeout=15, allow_redirects=False)
    if not 200 <= response.status_code < 300:
        raise ProviderError("Google did not confirm revocation")


def instagram_get(path, token, fields):
    return response_json(requests.get(graph_base() + "/" + path,
                                      headers={"Authorization": f"Bearer {token}"},
                                      params={"fields": fields}, timeout=15, allow_redirects=False))


def drive_files(token, folder, page, folders=False):
    if folder != "root" and not re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", folder):
        raise ValueError("Invalid Drive folder")
    mime = "mimeType = 'application/vnd.google-apps.folder'" if folders else "mimeType contains 'video/'"
    return response_json(requests.get("https://www.googleapis.com/drive/v3/files",
                                      headers={"Authorization": f"Bearer {token}"},
                                      params={"q": f"'{folder}' in parents and trashed = false and {mime}",
                                              "fields": "nextPageToken,files(id,name,mimeType,size,md5Checksum)",
                                              "pageSize": 50, "pageToken": page or None,
                                              "orderBy": "name"}, timeout=20, allow_redirects=False))

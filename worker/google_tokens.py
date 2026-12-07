"""Refresh Google access tokens using operator-configured OAuth credentials."""
import os, requests
def refresh(prefix):
    if prefix not in ("DRIVE","YOUTUBE"): raise ValueError("Unknown integration")
    r=requests.post("https://oauth2.googleapis.com/token",data={
        "client_id":os.environ[prefix+"_CLIENT_ID"],
        "client_secret":os.environ[prefix+"_CLIENT_SECRET"],
        "refresh_token":os.environ[prefix+"_REFRESH_TOKEN"],
        "grant_type":"refresh_token"
    },timeout=20)
    if not r.ok: raise RuntimeError("Google token refresh failed")
    access=r.json()["access_token"]
    os.environ[prefix+"_ACCESS_TOKEN"]=access
    return access

"""Explicitly authorized OAuth access tokens are supplied by the operator.
Never log tokens. Publishing is disabled unless explicitly enabled.
"""
import os, requests
from urllib.parse import urlsplit
def token(name):
    value=os.environ.get(name)
    if not value: raise RuntimeError("Missing "+name)
    return {"Authorization":"Bearer "+value}
def checked(r):
    r.raise_for_status()
    return r.json()
def drive_list():
    return checked(requests.get("https://www.googleapis.com/drive/v3/files",headers=token("DRIVE_ACCESS_TOKEN"),params={"q":"trashed = false and mimeType contains 'video/'","fields":"nextPageToken,files(id,name,mimeType,size)","pageSize":100},timeout=30))
def youtube_trends(region="IN"):
    return checked(requests.get("https://www.googleapis.com/youtube/v3/videos",params={"part":"snippet,statistics","chart":"mostPopular","regionCode":region,"maxResults":25,"key":os.environ["YOUTUBE_API_KEY"]},timeout=30))
def publishing_enabled():
    if os.environ.get("ENABLE_PUBLISHING")!="true": raise RuntimeError("Publishing disabled")
def youtube_upload(path,title,description,privacy="private", access_token=None):
    publishing_enabled()
    if privacy not in ("private","unlisted","public"): raise ValueError("Invalid privacy")
    headers={"Authorization": f"Bearer {access_token}"} if access_token else token("YOUTUBE_ACCESS_TOKEN")
    init=requests.post("https://www.googleapis.com/upload/youtube/v3/videos",params={"uploadType":"resumable","part":"snippet,status"},headers={**headers,"X-Upload-Content-Type":"video/mp4"},json={"snippet":{"title":title,"description":description},"status":{"privacyStatus":privacy}},timeout=30,allow_redirects=False)
    init.raise_for_status()
    location = urlsplit(init.headers["Location"])
    if location.scheme != "https" or location.netloc not in {"www.googleapis.com", "upload.youtube.com", "youtube.googleapis.com"}:
        raise RuntimeError("Unexpected YouTube upload destination")
    with open(path,"rb") as f:
        return checked(requests.put(location.geturl(),headers={"Content-Type":"video/mp4"},data=f,timeout=600,allow_redirects=False))
def instagram_prepare(video_url,caption):
    publishing_enabled()
    base="https://graph.facebook.com/"+os.environ["META_GRAPH_VERSION"]+"/"+os.environ["INSTAGRAM_ACCOUNT_ID"]
    return checked(requests.post(base+"/media",headers=token("INSTAGRAM_ACCESS_TOKEN"),data={"media_type":"REELS","video_url":video_url,"caption":caption},timeout=30))
def instagram_status(container_id):
    return checked(requests.get("https://graph.facebook.com/"+os.environ["META_GRAPH_VERSION"]+"/"+container_id,headers=token("INSTAGRAM_ACCESS_TOKEN"),params={"fields":"status_code"},timeout=30))
def instagram_publish(container_id):
    publishing_enabled()
    if instagram_status(container_id).get("status_code")!="FINISHED": raise RuntimeError("Container not ready")
    return checked(requests.post("https://graph.facebook.com/"+os.environ["META_GRAPH_VERSION"]+"/"+os.environ["INSTAGRAM_ACCOUNT_ID"]+"/media_publish",headers=token("INSTAGRAM_ACCESS_TOKEN"),data={"creation_id":container_id},timeout=30))

"""Download an authorized Drive video into a new local file with a size cap."""
import os, re, pathlib, time, requests
from integrations import token

def download(file_id, output, max_bytes=200*1024*1024, access_token=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",file_id):
        raise ValueError("Invalid Drive ID")
    out=pathlib.Path(output)
    if out.exists(): raise FileExistsError(out)
    url="https://www.googleapis.com/drive/v3/files/"+file_id
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else token("DRIVE_ACCESS_TOKEN")
    meta=requests.get(url,headers=headers,params={"fields":"mimeType,size"},timeout=30,allow_redirects=False)
    meta.raise_for_status()
    info=meta.json()
    if not info.get("mimeType","").startswith("video/") or int(info.get("size",0))>max_bytes:
        raise ValueError("Unsupported video or size")
    created=False
    try:
        with requests.get(url,headers=headers,params={"alt":"media"},stream=True,timeout=(15,60),allow_redirects=False) as response:
            if response.status_code != 200: raise ValueError("Drive media download failed")
            total=0
            deadline = time.monotonic() + 300
            with out.open("xb") as f:
                created=True
                for chunk in response.iter_content(65536):
                    total+=len(chunk)
                    if total>max_bytes or time.monotonic() > deadline: raise ValueError("Drive transfer limit exceeded")
                    f.write(chunk)
    except Exception:
        if created: out.unlink(missing_ok=True)
        raise
    return out

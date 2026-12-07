"""Download an authorized Drive video into a new local file with a size cap."""
import os, re, pathlib, requests
from integrations import token

def download(file_id, output, max_bytes=200*1024*1024):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",file_id):
        raise ValueError("Invalid Drive ID")
    out=pathlib.Path(output)
    if out.exists(): raise FileExistsError(out)
    url="https://www.googleapis.com/drive/v3/files/"+file_id
    meta=requests.get(url,headers=token("DRIVE_ACCESS_TOKEN"),params={"fields":"mimeType,size"},timeout=30)
    meta.raise_for_status()
    info=meta.json()
    if not info.get("mimeType","").startswith("video/") or int(info.get("size",0))>max_bytes:
        raise ValueError("Unsupported video or size")
    created=False
    try:
        with requests.get(url,headers=token("DRIVE_ACCESS_TOKEN"),params={"alt":"media"},stream=True,timeout=(15,60)) as response:
            response.raise_for_status()
            total=0
            with out.open("xb") as f:
                created=True
                for chunk in response.iter_content(65536):
                    total+=len(chunk)
                    if total>max_bytes: raise ValueError("Size limit exceeded")
                    f.write(chunk)
    except Exception:
        if created: out.unlink(missing_ok=True)
        raise
    return out

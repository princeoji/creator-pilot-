"""Single-instance publishing worker. Failed or ambiguous uploads require review."""
import argparse
import json
import os
import time
from pathlib import Path
from queue_store import Queue

def publish(job, root, youtube, instagram):
    job_id, topic = job
    manifest = json.loads((root / str(job_id) / "publish.json").read_text())
    platforms = manifest["platforms"]
    if not platforms or len(set(platforms)) != len(platforms) or not set(platforms) <= {"youtube", "instagram"}:
        raise ValueError("Invalid platforms")
    if "youtube" in platforms and not (root / str(job_id) / "video.mp4").is_file():
        raise ValueError("Missing rendered video")
    if "instagram" in platforms and not manifest.get("instagram_container_id"):
        raise ValueError("Missing prepared Instagram container")
    results = {}
    for platform in platforms:
        if platform == "youtube":
            results[platform] = youtube(root / str(job_id) / "video.mp4", topic, manifest.get("caption", ""), manifest.get("privacy", "private"))
        else:
            results[platform] = instagram(manifest["instagram_container_id"])
    return results

def tick(queue, root, youtube, instagram):
    if os.environ.get("ENABLE_PUBLISHING") != "true":
        return False
    job = queue.claim()
    if not job:
        return False
    try:
        result = publish(job, root, youtube, instagram)
    except Exception as exc:
        queue.finish(job[0], type(exc).__name__ + ": inspect platform history before retry", False)
    else:
        queue.finish(job[0], json.dumps(result), True)
    return True

def main():
    from integrations import youtube_upload, instagram_publish
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    queue = Queue(args.db)
    while True:
        worked = tick(queue, args.artifacts, youtube_upload, instagram_publish)
        if args.once:
            break
        if not worked:
            time.sleep(15)

if __name__ == "__main__":
    main()

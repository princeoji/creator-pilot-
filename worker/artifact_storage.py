"""Optional private S3-compatible storage for exported artifacts."""
from contextlib import closing
from functools import lru_cache
import os
import re
from urllib.parse import urlsplit

from providers import ProviderError


class ArtifactMissing(Exception):
    pass


@lru_cache(maxsize=1)
def storage():
    bucket = os.environ.get("STUDIO_S3_BUCKET")
    if not bucket:
        return None
    import boto3
    from botocore.config import Config
    endpoint = os.environ.get("STUDIO_S3_ENDPOINT") or None
    if endpoint:
        url = urlsplit(endpoint)
        if url.scheme != "https" or not url.hostname or url.username or url.password or (
            url.path not in {"", "/"} or url.query or url.fragment
        ):
            raise ValueError("Object storage requires a configured HTTPS endpoint")
    prefix = os.environ.get("STUDIO_S3_PREFIX", "creator-pilot")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", prefix):
        raise ValueError("Invalid object storage prefix")
    client = boto3.client("s3", endpoint_url=endpoint,
                          config=Config(connect_timeout=10, read_timeout=20, retries={"max_attempts": 2}))
    return client, bucket, prefix


def object_ref(draft_id, filename):
    remote = storage()
    if remote is None:
        raise ArtifactMissing
    client, bucket, prefix = remote
    return client, {"Bucket": bucket, "Key": f"{prefix}/{draft_id}/{filename}"}


def put(draft_id, filename, source, media_type):
    if storage() is None:
        return
    from botocore.exceptions import BotoCoreError, ClientError
    client, key = object_ref(draft_id, filename)
    try:
        with source.open("rb") as stream:
            client.put_object(**key, Body=stream, ContentType=media_type,
                              CacheControl="private, no-store")
    except (BotoCoreError, ClientError):
        raise ProviderError("Private object storage could not save the media") from None


def get(draft_id, filename, byte_range=None, head=False):
    client, key = object_ref(draft_id, filename)
    from botocore.exceptions import BotoCoreError, ClientError
    arguments = dict(key)
    if byte_range:
        arguments["Range"] = byte_range
    try:
        return client.head_object(**arguments) if head else client.get_object(**arguments)
    except ClientError as exc:
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if status in {404, 416}:
            raise ArtifactMissing from None
        raise ProviderError("Private object storage could not read the media") from None
    except BotoCoreError:
        raise ProviderError("Private object storage could not read the media") from None


def restore(draft_id, filename, destination):
    remote = get(draft_id, filename)
    with closing(remote["Body"]) as body:
        if not 1 <= remote.get("ContentLength", 0) <= 100 * 1024 * 1024:
            raise ProviderError("Stored media does not meet size limits")
        with destination.open("xb") as output:
            for chunk in body.iter_chunks(chunk_size=65536):
                output.write(chunk)


def delete(draft_id):
    if storage() is None:
        return
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        for name in ("video.mp4", "captions.srt"):
            client, key = object_ref(draft_id, name)
            client.delete_object(**key)
    except (BotoCoreError, ClientError):
        raise ProviderError("Object storage deletion needs retry") from None

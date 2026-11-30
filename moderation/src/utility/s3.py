"""S3 helpers: list frame keys and download them in parallel, in memory."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def list_frame_keys(s3, bucket: str, prefix: str) -> list[str]:
    keys: list[str] = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].lower().endswith(IMAGE_EXTS):
                keys.append(obj["Key"])
    return sorted(keys)  # ffmpeg names frames 00001.jpg, 00002.jpg ... -> time order


def download_many(s3, bucket: str, keys: list[str], threads: int) -> list[bytes]:
    def fetch(key: str) -> bytes:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()

    with ThreadPoolExecutor(max_workers=threads) as pool:
        return list(pool.map(fetch, keys))

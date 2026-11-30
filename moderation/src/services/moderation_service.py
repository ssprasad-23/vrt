"""Moderation pipeline: list frames -> download in batches -> detect -> policy aggregate."""
from __future__ import annotations

from typing import Callable

from src.config.settings import Settings
from src.services.policy import VideoAggregate
from src.utility import s3 as storage


def moderate_frames(job, s3, detector, settings: Settings, on_batch: Callable[[], None] = lambda: None) -> dict:
    """Runs one job and returns the result dict. `on_batch` is called after each non-final batch
    (the worker uses it to extend the SQS visibility timeout)."""
    if not job.keys and not job.prefix:  # an empty prefix would moderate the whole bucket
        raise ValueError(f"job {job.job_id} has no keys or prefix")
    keys = job.keys or storage.list_frame_keys(s3, job.bucket, job.prefix)
    if not keys:
        raise ValueError(f"no frames found for job {job.job_id}")
    keys = keys[: settings.max_frames]

    agg = VideoAggregate()
    stopped_early = False
    unreadable: list[str] = []
    for start in range(0, len(keys), settings.batch_size):
        chunk = keys[start:start + settings.batch_size]
        images = storage.download_many(s3, job.bucket, chunk, settings.download_threads)
        preds = detector.detect_batch(images)
        for offset, (key, dets) in enumerate(zip(chunk, preds)):
            idx = start + offset
            if dets is None:
                unreadable.append(key)
                continue
            ts = round(idx / job.fps, 3) if job.fps else None
            agg.add_frame(key, dets, ts)
        if settings.early_stop and agg.is_fail:
            stopped_early = start + len(chunk) < len(keys)
            break
        on_batch()
    # a failing frame is enough to reject; otherwise every frame must have been checked to pass
    if unreadable and not agg.is_fail:
        raise ValueError(f"could not decode {len(unreadable)} frame(s), first: {unreadable[0]}")
    return agg.result(job.job_id, stopped_early)

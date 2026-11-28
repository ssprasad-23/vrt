"""Local end-to-end test: upload frames to S3, enqueue a job, wait for the result.

    python -m scripts.send_test_job ./test_images --fps 1

Uses the same env vars as the worker (S3_ENDPOINT, SQS_ENDPOINT, JOBS_QUEUE_URL, RESULTS_QUEUE_URL).
"""
from __future__ import annotations

import argparse
import json
import time
import uuid
from pathlib import Path

from src.config.aws_clients import make_s3_client, make_sqs_client
from src.config.settings import settings

EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("frames_dir", type=Path)
    ap.add_argument("--bucket", default="frames")
    ap.add_argument("--fps", type=float, default=1.0)
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    s3, sqs = make_s3_client(), make_sqs_client()

    job_id = f"test_{uuid.uuid4().hex[:8]}"
    files = sorted(p for p in args.frames_dir.iterdir() if p.suffix.lower() in EXTS)
    if not files:
        raise SystemExit(f"No images in {args.frames_dir}")
    for f in files:
        s3.upload_file(str(f), args.bucket, f"{job_id}/{f.name}")
    print(f"Uploaded {len(files)} frames to s3://{args.bucket}/{job_id}/")

    job = {"job_id": job_id, "bucket": args.bucket, "prefix": f"{job_id}/", "fps": args.fps}
    sqs.send_message(QueueUrl=settings.jobs_queue_url, MessageBody=json.dumps(job))
    print(f"Sent job {job_id}, waiting for result...")

    deadline = time.time() + args.timeout
    while time.time() < deadline:
        resp = sqs.receive_message(QueueUrl=settings.results_queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=10)
        for m in resp.get("Messages", []):
            body = json.loads(m["Body"])
            if body.get("job_id") == job_id:
                sqs.delete_message(QueueUrl=settings.results_queue_url, ReceiptHandle=m["ReceiptHandle"])
                print(json.dumps(body, indent=2))
                return
    raise SystemExit("Timed out waiting for result")


if __name__ == "__main__":
    main()

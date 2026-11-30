"""Worker tests with moto (fake S3 + SQS) and a stub detector - no model or AWS needed."""
import json

import boto3
import pytest
from moto import mock_aws

from src.config.settings import Settings
from src.sqs.incoming import Worker


class StubDetector:
    """Returns detections based on the image bytes, e.g. b'ANUS_EXPOSED:0.9'."""

    def __init__(self):
        self.calls = 0

    def detect_batch(self, images):
        self.calls += 1
        out = []
        for b in images:
            text = b.decode()
            if text == "broken":  # stands in for bytes that aren't an image
                out.append(None)
                continue
            if ":" in text:
                label, score = text.split(":")
                out.append([{"class": label, "score": float(score), "box": [1, 2, 3, 4]}])
            else:
                out.append([])
        return out


@pytest.fixture
def env():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        sqs = boto3.client("sqs", region_name="us-east-1")
        s3.create_bucket(Bucket="frames")
        jobs = sqs.create_queue(QueueName="jobs")["QueueUrl"]
        results = sqs.create_queue(QueueName="results")["QueueUrl"]
        settings = Settings(jobs_queue_url=jobs, results_queue_url=results, wait_time_seconds=0,
                            batch_size=2, model_path=None, _env_file=None)
        yield settings, s3, sqs


def put_frames(s3, prefix, contents):
    for i, c in enumerate(contents, 1):
        s3.put_object(Bucket="frames", Key=f"{prefix}{i:05d}.jpg", Body=c.encode())


def send_job(sqs, settings, **job):
    sqs.send_message(QueueUrl=settings.jobs_queue_url, MessageBody=json.dumps(job))


def get_results(sqs, settings):
    msgs = sqs.receive_message(QueueUrl=settings.results_queue_url, MaxNumberOfMessages=10).get("Messages", [])
    return [json.loads(m["Body"]) for m in msgs]


def queue_count(sqs, url):
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]
    return int(attrs["ApproximateNumberOfMessages"]) + int(attrs["ApproximateNumberOfMessagesNotVisible"])


def test_pass_flow(env):
    settings, s3, sqs = env
    put_frames(s3, "vid1/", ["none", "FACE_FEMALE:0.9", "none"])
    send_job(sqs, settings, job_id="vid1", bucket="frames", prefix="vid1/", fps=1)

    Worker(settings, StubDetector(), sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r["job_id"] == "vid1" and r["verdict"] == "pass" and r["frames_processed"] == 3
    assert queue_count(sqs, settings.jobs_queue_url) == 0  # job deleted after result sent


def test_fail_stops_early(env):
    settings, s3, sqs = env
    put_frames(s3, "vid2/", ["none", "FEMALE_GENITALIA_EXPOSED:0.92", "none", "none", "none", "none"])
    send_job(sqs, settings, job_id="vid2", bucket="frames", prefix="vid2/", fps=2)
    det = StubDetector()

    Worker(settings, det, sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r["verdict"] == "fail" and r["stopped_early"] is True
    assert det.calls == 1 and r["frames_processed"] == 2
    d = r["detections"][0]
    assert d["label"] == "FEMALE_GENITALIA_EXPOSED" and d["frame_key"] == "vid2/00002.jpg" and d["timestamp_s"] == 0.5


def test_explicit_keys_only_moderates_listed_frames(env):
    settings, s3, sqs = env
    put_frames(s3, "vid3/", ["FEMALE_BREAST_EXPOSED:0.7", "MALE_GENITALIA_EXPOSED:0.95"])
    send_job(sqs, settings, job_id="vid3", bucket="frames", keys=["vid3/00001.jpg"])

    Worker(settings, StubDetector(), sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r["verdict"] == "fail" and r["frames_processed"] == 1


def test_duplicate_job_skipped(env):
    settings, s3, sqs = env
    put_frames(s3, "vid4/", ["none"])
    w = Worker(settings, StubDetector(), sqs, s3)
    send_job(sqs, settings, job_id="vid4", bucket="frames", prefix="vid4/")
    w.poll_once()
    send_job(sqs, settings, job_id="vid4", bucket="frames", prefix="vid4/")
    w.poll_once()
    assert len(get_results(sqs, settings)) == 1
    assert queue_count(sqs, settings.jobs_queue_url) == 0


def test_failure_keeps_message_for_retry(env):
    settings, s3, sqs = env
    send_job(sqs, settings, job_id="missing", bucket="frames", prefix="nothing-here/")

    Worker(settings, StubDetector(), sqs, s3).poll_once()

    assert get_results(sqs, settings) == []  # attempt 1 of 3: no error result yet
    assert queue_count(sqs, settings.jobs_queue_url) == 1  # left for SQS retry / DLQ


def test_invalid_message_dropped(env):
    settings, s3, sqs = env
    sqs.send_message(QueueUrl=settings.jobs_queue_url, MessageBody='{"job_id": "bad"}')

    Worker(settings, StubDetector(), sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r == {"job_id": "bad", "verdict": "error", "error": "invalid message"}
    assert queue_count(sqs, settings.jobs_queue_url) == 0


@pytest.mark.parametrize("job", [{}, {"keys": []}, {"prefix": ""}])
def test_job_without_frames_never_scans_bucket(env, job):
    settings, s3, sqs = env
    put_frames(s3, "other/", ["none"])
    settings.max_receive_count = 1  # first failure is final, so the error is reported
    send_job(sqs, settings, job_id="empty", bucket="frames", **job)
    det = StubDetector()

    Worker(settings, det, sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r["verdict"] == "error" and det.calls == 0


@pytest.mark.parametrize("frames,verdict", [
    (["none", "broken"], "error"),
    (["broken", "FEMALE_GENITALIA_EXPOSED:0.92"], "fail"),
])
def test_unreadable_frame_cannot_pass(env, frames, verdict):
    settings, s3, sqs = env
    put_frames(s3, "vid5/", frames)
    settings.max_receive_count = 1
    send_job(sqs, settings, job_id="vid5", bucket="frames", prefix="vid5/")

    Worker(settings, StubDetector(), sqs, s3).poll_once()

    [r] = get_results(sqs, settings)
    assert r["verdict"] == verdict

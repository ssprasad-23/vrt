"""SQS job consumer: receive job -> download frames -> detect -> policy -> send result -> delete job."""
from __future__ import annotations

import json
import logging
import signal
import time
from collections import OrderedDict

from pydantic import BaseModel, ValidationError

from src.config.settings import Settings
from src.services.moderation_service import moderate_frames
from src.sqs.outgoing import send_result

log = logging.getLogger(__name__)

RETRY_DELAY_SECONDS = 5


class Job(BaseModel):
    job_id: str
    bucket: str
    prefix: str | None = None
    keys: list[str] | None = None
    fps: float | None = None


class _LRU:
    """Remembers recently finished job_ids so duplicate SQS deliveries are skipped.
    In-memory only - use Redis/DB if you run many workers and need strict dedupe."""

    def __init__(self, size: int) -> None:
        self.size, self._d = size, OrderedDict()

    def __contains__(self, k: str) -> bool:
        return k in self._d

    def add(self, k: str) -> None:
        self._d[k] = True
        self._d.move_to_end(k)
        if len(self._d) > self.size:
            self._d.popitem(last=False)


class Worker:
    def __init__(self, settings: Settings, detector, sqs, s3) -> None:
        self.s = settings
        self.detector = detector
        self.sqs = sqs
        self.s3 = s3
        self.done = _LRU(settings.idempotency_cache_size)
        self._running = True

    # ---------- lifecycle ----------
    def install_signal_handlers(self) -> None:
        def stop(signum, _frame):
            log.info("Signal %s received, finishing current job then exiting", signum)
            self._running = False

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)

    def run_forever(self) -> None:
        log.info("Worker started, polling %s", self.s.jobs_queue_url)
        while self._running:
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001 - e.g. SQS unreachable or queue missing: retry, don't exit
                log.exception("SQS receive message failed, retrying in %ds", RETRY_DELAY_SECONDS)
                time.sleep(RETRY_DELAY_SECONDS)

    def poll_once(self) -> int:
        resp = self.sqs.receive_message(
            QueueUrl=self.s.jobs_queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=self.s.wait_time_seconds,
            VisibilityTimeout=self.s.visibility_timeout,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages = resp.get("Messages", [])
        for msg in messages:
            self.handle_message(msg)
        return len(messages)

    # ---------- one message ----------
    def handle_message(self, msg: dict) -> None:
        receipt = msg["ReceiptHandle"]
        try:
            job = Job.model_validate_json(msg["Body"])
        except ValidationError as e:
            # Bad message will never succeed - report and drop it.
            log.error("Invalid job message, dropping: %s", e)
            self._send_result({"job_id": _job_id_from_raw(msg["Body"]), "verdict": "error",
                               "error": "invalid message"})
            self._delete(receipt)
            return

        if job.job_id in self.done:
            log.info("Job %s already processed, deleting duplicate", job.job_id)
            self._delete(receipt)
            return

        started = time.monotonic()
        try:
            result = self.process(job, receipt)
        except Exception as e:  # noqa: BLE001
            # Leave the message on the queue: SQS retries it, then moves it to the DLQ.
            attempt = int(msg.get("Attributes", {}).get("ApproximateReceiveCount", 1))
            log.exception("Job %s failed (attempt %d/%d)", job.job_id, attempt, self.s.max_receive_count)
            if attempt >= self.s.max_receive_count:  # last try: tell the backend
                self._send_result({"job_id": job.job_id, "verdict": "error", "error": str(e)[:500]})
            return

        result["duration_ms"] = int((time.monotonic() - started) * 1000)
        self._send_result(result)   # publish first ...
        self._delete(receipt)       # ... then delete, so a crash in between causes a retry, not a loss
        self.done.add(job.job_id)
        log.info("Job %s -> %s (max_score=%.3f, frames=%d, %dms)", job.job_id, result["verdict"],
                 result["max_score"], result["frames_processed"], result["duration_ms"])

    def process(self, job: Job, receipt: str) -> dict:
        return moderate_frames(job, self.s3, self.detector, self.s,
                               on_batch=lambda: self._extend_visibility(receipt))

    # ---------- SQS helpers ----------
    def _send_result(self, body: dict) -> None:
        send_result(self.sqs, self.s.results_queue_url, body)

    def _delete(self, receipt: str) -> None:
        self.sqs.delete_message(QueueUrl=self.s.jobs_queue_url, ReceiptHandle=receipt)

    def _extend_visibility(self, receipt: str) -> None:
        try:
            self.sqs.change_message_visibility(QueueUrl=self.s.jobs_queue_url, ReceiptHandle=receipt,
                                               VisibilityTimeout=self.s.visibility_timeout)
        except Exception:  # noqa: BLE001 - best effort
            log.warning("Could not extend visibility timeout", exc_info=True)


def _job_id_from_raw(body: str) -> str | None:
    try:
        return json.loads(body).get("job_id")
    except Exception:  # noqa: BLE001
        return None

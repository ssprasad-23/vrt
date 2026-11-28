"""Sends moderation results (or errors) to the results queue."""
from __future__ import annotations

import json


def send_result(sqs, queue_url: str, body: dict) -> None:
    sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(body))

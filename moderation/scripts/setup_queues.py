"""Creates the jobs queue, its dead-letter queue and the results queue. Safe to re-run.

    npm run setup:queues      # or: python -m scripts.setup_queues

Queue names come from JOBS_QUEUE_URL and RESULTS_QUEUE_URL. Works against ElasticMQ locally
(SQS_ENDPOINT) and real AWS SQS. ElasticMQ keeps queues in memory, so re-run it after a restart.
"""
from __future__ import annotations

import json

from src.config.aws_clients import make_sqs_client
from src.config.settings import settings

# keep failed messages around long enough to look at them (14 days is the SQS maximum)
DLQ_RETENTION_SECONDS = 14 * 24 * 60 * 60


def main() -> None:
    if not settings.jobs_queue_url or not settings.results_queue_url:
        raise SystemExit("JOBS_QUEUE_URL and RESULTS_QUEUE_URL must be set")
    jobs = settings.jobs_queue_url.rstrip("/").split("/")[-1]
    results = settings.results_queue_url.rstrip("/").split("/")[-1]
    sqs = make_sqs_client()

    dlq_url = sqs.create_queue(QueueName=f"{jobs}-dlq")["QueueUrl"]
    sqs.set_queue_attributes(QueueUrl=dlq_url,
                             Attributes={"MessageRetentionPeriod": str(DLQ_RETENTION_SECONDS)})
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]

    # Attributes are set after creation so re-running never conflicts with an existing queue.
    jobs_url = sqs.create_queue(QueueName=jobs)["QueueUrl"]
    sqs.set_queue_attributes(QueueUrl=jobs_url, Attributes={
        "VisibilityTimeout": str(settings.visibility_timeout),
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn,
                                     "maxReceiveCount": settings.max_receive_count}),
    })
    sqs.create_queue(QueueName=results)

    print(f"{jobs} -> {jobs}-dlq (after {settings.max_receive_count} receives)")
    print(results)


if __name__ == "__main__":
    main()

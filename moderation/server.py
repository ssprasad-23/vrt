"""Entrypoint: python server.py"""
import logging

from src.config.aws_clients import make_s3_client, make_sqs_client
from src.config.settings import settings
from src.services.policy import TARGET_LABELS, validate_labels
from src.sqs.incoming import Worker
from src.utility.detector import Detector
from src.utility.logger import setup_logging


def main() -> None:
    setup_logging()
    if not settings.jobs_queue_url or not settings.results_queue_url:
        raise SystemExit("JOBS_QUEUE_URL and RESULTS_QUEUE_URL must be set")

    detector = Detector(settings.model_path, settings.model_resolution)  # loaded once
    validate_labels(detector.labels)
    logging.info("Moderating labels: %s", TARGET_LABELS)

    worker = Worker(settings, detector, make_sqs_client(), make_s3_client())
    worker.install_signal_handlers()
    worker.run_forever()


if __name__ == "__main__":
    main()

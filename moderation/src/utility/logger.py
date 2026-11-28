"""Prefixes every log line with the time and this service's name, e.g. "1:22am moderation: ..."."""
from __future__ import annotations

import logging
from datetime import datetime

SERVICE = "moderation"


class _Formatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        t = datetime.fromtimestamp(record.created)
        return f"{t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_Formatter(f"%(asctime)s {SERVICE}: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    # boto logs where it found credentials on every start
    logging.getLogger("botocore.credentials").setLevel(logging.WARNING)

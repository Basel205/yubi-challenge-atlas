"""Structured JSON-lines stderr logging setup (Section 3.8)."""

import json
import logging
import sys
from datetime import UTC, datetime

_STANDARD_RECORD_KEYS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


class JsonLineFormatter(logging.Formatter):
    """Formats log records as compact single-line UTF-8 JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in sorted(record.__dict__.items()):
            if key not in _STANDARD_RECORD_KEYS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)


def configure_logging(level: int | str = logging.INFO) -> logging.Logger:
    """Configure the 'atlas' package logger to write JSON lines to stderr."""
    logger = logging.getLogger("atlas")
    logger.setLevel(level)
    logger.propagate = False

    has_json_handler = any(
        isinstance(h, logging.StreamHandler) and isinstance(h.formatter, JsonLineFormatter)
        for h in logger.handlers
    )
    if not has_json_handler:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonLineFormatter())
        logger.addHandler(handler)

    return logger

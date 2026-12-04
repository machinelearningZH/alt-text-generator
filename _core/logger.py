"""Structured application diagnostics on stderr."""

import json
import logging
from datetime import UTC, datetime

from .config import config

_LOGGER = logging.getLogger("alt_text_generator")


class _JsonFormatter(logging.Formatter):
    """Format a log record without serializing exception text or tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name.removeprefix(f"{_LOGGER.name}."),
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0]:
            payload["exception_type"] = record.exc_info[0].__name__

        return json.dumps(payload, ensure_ascii=False)


_HANDLER = logging.StreamHandler()
_HANDLER.setFormatter(_JsonFormatter())


def setup_logging() -> logging.Logger:
    """Configure application logging independently of host and SDK logging."""
    _LOGGER.setLevel(config.log_level)
    _LOGGER.propagate = False
    _LOGGER.addHandler(_HANDLER)
    return get_logger(__name__)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger for messages without user or provider data."""
    return _LOGGER.getChild(name)


setup_logging()

"""Tests for application logging."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def test_application_logs_emit_json_to_stderr_with_safe_exception_details(
    tmp_path: Path,
) -> None:
    project_dir = Path(__file__).resolve().parents[1]
    script = """
import logging
import sys

sys.path.insert(0, sys.argv[1])
logging.basicConfig(level=logging.INFO, stream=sys.stdout)

from _core.logger import get_logger, setup_logging

setup_logging()
setup_logging()
logger = get_logger('test_worker')
logger.info('Run started')
try:
    raise ValueError('private provider response')
except ValueError:
    logger.exception('Run failed')
"""
    result = subprocess.run(
        [sys.executable, "-BI", "-c", script, str(project_dir)],
        cwd=tmp_path,
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )

    assert result.stdout == ""
    assert not list(tmp_path.iterdir())
    started, failed = [json.loads(line) for line in result.stderr.splitlines()]
    for record in (started, failed):
        assert datetime.fromisoformat(
            record.pop("timestamp")
        ).utcoffset() == UTC.utcoffset(None)

    assert started == {
        "level": "INFO",
        "logger": "test_worker",
        "message": "Run started",
    }
    assert failed == {
        "level": "ERROR",
        "logger": "test_worker",
        "message": "Run failed",
        "exception_type": "ValueError",
    }

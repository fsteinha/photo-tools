"""Unit tests for src/lib/logger.py."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.csingleton import CSingletonMeta
from lib.logger import Logger, get_logger


def reset_logger():
    CSingletonMeta._instances.pop(Logger, None)


@pytest.fixture(autouse=True)
def fresh_logger(tmp_path, monkeypatch):
    reset_logger()
    monkeypatch.chdir(tmp_path)
    yield
    reset_logger()


def test_singleton():
    a = get_logger()
    b = get_logger()
    assert a is b


def test_log_entry_writes_plain_file(tmp_path):
    logger = get_logger("test-photo-tools.log")
    logger.log("hello world", severity="info", source="unit-test")
    log_file = Path("test-photo-tools.log")
    content = log_file.read_text()
    assert "[unit-test]" in content
    assert "[INFO]" in content
    assert "hello world" in content
    assert content.startswith("[")  # timestamp


def test_levels_are_applied(capsys):
    logger = get_logger()
    logger.log("boom", severity="error", source="unit-test")
    captured = capsys.readouterr()
    assert "[ERROR]" in captured.out


def test_notification_can_log_to_stderr_without_creating_a_file(tmp_path):
    environment = {
        **os.environ,
        "PHOTO_TOOLS_LOG_FILE": "stderr",
        "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src"),
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import logging; import lib.notification; "
            "logging.getLogger().warning('deployment-log-probe')",
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )

    assert "deployment-log-probe" in result.stderr
    assert not (tmp_path / "photo-tools.log").exists()


def test_shared_logger_uses_stderr_mode_without_a_file_handler(monkeypatch, capsys):
    monkeypatch.setenv("PHOTO_TOOLS_LOG_FILE", "stderr")

    logger = get_logger()
    logger.info("container-log-probe")

    assert logger.file_handler is None
    assert "container-log-probe" in capsys.readouterr().out
    assert not Path("photo-tools.log").exists()

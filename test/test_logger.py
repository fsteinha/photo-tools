"""Unit tests for src/lib/logger.py."""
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

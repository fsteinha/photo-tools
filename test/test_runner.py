"""Tests for the P6-T04 subprocess runner."""

import json
import subprocess
import sys
import textwrap

import pytest

from websrv.runner import (
    SCHEMA_VERSION,
    ToolEnvironmentError,
    ToolRunner,
    _parse_envelope,
    _controlled_env,
)


def _write_script(tmp_path, name, body):
    script = tmp_path / name
    script.write_text(textwrap.dedent(body))
    return script


def test_unknown_tool_raises_environment_error():
    runner = ToolRunner()
    with pytest.raises(ToolEnvironmentError):
        runner.run("not-a-real-tool", [])


def test_missing_script_raises_environment_error(tmp_path):
    runner = ToolRunner(scripts_dir=tmp_path)
    with pytest.raises(ToolEnvironmentError):
        runner.run("list-images", [])


def test_successful_envelope_is_parsed(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        import json
        print(json.dumps({"schema_version": 1, "ok": True, "data": {"items": [1, 2]}}))
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable)
    result = runner.run("list-images", [])
    assert result.ok is True
    assert result.exit_code == 0
    assert result.data == {"items": [1, 2]}
    assert result.error is None
    assert result.partial is False
    assert result.operation_id
    assert result.duration_ms >= 0


def test_timeout_is_structured_and_bounded(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        import time
        print("partial output")
        time.sleep(10)
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable, timeout=0.2)
    result = runner.run("list-images", [], timeout=0.2)
    assert result.ok is False
    assert result.error["code"] == "TOOL_TIMEOUT"
    assert result.exit_code == 124


def test_output_truncation_marks_result(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        import json
        print(json.dumps({"schema_version": 1, "ok": True, "data": "x" * 5000}))
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable, max_output_bytes=100)
    result = runner.run("list-images", [])
    assert result.truncated is True


def test_invalid_json_is_structured_error(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        print("not json at all")
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable)
    result = runner.run("list-images", [])
    assert result.ok is False
    assert result.error["code"] == "TOOL_OUTPUT_INVALID"


def test_nonzero_exit_with_error_envelope(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        import json, sys
        print(json.dumps({"schema_version": 1, "ok": False, "error": {"code": "SOME_ERROR", "message": "bad"}}))
        sys.exit(4)
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable)
    result = runner.run("list-images", [])
    assert result.ok is False
    assert result.error["code"] == "SOME_ERROR"
    assert result.exit_code == 4


def test_partial_success_exit_three(tmp_path):
    script = _write_script(
        tmp_path,
        "list_images.py",
        """
        import json, sys
        print(json.dumps({"schema_version": 1, "ok": True, "data": {"items": [1]}}))
        sys.exit(3)
        """,
    )
    runner = ToolRunner(scripts_dir=tmp_path, python_executable=sys.executable)
    result = runner.run("list-images", [])
    assert result.ok is True
    assert result.partial is True
    assert result.exit_code == 3


def test_controlled_env_has_no_inherited_secrets(monkeypatch):
    monkeypatch.setenv("PHOTO_TOOLS_LOG_FILE", "stderr")
    env = _controlled_env()
    assert env["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    assert "PYTHONPATH" not in env
    assert "HOME" in env
    assert env["PHOTO_TOOLS_LOG_FILE"] == "stderr"


def test_parse_envelope_rejects_bad_schema_version():
    data, err = _parse_envelope('{"schema_version": 99, "ok": true, "data": {}}')
    assert data is None
    assert err["code"] == "TOOL_OUTPUT_INVALID"


def test_parse_envelope_rejects_error_envelopes():
    data, err = _parse_envelope('{"schema_version": 1, "ok": false, "error": {"code": "X", "message": "y"}}')
    assert data is None
    assert err["code"] == "X"

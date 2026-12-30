"""Subprocess runner for the existing command-line tools (P6-T04).

The runner is the only bridge between the web layer and the tools. It invokes
tools via argument arrays (never through a shell), with a controlled environment,
explicit config paths, per-tool timeouts, bounded output capture, and structured
errors. Envelopes are validated — a missing, malformed, or unsupported envelope
never fabricates success.
"""

import json
import os
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"

DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_MAX_OUTPUT_BYTES = 1024 * 1024
SCHEMA_VERSION = 1

# Fixed registry of tools the web layer may invoke. Never client-supplied.
TOOL_SCRIPTS = {
    "add-image": "add_image.py",
    "search-images": "search_images.py",
    "list-images": "list_images.py",
    "tree": "tree_tool.py",
    "set-tags": "set_tags.py",
    "profile-tool": "profile_tool.py",
    "collections": "collections_tool.py",
    "export": "export_tool.py",
    "consistence-check": "consistence_check.py",
    "create-db": "create_db.py",
    "init-cli": "init_cli.py",
}


class ToolEnvironmentError(Exception):
    """Deployment-time misconfiguration: tool not registered or script missing."""


class ToolOutputLimitError(Exception):
    """A tool produced more output than the configured bound (reported, not raised)."""

    def __init__(self, limit_bytes):
        super().__init__(f"Tool produced more than {limit_bytes} bytes of output.")
        self.limit_bytes = limit_bytes


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    exit_code: int
    data: object
    error: dict | None
    partial: bool
    duration_ms: int
    operation_id: str
    truncated: bool = False

    def to_dict(self):
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "data": self.data,
            "error": self.error,
            "partial": self.partial,
            "duration_ms": self.duration_ms,
            "operation_id": self.operation_id,
            "truncated": self.truncated,
        }


def _controlled_env(extra=None):
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "HOME": "/var/lib/photo-tools/home",
        "PHOTO_TOOLS_LOG_FILE": os.environ.get(
            "PHOTO_TOOLS_LOG_FILE",
            "photo-tools.log",
        ),
    }
    if extra:
        env.update(extra)
    return env


def _truncate(text, limit):
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _parse_envelope(stdout_text):
    try:
        envelope = json.loads(stdout_text.strip())
    except (json.JSONDecodeError, ValueError) as error:
        return None, {"code": "TOOL_OUTPUT_INVALID", "message": "Tool produced invalid JSON."}
    if not isinstance(envelope, dict):
        return None, {"code": "TOOL_OUTPUT_INVALID", "message": "Envelope must be a JSON object."}
    if envelope.get("schema_version") != SCHEMA_VERSION:
        return None, {
            "code": "TOOL_OUTPUT_INVALID",
            "message": "Unsupported envelope schema version.",
        }
    if not envelope.get("ok"):
        err = envelope.get("error") or {}
        code = err.get("code", "TOOL_FAILED") if isinstance(err, dict) else "TOOL_FAILED"
        message = err.get("message", "Tool failed.") if isinstance(err, dict) else "Tool failed."
        return None, {"code": code, "message": message}
    data = envelope.get("data")
    if not isinstance(data, (dict, list, str, int, float, bool)) and data is not None:
        return None, {"code": "TOOL_OUTPUT_INVALID", "message": "Envelope data is malformed."}
    return data, None


class ToolRunner:
    """Invoke a registered tool with explicit arguments and capture a structured result."""

    def __init__(
        self,
        scripts_dir=SCRIPTS_DIR,
        python_executable=sys.executable,
        max_output_bytes=DEFAULT_MAX_OUTPUT_BYTES,
        timeout=DEFAULT_TIMEOUT_SECONDS,
        env_extra=None,
    ):
        self.scripts_dir = Path(scripts_dir)
        self.python_executable = python_executable
        self.max_output_bytes = max_output_bytes
        self.timeout = timeout
        self.env_extra = env_extra or {}

    def run(self, tool, args, *, config=None, timeout=None, cwd=None, operation_id=None):
        """Run ``tool`` with ``args`` (argument array).

        ``config`` (optional) is the explicit config path the caller wants; the
        runner passes it to the child verbatim and never invents or defaults it.
        Returns a frozen :class:`ToolResult`; never raises for expected domain
        failures. Raises :class:`ToolEnvironmentError` only for deployment-time
        misconfiguration (unknown tool, missing script).
        """
        operation_id = operation_id or secrets.token_hex(8)
        script_name = TOOL_SCRIPTS.get(tool)
        if script_name is None:
            raise ToolEnvironmentError(f"Unknown tool: {tool!r}")
        script_path = self.scripts_dir / script_name
        if not script_path.is_file():
            raise ToolEnvironmentError(f"Script for tool {tool!r} is missing.")

        argv = [self.python_executable, str(script_path)]
        # Caller supplies the full argument array (including --config/--output).
        argv.extend(str(a) for a in args)

        start = time.monotonic()
        try:
            completed = subprocess.run(
                argv,
                cwd=cwd,
                env=_controlled_env(self.env_extra),
                capture_output=True,
                text=True,
                timeout=(timeout if timeout is not None else self.timeout),
                check=False,
            )
            exit_code = completed.returncode
            stdout = completed.stdout or ""
            stderr = completed.stderr or ""
            timed_out = False
        except subprocess.TimeoutExpired as error:
            exit_code = None
            # Bound the output even for a killed child.
            stdout = (error.stdout or b"")
            stderr = (error.stderr or b"")
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            stderr = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr
            timed_out = True
        except OSError as error:
            raise ToolEnvironmentError("Could not invoke the tool subprocess.") from error

        duration_ms = int((time.monotonic() - start) * 1000)

        if timed_out:
            truncated = len(stdout) > self.max_output_bytes
            stdout_out, _ = _truncate(stdout, self.max_output_bytes)
            _, truncated_stderr = _truncate(stderr, self.max_output_bytes)
            return ToolResult(
                ok=False,
                exit_code=exit_code if exit_code is not None else 124,
                data=None,
                error={"code": "TOOL_TIMEOUT", "message": "Tool timed out."},
                partial=False,
                duration_ms=duration_ms,
                operation_id=operation_id,
                truncated=truncated,
            )

        truncated = len(stdout) > self.max_output_bytes
        stdout_out, _ = _truncate(stdout, self.max_output_bytes)
        _, trunc_stderr = _truncate(stderr, self.max_output_bytes)

        if exit_code == 0:
            data, error = _parse_envelope(stdout_out)
            if error is None:
                return ToolResult(
                    ok=True,
                    exit_code=0,
                    data=data,
                    error=None,
                    partial=False,
                    duration_ms=duration_ms,
                    operation_id=operation_id,
                    truncated=truncated,
                )
            return ToolResult(
                ok=False,
                exit_code=0,
                data=None,
                error=error,
                partial=False,
                duration_ms=duration_ms,
                operation_id=operation_id,
                truncated=truncated,
            )

        if exit_code == 3:
            data, error = _parse_envelope(stdout_out)
            if error is None and data is not None:
                return ToolResult(
                    ok=True,
                    exit_code=3,
                    data=data,
                    error=None,
                    partial=True,
                    duration_ms=duration_ms,
                    operation_id=operation_id,
                    truncated=truncated,
                )
            return ToolResult(
                ok=False,
                exit_code=3,
                data=None,
                error=error or {"code": "TOOL_FAILED", "message": "Tool failed."},
                partial=False,
                duration_ms=duration_ms,
                operation_id=operation_id,
                truncated=truncated,
            )

        data, error = _parse_envelope(stdout_out)
        if error is not None:
            # Fall back to a generic failure with bounded stderr.
            message = (
                stderr.strip().splitlines()[0]
                if stderr.strip()
                else "Tool failed."
            )[:200]
            return ToolResult(
                ok=False,
                exit_code=exit_code,
                data=None,
                error={"code": (error or {}).get("code", "TOOL_FAILED"), "message": message},
                partial=False,
                duration_ms=duration_ms,
                operation_id=operation_id,
                truncated=truncated,
            )
        return ToolResult(
            ok=False,
            exit_code=exit_code,
            data=None,
            error={"code": "TOOL_FAILED", "message": "Tool failed."},
            partial=False,
            duration_ms=duration_ms,
            operation_id=operation_id,
            truncated=truncated,
        )

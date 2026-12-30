"""Bounded background job worker for the web layer (P8-T03).

Jobs run the existing command-line tools as bounded subprocesses via the shared
:class:`ToolRunner`, with bounded concurrency and bounded diagnostics. Each job
record is persisted atomically (fsync, 0600 files in a 0700 directory, flock)
through the same registry pattern as the export command.

Security: jobs never carry raw filesystem paths beyond the staged photo the
worker owns; diagnostics are truncated to a configurable cap and never include
session material.
"""

import shutil
import threading
from pathlib import Path

from lib.export_jobs import JobRegistry

SCHEMA_VERSION = 1
DEFAULT_MAX_CONCURRENT_JOBS = 2
DEFAULT_MAX_DIAGNOSTICS_BYTES = 4096
_DIAGNOSTICS_LIMIT = DEFAULT_MAX_DIAGNOSTICS_BYTES


class JobBusyError(Exception):
    """Raised when the background worker is at capacity."""

    def __init__(self, message="Too many jobs running."):
        super().__init__(message)


def _bounded_diagnostics(text):
    if not isinstance(text, str):
        return ""
    if len(text) <= _DIAGNOSTICS_LIMIT:
        return text
    return text[:_DIAGNOSTICS_LIMIT] + "…"


def _summarize_error(error):
    if not isinstance(error, dict):
        return {"code": "JOB_FAILED", "message": "Job failed."}
    return {
        "code": str(error.get("code", "JOB_FAILED"))[:64],
        "message": _bounded_diagnostics(str(error.get("message", "Job failed."))),
    }


class JobRunner:
    """Spawn bounded background workers for tool invocations."""

    def __init__(self, jobs_dir, runner, max_concurrent=DEFAULT_MAX_CONCURRENT_JOBS, max_diagnostics_bytes=DEFAULT_MAX_DIAGNOSTICS_BYTES):
        self.jobs_dir = Path(jobs_dir)
        self.runner = runner
        self.max_concurrent = max(1, int(max_concurrent))
        self.max_diagnostics_bytes = max(256, int(max_diagnostics_bytes))
        self.registry = JobRegistry(self.jobs_dir)
        self._lock = threading.Lock()
        self._running = 0

    def enqueue(self, *, owner_uid, profile_id, tool, args, cleanup=None):
        """Create a job record and spawn a daemon thread to run *tool*.

        ``cleanup`` is an optional callable invoked in the worker's ``finally``
        block (used to remove job-owned staging directories). Returns the
        record dict. Raises :class:`JobBusyError` when at capacity.
        """
        with self._lock:
            if self._running >= self.max_concurrent:
                raise JobBusyError()
            self._running += 1
        record = self.registry.create(
            "queued",
            owner_uid=owner_uid,
            profile_id=profile_id,
            tool=tool,
        )
        thread = threading.Thread(
            target=self._run,
            args=(record["job_id"], tool, args, cleanup),
            name=f"job-{record['job_id']}",
            daemon=True,
        )
        thread.start()
        return record

    def _run(self, job_id, tool, args, cleanup):
        try:
            self.registry.update(job_id, status="running")
            result = self.runner.run(tool, args)
            duration_ms = getattr(result, "duration_ms", None)
            diagnostics = _bounded_diagnostics(
                (result.error or {}).get("message") or (result.data if isinstance(result.data, str) else "") or ""
            )[: self.max_diagnostics_bytes]
            if result.ok:
                self.registry.update(
                    job_id,
                    status="completed",
                    diagnostics=diagnostics,
                    duration_ms=duration_ms,
                )
            else:
                self.registry.update(
                    job_id,
                    status="failed",
                    error=_summarize_error(result.error),
                    diagnostics=diagnostics,
                    duration_ms=duration_ms,
                )
        except Exception as error:  # worker must never crash the process
            try:
                self.registry.update(
                    job_id,
                    status="failed",
                    error={"code": "JOB_FAILED", "message": _bounded_diagnostics(str(error))[: self.max_diagnostics_bytes]},
                )
            except Exception:
                pass
        finally:
            if callable(cleanup):
                try:
                    cleanup()
                except Exception:
                    pass
            with self._lock:
                self._running -= 1


def queue_job(app_extensions, *, owner_uid, profile_id, tool, args, cleanup=None):
    """Enqueue a job using the app-scoped worker, raising JobBusyError."""
    manager = app_extensions.get("jobs_manager")
    if manager is None:
        from lib.cli_output import CliToolError

        raise CliToolError("JOB_UNAVAILABLE", "Background jobs are unavailable.", 4)
    return manager.enqueue(
        owner_uid=owner_uid,
        profile_id=profile_id,
        tool=tool,
        args=args,
        cleanup=cleanup,
    )

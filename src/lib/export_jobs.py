"""Atomic, permission-restricted job records for the export command.

Job records live in a caller-selected jobs directory (default ``<export-dir>/jobs``)
and are identified by a sortable timestamp + random suffix. Records are never
modified by other processes; the CLI owns the full lifecycle transition
(``queued`` -> ``completed``/``failed``) at a single point in the command.
"""

import contextlib
import datetime
import fcntl
import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path

from lib.cli_output import CliToolError

SCHEMA_VERSION = 1
_JOB_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")
_STATUSES = {"queued", "running", "completed", "failed"}


class JobRegistry:
    """Read/write job records for one export jobs directory."""

    def __init__(self, jobs_dir):
        self.jobs_dir = Path(jobs_dir)

    def new_job_id(self):
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S") + "Z"
        return f"{stamp}-{uuid.uuid4().hex[:8]}"

    def _job_path(self, job_id):
        if not isinstance(job_id, str) or not _JOB_ID_PATTERN.match(job_id):
            raise CliToolError(
                "JOB_INVALID",
                "The job identifier is invalid.",
                4,
            )
        return self.jobs_dir / f"{job_id}.json"

    def _ensure_dir(self):
        try:
            self.jobs_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(self.jobs_dir, 0o700)
        except OSError as error:
            raise CliToolError(
                "JOB_UNAVAILABLE",
                "The jobs directory could not be created.",
                4,
            ) from error

    @contextlib.contextmanager
    def _lock(self, job_id):
        self._ensure_dir()
        lock_path = self.jobs_dir / f"{job_id}.lock"
        try:
            descriptor = os.open(
                str(lock_path),
                os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            os.chmod(lock_path, 0o600)
        except OSError as error:
            raise CliToolError(
                "JOB_UNAVAILABLE",
                "The job lock could not be acquired.",
                4,
            ) from error
        acquired = False
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except OSError as error:
                raise CliToolError(
                    "JOB_UNAVAILABLE",
                    "The job lock could not be acquired.",
                    4,
                ) from error
            acquired = True
            yield
        finally:
            try:
                if acquired:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _write_record(self, job_id, record):
        self._ensure_dir()
        job_path = self._job_path(job_id)
        with self._lock(job_id):
            temporary_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    dir=str(self.jobs_dir),
                    prefix=".job-",
                    suffix=".tmp",
                    delete=False,
                    encoding="utf-8",
                ) as temporary_file:
                    temporary_path = Path(temporary_file.name)
                    temporary_file.write(json.dumps(record, sort_keys=True))
                    temporary_file.flush()
                    os.fsync(temporary_file.fileno())
                    os.fchmod(temporary_file.fileno(), 0o600)
                os.replace(str(temporary_path), str(job_path))
                os.chmod(job_path, 0o600)
            except OSError as error:
                raise CliToolError(
                    "JOB_UNAVAILABLE",
                    "The job record could not be written.",
                    4,
                ) from error
            finally:
                if temporary_path is not None:
                    try:
                        temporary_path.unlink()
                    except OSError:
                        pass

    def create(self, status="queued", **fields):
        if status not in _STATUSES:
            raise CliToolError(
                "JOB_INVALID",
                "The job status is invalid.",
                4,
            )
        job_id = self.new_job_id()
        now = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        record = {
            "schema_version": SCHEMA_VERSION,
            "job_id": job_id,
            "status": status,
            "created_at": now,
            "updated_at": now,
        }
        record.update(fields)
        self._write_record(job_id, record)
        return record

    def update(self, job_id, status=None, **fields):
        record = self.get(job_id)
        if status is not None:
            if status not in _STATUSES:
                raise CliToolError(
                    "JOB_INVALID",
                    "The job status is invalid.",
                    4,
                )
            record["status"] = status
        record["updated_at"] = datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat().replace("+00:00", "Z")
        record.update(fields)
        self._write_record(job_id, record)
        return record

    def get(self, job_id):
        job_path = self._job_path(job_id)
        try:
            file_stat = job_path.lstat()
        except FileNotFoundError as error:
            raise CliToolError(
                "JOB_NOT_FOUND",
                "The requested job record does not exist.",
                4,
            ) from error
        except OSError as error:
            raise CliToolError(
                "JOB_UNAVAILABLE",
                "The job record could not be inspected.",
                4,
            ) from error
        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            raise CliToolError(
                "JOB_INVALID",
                "The job record must be a regular file.",
                4,
            )
        mode = stat.S_IMODE(file_stat.st_mode)
        if mode & 0o077:
            raise CliToolError(
                "JOB_INVALID",
                "The job record permissions are too permissive.",
                4,
            )
        try:
            with open(job_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (json.JSONDecodeError, OSError) as error:
            raise CliToolError(
                "JOB_INVALID",
                "The job record is not valid JSON.",
                4,
            ) from error
        if not isinstance(data, dict):
            raise CliToolError(
                "JOB_INVALID",
                "The job record is not a JSON object.",
                4,
            )
        if data.get("schema_version") != SCHEMA_VERSION:
            raise CliToolError(
                "JOB_INVALID",
                "The job record has an unsupported schema version.",
                4,
            )
        if data.get("job_id") != job_id:
            raise CliToolError(
                "JOB_INVALID",
                "The job record is not bound to this identifier.",
                4,
            )
        if data.get("status") not in _STATUSES:
            raise CliToolError(
                "JOB_INVALID",
                "The job record has an unknown status.",
                4,
            )
        return data

    def list_jobs(self):
        self._ensure_dir()
        records = []
        for entry in sorted(self.jobs_dir.glob("*.json")):
            job_id = entry.name[:-5]
            try:
                records.append(self.get(job_id))
            except CliToolError:
                continue
        return records

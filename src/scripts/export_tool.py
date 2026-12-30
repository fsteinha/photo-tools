#!/usr/bin/env python3
"""Resolve a collection or selected image IDs and prepare a download archive."""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.cli_output import (
    CliArgumentParser,
    CliOutput,
    CliToolError,
    PartialSuccess,
    add_output_argument,
    absolute_path,
    execute_json,
    execute_text,
    load_required_config,
)
from lib.cpigdb import CPigDb
from lib.export_archive import build_archive, safe_resolve_image_path
from lib.export_jobs import JobRegistry
from websrv.collections import DEFAULT_COLLECTIONS_ROOT, CollectionsStore
from websrv.profile_tool import DEFAULT_PROFILE_ROOT

FUNCTION_NAME = "export_tool"

DEFAULT_EXPORT_DIR = Path("/var/lib/photo-tools/exports")
DEFAULT_MAX_EXPORT_BYTES = 2 * 1024 * 1024 * 1024


def _positive_int(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Value must be an integer.") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be a positive integer.")
    return parsed


def _archive_name(args, export_dir):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "Z"
    profile_part = args.profile_id or "unknown"
    collection_part = args.collection_id if args.collection_id else "subset"
    base = f"{profile_part}-{collection_part}-{stamp}"
    name = f"{base}.zip"
    counter = 1
    while (export_dir / name).exists():
        name = f"{base}.{counter}.zip"
        counter += 1
    return name


def _deduplicate_entries(entries):
    """Make archive entry names unique, deterministically, per basename."""
    used = set()
    result = []
    for relative_name, path in entries:
        name = relative_name
        counter = 2
        while name in used:
            parts = name.rsplit("/", 1)
            dir_part, basename = (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])
            if "." in basename:
                stem, ext = basename.rsplit(".", 1)
                candidate_base = f"{stem}_{counter}.{ext}"
            else:
                candidate_base = f"{basename}_{counter}"
            name = f"{dir_part}/{candidate_base}" if dir_part else candidate_base
            counter += 1
        used.add(name)
        result.append((name, path))
    return result


def _jobs_dir(args):
    if args.jobs_dir is not None:
        return Path(args.jobs_dir)
    return Path(args.export_dir) / "jobs"


def _status_payload(record):
    payload = {
        "job_id": record["job_id"],
        "status": record["status"],
    }
    for field in ("archive_path", "size_bytes", "entries_count", "failed_count", "error"):
        if record.get(field) is not None:
            payload[field] = record[field]
    return payload


def _run_status_query(args):
    registry = JobRegistry(_jobs_dir(args))
    record = registry.get(args.status_id)
    return _status_payload(record)


def _run_defer(args):
    registry = JobRegistry(_jobs_dir(args))
    fields = {}
    if args.profile_id:
        fields["profile_id"] = args.profile_id
    if args.collection_id:
        fields["collection_id"] = args.collection_id
    if args.uid is not None:
        fields["owner_uid"] = args.uid
    record = registry.create("queued", **fields)
    return _status_payload(record)


def _plan_export(args):
    if args.collection_id is not None:
        base = _resolve_collection_ids(args)
        if args.id:
            member_ids = set(base)
            for image_id in args.id:
                if image_id not in member_ids:
                    raise CliToolError(
                        "INVALID_ARGUMENTS",
                        "Every --id must be a member of the collection.",
                        2,
                    )
            return list(args.id)
        return list(base)
    if args.id is not None:
        return list(args.id)
    return None


def _resolve_collection_ids(args):
    if args.collection_id is None:
        return None
    store = CollectionsStore(
        args.collections_root,
        args.profile_root,
        args.profile_id,
        args.uid,
    )
    document = store._read_validated_document()
    _, collection = store._require_collection(document, args.collection_id)
    return list(collection["image_ids"])


def _load_database(config_path):
    config = load_required_config(config_path)
    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )
    return config, db


def _photo_roots(config, db):
    roots = [Path(config.get_images_path())]
    legacy = Path(config.get_db_path()).parent
    if legacy not in roots:
        roots.append(legacy)
    return roots


def _resolve_images(db, target_ids, config):
    """Resolve ids to archive entries. Returns (entries, failed)."""
    entries = []
    failed = []
    roots = _photo_roots(config, db)
    for image_id in target_ids:
        stored = db.get_image_stored_path(image_id)
        if stored is None:
            if db.get_error() != db.ERROR_STAT_NONE:
                raise CliToolError(
                    "DATABASE_OPERATION_FAILED",
                    "The database could not be queried.",
                    4,
                )
            failed.append({"id": image_id, "error": "IMAGE_NOT_FOUND",
                           "message": "The requested image was not found."})
            continue
        resolved, relative_name, error_code = safe_resolve_image_path(roots, stored)
        if error_code is not None:
            message_by_code = {
                "IMAGE_PATH_TRAVERSAL": "The stored path is unsafe.",
                "IMAGE_PATH_SYMLINK": "The stored path resolves outside the photo root.",
                "EXPORT_PATH_UNSAFE": "The resolved target is not a regular file.",
                "IMAGE_MISSING": "The resolved image file is missing.",
            }
            failed.append({"id": image_id, "error": error_code,
                           "message": message_by_code[error_code]})
            continue
        entries.append((relative_name, resolved))
    return entries, failed


def _plan_targets(args):
    target_ids = _plan_export(args)
    if not target_ids:
        raise CliToolError(
            "EXPORT_EMPTY",
            "The collection has no members to export.",
            4,
        )
    return target_ids


def _build_from_targets(args, target_ids):
    config, db = _load_database(args.config)
    entries, failed = _resolve_images(db, target_ids, config)
    if not entries:
        raise CliToolError(
            "EXPORT_EMPTY",
            "No images could be resolved for the export.",
            4,
        )
    entries = _deduplicate_entries(entries)
    total_bytes = sum(Path(path).stat().st_size for _, path in entries)
    if total_bytes > args.max_size_bytes:
        raise CliToolError(
            "EXPORT_SIZE_LIMIT",
            f"The export exceeds the size limit of {args.max_size_bytes} bytes.",
            4,
        )
    export_dir = Path(args.export_dir)
    archive_name = _archive_name(args, export_dir)
    archive_path = build_archive(args.export_dir, entries, archive_name)
    return entries, failed, archive_path


def _plan_and_build(args):
    target_ids = _plan_targets(args)
    return _build_from_targets(args, target_ids)


def _job_record_fields(entries, failed, archive_path):
    fields = {
        "archive_path": str(archive_path),
        "entries_count": len(entries),
        "size_bytes": archive_path.stat().st_size,
        "failed_count": len(failed),
    }
    return fields


def _run_json(args):
    target_ids = _plan_targets(args)
    registry = JobRegistry(_jobs_dir(args))
    job_fields = {
        "profile_id": args.profile_id or None,
        "collection_id": args.collection_id or None,
    }
    if args.uid is not None:
        job_fields["owner_uid"] = args.uid
    job = registry.create("queued", **job_fields)
    try:
        entries, failed, archive_path = _build_from_targets(args, target_ids)
    except CliToolError as error:
        registry.update(job["job_id"], "failed", error=error.code)
        raise CliToolError(error.code, error.message, error.exit_code,
                          details={**(error.details or {}), "job_id": job["job_id"]}) from error
    fields = _job_record_fields(entries, failed, archive_path)
    registry.update(job["job_id"], "completed", **fields)
    size_bytes = archive_path.stat().st_size

    payload = {
        "job_id": job["job_id"],
        "status": "completed",
        "archive_path": str(archive_path),
        "entries_count": len(entries),
        "size_bytes": size_bytes,
        "failed_count": len(failed),
        "failed": failed,
    }
    if failed:
        return PartialSuccess(payload, 3)
    return payload


def _run_text(args):
    target_ids = _plan_targets(args)
    registry = JobRegistry(_jobs_dir(args))
    job_fields = {
        "profile_id": args.profile_id or None,
        "collection_id": args.collection_id or None,
    }
    if args.uid is not None:
        job_fields["owner_uid"] = args.uid
    job = registry.create("queued", **job_fields)
    try:
        entries, failed, archive_path = _build_from_targets(args, target_ids)
    except CliToolError as error:
        registry.update(job["job_id"], "failed", error=error.code)
        raise CliToolError(error.code, error.message, error.exit_code,
                          details={**(error.details or {}), "job_id": job["job_id"]}) from error
    fields = _job_record_fields(entries, failed, archive_path)
    registry.update(job["job_id"], "completed", **fields)
    size_bytes = archive_path.stat().st_size

    print(f"Job {job['job_id']}: Archive created: {archive_path} ({len(entries)} files, {size_bytes} bytes)")
    for failure in failed:
        print(f"Failed {failure['id']}: {failure['message']}")
    if failed:
        raise CliToolError(
            failed[0]["error"],
            "One or more images could not be exported.",
            3,
            details={"job_id": job["job_id"]},
        )


def main():
    args = parse_args()
    if args.status_id is not None:
        if args.output == "json":
            return execute_json(CliOutput(args.output), lambda: _run_status_query(args))
        return execute_text(lambda: _print_status(args))
    if args.defer:
        if args.output == "json":
            return execute_json(CliOutput(args.output), lambda: _run_defer(args))
        return execute_text(lambda: _print_defer(args))
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def _print_status(args):
    payload = _run_status_query(args)
    print(f"Job {payload['job_id']}: {payload['status']}")
    if payload.get("archive_path"):
        print(f"Archive: {payload['archive_path']}")
    return payload


def _print_defer(args):
    payload = _run_defer(args)
    print(f"Job {payload['job_id']}: {payload['status']}")
    return payload


def parse_args():
    parser = CliArgumentParser(description="Resolve a collection or image IDs and prepare a download archive.")
    parser.add_argument("--config", type=absolute_path,
                        help="Absolute path to the server-managed configuration file.")
    parser.add_argument("--export-dir", required=True, type=absolute_path,
                        help="Absolute controlled export directory.")
    parser.add_argument("--collection-id", help="Stable collection ID to export (read-only).")
    parser.add_argument("--id", action="append", type=_positive_int,
                        help="Stable positive integer image ID (repeatable).")
    parser.add_argument("--collections-root", type=absolute_path, default=str(DEFAULT_COLLECTIONS_ROOT),
                        help="Absolute persistent collections directory.")
    parser.add_argument("--profile-root", type=absolute_path, default=str(DEFAULT_PROFILE_ROOT),
                        help="Absolute persistent profile directory.")
    parser.add_argument("--uid", type=int, help="Authenticated container-local UID.")
    parser.add_argument("--profile-id", help="Authorized profile UUIDv4 ID.")
    parser.add_argument("--max-size-bytes", type=_positive_int, default=DEFAULT_MAX_EXPORT_BYTES,
                        help="Maximum number of resolved file bytes allowed in the archive (default: 2 GiB).")
    parser.add_argument("--defer", action="store_true",
                        help="Record the job as queued and return immediately (no archive work).")
    parser.add_argument("--status-id", help="Query an existing job by its id.")
    parser.add_argument("--jobs-dir", type=absolute_path, default=None,
                        help="Absolute directory for job records (default: <export-dir>/jobs).")
    add_output_argument(parser)
    args = parser.parse_args()
    if args.collection_id is not None and args.id and len(set(args.id)) != len(args.id):
        parser.error("--id values must be unique.")
    if args.collection_id is not None and (args.uid is None or args.profile_id is None):
        missing = []
        if args.uid is None:
            missing.append("--uid")
        if args.profile_id is None:
            missing.append("--profile-id")
        parser.error("--collection-id requires " + " and ".join(missing) + ".")
    if args.status_id is not None and args.defer:
        parser.error("--status-id and --defer are mutually exclusive.")
    if args.status_id is not None:
        if args.collection_id is not None or args.id is not None or args.config is not None:
            parser.error("--status-id is only valid alone.")
        args._parser = parser
        return args
    if args.defer:
        if args.config is not None or args.collection_id is not None or args.id is not None:
            parser.error("--defer is only valid alone.")
        args._parser = parser
        return args
    if args.config is None:
        parser.error("--config is required")
    if args.collection_id is None and args.id is None:
        parser.error("--collection-id or --id is required")
    args._parser = parser
    return args


if __name__ == "__main__":
    raise SystemExit(main())

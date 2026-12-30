#!/usr/bin/env python3
import argparse
from pathlib import Path
import sys

import argcomplete

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.logger import get_logger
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
from websrv.collections import DEFAULT_COLLECTIONS_ROOT, CollectionsStore
from websrv.profile_tool import DEFAULT_PROFILE_ROOT

FUNCTION_NAME = "set_tags"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library function
def set_tags(db: CPigDb, identifier, tags) -> bool:
    """Set tags for an image. identifier is an int DB id or a filename stem."""
    return db.set_tags(identifier, tags)


def _positive_int(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Value must be an integer.") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be a positive integer.")
    return parsed


def _parse_tags(value):
    tags = [tag.strip() for tag in value.split(",") if tag.strip()]
    if not tags:
        raise CliToolError(
            "INVALID_ARGUMENTS",
            "The tag list must contain at least one non-empty tag.",
            2,
        )
    return tags


def _resolve_collection_ids(args, parser):
    """Return the ordered, deduplicated member IDs of the authorized collection."""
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


def _open_database(config_path):
    config = load_required_config(config_path)
    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )
    return db


def _run_json(args):
    if args.collection_id is not None:
        target_ids = _resolve_collection_ids(args, args._parser)
    elif args.id is not None:
        target_ids = args.id
    else:
        target_ids = None

    tags = _parse_tags(args.tags)
    db = _open_database(args.config)

    # Legacy single-ID and name paths keep their original envelopes.
    if args.collection_id is None and args.id is not None and len(args.id) == 1:
        if set_tags(db, args.id[0], tags):
            return {"updated": True}
        if db.get_error() != db.ERROR_STAT_NONE:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The image tags could not be updated.",
                4,
            )
        raise CliToolError("IMAGE_NOT_FOUND", "The requested image was not found.", 3)

    if target_ids is None:
        # legacy --name path
        if set_tags(db, args.name, tags):
            return {"updated": True}
        if db.get_error() != db.ERROR_STAT_NONE:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The image tags could not be updated.",
                4,
            )
        raise CliToolError("IMAGE_NOT_FOUND", "The requested image was not found.", 3)

    updated = []
    failed = []
    for image_id in target_ids:
        if set_tags(db, image_id, tags):
            updated.append(image_id)
            continue
        if db.get_error() != db.ERROR_STAT_NONE:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The image tags could not be updated.",
                4,
            )
        failed.append(
            {
                "id": image_id,
                "error": "IMAGE_NOT_FOUND",
                "message": "The requested image was not found.",
            }
        )
    payload = {
        "updated": updated,
        "failed": failed,
        "updated_count": len(updated),
        "failed_count": len(failed),
    }
    if failed:
        return PartialSuccess(payload, 3)
    return payload


def _run_text(args):
    if args.collection_id is not None:
        target_ids = _resolve_collection_ids(args, args._parser)
    elif args.id is not None:
        target_ids = args.id
    else:
        target_ids = None

    tags = _parse_tags(args.tags)

    config = load_required_config(args.config)
    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        log(f"Error opening database: {db.get_error()}", severity="error")
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )

    if target_ids is None:
        identifier = args.name
        if set_tags(db, identifier, tags):
            log(f"Tags set for {identifier!r}: {','.join(tags)}", severity="success")
            return
        log(f"Image not found: {identifier!r}", severity="error")
        raise CliToolError("IMAGE_NOT_FOUND", "The requested image was not found.", 3)

    if len(target_ids) == 1:
        # legacy single-ID text path
        if set_tags(db, target_ids[0], tags):
            log(f"Tags set for {target_ids[0]!r}: {','.join(tags)}", severity="success")
            return
        log(f"Image not found: {target_ids[0]!r}", severity="error")
        raise CliToolError("IMAGE_NOT_FOUND", "The requested image was not found.", 3)

    updated = []
    failed = []
    for image_id in target_ids:
        if set_tags(db, image_id, tags):
            updated.append(image_id)
            continue
        if db.get_error() != db.ERROR_STAT_NONE:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The image tags could not be updated.",
                4,
            )
        failed.append((image_id, "The requested image was not found."))

    if updated:
        print(f"Updated {len(updated)} image(s): {', '.join(str(i) for i in updated)}")
    for image_id, message in failed:
        print(f"Failed {image_id}: {message}")
    if failed:
        raise CliToolError(
            "IMAGE_NOT_FOUND",
            "One or more images could not be updated.",
            3,
        )


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def parse_args():
    parser = CliArgumentParser(description="Set tags for an image in the database.")
    parser.add_argument(
        "--id",
        type=_positive_int,
        action="append",
        help="Stable positive integer DB row id of the image (repeatable).",
    )
    parser.add_argument("--name", help="Filename stem of the image (e.g. 2023_05_17__10_30_45)")
    parser.add_argument("--tags", required=True, help="Comma-separated tags to set")
    parser.add_argument("--config", required=True, type=absolute_path, help="Absolute path to configuration file")
    parser.add_argument(
        "--collection-id",
        help="Stable collection ID whose members are tagged (mutually exclusive with --id).",
    )
    parser.add_argument(
        "--collections-root",
        type=absolute_path,
        default=str(DEFAULT_COLLECTIONS_ROOT),
        help="Absolute persistent collections directory.",
    )
    parser.add_argument(
        "--profile-root",
        type=absolute_path,
        default=str(DEFAULT_PROFILE_ROOT),
        help="Absolute persistent profile directory.",
    )
    parser.add_argument("--uid", type=int, help="Authenticated container-local UID (passed by the caller).")
    parser.add_argument("--profile-id", help="Authorized profile UUIDv4 ID.")
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if args.output == "json" and not args.id and not args.collection_id:
        parser.error("--id or --collection-id is required for JSON output.")
    if args.collection_id is not None and args.id:
        parser.error("--collection-id and --id are mutually exclusive.")
    if args.collection_id is not None and args.name:
        parser.error("--collection-id cannot be combined with --name.")
    if args.collection_id is not None and (args.uid is None or args.profile_id is None):
        missing = []
        if args.uid is None:
            missing.append("--uid")
        if args.profile_id is None:
            missing.append("--profile-id")
        parser.error("--collection-id requires " + " and ".join(missing) + ".")
    if args.id and args.name:
        parser.error("Use either --id or --name, not both.")
    if not args.id and not args.name and not args.collection_id:
        parser.error("--id, --name, or --collection-id is required")
    if args.name and args.id and len(args.id) > 1:
        parser.error("--name is not supported with multiple --id values.")
    args._parser = parser
    return args


if __name__ == "__main__":
    raise SystemExit(main())

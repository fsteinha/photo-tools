#!/usr/bin/env python3
"""Manage per-user, per-profile collections in the persistent collections volume."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.cli_output import (
    CliArgumentParser,
    CliOutput,
    CliToolError,
    absolute_path,
    add_output_argument,
    execute_json,
    execute_text,
)
from websrv.collections import (
    DEFAULT_COLLECTIONS_ROOT,
    CollectionsStore,
)
from websrv.profile_tool import DEFAULT_PROFILE_ROOT


class _CollectionsArgumentParser(CliArgumentParser):
    def error(self, message):
        tokens = sys.argv[1:]
        self._json_output_requested = any(
            token == "--output=json"
            or (
                token == "--output"
                and index + 1 < len(tokens)
                and tokens[index + 1] == "json"
            )
            for index, token in enumerate(tokens)
        )
        super().error(message)


def _add_stale_arguments(parser):
    parser.add_argument(
        "--config",
        required=True,
        type=absolute_path,
        help="Absolute path to the server-managed configuration file.",
    )
    parser.add_argument("--id", required=True)


def _positive_int(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Value must be an integer.") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be a positive integer.")
    return parsed


def _add_common_arguments(parser):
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
    parser.add_argument(
        "--uid",
        required=True,
        type=int,
        help="Authenticated container-local UID (passed by the caller, never from a browser request).",
    )
    parser.add_argument("--profile-id", required=True)
    add_output_argument(parser)


def parse_args(argv=None):
    parser = _CollectionsArgumentParser(
        description="Manage per-user, per-profile collections."
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=_CollectionsArgumentParser,
    )

    list_parser = commands.add_parser(
        "list",
        help="List collections for an authorized UID and profile.",
    )
    _add_common_arguments(list_parser)

    create_parser = commands.add_parser(
        "create",
        help="Create a new collection.",
    )
    _add_common_arguments(create_parser)
    create_parser.add_argument("--name", required=True)

    rename_parser = commands.add_parser(
        "rename",
        help="Rename an existing collection.",
    )
    _add_common_arguments(rename_parser)
    rename_parser.add_argument("--id", required=True)
    rename_parser.add_argument("--name", required=True)

    delete_parser = commands.add_parser(
        "delete",
        help="Delete an existing collection (never touches photos or database rows).",
    )
    _add_common_arguments(delete_parser)
    delete_parser.add_argument("--id", required=True)

    add_parser = commands.add_parser(
        "add-members",
        help="Add stable integer image IDs to a collection.",
    )
    _add_common_arguments(add_parser)
    add_parser.add_argument("--id", required=True)
    add_parser.add_argument(
        "--image-id",
        action="append",
        required=True,
        type=_positive_int,
        metavar="IMAGE_ID",
        help="Stable positive integer image ID (repeatable).",
    )

    remove_parser = commands.add_parser(
        "remove-members",
        help="Remove stable integer image IDs from a collection.",
    )
    _add_common_arguments(remove_parser)
    remove_parser.add_argument("--id", required=True)
    remove_parser.add_argument(
        "--image-id",
        action="append",
        required=True,
        type=_positive_int,
        metavar="IMAGE_ID",
        help="Stable positive integer image ID (repeatable).",
    )


    stale_parser = commands.add_parser(
        "stale",
        help="Report image IDs in a collection that are missing from the database.",
    )
    _add_common_arguments(stale_parser)
    _add_stale_arguments(stale_parser)

    remove_stale_parser = commands.add_parser(
        "remove-stale",
        help="Remove image IDs confirmed missing from the database.",
    )
    _add_common_arguments(remove_stale_parser)
    _add_stale_arguments(remove_stale_parser)

    return parser.parse_args(argv)


def _run(args):
    store = CollectionsStore(
        args.collections_root,
        args.profile_root,
        args.profile_id,
        args.uid,
    )
    if args.command == "list":
        return store.list_collections()
    if args.command == "create":
        return store.create_collection(args.name)
    if args.command == "rename":
        return store.rename_collection(args.id, args.name)
    if args.command == "delete":
        return store.delete_collection(args.id)
    if args.command == "add-members":
        return store.add_members(args.id, args.image_id)
    if args.command == "remove-members":
        return store.remove_members(args.id, args.image_id)
    if args.command == "stale":
        return store.find_stale_members(args.config, args.id)
    if args.command == "remove-stale":
        return store.remove_stale_members(args.config, args.id)
    raise CliToolError("INVALID_ARGUMENTS", "Unsupported collections operation.", 2)


def _format_text(result):
    if "collections" in result:
        lines = [
            f"{item['name']} ({item['image_count']} images)"
            for item in result["collections"]
        ]
        return "\n".join(lines) if lines else "No collections."
    collection = result.get("collection")
    if "stale_image_ids" in result:
        stale = result["stale_image_ids"]
        return f"{len(stale)} stale image(s): {', '.join(str(i) for i in stale)}"
    if "removed_image_ids" in result:
        removed = result["removed_image_ids"]
        return f"Removed {len(removed)} stale image(s): {', '.join(str(i) for i in removed)}"
    if not collection:
        return "OK"
    return f"{collection['name']} ({collection['image_count']} images)"


def main(argv=None):
    args = parse_args(argv)
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run(args))
    return execute_text(lambda: print(_format_text(_run(args))))


if __name__ == "__main__":
    raise SystemExit(main())

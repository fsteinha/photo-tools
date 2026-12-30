#!/usr/bin/env python3
"""Manage validated Photo Tools profiles and their server-side configs."""

import argparse
import argcomplete
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.cli_output import (
    CliArgumentParser,
    CliOutput,
    CliToolError,
    add_output_argument,
    absolute_path,
    execute_json,
    execute_text,
)
from websrv.profile_tool import (
    DEFAULT_PROFILE_ROOT,
    DEFAULT_TOOL_TIMEOUT,
    ProfileTool,
)


class _ProfileArgumentParser(CliArgumentParser):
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


def _positive_float(value):
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Value must be a positive number.") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be a positive number.")
    return parsed


def _add_common_arguments(parser):
    parser.add_argument(
        "--profile-root",
        type=absolute_path,
        default=str(DEFAULT_PROFILE_ROOT),
        help="Absolute persistent profile directory.",
    )
    parser.add_argument(
        "--tool-timeout",
        type=_positive_float,
        default=DEFAULT_TOOL_TIMEOUT,
        help="Seconds to wait for the database creation tool.",
    )
    add_output_argument(parser)


def parse_args(argv=None):
    parser = _ProfileArgumentParser(
        description="Validate and manage Photo Tools database profiles."
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=_ProfileArgumentParser,
    )

    inspect_parser = commands.add_parser(
        "inspect-existing",
        help="Inspect an existing database without modifying it.",
    )
    _add_common_arguments(inspect_parser)
    inspect_parser.add_argument("--catalog-mount-id", required=True)
    inspect_parser.add_argument("--database-relative-path", required=True)

    validate_parser = commands.add_parser(
        "validate-config",
        help="Validate a registered profile and its generated config.",
    )
    _add_common_arguments(validate_parser)
    validate_parser.add_argument("--profile-id", required=True)

    register_parser = commands.add_parser(
        "register-existing",
        help="Inspect and register an existing database profile.",
    )
    _add_common_arguments(register_parser)
    register_parser.add_argument("--display-name", required=True)
    register_parser.add_argument("--owner-uid", required=True, type=int)
    register_parser.add_argument(
        "--allowed-uid",
        action="append",
        type=int,
        default=[],
        help="UID allowed to use the profile; repeat for additional UIDs.",
    )
    register_parser.add_argument("--catalog-mount-id", required=True)
    register_parser.add_argument("--database-relative-path", required=True)
    register_parser.add_argument("--photo-mount-id", required=True)
    register_parser.add_argument("--photo-root-relative-path", default="")

    provision_parser = commands.add_parser(
        "provision-new",
        help="Create a new database and atomically publish its profile.",
    )
    _add_common_arguments(provision_parser)
    provision_parser.add_argument("--display-name", required=True)
    provision_parser.add_argument("--owner-uid", required=True, type=int)
    provision_parser.add_argument(
        "--allowed-uid",
        action="append",
        type=int,
        default=[],
        help="UID allowed to use the profile; repeat for additional UIDs.",
    )
    provision_parser.add_argument("--catalog-mount-id", required=True)
    provision_parser.add_argument("--database-relative-path", required=True)
    provision_parser.add_argument("--photo-mount-id", required=True)
    provision_parser.add_argument("--photo-root-relative-path", default="")

    config_parser = commands.add_parser(
        "create-config",
        help="Create a config for a registered profile.",
    )
    _add_common_arguments(config_parser)
    config_parser.add_argument("--profile-id", required=True)

    database_parser = commands.add_parser(
        "create-database",
        help="Create a new database for a registered profile.",
    )
    _add_common_arguments(database_parser)
    database_parser.add_argument("--profile-id", required=True)

    argcomplete.autocomplete(parser)
    return parser.parse_args(argv)


def _run(args):
    tool = ProfileTool(args.profile_root, tool_timeout=args.tool_timeout)
    if args.command == "inspect-existing":
        return tool.inspect_existing(
            args.catalog_mount_id,
            args.database_relative_path,
        )
    if args.command == "validate-config":
        return tool.validate_config(args.profile_id)
    if args.command == "register-existing":
        return tool.register_existing_profile(
            display_name=args.display_name,
            owner_uid=args.owner_uid,
            allowed_uids=args.allowed_uid,
            catalog_mount_id=args.catalog_mount_id,
            database_relative_path=args.database_relative_path,
            photo_mount_id=args.photo_mount_id,
            photo_root_relative_path=args.photo_root_relative_path,
        )
    if args.command == "provision-new":
        return tool.provision_new_profile(
            display_name=args.display_name,
            owner_uid=args.owner_uid,
            allowed_uids=args.allowed_uid,
            catalog_mount_id=args.catalog_mount_id,
            database_relative_path=args.database_relative_path,
            photo_mount_id=args.photo_mount_id,
            photo_root_relative_path=args.photo_root_relative_path,
        )
    if args.command == "create-config":
        return tool.create_config(args.profile_id)
    if args.command == "create-database":
        return tool.create_database(args.profile_id)
    raise CliToolError("INVALID_ARGUMENTS", "Unsupported profile operation.", 2)


def main(argv=None):
    args = parse_args(argv)
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run(args))
    return execute_text(lambda: print(json.dumps(_run(args), indent=2)))


if __name__ == "__main__":
    raise SystemExit(main())

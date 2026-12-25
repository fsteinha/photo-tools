#!/usr/bin/env python3
"""Read per-user, per-profile collections from the persistent collections volume."""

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
        description="Read per-user, per-profile collections."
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
    return parser.parse_args(argv)


def _run(args):
    if args.command != "list":
        raise CliToolError("INVALID_ARGUMENTS", "Unsupported collections operation.", 2)
    store = CollectionsStore(
        args.collections_root,
        args.profile_root,
        args.profile_id,
        args.uid,
    )
    return store.list_collections()


def main(argv=None):
    args = parse_args(argv)
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run(args))
    return execute_text(lambda: print(_format_text(_run(args))))


def _format_text(result):
    lines = [
        f"{item['name']} ({item['image_count']} images)"
        for item in result["collections"]
    ]
    return "\n".join(lines) if lines else "No collections."


if __name__ == "__main__":
    raise SystemExit(main())

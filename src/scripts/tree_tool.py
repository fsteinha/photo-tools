#!/usr/bin/env python3
"""List generic tree nodes for an explicitly selected strategy."""

import argparse
import sqlite3
import sys
from pathlib import Path

import argcomplete

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.cli_output import (
    CliArgumentParser,
    CliOutput,
    CliToolError,
    absolute_path,
    add_output_argument,
    execute_json,
    execute_text,
    load_required_config,
)
from lib.cpigdb import DatabaseSchemaError
from lib.tree_strategy import (
    TreeStrategyError,
    UnknownTreeStrategyError,
    build_tree,
)


def _run(args):
    config = load_required_config(args.config)
    try:
        return build_tree(config.get_db_path(), args.strategy)
    except UnknownTreeStrategyError as error:
        raise CliToolError(
            "TREE_STRATEGY_UNSUPPORTED",
            "The requested tree strategy is unsupported.",
            2,
        ) from error
    except TreeStrategyError as error:
        raise CliToolError(
            "TREE_RESULT_INVALID",
            "The tree strategy returned an invalid result.",
            4,
        ) from error
    except FileNotFoundError as error:
        raise CliToolError(
            "DATABASE_NOT_FOUND",
            "The configured database was not found.",
            3,
        ) from error
    except DatabaseSchemaError as error:
        raise CliToolError(
            "DATABASE_SCHEMA_UNSUPPORTED",
            "The configured database has an unsupported image schema.",
            3,
        ) from error
    except sqlite3.OperationalError as error:
        raise CliToolError(
            "DATABASE_UNAVAILABLE",
            "The configured database is unavailable.",
            4,
        ) from error
    except sqlite3.DatabaseError as error:
        raise CliToolError(
            "DATABASE_INVALID",
            "The configured database is invalid.",
            3,
        ) from error
    except OSError as error:
        raise CliToolError(
            "DATABASE_UNAVAILABLE",
            "The configured database is unavailable.",
            4,
        ) from error


def _run_text(args):
    result = _run(args)
    stack = [(node, 0) for node in reversed(result["nodes"])]
    if not stack:
        print("No tree nodes.")
        return

    while stack:
        node, depth = stack.pop()
        print(
            f"{'  ' * depth}{node['label']} "
            f"({node['image_count']} images)"
        )
        stack.extend(
            (child, depth + 1)
            for child in reversed(node["children"])
        )


def parse_args():
    parser = CliArgumentParser(description="List nodes from a selected tree strategy.")
    parser.add_argument(
        "--config",
        required=True,
        type=absolute_path,
        help="Absolute path to an existing configuration file",
    )
    parser.add_argument(
        "--strategy",
        required=True,
        help="Registered tree strategy ID (initially: date)",
    )
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    return parser.parse_args()


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run(args))
    return execute_text(lambda: _run_text(args))


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""List one page of image metadata from an explicit database config."""

import argparse
import argcomplete
import sqlite3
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
    load_required_config,
)
from lib.cpigdb import DatabaseSchemaError, list_image_metadata_page
from lib.tree_strategy import (
    InvalidTreeSelectorError,
    TreeStrategyError,
    UnknownTreeStrategyError,
    create_default_tree_registry,
)


DEFAULT_PAGE_SIZE = 50
DEFAULT_MAX_PAGE_SIZE = 200


def _positive_integer(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Value must be a positive integer.") from error
    if parsed < 1:
        raise argparse.ArgumentTypeError("Value must be a positive integer.")
    return parsed


def _run(args):
    config = load_required_config(args.config)
    try:
        query_filter = None
        if args.selector is not None:
            strategy = create_default_tree_registry().get(args.strategy)
            build_selector_filter = getattr(
                strategy,
                "build_selector_filter",
                None,
            )
            if not callable(build_selector_filter):
                raise InvalidTreeSelectorError(
                    "The selected tree strategy does not support image queries."
                )
            query_filter = build_selector_filter(args.selector)
        return list_image_metadata_page(
            config.get_db_path(),
            page=args.page,
            page_size=args.page_size,
            max_page_size=args.max_page_size,
            query_filter=query_filter,
            tags=args.tags,
        )
    except UnknownTreeStrategyError as error:
        raise CliToolError(
            "TREE_STRATEGY_UNSUPPORTED",
            "The requested tree strategy is unsupported.",
            2,
        ) from error
    except InvalidTreeSelectorError as error:
        raise CliToolError(
            "TREE_SELECTOR_INVALID",
            "The requested tree selector is unsupported.",
            2,
        ) from error
    except TreeStrategyError as error:
        raise CliToolError(
            "TREE_STRATEGY_INVALID",
            "The selected tree strategy returned an invalid query.",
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
    except ValueError as error:
        raise CliToolError(
            "INVALID_PAGINATION",
            "The requested pagination values are invalid.",
            2,
        ) from error


def _run_text(args):
    result = _run(args)
    pagination = result["pagination"]
    print(
        f"Page {pagination['page']} of {pagination['total_pages']} "
        f"({pagination['total_items']} images total)"
    )
    for item in result["items"]:
        date = item["creation_date"] or "Undated"
        tags = ", ".join(item["tags"])
        print(f"{item['id']}\t{date}\t{tags}\t{item['filename']}")


def parse_args():
    parser = CliArgumentParser(description="List image metadata by page.")
    parser.add_argument(
        "--config",
        required=True,
        type=absolute_path,
        help="Absolute path to an existing configuration file",
    )
    parser.add_argument(
        "--page",
        type=_positive_integer,
        default=1,
        help="1-based page number (default: %(default)s)",
    )
    parser.add_argument(
        "--page-size",
        type=_positive_integer,
        default=DEFAULT_PAGE_SIZE,
        help="Number of images per page (default: %(default)s)",
    )
    parser.add_argument(
        "--max-page-size",
        type=_positive_integer,
        default=DEFAULT_MAX_PAGE_SIZE,
        help="Maximum accepted page size (default: %(default)s)",
    )
    parser.add_argument(
        "--strategy",
        help="Tree strategy for --selector (initially: date)",
    )
    parser.add_argument(
        "--selector",
        help="Opaque tree query selector from photo-tree output",
    )
    parser.add_argument(
        "--tags",
        help="Comma-separated tags; all supplied tags must match",
    )
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if args.page_size > args.max_page_size:
        parser.error("--page-size must not exceed --max-page-size.")
    if (args.strategy is None) != (args.selector is None):
        parser.error("--strategy and --selector must be provided together.")
    args.tags = (
        [tag.strip() for tag in args.tags.split(",") if tag.strip()]
        if args.tags
        else None
    )
    return args


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run(args))
    return execute_text(lambda: _run_text(args))


if __name__ == "__main__":
    raise SystemExit(main())

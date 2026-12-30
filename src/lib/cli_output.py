"""Shared output contract for command-line tools invoked by the web layer."""

import argparse
from contextlib import contextmanager, redirect_stdout
import json
import os
import sys

from .logger import get_logger


class PartialSuccess:
    """Successful operation that exits non-zero (e.g. partial batch failure)."""

    def __init__(self, data, exit_code=3):
        self.data = data
        self.exit_code = exit_code


class CliToolError(Exception):
    """A handled CLI failure with a stable code and process status."""

    def __init__(self, code, message, exit_code, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.details = details


class CliArgumentParser(argparse.ArgumentParser):
    """Argument parser that emits the JSON error envelope when requested."""

    def __init__(self, *args, json_schema_version=1, **kwargs):
        super().__init__(*args, **kwargs)
        self.json_schema_version = json_schema_version

    def parse_args(self, args=None, namespace=None):
        tokens = list(sys.argv[1:] if args is None else args)
        self._json_output_requested = any(
            token == "--output=json"
            or (token == "--output" and index + 1 < len(tokens) and tokens[index + 1] == "json")
            for index, token in enumerate(tokens)
        )
        return super().parse_args(args, namespace)

    def error(self, message):
        if getattr(self, "_json_output_requested", False):
            CliOutput.write_error(
                "INVALID_ARGUMENTS",
                "Invalid command-line arguments.",
                schema_version=self.json_schema_version,
            )
            self.exit(2)
        super().error(message)


def add_output_argument(parser):
    parser.add_argument(
        "--output",
        choices=("text", "json"),
        default="text",
        help="Output format (default: %(default)s)",
    )


def absolute_path(value):
    if not os.path.isabs(value):
        raise argparse.ArgumentTypeError("Path must be absolute.")
    return value


def load_required_config(path):
    from .config import Config

    try:
        return Config.load_existing(path)
    except FileNotFoundError as error:
        raise CliToolError("CONFIG_NOT_FOUND", "The configuration file was not found.", 2) from error
    except ValueError as error:
        raise CliToolError("CONFIG_INVALID", "Configuration is invalid.", 2) from error


class CliOutput:
    """Write one versioned JSON envelope while keeping diagnostics off stdout."""

    def __init__(self, output_format, schema_version=1):
        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version < 1
        ):
            raise ValueError("schema_version must be a positive integer.")
        self.json_mode = output_format == "json"
        self.schema_version = schema_version
        if self.json_mode:
            get_logger().set_console_stream(sys.stderr)

    @contextmanager
    def capture_diagnostics(self):
        if self.json_mode:
            with redirect_stdout(sys.stderr):
                yield
        else:
            yield

    def success(self, data):
        if self.json_mode:
            print(json.dumps({
                "schema_version": self.schema_version,
                "ok": True,
                "data": data,
            }))
        return 0

    def error(self, code, message, exit_code, details=None):
        if self.json_mode:
            self.write_error(
                code,
                message,
                details=details,
                schema_version=self.schema_version,
            )
        else:
            print(message, file=sys.stderr)
        return exit_code

    @staticmethod
    def write_error(code, message, details=None, schema_version=1):
        error = {
            "code": code,
            "message": message,
        }
        if details is not None:
            error["details"] = details
        print(json.dumps({
            "schema_version": schema_version,
            "ok": False,
            "error": error,
        }))


def execute_json(output, operation):
    """Run a JSON-mode operation, keeping incidental output on stderr."""
    try:
        with output.capture_diagnostics():
            data = operation()
    except CliToolError as error:
        return output.error(
            error.code,
            error.message,
            error.exit_code,
            details=error.details,
        )
    except Exception as error:
        print(
            f"Unexpected operational failure ({type(error).__name__}).",
            file=sys.stderr,
        )
        return output.error(
            "OPERATIONAL_ERROR",
            "The operation failed due to a database, filesystem, or internal error.",
            4,
        )
    if isinstance(data, PartialSuccess):
        if output.json_mode:
            print(json.dumps({
                "schema_version": output.schema_version,
                "ok": True,
                "data": data.data,
            }))
        return data.exit_code
    return output.success(data)


def execute_text(operation):
    """Run a text-mode operation and report expected config/input errors."""
    try:
        operation()
    except CliToolError as error:
        print(error.message, file=sys.stderr)
        return error.exit_code
    return 0

#!/usr/bin/env python3
"""Central, colored singleton logger for Photo Tools.

Every module defines a global function name (``FUNCTION_NAME``) and uses the
module-level ``log(...)`` helper, so every log entry carries the name of the
module that produced it (e.g. ``add_image``, ``create_db``).

Entries are always written to the same log file (``photo-tools.log``) and to
stdout (colored). Each entry carries a timestamp.
"""

import logging
import os
import sys
from datetime import datetime

from .csingleton import CSingletonMeta

RESET = "\033[0m"
COLORS = {
    "error": "\033[91m",   # red
    "warning": "\033[93m",  # yellow
    "debug": "\033[94m",    # blue
    "info": "\033[97m",     # white
    "success": "\033[92m",   # green
}

SUCCESS_LEVEL = 25  # between INFO and WARNING


class LogEntry:
    """Base class for colored log entries."""

    severity = "INFO"
    level = logging.INFO
    color = COLORS["info"]

    def __init__(self, message, source="unknown", timestamp=None):
        self.timestamp = timestamp or datetime.now()
        self.source = source or "unknown"
        self.message = message

    def format_file(self):
        """Timestamped plain-text entry, used for the shared log file."""
        return f"[{self.timestamp:%Y-%m-%d %H:%M:%S}] [{self.source}] [{self.severity}] {self.message}"

    def format_console(self):
        """Colored entry, used for stdout."""
        return f"{self.color}{self.format_file()}{RESET}"


class DebugEntry(LogEntry):
    severity = "DEBUG"
    level = logging.DEBUG
    color = COLORS["debug"]


class InfoEntry(LogEntry):
    severity = "INFO"
    level = logging.INFO
    color = COLORS["info"]


class SuccessEntry(LogEntry):
    severity = "SUCCESS"
    level = SUCCESS_LEVEL
    color = COLORS["success"]


class WarningEntry(LogEntry):
    severity = "WARNING"
    level = logging.WARNING
    color = COLORS["warning"]


class ErrorEntry(LogEntry):
    severity = "ERROR"
    level = logging.ERROR
    color = COLORS["error"]


ENTRY_CLASSES = {
    "debug": DebugEntry,
    "info": InfoEntry,
    "success": SuccessEntry,
    "warning": WarningEntry,
    "error": ErrorEntry,
}


class _ColoredFormatter(logging.Formatter):
    """Console formatter that wraps the message in the entry's color."""

    def format(self, record):
        color = getattr(record, "color", COLORS["info"])
        return f"{color}{record.getMessage()}{RESET}"


class Logger(logging.Logger, metaclass=CSingletonMeta):
    """Singleton logger deriving from :class:`logging.Logger`.

    Writes entries to stdout (colored, real-time) and, unless configured for
    stderr-only container logging, to the shared plain-text log file.
    """

    def __init__(self, name="photo-tools", log_file=None):
        super().__init__(name)
        self.setLevel(logging.DEBUG)
        self.propagate = False
        if log_file is None:
            log_file = os.environ.get("PHOTO_TOOLS_LOG_FILE", "photo-tools.log")
        self.log_file = log_file

        self.console_handler = logging.StreamHandler(sys.stdout)
        self.console_handler.setLevel(logging.DEBUG)
        self.console_handler.setFormatter(_ColoredFormatter())
        self.addHandler(self.console_handler)

        self.file_handler = None
        if log_file != "stderr":
            try:
                self.file_handler = logging.FileHandler(log_file, encoding="utf-8")
                self.file_handler.setLevel(logging.DEBUG)
                self.file_handler.setFormatter(logging.Formatter("%(message)s"))
                self.addHandler(self.file_handler)
            except OSError as exc:
                self.debug(f"Could not open log file {log_file}: {exc}")

    def log(self, message, severity="info", source="unknown"):
        """Log *message* as a colored entry with the given *severity*."""
        entry = self._build_entry(message, severity, source)
        record = logging.LogRecord(
            self.name,
            entry.level,
            __file__,
            0,
            entry.format_file(),
            (),
            None,
        )
        record.color = entry.color
        self.handle(record)

    def set_console_stream(self, stream):
        """Route console log entries to *stream*."""
        self.console_handler.setStream(stream)

    def log_entry(self, entry, source=None):
        """Log a pre-built :class:`LogEntry`."""
        if source is not None:
            entry.source = source
        record = logging.LogRecord(
            self.name,
            entry.level,
            __file__,
            0,
            entry.format_file(),
            (),
            None,
        )
        record.color = entry.color
        self.handle(record)

    def _build_entry(self, message, severity, source):
        entry_class = ENTRY_CLASSES.get(severity.lower(), InfoEntry)
        return entry_class(str(message), source=source)

    # convenience wrappers -------------------------------------------------
    def info(self, message, source="unknown"):
        self.log(message, severity="info", source=source)

    def error(self, message, source="unknown"):
        self.log(message, severity="error", source=source)

    def warning(self, message, source="unknown"):
        self.log(message, severity="warning", source=source)

    def debug(self, message, source="unknown"):
        self.log(message, severity="debug", source=source)

    def success(self, message, source="unknown"):
        self.log(message, severity="success", source=source)


def get_logger(log_file=None):
    """Return the shared singleton logger."""
    return Logger(log_file=log_file)

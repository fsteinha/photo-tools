"""Route input validation (P6-T07).

Pure validation and decoding layer: no domain logic, no storage, no I/O. Every
validator fails closed with ``ValidationError`` carrying a safe machine code;
messages never contain paths, environment details, or raw client input.
"""

import re
from datetime import date

SCHEMA_VERSION = 1

_PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_COLLECTION_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,127}$")
_JOB_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")
_TAG_PATTERN = re.compile(r"^[\w\- .]{1,64}$", re.UNICODE)
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NAME_PATTERN = re.compile(r"^[\w\- .]{1,200}$", re.UNICODE)
_STRATEGIES = {"date"}

MAX_NAME_LENGTH = 200
MAX_TAG_COUNT = 100
MAX_IMAGE_ID_BATCH = 500
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# Keep in sync with the configured image extensions (default). The importer
# remains authoritative; this is the endpoint-level fast-fail allowlist.
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}

_PATH_LIKE_PATTERN = re.compile(r"(/|\\|\.\.|^[a-zA-Z]:)")


class ValidationError(Exception):
    """Malformed or out-of-range input; fail closed with a safe code."""

    def __init__(self, message="Invalid input.", code="INVALID_ARGUMENTS"):
        super().__init__(message)
        self.code = code
        self.message = message


def _reject_path_like(value, field_name):
    if _PATH_LIKE_PATTERN.search(str(value)):
        raise ValidationError(f"{field_name} contains a path-like value.", "INVALID_ARGUMENTS")


def validate_profile_id(value):
    if not isinstance(value, str) or not _PROFILE_ID_PATTERN.match(value):
        raise ValidationError("profile_id is malformed.")
    _reject_path_like(value, "profile_id")
    return value


def validate_collection_id(value):
    if not isinstance(value, str) or not _COLLECTION_ID_PATTERN.match(value):
        raise ValidationError("collection_id is malformed.")
    _reject_path_like(value, "collection_id")
    return value


def validate_job_id(value):
    if not isinstance(value, str) or not _JOB_ID_PATTERN.match(value):
        raise ValidationError("job_id is malformed.")
    return value


def validate_image_id(value):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValidationError("image_id is not a positive integer.") from error
    if number < 1:
        raise ValidationError("image_id must be a positive integer.")
    return number


def validate_image_id_list(values, max_count=MAX_IMAGE_ID_BATCH):
    if not isinstance(values, list) or not values:
        raise ValidationError("image_ids must be a non-empty list.")
    if len(values) > max_count:
        raise ValidationError(f"image_ids exceeds limit ({max_count}).")
    return [validate_image_id(v) for v in values]


def validate_name(value, field_name="name"):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} is required.")
    text = value.strip()
    if len(text) > MAX_NAME_LENGTH:
        raise ValidationError(f"{field_name} exceeds length limit.")
    if not _NAME_PATTERN.match(text):
        raise ValidationError(f"{field_name} contains unsupported characters.")
    return text


def validate_tags(value):
    """Validate a comma-separated tag list (max bounded count, each tag safe)."""
    if not isinstance(value, str):
        raise ValidationError("tags must be a string.")
    tags = [t.strip() for t in value.split(",") if t.strip()]
    if not tags:
        raise ValidationError("tags must not be empty.")
    if len(tags) > MAX_TAG_COUNT:
        raise ValidationError("Too many tags.")
    for tag in tags:
        if not _TAG_PATTERN.match(tag):
            raise ValidationError("tags contain unsupported characters.")
    return tags


def validate_date(value):
    """Validate an exact calendar date in canonical YYYY-MM-DD form."""
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        raise ValidationError("date must use YYYY-MM-DD format.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValidationError("date must be a valid calendar date.") from error
    if parsed.isoformat() != value:
        raise ValidationError("date must use YYYY-MM-DD format.")
    return value


def validate_strategy(value, allowed=None):
    allowed = allowed or _STRATEGIES
    if not isinstance(value, str) or value not in allowed:
        raise ValidationError("strategy is not supported.", "INVALID_ARGUMENTS")
    return value


def validate_upload_filename(value, max_bytes=MAX_UPLOAD_BYTES, allowed_extensions=None):
    allowed = allowed_extensions if allowed_extensions is not None else ALLOWED_EXTENSIONS
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("filename is required.")
    if _PATH_LIKE_PATTERN.search(value):
        raise ValidationError("filename must not contain paths.")
    dot = value.rfind(".")
    if dot == -1:
        raise ValidationError("filename must have a supported extension.")
    ext = value[dot:].lower()
    if ext not in {e.lower() for e in allowed}:
        raise ValidationError("filename extension is not allowed.")
    return value.strip()


def validate_upload_bytes(data, max_bytes=MAX_UPLOAD_BYTES):
    if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
        raise ValidationError("Upload must not be empty.", "UPLOAD_REJECTED")
    if len(data) > max_bytes:
        raise ValidationError("Upload exceeds the size cap.", "PAYLOAD_TOO_LARGE")
    return data


def validate_json_object(value):
    if not isinstance(value, dict):
        raise ValidationError("JSON body must be an object.")
    return value

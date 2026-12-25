"""Per-user, per-profile collection storage outside the photo database.

Collections live in a dedicated persistent volume, partitioned by container-local
UID and profile ID: ``<collections-root>/<uid>/<profile-id>.json``. They contain
collection identifiers, names, and stable image IDs only — never photo bytes,
arbitrary host paths, or database configuration.
"""

import json
import os
import stat
import uuid
from pathlib import Path

from lib.cli_output import CliToolError

from .profile_registry import (
    ProfileAccessDeniedError,
    ProfileNotFoundError,
    ProfileRegistry,
    RegistryNotFoundError,
    RegistryStorageError,
    RegistryValidationError,
)


DEFAULT_COLLECTIONS_ROOT = Path("/var/lib/photo-tools/collections")
SCHEMA_VERSION = 1
_COLLECTION_FIELDS = {"id", "name", "image_ids"}
_TOP_LEVEL_FIELDS = {"schema_version", "uid", "profile_id", "collections"}
_MAX_NAME_LENGTH = 200
_MAX_ID_LENGTH = 128


class _DuplicateJSONKeyError(ValueError):
    pass


def _unique_json_object(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise _DuplicateJSONKeyError(f"Duplicate JSON key: {key}")
        seen[key] = value
    return seen


def _load_unique_json(path):
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique_json_object,
    )


def _validate_uid(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CliToolError("COLLECTIONS_FILE_INVALID", "uid must be a non-negative integer.", 4)
    return value


def _validate_collection_entry(entry, index):
    if not isinstance(entry, dict) or set(entry) != _COLLECTION_FIELDS:
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}] has missing or unsupported fields.",
            4,
        )
    collection_id = entry["id"]
    if not isinstance(collection_id, str) or not collection_id.strip():
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}].id must be a non-empty string.",
            4,
        )
    if len(collection_id) > _MAX_ID_LENGTH:
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}].id is too long.",
            4,
        )
    name = entry["name"]
    if not isinstance(name, str) or not name.strip():
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}].name must be a non-empty string.",
            4,
        )
    if len(name) > _MAX_NAME_LENGTH:
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}].name is too long.",
            4,
        )
    image_ids = entry["image_ids"]
    if not isinstance(image_ids, list):
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collections[{index}].image_ids must be a list.",
            4,
        )
    previous = 0
    for value in image_ids:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                f"Collections[{index}].image_ids must contain positive integers.",
                4,
            )
        if value <= previous:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                f"Collections[{index}].image_ids must be strictly ascending.",
                4,
            )
        previous = value
    return {
        "id": collection_id,
        "name": name.strip(),
        "image_ids": list(image_ids),
    }


def _require_restrictive_permissions(file_stat, dir_stat, label):
    mode = stat.S_IMODE(file_stat.st_mode)
    if mode & 0o077:
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            f"Collection file permissions must be restrictive ({label} is {mode:o}).",
            4,
        )
    dir_mode = stat.S_IMODE(dir_stat.st_mode)
    if dir_mode & 0o077:
        raise CliToolError(
            "COLLECTIONS_FILE_INVALID",
            "Collection directory permissions must be restrictive.",
            4,
        )


class CollectionsStore:
    "Resolve and validate the collection file for one UID and profile."""

    def __init__(self, collections_root, profile_root, profile_id, uid):
        self.collections_root = Path(collections_root)
        self.uid = _validate_uid(uid)
        try:
            parsed_id = uuid.UUID(str(profile_id))
        except (ValueError, AttributeError, TypeError) as error:
            raise CliToolError(
                "INVALID_ARGUMENTS",
                "The profile ID must be a canonical lowercase UUIDv4 string.",
                2,
            ) from error
        if parsed_id.version != 4 or str(parsed_id) != profile_id:
            raise CliToolError(
                "INVALID_ARGUMENTS",
                "The profile ID must be a canonical lowercase UUIDv4 string.",
                2,
            )
        if not self.collections_root.is_absolute():
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collections root must be an absolute path.",
                4,
            )
        try:
            registry = ProfileRegistry(profile_root)
        except (ValueError, RegistryStorageError) as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "Collection storage is unavailable.",
                4,
            ) from error
        try:
            record = registry.get_accessible(profile_id, self.uid)
        except ProfileAccessDeniedError as error:
            raise CliToolError(
                "COLLECTIONS_UNAUTHORIZED",
                "The user is not allowed to use this profile.",
                2,
            ) from error
        except ProfileNotFoundError as error:
            raise CliToolError(
                "COLLECTIONS_UNAUTHORIZED",
                "The requested profile is not registered.",
                2,
            ) from error
        except (RegistryNotFoundError, RegistryValidationError, RegistryStorageError) as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "Collection storage is unavailable.",
                4,
            ) from error
        self.profile_id = record.profile_id
        self.file_path = self.collections_root / str(self.uid) / f"{self.profile_id}.json"

    def list_collections(self):
        "Return validated collections: identifiers, names, and image-count summaries."""
        file_path = self.file_path
        try:
            file_stat = file_path.lstat()
        except FileNotFoundError:
            return {"collection_count": 0, "collections": []}
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection file could not be inspected.",
                4,
            ) from error

        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "The collection file must be a regular file.",
                4,
            )

        root_resolved = self.collections_root.resolve()
        try:
            resolved_file = file_path.resolve()
            resolved_parent = file_path.parent.resolve()
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection file could not be resolved.",
                4,
            ) from error
        if (
            not resolved_file.is_relative_to(root_resolved)
            or not resolved_parent.is_relative_to(root_resolved)
        ):
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "The collection file resolves outside the configured root.",
                4,
            )

        try:
            dir_stat = file_path.parent.stat()
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection directory could not be inspected.",
                4,
            ) from error
        _require_restrictive_permissions(file_stat, dir_stat, "file")

        try:
            data = _load_unique_json(file_path)
        except (json.JSONDecodeError, _DuplicateJSONKeyError) as error:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "The collection file is not valid JSON.",
                4,
            ) from error
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection file could not be read.",
                4,
            ) from error

        if not isinstance(data, dict) or set(data) != _TOP_LEVEL_FIELDS:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "Collection file has missing or unsupported fields.",
                4,
            )
        if isinstance(data["schema_version"], bool) or data["schema_version"] != SCHEMA_VERSION:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "Collection file schema_version is unsupported.",
                4,
            )
        if _validate_uid(data["uid"]) != self.uid:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "Collection file uid does not match the resolved container-local UID.",
                4,
            )
        if not isinstance(data["profile_id"], str) or data["profile_id"] != self.profile_id:
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "Collection file profile_id does not match the resolved profile.",
                4,
            )
        if not isinstance(data["collections"], list):
            raise CliToolError(
                "COLLECTIONS_FILE_INVALID",
                "collections must be a list.",
                4,
            )

        collections = []
        seen_ids = set()
        for index, entry in enumerate(data["collections"]):
            validated = _validate_collection_entry(entry, index)
            if validated["id"] in seen_ids:
                raise CliToolError(
                    "COLLECTIONS_FILE_INVALID",
                    "Collection identifiers must be unique.",
                    4,
                )
            seen_ids.add(validated["id"])
            collections.append({
                "id": validated["id"],
                "name": validated["name"],
                "image_count": len(validated["image_ids"]),
            })

        return {
            "collection_count": len(collections),
            "collections": collections,
        }

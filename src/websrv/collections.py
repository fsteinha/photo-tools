"""Per-user, per-profile collection storage outside the photo database.

Collections live in a dedicated persistent volume, partitioned by container-local
UID and profile ID: ``<collections-root>/<uid>/<profile-id>.json``. They contain
collection identifiers, names, and stable image IDs only — never photo bytes,
arbitrary host paths, or database configuration.
"""

import contextlib
import fcntl
import json
import os
import stat
import tempfile
import uuid
from pathlib import Path

from lib.cli_output import CliToolError
from lib.config import Config
from lib.cpigdb import CPigDb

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


def _validate_name(name, label="name"):
    if not isinstance(name, str) or not name.strip():
        raise CliToolError(
            "INVALID_ARGUMENTS",
            f"The {label} must be a non-empty string.",
            2,
        )
    if len(name) > _MAX_NAME_LENGTH:
        raise CliToolError(
            "INVALID_ARGUMENTS",
            f"The {label} is too long.",
            2,
        )
    return name.strip()


def _validate_image_ids(values, label="image_id"):
    if not isinstance(values, list) or not values:
        raise CliToolError(
            "INVALID_ARGUMENTS",
            f"At least one --{label} value is required.",
            2,
        )
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CliToolError(
                "INVALID_ARGUMENTS",
                f"{label} values must be positive integers.",
                2,
            )
    return list(values)


def _summary(collection):
    return {
        "id": collection["id"],
        "name": collection["name"],
        "image_count": len(collection["image_ids"]),
    }


def _load_database(config_path):
    """Load the server-managed Config and open the database read-only-ish."""
    try:
        config = Config.load_existing(config_path)
    except FileNotFoundError as error:
        raise CliToolError(
            "CONFIG_NOT_FOUND",
            "The configuration file was not found.",
            2,
        ) from error
    except ValueError as error:
        raise CliToolError(
            "CONFIG_INVALID",
            "Configuration is invalid.",
            2,
        ) from error
    try:
        db = CPigDb(config.get_db_path(), config.get_images_path())
    except Exception as error:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        ) from error
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )
    return db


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


    @contextlib.contextmanager
    def _write_lock(self):
        "Acquire the exclusive writer lock for this UID/profile."
        file_path = self.file_path
        lock_path = file_path.parent / f"{self.profile_id}.json.lock"
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(file_path.parent, 0o700)
            descriptor = os.open(
                str(lock_path),
                os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            os.chmod(lock_path, 0o600)
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection lock could not be acquired.",
                4,
            ) from error
        acquired = False
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except OSError as error:
                raise CliToolError(
                    "COLLECTIONS_UNAVAILABLE",
                    "The collection lock could not be acquired.",
                    4,
                ) from error
            acquired = True
            yield
        finally:
            try:
                if acquired:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _atomic_write_document(self, document):
        file_path = self.file_path
        temporary_path = None
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(file_path.parent),
                prefix=f".{self.profile_id}.json.tmp.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                os.fchmod(temporary_file.fileno(), 0o600)
                temporary_file.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(str(temporary_path), str(file_path))
            temporary_path = None
            os.chmod(file_path, 0o600)
            os.chmod(file_path.parent, 0o700)
        except OSError as error:
            raise CliToolError(
                "COLLECTIONS_UNAVAILABLE",
                "The collection file could not be written.",
                4,
            ) from error
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except OSError:
                    pass
        return self._read_validated_document()

    def _read_validated_document(self):
        file_path = self.file_path
        try:
            file_stat = file_path.lstat()
        except FileNotFoundError:
            return {
                "schema_version": SCHEMA_VERSION,
                "uid": self.uid,
                "profile_id": self.profile_id,
                "collections": [],
            }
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
            collections.append(validated)

        return {
            "schema_version": SCHEMA_VERSION,
            "uid": self.uid,
            "profile_id": self.profile_id,
            "collections": collections,
        }

    def _write_document(self, document):
        return self._atomic_write_document(document)

    def _require_collection(self, document, collection_id):
        if not isinstance(collection_id, str) or not collection_id.strip():
            raise CliToolError(
                "INVALID_ARGUMENTS",
                "The collection ID must be a non-empty string.",
                2,
            )
        for index, collection in enumerate(document["collections"]):
            if collection["id"] == collection_id:
                return index, collection
        raise CliToolError(
            "COLLECTIONS_NOT_FOUND",
            f"Collection '{collection_id}' does not exist.",
            4,
        )

    def list_collections(self):
        "Return validated collections as summary dicts."""
        document = self._read_validated_document()
        collections = [_summary(collection) for collection in document["collections"]]
        return {
            "collection_count": len(collections),
            "collections": collections,
        }

    def create_collection(self, name):
        "Create a new collection with a server-generated UUIDv4 identifier."""
        with self._write_lock():
            clean_name = _validate_name(name)
            document = self._read_validated_document()
            existing_ids = {collection["id"] for collection in document["collections"]}
            new_id = str(uuid.uuid4())
            while new_id in existing_ids:
                new_id = str(uuid.uuid4())
            document["collections"].append({
                "id": new_id,
                "name": clean_name,
                "image_ids": [],
            })
            document = self._write_document(document)
            _, collection = self._require_collection(document, new_id)
            return {"collection": _summary(collection)}


    def rename_collection(self, collection_id, name):
        with self._write_lock():
            clean_name = _validate_name(name)
            document = self._read_validated_document()
            index, _ = self._require_collection(document, collection_id)
            document["collections"][index]["name"] = clean_name
            document = self._write_document(document)
            _, collection = self._require_collection(document, collection_id)
            return {"collection": _summary(collection)}


    def delete_collection(self, collection_id):
        with self._write_lock():
            document = self._read_validated_document()
            index, collection = self._require_collection(document, collection_id)
            summary = _summary(collection)
            del document["collections"][index]
            document = self._write_document(document)
            return {"collection": summary}


    def add_members(self, collection_id, image_ids):
        with self._write_lock():
            ids = _validate_image_ids(image_ids)
            document = self._read_validated_document()
            index, collection = self._require_collection(document, collection_id)
            merged = sorted(set(collection["image_ids"]) | set(ids))
            document["collections"][index]["image_ids"] = merged
            document = self._write_document(document)
            _, updated = self._require_collection(document, collection_id)
            return {"collection": _summary(updated)}


    def remove_members(self, collection_id, image_ids):
        with self._write_lock():
            ids = _validate_image_ids(image_ids)
            document = self._read_validated_document()
            index, collection = self._require_collection(document, collection_id)
            drop = set(ids)
            document["collections"][index]["image_ids"] = [
                value for value in collection["image_ids"] if value not in drop
            ]
            document = self._write_document(document)
            _, updated = self._require_collection(document, collection_id)
            return {"collection": _summary(updated)}

    def find_stale_members(self, config_path, collection_id):
        """Return the image IDs that are missing from the live database."""
        document = self._read_validated_document()
        _, collection = self._require_collection(document, collection_id)
        db = _load_database(config_path)
        ids = collection["image_ids"]
        existing = db.existing_image_ids(ids)
        if existing is None:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The database could not be queried.",
                4,
            )
        stale = [image_id for image_id in ids if image_id not in set(existing)]
        return {
            "collection": _summary(collection),
            "stale_image_ids": stale,
            "missing_count": len(stale),
        }

    def remove_stale_members(self, config_path, collection_id):
        """Remove confirmed-stale image IDs from the collection, atomically."""
        with self._write_lock():
            document = self._read_validated_document()
            index, collection = self._require_collection(document, collection_id)
            db = _load_database(config_path)
            ids = collection["image_ids"]
            existing = db.existing_image_ids(ids)
            if existing is None:
                raise CliToolError(
                    "DATABASE_OPERATION_FAILED",
                    "The database could not be queried.",
                    4,
                )
            stale = [image_id for image_id in ids if image_id not in set(existing)]
            if not stale:
                return {
                    "collection": _summary(collection),
                    "removed_image_ids": [],
                }
            remaining = [image_id for image_id in ids if image_id not in set(stale)]
            document["collections"][index]["image_ids"] = remaining
            document = self._write_document(document)
            _, updated = self._require_collection(document, collection_id)
            return {
                "collection": _summary(updated),
                "removed_image_ids": stale,
            }

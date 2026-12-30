import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import os
import stat
from typing import List, Optional, Tuple
import inspect

from .image import CImage
from .notification import Notification
from . import version as schema_version


class DatabaseSchemaError(sqlite3.DatabaseError):
    """The database does not contain the current image metadata schema."""


@dataclass(frozen=True)
class ImageQueryFilter:
    """A trusted strategy-owned SQL predicate and its bound values."""

    predicate: str
    parameters: Tuple = ()

    def __post_init__(self):
        if not isinstance(self.predicate, str) or not self.predicate.strip():
            raise ValueError("An image query predicate is required.")
        if not isinstance(self.parameters, tuple):
            raise ValueError("Image query parameters must be a tuple.")


@contextmanager
def _read_only_image_database(database_path):
    """Open a supported image database in one read-only snapshot."""
    database_path = Path(database_path)
    if not database_path.is_absolute():
        raise ValueError("The database path must be absolute.")
    try:
        database_stat = database_path.stat()
    except FileNotFoundError as error:
        raise FileNotFoundError(
            "The configured database does not exist."
        ) from error
    if not stat.S_ISREG(database_stat.st_mode):
        raise sqlite3.DatabaseError("The configured database is not a regular file.")

    connection = sqlite3.connect(
        f"{database_path.as_uri()}?mode=ro",
        uri=True,
    )
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        column_info = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(images)").fetchall()
        }
        required_columns = {
            "path",
            "creation_date",
            "tags",
        }
        id_column = column_info.get("id")
        if (
            schema_version.get_db_version(connection) != schema_version.CURRENT_VERSION
            or not required_columns.issubset(column_info)
            or id_column is None
            or not isinstance(id_column[2], str)
            or id_column[2].upper() != "INTEGER"
            or id_column[5] != 1
        ):
            raise DatabaseSchemaError("The image metadata schema is unsupported.")
        yield connection
    finally:
        connection.close()


def _parse_canonical_date(value):
    if (
        not isinstance(value, str)
        or len(value) != 10
        or value[4] != "-"
        or value[7] != "-"
        or not all("0" <= character <= "9" for character in value[:4])
        or not all("0" <= character <= "9" for character in value[5:7])
        or not all("0" <= character <= "9" for character in value[8:10])
    ):
        return None
    try:
        parsed = date(int(value[:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def list_image_metadata_page(
    database_path,
    page,
    page_size,
    max_page_size,
    query_filter=None,
    tags=None,
):
    """Return one deterministic metadata page using a read-only snapshot."""
    for name, value in (
        ("page", page),
        ("page_size", page_size),
        ("max_page_size", max_page_size),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer.")
    if page_size > max_page_size:
        raise ValueError("page_size must not exceed max_page_size.")
    if query_filter is not None and not isinstance(
        query_filter,
        ImageQueryFilter,
    ):
        raise ValueError("query_filter must be an ImageQueryFilter.")
    if tags is None:
        normalized_tags = ()
    elif isinstance(tags, (list, tuple)):
        if any(not isinstance(tag, str) for tag in tags):
            raise ValueError("tags must contain only strings.")
        normalized_tags = tuple(tag.strip() for tag in tags if tag.strip())
    else:
        raise ValueError("tags must be a list or tuple of strings.")

    with _read_only_image_database(database_path) as connection:
        if query_filter is not None:
            connection.create_function(
                "photo_is_canonical_date",
                1,
                lambda value: int(_parse_canonical_date(value) is not None),
                deterministic=True,
            )
        if normalized_tags:
            connection.create_function(
                "photo_has_exact_tag",
                2,
                _has_exact_tag,
                deterministic=True,
            )
        conditions = []
        query_parameters = []
        if query_filter is not None:
            conditions.append(f"({query_filter.predicate})")
            query_parameters.extend(query_filter.parameters)
        for tag in normalized_tags:
            conditions.append("photo_has_exact_tag(tags, ?) = 1")
            query_parameters.append(tag)
        where_clause = (
            f" WHERE {' AND '.join(conditions)}"
            if conditions
            else ""
        )

        total_items = connection.execute(
            f"SELECT COUNT(*) FROM images{where_clause}",
            query_parameters,
        ).fetchone()[0]
        total_pages = (total_items + page_size - 1) // page_size
        if page <= total_pages:
            offset = (page - 1) * page_size
            try:
                rows = connection.execute(
                    "SELECT id, path, creation_date, tags "
                    f"FROM images{where_clause} "
                    "ORDER BY id ASC LIMIT ? OFFSET ?",
                    (
                        *query_parameters,
                        min(page_size, total_items),
                        offset,
                    ),
                ).fetchall()
            except OverflowError as error:
                raise ValueError(
                    "Pagination values exceed the database integer range."
                ) from error
        else:
            rows = ()

        items = []
        for image_id, stored_path, creation_date, tags in rows:
            if creation_date is not None and not isinstance(creation_date, str):
                creation_date = None
            if (
                type(image_id) is not int
                or not isinstance(stored_path, str)
                or not stored_path
                or (tags is not None and not isinstance(tags, str))
            ):
                raise DatabaseSchemaError(
                    "The image metadata contains invalid values."
                )
            filename = Path(stored_path).name
            if not filename:
                raise DatabaseSchemaError(
                    "The image metadata contains an invalid stored filename."
                )
            items.append({
                "id": image_id,
                "filename": filename,
                "creation_date": creation_date,
                "tags": [
                    tag.strip()
                    for tag in (tags or "").split(",")
                    if tag.strip()
                ],
            })

        return {
            "items": items,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_items": total_items,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
            },
        }


def _has_exact_tag(stored_tags, requested_tag):
    if not isinstance(stored_tags, str):
        return 0
    return int(
        requested_tag
        in {tag.strip() for tag in stored_tags.split(",") if tag.strip()}
    )


def search_image_ids(database_path, date=None, date_from=None, date_to=None, tags=None):
    """Return matching stable database IDs without resolving photo paths."""
    if date is not None:
        date_from = date
        date_to = date
    if tags is None:
        normalized_tags = ()
    elif isinstance(tags, (list, tuple)):
        if any(not isinstance(tag, str) for tag in tags):
            raise ValueError("tags must contain only strings.")
        normalized_tags = tuple(tag.strip() for tag in tags if tag.strip())
    else:
        raise ValueError("tags must be a list or tuple of strings.")

    conditions = []
    parameters = []
    if date_from is not None or date_to is not None:
        conditions.append("typeof(creation_date) = 'text'")
    if date_from is not None:
        conditions.append("creation_date >= ?")
        parameters.append(date_from)
    if date_to is not None:
        conditions.append("creation_date <= ?")
        parameters.append(date_to)
    for tag in normalized_tags:
        conditions.append("photo_has_exact_tag(tags, ?) = 1")
        parameters.append(tag)
    where_clause = (
        f" WHERE {' AND '.join(conditions)}"
        if conditions
        else ""
    )

    with _read_only_image_database(database_path) as connection:
        if normalized_tags:
            connection.create_function(
                "photo_has_exact_tag",
                2,
                _has_exact_tag,
                deterministic=True,
            )
        rows = connection.execute(
            f"SELECT id FROM images{where_clause} ORDER BY id ASC",
            parameters,
        ).fetchall()

    ids = [row[0] for row in rows]
    if any(type(image_id) is not int for image_id in ids):
        raise DatabaseSchemaError("The image database contains invalid IDs.")
    return {"ids": ids, "count": len(ids)}


def build_date_tree(database_path):
    """Build chronological date nodes and an optional undated node."""
    with _read_only_image_database(database_path) as connection:
        grouped_dates = connection.execute(
            "SELECT creation_date, COUNT(*) FROM images GROUP BY creation_date"
        ).fetchall()

    year_groups = {}
    undated_count = 0
    for creation_date, image_count in grouped_dates:
        parsed_date = _parse_canonical_date(creation_date)
        if parsed_date is None:
            undated_count += image_count
            continue
        year_groups.setdefault(parsed_date.year, {}).setdefault(
            parsed_date.month,
            {},
        )[parsed_date.day] = image_count

    nodes = []
    for year in sorted(year_groups):
        month_nodes = []
        year_count = 0
        for month in sorted(year_groups[year]):
            day_nodes = []
            month_count = 0
            for day in sorted(year_groups[year][month]):
                image_count = year_groups[year][month][day]
                node_date = date(year, month, day).isoformat()
                month_count += image_count
                day_nodes.append({
                    "selector": f"date:day:{node_date}",
                    "level": "day",
                    "label": node_date,
                    "image_count": image_count,
                    "children": [],
                })
            year_count += month_count
            month_label = f"{year:04d}-{month:02d}"
            month_nodes.append({
                "selector": f"date:month:{month_label}",
                "level": "month",
                "label": month_label,
                "image_count": month_count,
                "children": day_nodes,
            })
        nodes.append({
            "selector": f"date:year:{year:04d}",
            "level": "year",
            "label": f"{year:04d}",
            "image_count": year_count,
            "children": month_nodes,
        })

    if undated_count:
        nodes.append({
            "selector": "date:undated",
            "level": "undated",
            "label": "Undated",
            "image_count": undated_count,
            "children": [],
        })
    return {"nodes": nodes}


class CPigDb:
    # class constants
    KEY_MD5 = "md5_hash"
    KEY_IMAGE = "image_hash"
    KEY_PATH = "path"
    KEY_CREATION_DATE = "creation_date"
    KEY_TAGS = "tags"
    
    VALUE_NONE = "None"

    ERROR_STAT_NONE = "ERROR_NONE"
    
    ERROR_DB_NOT_FOUND = "ERROR_DB_NOT_FOUND"
    ERROR_DB_INVALID = "ERROR_DB_INVALID"
    ERROR_IMAGE_PATH = "ERROR_IMAGE_PATH"
    ERROR_DATABASE_INTEGRITY = "ERROR_DATABASE_INTEGRITY"
    ERROR_UNREGISTERED_FILES = "ERROR_UNREGISTERED_FILES"
    ERROR_FILES_LOST = "ERROR_FILES_LOST"
    ERROR_DOUBLE_FILES = "ERROR_DOUBLE_FILES"
    ERROR_HASH_COMPUTE_MD5 = "ERROR_HASH_COMPUTE_MD5"
    ERROR_HASH_COMPUTE_IMAGE = "ERROR_HASH_COMPUTE_IMAGE"
    
    IMAGE_EXTERNSIONS_DEFAULT = [".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tiff"]

    # columns the current schema requires in the images table
    REQUIRED_COLUMNS = ["creation_date", "tags"]
    

    @contextmanager
    def _connect(self):
        """Open a connection and guarantee it is closed afterwards."""
        conn = sqlite3.connect(self.file_name)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def __init__(self, file_name: str, images_path: Optional[str] = None):
        """init the database object and check if the database is valid"""
        self.file_name = file_name
        self.unregistered_files = []
        self.lost_files = []
        self.__init_error__()
        self.notify = Notification()
        self.image_extensions = self.IMAGE_EXTERNSIONS_DEFAULT
        
        if (self.is_valid_db()):
            self.db_path = os.path.abspath(file_name)
            self.legacy_images_path = os.path.dirname(self.db_path)
            if images_path is None:
                self.images_path = self.legacy_images_path
            else:
                configured_images_path = os.fspath(images_path)
                if (
                    not isinstance(configured_images_path, str)
                    or not configured_images_path.strip()
                ):
                    raise ValueError("images_path must be a non-empty path.")
                self.images_path = os.path.abspath(configured_images_path)
        elif self.get_error() == self.ERROR_DB_NOT_FOUND:
            raise FileNotFoundError(f"Database file {file_name} is invalid or missing.")
        elif self.get_error() == self.ERROR_DB_INVALID:
            raise sqlite3.DatabaseError(f"Database file {file_name} is invalid.")
        else:
            raise Exception(f"Unknown error with database file {file_name}.")

    def _photo_roots(self) -> List[Path]:
        roots = [Path(self.images_path)]
        legacy_root = Path(self.legacy_images_path)
        if legacy_root not in roots:
            roots.append(legacy_root)
        return roots

    @staticmethod
    def _normalized_stored_path(path: str) -> Optional[str]:
        try:
            relative_path = Path(path)
        except TypeError:
            return None
        if (
            not relative_path.parts
            or relative_path.is_absolute()
            or ".." in relative_path.parts
        ):
            return None
        return relative_path.as_posix()

    def _stored_path_candidates(self, path: str) -> List[Path]:
        relative_path = self._normalized_stored_path(path)
        if relative_path is None:
            return []
        return [root / relative_path for root in self._photo_roots()]

    def _resolve_stored_path(self, path: str) -> Optional[Path]:
        candidates = self._stored_path_candidates(path)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return candidates[0] if candidates else None

    @staticmethod
    def _relative_to_root(path: Path, root: Path) -> Optional[str]:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return None

    def _iter_managed_photo_files(self, root: Path):
        if not root.is_dir():
            return

        for entry in root.iterdir():
            if entry.is_file() and entry.suffix.lower() in self.image_extensions:
                yield entry
                continue
            if not entry.is_dir() or len(entry.name) != 4 or not entry.name.isdigit():
                continue

            for month_dir in entry.iterdir():
                if not month_dir.is_dir() or not month_dir.name.startswith(f"{entry.name}-"):
                    continue
                for image_path in month_dir.iterdir():
                    if image_path.is_file() and image_path.suffix.lower() in self.image_extensions:
                        yield image_path
              
    def __init_error__(self):
        """Init the error dictionary."""
        self.d_error = {
            self.ERROR_DB_NOT_FOUND: None,
            self.ERROR_IMAGE_PATH: None,
            self.ERROR_DATABASE_INTEGRITY: None,
            self.ERROR_UNREGISTERED_FILES: None,
            self.ERROR_FILES_LOST: None,
            self.ERROR_DOUBLE_FILES: None
        }

    def create_database(self):
        """Create the database file and the images table if not exists"""
        try:
            with self._connect() as conn:
                self._create_table(conn)
                self._create_metadata_table(conn)
                self._set_db_version(conn)
                self.d_error[self.ERROR_DB_NOT_FOUND] = None  # Fehler zurücksetzen
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)

    def _create_metadata_table(self, conn):
        """Create the metadata table if it does not exist."""
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {schema_version.TABLE_METADATA} ("
            "key TEXT PRIMARY KEY,"
            "value TEXT"
            ")"
        )

    def _set_db_version(self, conn, version: str = None):
        """Write the schema version into the metadata table."""
        conn.execute(
            f"INSERT OR REPLACE INTO {schema_version.TABLE_METADATA} (key, value) VALUES (?, ?)",
            (schema_version.KEY_DB_VERSION, version or schema_version.CURRENT_VERSION),
        )

    def get_db_version(self):
        """Return the stored db_version (or None)."""
        try:
            with self._connect() as conn:
                return schema_version.get_db_version(conn)
        except sqlite3.DatabaseError:
            return None

    def _table_columns(self, conn):
        """Return the set of column names currently present in the images table."""
        cursor = conn.execute("PRAGMA table_info(images)")
        return {row[1] for row in cursor.fetchall()}

    def get_schema_status(self) -> dict:
        """Report whether the schema is at the current stand.

        Returns a dict with ``ok`` (bool) and ``issues`` (list of strings).
        """
        issues = []
        try:
            with self._connect() as conn:
                version = schema_version.get_db_version(conn)
                if version is None:
                    issues.append("metadata table missing or empty")
                elif version != schema_version.CURRENT_VERSION:
                    issues.append(f"outdated version: {version} (expected {schema_version.CURRENT_VERSION})")
                missing = [c for c in self.REQUIRED_COLUMNS if c not in self._table_columns(conn)]
                if missing:
                    issues.append(f"missing columns: {missing}")
        except sqlite3.DatabaseError:
            return {"ok": False, "issues": ["database unavailable"]}
        return {"ok": not issues, "issues": issues}

    def repair_schema(self) -> bool:
        """Migrate the database to the current schema stand.

        Creates the metadata table, adds any missing columns and stamps the
        current version.  ``creation_date`` is backfilled from the stored
        path filename when it parses; tags are not reconstructed.
        """
        try:
            with self._connect() as conn:
                self._create_metadata_table(conn)
                existing = self._table_columns(conn)
                for col in self.REQUIRED_COLUMNS:
                    if col not in existing:
                        conn.execute(f"ALTER TABLE images ADD COLUMN {col} TEXT")
                self._set_db_version(conn)
                # backfill creation_date from the filename (YYYY_MM_DD__HH_MM_SS)
                for (path,) in conn.execute(
                    f"SELECT {self.KEY_PATH} FROM images WHERE {self.KEY_CREATION_DATE} IS NULL"
                ).fetchall():
                    stem = os.path.basename(path).rsplit(".", 1)[0]
                    try:
                        date_part = stem.split("__")[0]
                        parts = date_part.split("_")
                        if len(parts) == 3 and all(p.isdigit() for p in parts):
                            date_str = f"{parts[0]}-{parts[1]}-{parts[2]}"
                            conn.execute(
                                f"UPDATE images SET {self.KEY_CREATION_DATE}=? WHERE {self.KEY_PATH}=?",
                                (date_str, path),
                            )
                    except Exception:
                        pass
                return True
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False
            
    def __set_error__(self, error_key: str):
        """set an error in the error dictionary"""
        if error_key in self.d_error:
            self.d_error[error_key] = True 
            filename, line_number = Notification._caller_filename_lineno()
 
            self.notify.__error__(f"Error set: {error_key}", filename=filename, lineno=line_number)
        else:
            raise ValueError(f"Unknown error key: {error_key}")
    
    def get_error(self) -> str:
        """get the current error status"""
        for key, value in self.d_error.items():
            if value is not None:
                return key
        return self.ERROR_STAT_NONE

    def is_valid_db(self) -> bool:
        """Check is the database valid"""
        db_file_path = Path(self.file_name)
        
        if not db_file_path.exists():
            self.__set_error__(self.ERROR_DB_NOT_FOUND)
            return False
        
        if db_file_path.stat().st_size < 100:
            self.__set_error__(self.ERROR_DB_INVALID)
            return False
        
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='images';"
                )
                return cursor.fetchone() is not None
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False

    def check_unregistered_files(self) -> bool:
        """Check managed photo roots for images absent from the database."""
        self.unregistered_files = []
        try:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT {self.KEY_PATH} FROM images;").fetchall()
                db_paths = {
                    normalized_path
                    for (path,) in rows
                    if (normalized_path := self._normalized_stored_path(path)) is not None
                }
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            self.notify.__error__(
                "Database integrity error while checking for unregistered files: "
                f"{self.get_error()}"
            )
            return False

        photo_files = {}
        photo_roots = self._photo_roots()
        for root in photo_roots:
            for image_path in self._iter_managed_photo_files(root):
                photo_files[str(image_path.absolute())] = image_path

        for image_path in photo_files.values():
            relative_paths = [
                relative_path
                for root in photo_roots
                if (relative_path := self._relative_to_root(image_path, root)) is not None
            ]
            if not any(path in db_paths for path in relative_paths):
                self.unregistered_files.append(str(image_path.absolute()))

        if self.unregistered_files:
            self.__set_error__(self.ERROR_UNREGISTERED_FILES)
            self.notify.__error__(f"Unregistered files found: {self.unregistered_files}")
            return False
        return True

    def check_lost_files(self) -> bool:
        """Checks whether the database contains paths to files that no longer exist."""
        try:
            with self._connect() as conn:
                cursor = conn.execute(f"SELECT {self.KEY_PATH} FROM images;")
                db_paths = {row[0] for row in cursor.fetchall()}
                self.lost_files = []
                
                for path in db_paths:
                    candidates = self._stored_path_candidates(path)
                    if not any(candidate.is_file() for candidate in candidates):
                        self.lost_files.append(path)
                if self.lost_files:
                    self.__set_error__(self.ERROR_FILES_LOST)
                    return False
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False
        return True

    def consistency_check(self) -> bool:
        if self.get_error() != self.ERROR_STAT_NONE:
            self.notify.__error__(f"Consistency check failed: {self.get_error()}")
            return False
        if not self.check_unregistered_files():
            self.notify.__error__(f"Consistency check failed: {self.get_error()}")
            return False
        if not self.check_lost_files():
            self.notify.__error__(f"Consistency check failed: {self.get_error()}")
            return False
            
        return True
    def get_stats(self) -> dict:
        """Returns statistics about the database."""
        stats = {
            "total_images": 0,
            "images_with_md5": 0,
            "images_with_image_hash": 0,
            "images_with_both_hashes": 0,
            "unregistered_files": len(self.unregistered_files),
            "double_files": len(self.find_doubles_by_md5())
        }
        try:
            with self._connect() as conn:
                cursor = conn.execute(f"SELECT {self.KEY_MD5}, {self.KEY_IMAGE} FROM images;")
                rows = cursor.fetchall()
                stats["total_images"] = len(rows)
                for md5, img_hash in rows:
                    if md5 and md5 != self.VALUE_NONE:
                        stats["images_with_md5"] += 1
                    if img_hash and img_hash != self.VALUE_NONE:
                        stats["images_with_image_hash"] += 1
                    if md5 and img_hash and md5 != self.VALUE_NONE and img_hash != self.VALUE_NONE:
                        stats["images_with_both_hashes"] += 1
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
        return stats

    def find_photo_by_md5(self, md5_hash: str) -> List[Tuple[str, str]]:
        """Finds photos based on the MD5 hash."""
        results = []
        try:
            with self._connect() as conn:
                cursor = conn.execute(f'''
                    SELECT {self.KEY_PATH}, {self.KEY_IMAGE}
                    FROM images
                    WHERE {self.KEY_MD5}=?
                ''', (md5_hash,))
                results = cursor.fetchall()
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
        return results
    
    def is_image_in_db_by_md5(self, md5_hash: str) -> bool:
        """Checks whether an image with the given MD5 hash exists in the database."""
        try:
            with self._connect() as conn:
                cursor = conn.execute(f'''
                    SELECT 1 FROM images WHERE {self.KEY_MD5}=? LIMIT 1;
                ''', (md5_hash,))
                return cursor.fetchone() is not None
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False
        
    def find_doubles_by_md5(self) -> list:
        """Finds duplicate entries based on the MD5 hash."""
        doubles = []
        try:
            with self._connect() as conn:
                cursor = conn.execute(f'''
                    SELECT {self.KEY_MD5}, COUNT(*) as count
                    FROM images
                    WHERE {self.KEY_MD5} IS NOT NULL AND {self.KEY_MD5} != '{self.VALUE_NONE}'
                    GROUP BY {self.KEY_MD5}
                    HAVING count > 1;
                ''')
                rows = cursor.fetchall()
                for md5, count in rows:
                    cursor2 = conn.execute(f'''
                        SELECT {self.KEY_PATH} FROM images WHERE {self.KEY_MD5}=?;
                    ''', (md5,))
                    paths = [row[0] for row in cursor2.fetchall()]
                    doubles.append((md5, paths))
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
        return doubles
    
    def get_unregistered_files(self) -> list:
        """Returns a list of unregistered files."""
        return self.unregistered_files

    def delete_file_entry(self, md5_hash: str, path: str) -> bool:
        """Deletes an entry from the database based on the MD5 hash and path."""
        try:
            with self._connect() as conn:
                conn.execute(f'''
                    DELETE FROM images WHERE {self.KEY_MD5}=? AND {self.KEY_PATH}=?
                ''', (md5_hash, path))
            file_path = self._resolve_stored_path(path)
            try:
                if file_path is not None and file_path.is_file():
                    os.remove(file_path)
            except OSError:
                self.__set_error__(self.ERROR_IMAGE_PATH)
                return False
            return True
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False

    def _create_table(self, conn):
        sql = "CREATE TABLE IF NOT EXISTS images (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        sql += f"{self.KEY_MD5} TEXT,"
        sql += f"{self.KEY_IMAGE} TEXT,"
        sql += f"{self.KEY_PATH} TEXT UNIQUE,"
        sql += f"{self.KEY_CREATION_DATE} TEXT,"
        sql += f"{self.KEY_TAGS} TEXT"
        sql += ")"
        conn.execute(sql)
            
    def _creation_date_from(self, creation_time) -> str:
        """Derive a YYYY-MM-DD date string from an EXIF creation time."""
        date_time = str(creation_time)
        if len(date_time) >= 10:
            return f"{date_time[0:4]}-{date_time[5:7]}-{date_time[8:10]}"
        return None

    def insert_image(self, image_path: str, b_check_exists: bool = True, dryrun: bool = False, tags=None) -> bool:
        
        extension = os.path.splitext(image_path)[1].lower()
        if extension not in self.image_extensions:
            self.notify.__error__(f"Unsupported file extension: {extension} for file {image_path}")
            self.__set_error__(self.ERROR_IMAGE_PATH)
            return False
        
        try:
            image = CImage(image_path)
        except Exception:
            self.notify.__error__(f"Failed to process image: {image_path}")
            self.__set_error__(self.ERROR_IMAGE_PATH)
            return False
       
        if b_check_exists:
            if self.is_image_in_db_by_md5(image.md5_hash):
                exist_image = self.find_photo_by_md5(image.md5_hash)
                self.notify.__info__(f"Image already exists in database: {image_path} as {exist_image[0][0]}")
                return False
            
        image_path_year = image.creation_time.year
        image_path_month = f"{image_path_year}/{image_path_year}-{image.creation_time.month}"
        image_timestamp = str(image.creation_time).replace(":", "_").replace(" ", "__")
        image_extension = Path(image.file_path).suffix.lstrip(".")
        new_file_name = f"{image_timestamp}.{image_extension}"
        relative_file_path = Path(image_path_month) / new_file_name
        full_file_path = Path(self.images_path) / relative_file_path

        if full_file_path.exists():
            suffix = image.md5_hash[:8]
            new_file_name = (
                f"{relative_file_path.stem}_{suffix}{relative_file_path.suffix}"
            )
            relative_file_path = relative_file_path.with_name(new_file_name)
            full_file_path = Path(self.images_path) / relative_file_path

        if not dryrun:
            full_file_path.parent.mkdir(parents=True, exist_ok=True)
            if not image.copy_to_new_path(str(full_file_path)):
                self.notify.__error__(f"Failed to copy image to {full_file_path}")
                self.__set_error__(self.ERROR_IMAGE_PATH)
                return False
        else:
            self.notify.__info__(f"Dry run: Would copy {image.file_path} to {full_file_path}")
        
        creation_date = self._creation_date_from(image.creation_time)
        tags_str = ",".join(tags) if tags else None

        if not dryrun:
            with self._connect() as conn:
                conn.execute(f'''
                    INSERT OR IGNORE INTO images ({self.KEY_MD5}, {self.KEY_IMAGE}, {self.KEY_PATH}, {self.KEY_CREATION_DATE}, {self.KEY_TAGS})
                    VALUES (?, ?, ?, ?, ?)
                ''', (
                    image.md5_hash,
                    image.image_hash,
                    relative_file_path.as_posix(),
                    creation_date,
                    tags_str,
                ))
        else:
            self.notify.__info__(
                f"Dry run: Would insert into database: MD5={image.md5_hash}, "
                f"ImageHash={image.image_hash}, OldPath={image.file_path}, "
                f"NewPath={relative_file_path.as_posix()}"
            )
        return True

    def update_hashes(self, path: str, md5_hash: str = None, image_hash: str = None):
        """Sets/updates the md5 and/or image hash for a given path."""
        fields = []
        values = []
        if md5_hash is not None:
            fields.append(f"{self.KEY_MD5}=?")
            values.append(md5_hash)
        if image_hash is not None:
            fields.append(f"{self.KEY_IMAGE}=?")
            values.append(image_hash)
        if not fields:
            return  # Nichts zu aktualisieren
        values.append(path)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE images SET {', '.join(fields)} WHERE {self.KEY_PATH}=?",
                values
            )
    
    def list_all(self) -> list:
        """Return the stored relative paths of all registered images."""
        try:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT {self.KEY_PATH} FROM images").fetchall()
                return [row[0] for row in rows]
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return []

    def search(self, date: str = None, date_from: str = None,
               date_to: str = None, tags=None) -> dict:
        """Search images by exact date and/or a date range and/or tags.

        Returns a dict with ``paths`` (list of absolute paths) and ``count``.
        ``date`` is an exact YYYY-MM-DD match; ``date_from``/``date_to`` define
        an inclusive range. ``tags`` is a list of tags that must all be
        present (AND match). Rows with NULL creation_date are excluded when a
        date filter is given.
        """
        if date is not None:
            date_from = date
            date_to = date

        tag_list = [t.strip() for t in tags] if tags else None
        results = []
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT {self.KEY_PATH}, {self.KEY_CREATION_DATE}, {self.KEY_TAGS} FROM images"
                ).fetchall()
                for path, creation_date, tags_str in rows:
                    if date_from or date_to:
                        if not creation_date:
                            continue
                        if date_from and creation_date < date_from:
                            continue
                        if date_to and creation_date > date_to:
                            continue
                    if tag_list:
                        row_tags = [t.strip() for t in (tags_str or "").split(",") if t.strip()]
                        if not all(t in row_tags for t in tag_list):
                            continue
                    resolved_path = self._resolve_stored_path(path)
                    if resolved_path is None:
                        self.__set_error__(self.ERROR_IMAGE_PATH)
                        continue
                    results.append(str(resolved_path))
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
        return {"paths": results, "count": len(results)}

    def set_tags(self, identifier, tags) -> bool:
        """Set the tags for an image identified by a DB id or filename stem.

        ``identifier`` may be an int row id (``--id``) or a string matching the
        filename stem (e.g. ``2023_05_17__10_30_45``) of the stored path.
        ``tags`` is a list of tag strings; they are stored comma-separated.
        Returns True on success.
        """
        tags_str = ",".join(tags) if tags else None
        try:
            with self._connect() as conn:
                if type(identifier) is int:
                    cursor = conn.execute(
                        f"UPDATE images SET {self.KEY_TAGS}=? WHERE id=?",
                        (tags_str, identifier),
                    )
                    return cursor.rowcount == 1

                row = None
                for (stored_path,) in conn.execute(
                    f"SELECT {self.KEY_PATH} FROM images"
                ).fetchall():
                    stem = os.path.basename(stored_path).rsplit(".", 1)[0]
                    if stem == identifier:
                        row = (stored_path,)
                        break
                if row is None:
                    return False
                conn.execute(
                    f"UPDATE images SET {self.KEY_TAGS}=? WHERE {self.KEY_PATH}=?",
                    (tags_str, row[0]),
                )
                return True
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return False

    def existing_image_ids(self, image_ids):
        """Return the sorted subset of image IDs that exist in the images table.

        Returns None on database error so callers can fail closed.
        """
        ids = [value for value in image_ids if type(value) is int]
        if not ids:
            return []
        placeholders = ",".join("?" * len(ids))
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT id FROM images WHERE id IN ({placeholders})", ids
                ).fetchall()
            return sorted(row[0] for row in rows)
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return None

    def get_image_stored_path(self, image_id):
        """Return the stored relative path for one image id, or None if missing.

        Returns None on database error so callers can fail closed.
        """
        if type(image_id) is not int:
            return None
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT {self.KEY_PATH} FROM images WHERE id=?", (image_id,)
                ).fetchone()
            return row[0] if row else None
        except sqlite3.DatabaseError:
            self.__set_error__(self.ERROR_DATABASE_INTEGRITY)
            return None

    def resolve_image_path(self, stored_path):
        """Resolve a stored relative path to an existing absolute path, or None.

        Only regular files directly under a known photo root (configured
        images_path plus the legacy root fallback) are returned; anything else
        resolves to None so callers can fail closed.
        """
        candidates = self._stored_path_candidates(stored_path)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def diagnose(self, b_print=False) -> dict:
        """Performs a consistency check and returns a report."""
        report = {
            "consistency_check": self.consistency_check(),
            "unregistered_files": self.get_unregistered_files(),
            "lost_files": self.lost_files,
            "double_files": self.find_doubles_by_md5(),
            "stats": self.get_stats(),
            "error": self.get_error()
        }
        if b_print:
            print("Database Consistency Report:")
            print(f"  Consistency Check: {'Passed' if report['consistency_check'] else 'Failed'}")
            print(f"  Unregistered Files: {len(report['unregistered_files'])}")
            for file in report['unregistered_files']:
                print(f"    - {file}")
            print(f"  Lost Files: {len(report['lost_files'])}")
            for file in report['lost_files']:
                print(f"    - {file}")
            print(f"  Double Files: {len(report['double_files'])}")
            for md5, paths in report['double_files']:
                print(f"    - MD5: {md5}, Paths: {paths}")
            print("  Stats:")
            for key, value in report['stats'].items():
                print(f"    - {key}: {value}")
            print(f"  Error Status: {report['error']}")
        return report
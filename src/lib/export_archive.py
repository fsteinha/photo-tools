"""Archive building and path safety for the photo-export tool (Phase 5).

Keeps archive construction free of filesystem-root policy: callers pass
pre-resolved absolute paths and their normalized relative names. Validation
rejects traversal, symlink escapes, and unsafe entries before any bytes are
written. Atomic temp-file + fsync + replace so no partial archive is ever
left at a final name.
"""

import os
import shutil
import stat
import zipfile
from pathlib import Path


def _normalize_relative_name(relative_path):
    """Validate and normalize an archive entry relative name.

    Returns a posix-style relative path with no '.' or '..' segments.
    Raises ValueError for absolute paths or traversal segments.
    """
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("Archive entry names must not be empty.")
    name_path = Path(relative_path)
    if name_path.is_absolute():
        raise ValueError("Archive entry names must be relative paths.")
    parts = [part for part in name_path.parts if part not in (".",)]
    if not parts:
        raise ValueError("Archive entry names must not be empty.")
    if any(part == ".." for part in parts):
        raise ValueError("Archive entry names must not contain '..' segments.")
    if any(part in ("",) for part in parts):
        raise ValueError("Archive entry names must not contain empty segments.")
    return Path(*parts).as_posix()


def safe_resolve_image_path(roots, stored_path):
    """Resolve a stored relative path against the known photo roots.

    ``roots`` is an ordered list of absolute photo roots (images_path first,
    legacy root last). Returns a tuple ``(resolved, relative_name, error_code)``.
    On success ``resolved`` is a Path and ``relative_name`` a posix string.
    On failure ``resolved``/``relative_name`` are None and ``error_code`` is one
    of IMAGE_PATH_TRAVERSAL, IMAGE_PATH_SYMLINK, EXPORT_PATH_UNSAFE,
    IMAGE_MISSING.
    """
    if not isinstance(stored_path, str) or not stored_path.strip():
        return None, None, "IMAGE_PATH_TRAVERSAL"
    stored = Path(stored_path)
    if stored.is_absolute() or ".." in stored.parts:
        return None, None, "IMAGE_PATH_TRAVERSAL"

    for root in roots:
        try:
            root_resolved = Path(root).resolve()
        except OSError:
            continue
        candidate = root_resolved / stored
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if not resolved.is_relative_to(root_resolved):
            return None, None, "IMAGE_PATH_SYMLINK"
        try:
            stat_info = resolved.stat()
        except OSError:
            continue
        if not stat.S_ISREG(stat_info.st_mode):
            return None, None, "EXPORT_PATH_UNSAFE"
        try:
            relative_name = resolved.relative_to(root_resolved).as_posix()
        except ValueError:
            return None, None, "IMAGE_PATH_SYMLINK"
        return resolved, relative_name, None

    return None, None, "IMAGE_MISSING"


def build_archive(export_dir, entries, archive_name):
    """Create an atomic zip archive in ``export_dir``.

    ``entries`` is a list of ``(relative_name, absolute_path)`` tuples.
    ``archive_name`` is a bare filename (no directories, no separators).
    Returns the final archive path. Raises ValueError for unsafe arguments.
    """
    if not entries:
        raise ValueError("Archive entries must not be empty.")
    if os.path.basename(archive_name) != archive_name or not archive_name.endswith(".zip"):
        raise ValueError("The archive name must be a bare .zip filename.")
    export_path = Path(export_dir)
    if not export_path.is_absolute():
        raise ValueError("The export directory must be absolute.")

    if not export_path.exists():
        export_path.mkdir(parents=True, exist_ok=True)
        os.chmod(export_path, 0o700)
    elif not export_path.is_dir():
        raise ValueError("The export path must be a directory.")

    normalized_entries = []
    seen_names = set()
    for relative_name, absolute_path in entries:
        name = _normalize_relative_name(relative_name)
        if name in seen_names:
            raise ValueError("Duplicate archive entry names are not allowed.")
        seen_names.add(name)
        path_obj = Path(absolute_path)
        if not path_obj.is_absolute():
            raise ValueError("Archive entry sources must be absolute paths.")
        try:
            stat_info = path_obj.stat()
        except OSError as error:
            raise ValueError("Archive entry source is missing.") from error
        if not stat.S_ISREG(stat_info.st_mode):
            raise ValueError("Archive entry source must be a regular file.")
        normalized_entries.append((name, path_obj))

    final_path = export_path / archive_name
    temp_path = export_path / f".tmp-{os.getpid()}-{os.urandom(8).hex()}.zip"
    try:
        with open(temp_path, "wb") as temp_file:
            with zipfile.ZipFile(temp_file, "w", zipfile.ZIP_DEFLATED) as archive:
                for relative_name, absolute_path in normalized_entries:
                    archive.write(str(absolute_path), relative_name)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, final_path)
        os.chmod(final_path, 0o600)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
    return final_path

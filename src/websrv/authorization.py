"""Authorization checks for the web layer (P6-T05).

Every check re-validates access per request; no decisions are cached across
requests. Checks fail closed on any storage/validation error. Authorization
never trusts client-supplied profile/collection/job identity for the UID: the
UID always comes from the authenticated session, and profile/collection/job
identity is resolved from stored files.
"""

import stat
from pathlib import Path

from flask import redirect, request, url_for

from .auth import SESSION_COOKIE

ADMIN_GROUP = "photo-admin"


class AuthorizationError(Exception):
    """Authorization denied or lookup failed; carries a safe machine code."""

    def __init__(self, code, message, status=403):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def get_session_uid(store):
    """Return the authenticated session UID or None."""
    token = request.cookies.get(SESSION_COOKIE)
    if token is None:
        return None
    record = store.get(token)
    return record.uid if record is not None else None


def require_auth(store, uid_is_active=None):
    """Require an authenticated session; raise AuthorizationError(401) or return uid."""
    token = request.cookies.get(SESSION_COOKIE)
    uid = get_session_uid(store)
    if uid is None:
        raise AuthorizationError("UNAUTHORIZED", "Authentication required.", status=401)
    if uid_is_active is not None:
        try:
            active = uid_is_active(uid)
        except Exception:
            active = False
        if not active:
            if token is not None:
                store.invalidate(token)
            raise AuthorizationError("UNAUTHORIZED", "Authentication required.", status=401)
    return uid


def require_profile_access(registry, uid, profile_id):
    """Require the UID to be in the profile's allowed_uids.

    Registry/validation failures raise AuthorizationError(403) — fail closed.
    """
    try:
        profile = registry.get_accessible(profile_id, uid)
    except Exception:
        # Fail closed on any registry/validation/lookup error.
        raise AuthorizationError("PROFILE_ACCESS_DENIED", "Profile access denied.", status=403)
    return profile


def require_collection_access(collections_root, uid, profile_id, collection_id):
    """Require uid-scoped collection file access for the profile.

    Resolves <collections-root>/<uid>/<profile-id>.json and checks the
    collection exists in it; never reads another UID's files.
    """
    import json
    import re

    if not isinstance(collection_id, str) or not collection_id.strip():
        raise AuthorizationError("COLLECTION_INVALID", "Collection id invalid.", status=403)
    # Defense against path traversal: collection ids are file-level keys, never paths.
    if "/" in collection_id or "\\" in collection_id or ".." in collection_id:
        raise AuthorizationError("COLLECTION_INVALID", "Collection id invalid.", status=403)

    uid_dir = Path(collections_root) / str(uid)
    if not uid_dir.is_dir():
        raise AuthorizationError("COLLECTION_NOT_FOUND", "Collection unavailable.", status=403)

    try:
        doc_path = uid_dir / f"{profile_id}.json"
        file_stat = doc_path.lstat()
        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            raise AuthorizationError("COLLECTION_INVALID", "Collection file invalid.", status=403)
        with open(doc_path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError) as error:
        raise AuthorizationError("COLLECTION_UNAVAILABLE", "Collection unavailable.", status=403) from error

    if not isinstance(document, dict):
        raise AuthorizationError("COLLECTION_INVALID", "Collection document invalid.", status=403)
    if document.get("uid") != uid:
        raise AuthorizationError("COLLECTION_ACCESS_DENIED", "Collection access denied.", status=403)
    if document.get("profile_id") != profile_id:
        raise AuthorizationError("COLLECTION_ACCESS_DENIED", "Collection access denied.", status=403)

    collections = document.get("collections")
    if not isinstance(collections, list):
        raise AuthorizationError("COLLECTION_INVALID", "Collection document invalid.", status=403)
    match = None
    for entry in collections:
        if isinstance(entry, dict) and entry.get("id") == collection_id:
            match = entry
            break
    if match is None:
        raise AuthorizationError("COLLECTION_NOT_FOUND", "Collection not found.", status=403)
    return match


def require_job_access(job_records_dir, uid, job_id):
    """Require the job to exist and belong to the UID."""
    import json
    import re
    import stat

    if not isinstance(job_id, str) or not re.match(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$", job_id):
        raise AuthorizationError("JOB_INVALID", "Job id invalid.", status=403)

    job_path = Path(job_records_dir) / f"{job_id}.json"
    try:
        file_stat = job_path.lstat()
        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            raise AuthorizationError("JOB_INVALID", "Job record invalid.", status=403)
        with open(job_path, "r", encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError) as error:
        raise AuthorizationError("JOB_NOT_FOUND", "Job not found.", status=404) from error

    if not isinstance(record, dict):
        raise AuthorizationError("JOB_INVALID", "Job record invalid.", status=403)
    owner = record.get("owner_uid")
    if owner != uid:
        raise AuthorizationError("JOB_ACCESS_DENIED", "Job access denied.", status=403)
    return record


def require_admin(current_uid, admin_group_check):
    """Require the UID to be in the photo-admin group (injected lookup)."""
    if not isinstance(current_uid, int) or current_uid <= 0:
        raise AuthorizationError("UNAUTHORIZED", "Authentication required.", status=401)
    try:
        is_admin = admin_group_check(current_uid, ADMIN_GROUP)
    except Exception:
        is_admin = False
    if not is_admin:
        raise AuthorizationError("ADMIN_REQUIRED", "Admin access required.", status=403)
    return True

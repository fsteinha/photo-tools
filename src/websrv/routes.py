"""Web routes for Photo Tools (P6-T06).

Routes are thin wrappers over the P6-T04 runner and P6-T05 authorization checks.
No in-process domain logic: every mutation goes through a registered tool; output
is envelope-validated and stripped of raw paths and secrets. All responses use a
versioned JSON envelope.
"""

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import mimetypes
import sqlite3
from urllib.parse import urlsplit, parse_qsl, urlencode

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, send_file, url_for

from .auth import SESSION_COOKIE, SessionStore
from .account_service import AccountServiceError
from .authorization import (
    ADMIN_GROUP,
    AuthorizationError,
    require_auth,
    require_admin,
    require_collection_access,
    require_job_access,
    require_profile_access,
)
from .profile_management import ProfileManagementError, ProfileManagementService
from .runner import ToolEnvironmentError, ToolRunner, ToolResult
from .profile_registry import RegistryNotFoundError
from .profile_setup import ProfileSetupError
from . import validation as _validate
from .validation import ValidationError
from lib.cpigdb import CPigDb

SCHEMA_VERSION = 1
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _envelope(ok, data=None, error=None, status=200):
    body = {"schema_version": SCHEMA_VERSION, "ok": ok}
    if ok:
        body["data"] = data
    else:
        body["error"] = error or {"code": "ERROR", "message": "Operation failed."}
    return jsonify(body), status


def _tool_error_body(result, default_message="Tool failed."):
    return {
        "code": (result.error or {}).get("code", "TOOL_ERROR"),
        "message": (result.error or {}).get("message", default_message),
    }


def _authorized_uid():
    """Return the authenticated UID or raises AuthorizationError(401)."""
    store = current_app.extensions["auth_store"]
    manager = current_app.extensions.get("account_manager")

    def account_session_check(uid):
        token = request.cookies.get(SESSION_COOKIE)
        record = store.get(token) if token is not None else None
        if record is None or record.uid != uid:
            return False
        session_check = getattr(manager, "is_session_valid", None)
        if record.auth_epoch is not None and callable(session_check):
            try:
                return session_check(uid, record.auth_epoch)
            except Exception:
                current_app.logger.error(
                    "Account session validation failed for uid=%d.",
                    uid,
                    exc_info=True,
                )
                raise
        active_check = getattr(manager, "is_active_uid", None)
        return active_check(uid) if callable(active_check) else True

    return require_auth(store, account_session_check if manager is not None else None)



_SETUP_FORM_DEFAULTS = {
    "mode": "create-new",
    "display_name": "",
    "catalog_mount_id": "",
    "database_relative_path": "",
    "photo_mount_id": "",
    "photo_root_relative_path": "",
    "owner_username": "",
    "allowed_usernames": "",
    "confirmed": False,
}


def _setup_service():
    return current_app.extensions.get("setup_service")


def _accessible_profiles(uid):
    registry = current_app.extensions["profile_registry"]
    try:
        return registry.list_accessible(uid)
    except RegistryNotFoundError:
        return []


def _setup_mount_choices(uid):
    """Return (catalog_mounts, photo_mounts, error_message); empty lists on failure."""
    setup_service = _setup_service()
    if setup_service is None:
        return [], [], "Profile setup is not configured in this deployment. Contact an administrator."
    try:
        choices = setup_service.list_mount_choices(uid)
    except ProfileSetupError as error:
        current_app.logger.warning(
            "Profile setup options were denied or unavailable for UID %s (%s).",
            uid,
            error.code,
        )
        return [], [], error.message
    except Exception:
        current_app.logger.exception(
            "Profile setup mount choices could not be loaded for UID %s.",
            uid,
        )
        return [], [], "Configured storage mounts could not be loaded. Check the server logs or contact an administrator."
    catalog = [c for c in choices if c.kind == "catalog"]
    photos = [c for c in choices if c.kind == "photos"]
    return catalog, photos, None


def _render_setup(uid, error_message=None, form=None, status=200):
    context = {
        "profiles": _accessible_profiles(uid),
        "selected_profile": (request.args.get("profile") or "") or None,
        "setup_available": _setup_service() is not None,
        "setup_error": None,
        "error_message": error_message,
        "form": form or dict(_SETUP_FORM_DEFAULTS),
        "catalog_mounts": [],
        "photo_mounts": [],
    }
    context["profiles"] = [
        {"id": p.profile_id, "display_name": p.display_name} for p in context["profiles"]
    ]
    if context["setup_available"]:
        catalog, photos, mount_error = _setup_mount_choices(uid)
        context["catalog_mounts"] = catalog
        context["photo_mounts"] = photos
        if mount_error is not None:
            context["setup_available"] = False
            context["setup_error"] = mount_error
    else:
        context["setup_error"] = (
            "Profile setup is not configured in this deployment. Contact an administrator."
        )
    return render_template("setup.html", **context), status


def _shell_context(uid):
    profiles = _accessible_profiles(uid)
    profile_map = {p.profile_id: p for p in profiles}
    profile_id = request.args.get("profile")
    selected = profile_id if profile_id in profile_map else None
    if selected is None and profiles:
        selected = profiles[0].profile_id
    return profiles, selected


def _validate_strategy(value):
    try:
        return _validate.validate_strategy(value)
    except ValidationError:
        return None


def _validate_selector(value):
    if not isinstance(value, str) or not value or len(value) > 128:
        return None
    if "/" in value or "\\" in value or ".." in value:
        return None
    return value


MAX_PAGE_SIZE = 20
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_SELECTED_IDS = 50


def _parse_page_param():
    raw = request.args.get("page", "1")
    try:
        page = int(raw)
    except (TypeError, ValueError):
        return None
    return page if page >= 1 else None


def _parse_selected_param():
    raw = request.args.get("selected") or ""
    if not raw or len(raw) > 1024:
        return []
    selected = []
    for token in raw.split(","):
        try:
            value = int(token.strip())
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in selected:
            selected.append(value)
        if len(selected) >= MAX_SELECTED_IDS:
            break
    return sorted(selected)


def _read_profile_config(record):
    """Read the server-managed profile config file (never rendered to the client)."""
    try:
        with open(record.config_path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        db_path = document.get("db_path") if isinstance(document, dict) else None
        images_path = document.get("images_path") if isinstance(document, dict) else None
        if not isinstance(db_path, str) or not db_path.strip():
            return None
        if images_path is not None and (not isinstance(images_path, str) or not images_path.strip()):
            return None
        return {"db_path": db_path, "images_path": images_path or None}
    except Exception:
        return None


def _pagination_for(items, page, page_size=MAX_PAGE_SIZE):
    total_items = len(items)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    return {
        "page": page,
        "page_size": page_size,
        "total_items": total_items,
        "total_pages": total_pages,
        "items": items[(page - 1) * page_size: page * page_size],
    }



def _missing_image_ids(record, image_ids):
    """Return the subset of image_ids whose stored file is missing/unresolvable."""
    cfg = _read_profile_config(record)
    if cfg is None:
        return set(image_ids)
    try:
        db = CPigDb(cfg["db_path"], cfg["images_path"])
    except Exception:
        return set(image_ids)
    missing = set()
    for image_id in image_ids:
        try:
            stored = db.get_image_stored_path(image_id)
        except Exception:
            stored = None
        if not stored:
            missing.add(image_id)
            continue
        resolved = None
        try:
            resolved = db.resolve_image_path(stored)
        except Exception:
            resolved = None
        if not resolved:
            missing.add(image_id)
            continue
        try:
            if not Path(resolved).is_file():
                missing.add(image_id)
        except OSError:
            missing.add(image_id)
    return missing


def _grid_context(uid, record, selector=None, page=1, selected=None, tags=None):
    """Build the grid model for the right panel."""
    page = page if isinstance(page, int) and page >= 1 else 1
    selected = selected if isinstance(selected, list) else []
    if selector is not None or tags:
        args = [
            "--config",
            record.config_path,
            "--page",
            str(page),
            "--page-size",
            str(MAX_PAGE_SIZE),
            "--output",
            "json",
        ]
        if selector:
            args += ["--strategy", _validate_strategy(request.args.get("strategy", "date")) or "date", "--selector", selector]
        if tags:
            args += ["--tags", ",".join(tags)]
        try:
            result = _runner().run("list-images", args)
        except ToolEnvironmentError:
            return {"error": "The image list is unavailable.", "page": page, "page_size": MAX_PAGE_SIZE, "total_items": 0, "total_pages": 1, "items": [], "selected": selected}
        if not result.ok:
            message = (result.error or {}).get("message") if isinstance(result.error, dict) else None
            return {"error": message or "The image list could not be loaded.", "page": page, "page_size": MAX_PAGE_SIZE, "total_items": 0, "total_pages": 1, "items": [], "selected": selected}
        data = result.data if isinstance(result.data, dict) else {}
        items = data.get("items") if isinstance(data.get("items"), list) else []
        pagination = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
        missing = _missing_image_ids(record, [item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), int)])
        for item in items:
            if isinstance(item, dict):
                item["missing"] = item.get("id") in missing
        return {
            "error": None,
            "page": page,
            "page_size": MAX_PAGE_SIZE,
            "total_items": pagination.get("total_items", len(items)) if isinstance(pagination.get("total_items"), int) else len(items),
            "total_pages": pagination.get("total_pages", 1) if isinstance(pagination.get("total_pages"), int) and pagination["total_pages"] >= 1 else 1,
            "items": items,
            "selected": selected,
        }
    # collections: explicit ids
    collection_id = request.args.get("collection")
    if not collection_id:
        return None
    collections = _load_collections_document(uid, record.profile_id)
    collection = next((c for c in collections if c["id"] == collection_id), None)
    if collection is None:
        return None
    # reuse raw doc to get image_ids
    raw = _load_collections_document_raw(uid, record.profile_id)
    raw_collection = None
    if isinstance(raw, list):
        raw_collection = next((c for c in raw if c.get("id") == collection_id), None)
    image_ids = (raw_collection or {}).get("image_ids") or []
    if not isinstance(image_ids, list) or not image_ids:
        return {"error": None, "page": page, "page_size": MAX_PAGE_SIZE, "total_items": 0, "total_pages": 1, "items": [], "selected": selected}
    cfg = _read_profile_config(record)
    items = None
    if cfg is not None:
        try:
            uri = Path(cfg["db_path"]).as_uri() + "?mode=ro"
            connection = sqlite3.connect(uri, uri=True)
            placeholders = ",".join("?" * len(image_ids))
            rows = connection.execute(
                f"SELECT id, path, creation_date, tags FROM images WHERE id IN ({placeholders})",
                image_ids,
            ).fetchall()
            connection.close()
            missing = _missing_image_ids(record, [image_id for image_id, stored_path, creation_date, tags in rows])
            items = []
            for image_id, stored_path, creation_date, tags in rows:
                filename = Path(stored_path).name if isinstance(stored_path, str) and stored_path else ""
                if not filename:
                    continue
                items.append({
                    "id": image_id,
                    "filename": filename,
                    "creation_date": creation_date if isinstance(creation_date, str) else None,
                    "tags": [tag.strip() for tag in (tags or "").split(",") if tag.strip()],
                    "missing": image_id in missing,
                })
            items.sort(key=lambda item: item["id"])
        except Exception:
            items = None
    if items is None:
        return {"error": "The collection contents could not be loaded.", "page": page, "page_size": MAX_PAGE_SIZE, "total_items": 0, "total_pages": 1, "items": [], "selected": selected}
    return _pagination_for(items, page) | {"error": None, "selected": selected}


def _load_collections_document_raw(uid, profile_id):
    collections_root = current_app.extensions["collections_root"]
    try:
        doc_path = Path(collections_root) / str(uid) / f"{profile_id}.json"
        with open(doc_path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        if not isinstance(document, dict):
            return []
        collections = document.get("collections")
        if not isinstance(collections, list):
            return []
        return [
            {"id": c.get("id"), "name": c.get("name"), "image_ids": c.get("image_ids") if isinstance(c.get("image_ids"), list) else []}
            for c in collections
            if isinstance(c, dict) and isinstance(c.get("id"), str)
        ]
    except Exception:
        return []



_RETURN_TO_ALLOWED_PATHS = {"/tree", "/collections"}
_RETURN_TO_ALLOWED_PARAMS = {
    "profile", "strategy", "node", "collection", "page", "selected", "date", "tags",
}


def _validated_return_to(raw):
    """Validate a client-supplied relative return URL (fail closed)."""
    if not isinstance(raw, str) or not raw.startswith("/"):
        return "/collections"
    if "\\" in raw or ".." in raw:
        return "/collections"
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return "/collections"
    if parts.path not in _RETURN_TO_ALLOWED_PATHS:
        return "/collections"
    params = [(k, v) for k, v in parse_qsl(parts.query) if k in _RETURN_TO_ALLOWED_PARAMS]
    qs = urlencode(params)
    return parts.path + ("?" + qs if qs else "")


def _append_notice_params(return_to, extra_params):
    """Return the sanitized return URL with extra notice params appended."""
    parts = urlsplit(return_to)
    params = dict(parse_qsl(parts.query))
    for key, value in extra_params.items():
        if value is None or value == "":
            continue
        params[key] = str(value)[:300]
    qs = urlencode(params)
    return parts.path + ("?" + qs if qs else "")


def _string_param(name, default=""):
    raw = request.args.get(name)
    if not isinstance(raw, str):
        return default
    return raw.strip()[:300]


def _redirect_back(return_to, extra_params):
    target = _validated_return_to(return_to)
    return redirect(_append_notice_params(target, extra_params))


def _find_ancestors(nodes, selector, ancestors=None):
    if ancestors is None:
        ancestors = []
    for node in nodes:
        if node.get("query_selector") == selector:
            return ancestors + [node.get("id")]
        children = node.get("children") or []
        found = _find_ancestors(children, selector, ancestors + [node.get("id")])
        if found:
            return found
    return None


def _find_node(nodes, selector):
    for node in nodes:
        if node.get("query_selector") == selector:
            return node
        for child in node.get("children") or []:
            found = _find_node([child], selector)
            if found:
                return found
    return None


def _render_tree_shell(uid):
    profiles, selected = _shell_context(uid)
    record = None
    try:
        record = _require_profile(uid, selected) if selected else None
    except (AuthorizationError, ValidationError, Exception):
        record = None
    raw_search_date = (request.args.get("date") or "").strip()
    raw_search_tags = (request.args.get("tags") or "").strip()
    search_date = None
    search_tags = None
    search_error = None
    if raw_search_date:
        try:
            search_date = _validate.validate_date(raw_search_date)
        except ValidationError as error:
            search_error = error.message
    if raw_search_tags:
        try:
            search_tags = _validate.validate_tags(raw_search_tags)
        except ValidationError as error:
            search_error = error.message

    strategy = "date" if search_date else _validate_strategy(request.args.get("strategy", "date"))
    if strategy is None:
        return (
            render_template(
                "tree.html",
                profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                selected_profile=selected,
                active_view="tree",
                tree_nodes=[],
                tree_error="The tree strategy is unsupported.",
                expanded_ids=[],
                selected_selector=None,
                selected_node=None,
                strategy="date",
            ),
            400,
        )
    selector = (
        f"date:day:{search_date}"
        if search_date
        else _validate_selector(request.args.get("node") or "")
    )
    if request.args.get("node") and selector is None:
        return (
            render_template(
                "tree.html",
                profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                selected_profile=selected,
                active_view="tree",
                tree_nodes=[],
                tree_error="The selected node is invalid.",
                expanded_ids=[],
                selected_selector=None,
                selected_node=None,
                strategy=strategy,
            ),
            400,
        )
    nodes = []
    tree_error = None
    if record is not None:
        try:
            result = _runner().run(
                "tree",
                [
                    "--config",
                    record.config_path,
                    "--strategy",
                    strategy,
                    "--output",
                    "json",
                ],
            )
        except ToolEnvironmentError:
            tree_error = "The tree tool is unavailable."
        else:
            if result.ok:
                data = result.data
                if isinstance(data, dict):
                    nodes = data.get("nodes") if isinstance(data.get("nodes"), list) else []
                else:
                    nodes = []
            else:
                tree_error = (result.error or {}).get("message") if isinstance(result.error, dict) else "The tree tool failed."
    if not nodes and not tree_error:
        tree_error = "No tree data is available for this profile."
    expanded_ids = _find_ancestors(nodes, selector) if selector else None
    if selector and not search_date and not expanded_ids and _find_node(nodes, selector) is None:
        return (
            render_template(
                "tree.html",
                profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                selected_profile=selected,
                active_view="tree",
                tree_nodes=nodes,
                tree_error="The selected node is invalid.",
                expanded_ids=[],
                selected_selector=None,
                selected_node=None,
                strategy=strategy,
            ),
            400,
        )
    selected_node = _find_node(nodes, selector) if selector else None
    page = _parse_page_param()
    if page is None:
        return (
            render_template(
                "tree.html",
                profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                selected_profile=selected,
                active_view="tree",
                tree_nodes=nodes,
                tree_error="The requested page is invalid.",
                expanded_ids=(expanded_ids or []) if expanded_ids else [],
                selected_selector=selector,
                selected_node=selected_node,
                strategy=strategy,
                grid=None,
                grid_page=1,
                grid_selected=[],
            ),
            400,
        )
    selected_ids = _parse_selected_param()
    grid = None
    if record is not None and not search_error and (selector is not None or search_tags):
        grid = _grid_context(
            uid,
            record,
            selector=selector,
            page=page,
            selected=selected_ids,
            tags=search_tags,
        )
    return render_template(
        "tree.html",
        profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
        selected_profile=selected,
        active_view="tree",
        tree_nodes=nodes,
        tree_error=tree_error,
        expanded_ids=(expanded_ids or []) if expanded_ids else [],
        selected_selector=selector,
        selected_node=selected_node,
        strategy=strategy,
        search_date=search_date,
        search_tags=search_tags,
        search_date_input=raw_search_date,
        search_tags_input=raw_search_tags,
        search_error=search_error,
        grid_empty_message="No photos match these search filters." if (search_date or search_tags) else None,
        grid=grid,
        grid_page=page,
        grid_selected=selected_ids,
        notice=_string_param("notice") or None,
        error=_string_param("error") or None,
        tag_result=_string_param("tag_result") or None,
        tag_message=_string_param("tag_message") or None,
        return_to=request.path + ("?" + urlencode(list(request.args.items())) if request.args else ""),
    )


def _load_collections_document(uid, profile_id):
    collections_root = current_app.extensions["collections_root"]
    try:
        doc_path = Path(collections_root) / str(uid) / f"{profile_id}.json"
        with open(doc_path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        if not isinstance(document, dict):
            return []
        collections = document.get("collections")
        if not isinstance(collections, list):
            return []
        return [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "member_count": len(c.get("image_ids") or []),
            }
            for c in collections
            if isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("name"), str)
        ]
    except Exception:
        return []


def _render_collections_shell(uid):
    profiles, selected = _shell_context(uid)
    record = None
    try:
        record = _require_profile(uid, selected) if selected else None
    except (AuthorizationError, ValidationError, Exception):
        record = None
    collections = _load_collections_document(uid, selected) if record else []
    collection_id = request.args.get("collection")
    selected_collection = None
    if collection_id:
        selected_collection = next((c for c in collections if c["id"] == collection_id), None)
        if selected_collection is None:
            return (
                render_template(
                    "collections_list.html",
                    profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                    selected_profile=selected,
                    active_view="collections",
                    collections=collections,
                    selected_collection=None,
                    collection_error="The selected collection is invalid.",
                    grid=None,
                    grid_page=1,
                    grid_selected=[],
                ),
                400,
            )
    page = _parse_page_param()
    if page is None:
        return (
            render_template(
                "collections_list.html",
                profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
                selected_profile=selected,
                active_view="collections",
                collections=collections,
                selected_collection=selected_collection,
                collection_error="The requested page is invalid.",
                grid=None,
                grid_page=1,
                grid_selected=[],
            ),
            400,
        )
    selected_ids = _parse_selected_param()
    grid = None
    if record is not None and selected_collection is not None:
        grid = _grid_context(uid, record, selector=None, page=page, selected=selected_ids)
    return render_template(
        "collections_list.html",
        profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in profiles],
        selected_profile=selected,
        active_view="collections",
        collections=collections,
        selected_collection=selected_collection,
        collection_error=None,
        grid=grid,
        grid_page=page,
        grid_selected=selected_ids,
        notice=_string_param("notice") or None,
        error=_string_param("error") or None,
        tag_result=_string_param("tag_result") or None,
        tag_message=_string_param("tag_message") or None,
        return_to=request.path + ("?" + urlencode(list(request.args.items())) if request.args else ""),
    )


def _handle_setup_submit(uid, return_to="setup"):
    if return_to not in {"setup", "admin"}:
        return_to = "setup"

    def render_error(error_message, form, status):
        if return_to == "admin":
            return _render_admin_profiles(uid, status=status, error_message=error_message, form=form)
        return _render_setup(uid, error_message=error_message, form=form, status=status)

    svc = _setup_service()
    form = {
        "mode": (request.form.get("mode") or "").strip() or "create-new",
        "display_name": (request.form.get("display_name") or "").strip(),
        "catalog_mount_id": (request.form.get("catalog_mount_id") or "").strip(),
        "database_relative_path": (request.form.get("database_relative_path") or "").strip(),
        "photo_mount_id": (request.form.get("photo_mount_id") or "").strip(),
        "photo_root_relative_path": (request.form.get("photo_root_relative_path") or "").strip(),
        "owner_username": (request.form.get("owner_username") or "").strip(),
        "allowed_usernames": (request.form.get("allowed_usernames") or "").strip(),
        "confirmed": request.form.get("confirmed") == "yes",
    }
    if svc is None:
        return render_error("Profile setup is unavailable; contact an administrator.", form, 503)
    from .profile_setup import ProfileSetupRequest

    allowed_usernames = tuple(
        token.strip() for token in form["allowed_usernames"].split(",") if token.strip()
    )
    try:
        profile_request = ProfileSetupRequest(
            mode=form["mode"],
            display_name=form["display_name"],
            catalog_mount_id=form["catalog_mount_id"],
            database_relative_path=form["database_relative_path"],
            photo_mount_id=form["photo_mount_id"],
            photo_root_relative_path=form["photo_root_relative_path"],
            owner_username=form["owner_username"],
            allowed_usernames=allowed_usernames,
            confirmed=form["confirmed"],
        )
        result = svc.submit(uid, profile_request)
    except Exception as error:
        message = getattr(error, "message", "Profile setup could not be completed.")
        status = getattr(error, "status_code", 400)
        return render_error(message, form, status)
    if return_to == "admin":
        return redirect(
            url_for("routes.admin_profiles_page", notice="Profile saved."), code=303
        )
    return redirect(url_for("routes.tree_page", profile=result.profile_id))


def _require_profile(uid, profile_id):
    registry = current_app.extensions["profile_registry"]
    return require_profile_access(registry, uid, profile_id)


def _runner():
    return current_app.extensions["runner"]


def _require_account_admin():
    uid = _authorized_uid()
    admin_check = current_app.extensions.get("admin_group_check")
    require_admin(
        uid,
        admin_check if callable(admin_check) else (lambda _uid, _group: False),
    )
    return uid


def _is_admin(uid):
    admin_check = current_app.extensions.get("admin_group_check")
    if not callable(admin_check):
        return False
    try:
        return bool(admin_check(uid, ADMIN_GROUP))
    except Exception:
        return False


def _profile_management_service():
    registry = current_app.extensions.get("profile_registry")
    account_manager = current_app.extensions.get("account_manager")
    if registry is None:
        return None
    return ProfileManagementService(
        registry,
        account_manager,
        lambda uid: _is_admin(uid),
    )


def _admin_setup_context(uid):
    catalog, photos, mount_error = _setup_mount_choices(uid)
    return {
        "catalog_mounts": catalog,
        "photo_mounts": photos,
        "setup_available": _setup_service() is not None and mount_error is None,
        "setup_error": mount_error,
    }


def _render_admin_profiles(uid, status=200, error_message=None, form=None):
    service = _profile_management_service()
    profiles = []
    accounts = []
    accounts_error = None
    if service is None:
        error_message = "Profile management is unavailable in this deployment."
        status = 503
    else:
        try:
            profiles = service.list_profiles(uid)
            for profile in profiles:
                profile["allowed_uids"] = [member["uid"] for member in profile["allowed"]]
        except ProfileManagementError as error:
            current_app.logger.warning(
                "Profile list could not be loaded for uid=%s (%s).",
                uid,
                error.code,
            )
            error_message = error.message
            status = error.status_code if error.status_code >= 400 else 500
        try:
            accounts = service.list_accounts(uid)
        except ProfileManagementError as error:
            current_app.logger.warning(
                "Account list could not be loaded for uid=%s (%s).",
                uid,
                error.code,
            )
            accounts = []
            accounts_error = error.message
    return render_template(
        "admin_profiles.html",
        active_view="admin-profiles",
        profiles=[{"id": p.profile_id, "display_name": p.display_name} for p in _accessible_profiles(uid)],
        selected_profile=None,
        managed_profiles=profiles,
        managed_accounts=accounts,
        accounts_error=accounts_error,
        error_message=error_message or _string_param("error") or None,
        notice=_string_param("notice") or None,
        form=form or dict(_SETUP_FORM_DEFAULTS),
        **_admin_setup_context(uid),
    ), status


def _render_account_admin(uid, status=200, error_message=None):
    manager = current_app.extensions.get("account_manager")
    accounts = []
    if manager is None:
        error_message = "Account management is unavailable."
        status = 503
    elif error_message is None:
        try:
            accounts = manager.list_accounts()
        except AccountServiceError:
            current_app.logger.exception("Account list could not be loaded.")
            error_message = "Account list could not be loaded."
            status = 503
    return render_template(
        "admin_users.html",
        active_view="admin-users",
        profiles=_accessible_profiles(uid),
        selected_profile=None,
        accounts=accounts,
        error_message=error_message or _string_param("error") or None,
        notice=_string_param("notice") or None,
    ), status


def create_routes_blueprint():
    bp = Blueprint("routes", __name__)

    @bp.get("/")
    def index():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        accessible = _accessible_profiles(uid)
        if not accessible:
            if _is_admin(uid):
                return redirect(url_for("routes.admin_profiles_page"))
            return redirect(url_for("routes.setup_page"))
        return redirect(url_for("routes.tree_page"))

    @bp.get("/setup")
    def setup_page():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        if not _is_admin(uid):
            return render_template(
                "no_profile.html",
                active_view=None,
                profiles=[],
                selected_profile=None,
            ), 200
        return _render_setup(uid)

    @bp.get("/admin/users")
    def account_admin_page():
        try:
            uid = _require_account_admin()
        except AuthorizationError as error:
            if error.status == 401:
                return redirect(url_for("auth.login"))
            return render_template(
                "error.html",
                message=error.message,
                status_code=error.status,
            ), error.status
        return _render_account_admin(uid)

    @bp.post("/admin/users/<operation>")
    def account_admin_action(operation):
        if operation not in {
            "create",
            "reset-password",
            "set-administrator",
            "enable",
            "disable",
            "remove",
        }:
            return render_template(
                "error.html",
                message="Account operation not found.",
                status_code=404,
            ), 404
        try:
            uid = _require_account_admin()
        except AuthorizationError as error:
            if error.status == 401:
                return redirect(url_for("auth.login"))
            return render_template(
                "error.html",
                message=error.message,
                status_code=error.status,
            ), error.status

        manager = current_app.extensions.get("account_manager")
        if manager is None:
            return _render_account_admin(uid, status=503, error_message="Account management is unavailable.")

        username = (request.form.get("username") or "").strip()
        audit_username = (
            username
            if re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", username)
            else "<invalid>"
        )
        affected_uid = None
        try:
            if operation == "create":
                role = request.form.get("role")
                if role not in {"regular", "administrator"}:
                    raise ValidationError("Select a valid account role.")
                password = request.form.get("password") or ""
                confirmation = request.form.get("password_confirmation") or ""
                if password != confirmation:
                    raise ValidationError("Passwords do not match.")
                manager.create_account(
                    username,
                    administrator=(role == "administrator"),
                    password=password,
                )
                notice = "Account created."
            else:
                accounts = manager.list_accounts()
                target = next(
                    (account for account in accounts if account["username"] == username),
                    None,
                )
                if target is None:
                    raise AccountServiceError("The managed account was not found.")
                affected_uid = target["uid"]

                if operation == "reset-password":
                    password = request.form.get("password") or ""
                    confirmation = request.form.get("password_confirmation") or ""
                    if password != confirmation:
                        raise ValidationError("Passwords do not match.")
                    manager.reset_password(username, password)
                    notice = "Password reset. The user must sign in again."
                elif operation == "set-administrator":
                    if request.form.get("confirm") != "yes":
                        raise ValidationError("Confirm the administrator-role change.")
                    role = request.form.get("role")
                    if role not in {"regular", "administrator"}:
                        raise ValidationError("Select a valid account role.")
                    manager.set_administrator(username, role == "administrator")
                    notice = "Administrator role updated. The user must sign in again."
                elif operation in {"enable", "disable", "remove"}:
                    if request.form.get("confirm") != "yes":
                        raise ValidationError("Confirm the account change.")
                    getattr(manager, f"{operation}_account")(username)
                    notice = {
                        "enable": "Account enabled. The user must sign in again.",
                        "disable": "Account disabled.",
                        "remove": "Account removed. Its home and user data were retained.",
                    }[operation]

            if affected_uid is not None:
                current_app.extensions["auth_store"].invalidate_uid(affected_uid)
            current_app.logger.info(
                "account_admin actor_uid=%d target_username=%s action=%s outcome=success",
                uid,
                audit_username,
                operation,
            )
            if affected_uid == uid:
                return redirect(url_for("auth.login", notice=notice), code=303)
            return redirect(url_for("routes.account_admin_page", notice=notice), code=303)
        except (AccountServiceError, ValidationError) as error:
            current_app.logger.info(
                "account_admin actor_uid=%d target_username=%s action=%s outcome=failure",
                uid,
                audit_username,
                operation,
            )
            return redirect(
                url_for("routes.account_admin_page", error=error.message),
                code=303,
            )

    @bp.get("/admin/profiles")
    def admin_profiles_page():
        try:
            uid = _require_account_admin()
        except AuthorizationError as error:
            if error.status == 401:
                return redirect(url_for("auth.login"))
            return render_template(
                "error.html",
                message=error.message,
                status_code=error.status,
            ), error.status
        return _render_admin_profiles(uid)

    @bp.post("/admin/profiles/setup")
    def admin_profiles_setup():
        try:
            uid = _require_account_admin()
        except AuthorizationError as error:
            if error.status == 401:
                return redirect(url_for("auth.login"))
            return render_template(
                "error.html",
                message=error.message,
                status_code=error.status,
            ), error.status
        return _handle_setup_submit(uid, return_to="admin")

    @bp.post("/admin/profiles/<profile_id>/access")
    def admin_profile_access(profile_id):
        try:
            uid = _require_account_admin()
        except AuthorizationError as error:
            if error.status == 401:
                return redirect(url_for("auth.login"))
            return render_template(
                "error.html",
                message=error.message,
                status_code=error.status,
            ), error.status
        service = _profile_management_service()
        if service is None:
            return redirect(
                url_for("routes.admin_profiles_page", error="Profile management is unavailable."),
                code=303,
            )
        usernames = request.form.getlist("allowed_usernames")
        try:
            result = service.set_profile_access(uid, profile_id, usernames)
        except ProfileManagementError as error:
            current_app.logger.info(
                "profile_admin actor_uid=%d profile_id=%s action=set-access outcome=failure code=%s",
                uid,
                profile_id,
                error.code,
            )
            return redirect(
                url_for("routes.admin_profiles_page", error=error.message),
                code=303,
            )
        current_app.logger.info(
            "profile_admin actor_uid=%d profile_id=%s action=set-access outcome=success granted=%s revoked=%s",
            uid,
            result["profile_id"],
            ",".join(result["granted"]) or "-",
            ",".join(result["revoked"]) or "-",
        )
        notice_bits = []
        if result["granted"]:
            notice_bits.append("granted: " + ", ".join(result["granted"]))
        if result["revoked"]:
            notice_bits.append("revoked: " + ", ".join(result["revoked"]))
        notice = "Access updated" + ((" (" + "; ".join(notice_bits) + ")") if notice_bits else ".")
        return redirect(
            url_for("routes.admin_profiles_page", notice=notice),
            code=303,
        )

    @bp.post("/setup")
    def setup_page_post():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        if not _is_admin(uid):
            return render_template(
                "no_profile.html",
                active_view=None,
                profiles=[],
                selected_profile=None,
            ), 403
        return _handle_setup_submit(uid, return_to="setup")

    @bp.post("/api/profiles/setup")
    def profiles_setup():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        admin_check = current_app.extensions.get("admin_group_check")
        try:
            require_admin(uid, admin_check if callable(admin_check) else (lambda u, g: False))
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "JSON body required."}, status=400)
        profile_id = payload.get("profile_id")
        registry = current_app.extensions["profile_registry"]
        try:
            profile = require_profile_access(registry, uid, profile_id)
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        return _envelope(True, {"id": profile.profile_id, "display_name": profile.display_name})

    @bp.get("/api/profiles")
    def list_profiles():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        registry = current_app.extensions["profile_registry"]
        try:
            accessible = registry.list_accessible(uid)
        except Exception:
            return _envelope(False, error={"code": "PROFILES_UNAVAILABLE", "message": "Profile registry unavailable."}, status=403)
        return _envelope(True, {
            "profiles": [
                {"id": p.profile_id, "display_name": p.display_name}
                for p in accessible
            ]
        })

    @bp.get("/api/tree")
    def tree():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        profile_id = _validate.validate_profile_id(request.args.get("profile"))
        strategy = _validate.validate_strategy(request.args.get("strategy", "date"))
        record = _require_profile(uid, profile_id)
        runner = _runner()
        try:
            result = runner.run(
                "tree",
                [
                    "--config",
                    record.config_path,
                    "--strategy",
                    strategy,
                    "--output",
                    "json",
                ],
            )
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "Tree tool unavailable."}, status=503)
        if result.ok:
            return _envelope(True, result.data)
        return _envelope(False, error=_tool_error_body(result, "Tree tool failed."), status=502)

    @bp.get("/api/images")
    def images():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        profile_id = _validate.validate_profile_id(request.args.get("profile"))
        record = _require_profile(uid, profile_id)
        runner = _runner()
        args = ["--config", record.config_path, "--output", "json"]
        raw_date = request.args.get("date")
        raw_tags = request.args.get("tags")
        try:
            tags = _validate.validate_tags(raw_tags) if raw_tags else None
            date_filter = _validate.validate_date(raw_date) if raw_date else None
        except ValidationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=400)
        node = request.args.get("node")
        if date_filter:
            args += ["--strategy", "date", "--selector", f"date:day:{date_filter}"]
        elif node:
            if not isinstance(node, str) or len(node) > 128 or "/" in node or "\\" in node or ".." in node:
                return _envelope(False, error={"code": "INVALID_ARGUMENTS", "message": "node is invalid."}, status=400)
            strategy = _validate.validate_strategy(request.args.get("strategy", "date"))
            args += ["--strategy", strategy, "--selector", node]
        if tags:
            args += ["--tags", ",".join(tags)]
        try:
            result = runner.run("list-images", args)
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "List tool unavailable."}, status=503)
        if result.ok:
            return _envelope(True, result.data)
        return _envelope(False, error=_tool_error_body(result, "List tool failed."), status=502)

    @bp.get("/api/collections")
    def list_collections():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        profile_id = _validate.validate_profile_id(request.args.get("profile"))
        _require_profile(uid, profile_id)
        collections_root = current_app.extensions["collections_root"]
        try:
            doc_path = Path(collections_root) / str(uid) / f"{profile_id}.json"
            with open(doc_path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
            collections = document.get("collections") if isinstance(document, dict) else None
            if not isinstance(collections, list):
                raise ValueError("invalid document")
        except Exception:
            return _envelope(False, error={"code": "COLLECTIONS_UNAVAILABLE", "message": "Collections unavailable."}, status=403)
        return _envelope(True, {
            "collections": [
                {"id": c.get("id"), "name": c.get("name"), "image_ids": c.get("image_ids")}
                for c in collections
                if isinstance(c, dict)
            ]
        })

    @bp.post("/api/collections")
    def create_collection():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "JSON body required."}, status=400)
        name = _validate.validate_name(payload.get("name"), "name")
        profile_id = _validate.validate_profile_id(payload.get("profile_id") or request.args.get("profile"))
        _require_profile(uid, profile_id)
        runner = _runner()
        collections_root = current_app.extensions["collections_root"]
        try:
            result = runner.run("collections", [
                "create", "--name", name, "--profile-id", profile_id,
                "--collections-root", collections_root, "--profile-root", current_app.extensions["profile_root"],
                "--uid", str(uid), "--output", "json",
            ])
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "Collections tool unavailable."}, status=503)
        if result.ok:
            return _envelope(True, result.data)
        return _envelope(False, error=_tool_error_body(result, "Create collection failed."), status=502)

    @bp.delete("/api/collections/<collection_id>")
    def delete_collection(collection_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        profile_id = _validate.validate_profile_id(request.args.get("profile"))
        _require_profile(uid, profile_id)
        collections_root = current_app.extensions["collections_root"]
        try:
            require_collection_access(collections_root, uid, profile_id, collection_id)
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        runner = _runner()
        try:
            result = runner.run("collections", [
                "delete", "--id", collection_id, "--profile-id", profile_id,
                "--collections-root", collections_root, "--profile-root", current_app.extensions["profile_root"],
                "--uid", str(uid), "--output", "json",
            ])
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "Collections tool unavailable."}, status=503)
        if result.ok:
            return _envelope(True, result.data)
        return _envelope(False, error=_tool_error_body(result, "Delete collection failed."), status=502)

    @bp.post("/api/collections/<collection_id>/members")
    def add_members(collection_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "JSON body required."}, status=400)
        profile_id = _validate.validate_profile_id(payload.get("profile_id") or request.args.get("profile"))
        image_ids = _validate.validate_image_id_list(payload.get("image_ids"))
        _validate.validate_collection_id(collection_id)
        _require_profile(uid, profile_id)
        collections_root = current_app.extensions["collections_root"]
        try:
            require_collection_access(collections_root, uid, profile_id, collection_id)
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        runner = _runner()
        args = [
            "add-members", "--id", collection_id, "--profile-id", profile_id,
            "--collections-root", collections_root, "--profile-root", current_app.extensions["profile_root"],
            "--uid", str(uid), "--output", "json",
        ]
        for image_id in image_ids:
            args += ["--image-id", str(image_id)]
        try:
            result = runner.run("collections", args)
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "Collections tool unavailable."}, status=503)
        if result.ok:
            return _envelope(True, result.data)
        return _envelope(False, error=_tool_error_body(result, "Add members failed."), status=502)

    @bp.post("/api/tags")
    def set_tags():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "JSON body required."}, status=400)
        profile_id = _validate.validate_profile_id(payload.get("profile_id"))
        image_ids = _validate.validate_image_id_list(payload.get("image_ids"))
        tags = _validate.validate_tags(payload.get("tags"))
        record = _require_profile(uid, profile_id)
        runner = _runner()
        config_path = record.config_path
        results = []
        errors = []
        tag_csv = ",".join(tags)
        for image_id in image_ids:
            try:
                result = runner.run("set-tags", [
                    "--config", config_path, "--id", str(image_id), "--tags", tag_csv,
                    "--uid", str(uid), "--profile-id", profile_id, "--output", "json",
                ])
            except ToolEnvironmentError:
                errors.append({"image_id": image_id, "code": "TOOL_UNAVAILABLE", "message": "Set-tags tool unavailable."})
                continue
            if result.ok:
                results.append({"image_id": image_id, "ok": True})
            else:
                errors.append({"image_id": image_id, **_tool_error_body(result)})
        if errors and not results:
            return _envelope(False, error={"code": "TAG_FAILED", "message": "All tag operations failed."}, status=502)
        return _envelope(True, {"updated": results, "failed": errors})

    @bp.post("/api/uploads")
    def upload():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        content_type = request.content_type or ""
        if not content_type.startswith("multipart/form-data"):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "multipart/form-data body required."}, status=400)
        profile_id = _validate.validate_profile_id(request.form.get("profile_id"))
        file = request.files.get("file")
        if file is None or not isinstance(file.filename, str) or not file.filename.strip():
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "file required."}, status=400)
        record = _require_profile(uid, profile_id)
        max_bytes = current_app.extensions.get("max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES)
        defer = request.args.get("defer") == "true" or request.form.get("defer") == "true"

        # Reject oversized uploads before reading the body into memory.
        content_length = request.content_length
        if content_length is not None and content_length > max_bytes:
            return _envelope(False, error={"code": "PAYLOAD_TOO_LARGE", "message": "Upload exceeds size limit."}, status=413)

        allowed_extensions = _load_profile_image_extensions(record)
        filename = _validate.validate_upload_filename(file.filename, allowed_extensions=allowed_extensions)

        try:
            data = _read_capped(file.stream, max_bytes)
        except _validate.ValidationError as error:
            if error.code == "PAYLOAD_TOO_LARGE":
                return _envelope(False, error={"code": "PAYLOAD_TOO_LARGE", "message": "Upload exceeds size limit."}, status=413)
            raise
        try:
            _validate.validate_upload_bytes(data, max_bytes)
        except _validate.ValidationError as error:
            if error.code == "PAYLOAD_TOO_LARGE":
                return _envelope(False, error={"code": "PAYLOAD_TOO_LARGE", "message": "Upload exceeds size limit."}, status=413)
            raise
        if not _looks_like_image(data):
            return _envelope(False, error={"code": "INVALID_IMAGE", "message": "File is not a supported image."}, status=400)

        staging = tempfile.mkdtemp(prefix="upload-", dir=current_app.extensions.get("staging_root", "/tmp"))
        staging_owned_by_job = False
        try:
            try:
                os.chmod(staging, 0o700)
            except OSError:
                pass
            staging_path = Path(staging) / f"photo{Path(filename).suffix.lower()}"
            staging_path.write_bytes(data)
            try:
                os.chmod(staging_path, 0o600)
            except OSError:
                pass
            runner = _runner()
            config_path = record.config_path
            tags = request.form.get("tags", "")

            if defer:
                from .jobs import queue_job, JobBusyError
                try:
                    record_job = queue_job(
                        current_app.extensions,
                        owner_uid=uid,
                        profile_id=profile_id,
                        tool="add-image",
                        args=[
                            "--config",
                            config_path,
                            "--photo",
                            str(staging_path),
                            "--tags",
                            tags,
                            "--output",
                            "json",
                        ],
                        cleanup=lambda: shutil.rmtree(staging, ignore_errors=True),
                    )
                except JobBusyError:
                    shutil.rmtree(staging, ignore_errors=True)
                    return _envelope(
                        False,
                        error={"code": "JOB_BUSY", "message": "Too many background jobs are running; try again later."},
                        status=503,
                    )
                except Exception:
                    shutil.rmtree(staging, ignore_errors=True)
                    return _envelope(
                        False,
                        error={"code": "JOB_UNAVAILABLE", "message": "Background jobs are unavailable."},
                        status=503,
                    )
                staging_owned_by_job = True  # worker cleans up
                return _envelope(True, {"job_id": record_job["job_id"], "status": "queued"})

            result = runner.run(
                "add-image",
                [
                    "--config",
                    config_path,
                    "--photo",
                    str(staging_path),
                    "--tags",
                    tags,
                    "--output",
                    "json",
                ],
            )
            if result.ok:
                data = result.data if isinstance(result.data, dict) else {}
                added = data.get("added")
                skipped = data.get("skipped")
                if isinstance(added, int) and isinstance(skipped, int) and added == 0 and skipped > 0:
                    # Imported nothing: the file was skipped (typically because it has
                    # no EXIF creation time, which the importer requires).
                    return _envelope(
                        False,
                        error={
                            "code": "EXIF_MISSING",
                            "message": "Image could not be imported: it has no EXIF creation time, which the importer requires.",
                        },
                        status=422,
                    )
                return _envelope(True, data)
            return _envelope(False, error=_tool_error_body(result, "Import failed."), status=502)
        finally:
            if not staging_owned_by_job:
                shutil.rmtree(staging, ignore_errors=True)

    @bp.post("/api/downloads")
    def start_download():
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "JSON body required."}, status=400)
        profile_id = _validate.validate_profile_id(payload.get("profile_id"))
        profile = _require_profile(uid, profile_id)
        collections_root = current_app.extensions["collections_root"]
        runner = _runner()
        export_dir = current_app.extensions["export_dir"]
        defer = payload.get("defer", True)
        if isinstance(defer, str):
            defer = defer.lower() in ("true", "1", "yes")
        args = ["--config", profile.config_path,
                "--export-dir", export_dir, "--uid", str(uid),
                "--profile-root", current_app.extensions["profile_root"],
                "--collections-root", collections_root, "--output", "json"]
        collection_id = payload.get("collection_id")
        if collection_id:
            _validate.validate_collection_id(collection_id)
            try:
                require_collection_access(collections_root, uid, profile_id, collection_id)
            except AuthorizationError as error:
                return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
            args += ["--collection-id", collection_id, "--profile-id", profile_id]
        elif payload.get("id") is not None:
            image_id = _validate.validate_image_id(payload.get("id"))
            args += ["--id", str(image_id), "--profile-id", profile_id]
        else:
            return _envelope(False, error={"code": "INVALID_REQUEST", "message": "collection_id or id required."}, status=400)
        if defer:
            from .jobs import queue_job, JobBusyError
            args = list(args)
            try:
                record = queue_job(
                    current_app.extensions,
                    owner_uid=uid,
                    profile_id=profile_id,
                    tool="export",
                    args=args,
                )
            except JobBusyError:
                return _envelope(False, error={"code": "JOB_BUSY", "message": "Too many background jobs are running; try again later."}, status=503)
            except Exception:
                return _envelope(False, error={"code": "JOB_UNAVAILABLE", "message": "Background jobs are unavailable."}, status=503)
            return _envelope(True, {"job_id": record["job_id"], "status": "queued"})
        try:
            result = runner.run("export", args)
        except ToolEnvironmentError:
            return _envelope(False, error={"code": "TOOL_UNAVAILABLE", "message": "Export tool unavailable."}, status=503)
        if result.ok:
            archive_path = (
                result.data.get("archive_path")
                if isinstance(result.data, dict)
                else None
            )
            if not isinstance(archive_path, str):
                return _envelope(
                    False,
                    error={
                        "code": "EXPORT_INVALID",
                        "message": "The export tool returned an invalid archive.",
                    },
                    status=502,
                )
            try:
                export_root = Path(export_dir).resolve(strict=True)
                archive = Path(archive_path)
                if archive.is_symlink():
                    raise OSError("Archive must not be a symlink.")
                archive = archive.resolve(strict=True)
                archive.relative_to(export_root)
                if not archive.is_file():
                    raise OSError("Archive is not a regular file.")
            except (OSError, ValueError):
                return _envelope(
                    False,
                    error={
                        "code": "EXPORT_INVALID",
                        "message": "The export archive is unavailable.",
                    },
                    status=502,
                )
            return send_file(
                archive,
                mimetype="application/zip",
                as_attachment=True,
                download_name=archive.name,
                max_age=0,
            )
        return _envelope(False, error=_tool_error_body(result, "Export failed."), status=502)

    @bp.get("/api/jobs/<job_id>")
    def job_status(job_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        jobs_dir = current_app.extensions["jobs_dir"]
        _validate.validate_job_id(job_id)
        try:
            record = require_job_access(jobs_dir, uid, job_id)
        except AuthorizationError as error:
            return _envelope(False, error={"code": error.code, "message": error.message}, status=error.status)
        diagnostics = record.get("diagnostics")
        if isinstance(diagnostics, str) and len(diagnostics) > 4096:
            diagnostics = diagnostics[:4096] + "…"
        return _envelope(True, {
            "job_id": record.get("job_id"),
            "status": record.get("status"),
            "profile_id": record.get("profile_id"),
            "collection_id": record.get("collection_id"),
            "created_at": record.get("created_at"),
            "updated_at": record.get("updated_at"),
            "duration_ms": record.get("duration_ms"),
            "diagnostics": diagnostics,
            "error": record.get("error"),
        })

    @bp.post("/collections")
    def create_collection_form():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return_to = request.form.get("return_to") or "/collections"
        raw_name = (request.form.get("name") or "").strip()
        try:
            name = _validate.validate_name(raw_name, "name")
            profile_id = _validate.validate_profile_id(request.form.get("profile"))
            _require_profile(uid, profile_id)
        except (ValidationError, AuthorizationError) as error:
            return _redirect_back(return_to, {"error": getattr(error, "message", "Invalid input.")})
        collections_root = current_app.extensions["collections_root"]
        try:
            result = _runner().run("collections", [
                "create", "--name", name, "--profile-id", profile_id,
                "--collections-root", collections_root, "--profile-root", current_app.extensions["profile_root"],
                "--uid", str(uid), "--output", "json",
            ])
        except ToolEnvironmentError:
            return _redirect_back(return_to, {"error": "Collections are unavailable."})
        if not result.ok:
            return _redirect_back(return_to, {"error": _tool_error_body(result, "Create collection failed.")["message"]})
        return _redirect_back(return_to, {"notice": "Collection created."})

    @bp.post("/collections/<collection_id>/rename")
    def rename_collection_form(collection_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return_to = request.form.get("return_to") or "/collections"
        raw_name = (request.form.get("name") or "").strip()
        try:
            name = _validate.validate_name(raw_name, "name")
            profile_id = _validate.validate_profile_id(request.form.get("profile"))
            _validate.validate_collection_id(collection_id)
            _require_profile(uid, profile_id)
            require_collection_access(current_app.extensions["collections_root"], uid, profile_id, collection_id)
        except (ValidationError, AuthorizationError) as error:
            return _redirect_back(return_to, {"error": getattr(error, "message", "Invalid input.")})
        try:
            result = _runner().run("collections", [
                "rename", "--id", collection_id, "--name", name, "--profile-id", profile_id,
                "--collections-root", current_app.extensions["collections_root"], "--profile-root", current_app.extensions["profile_root"],
                "--uid", str(uid), "--output", "json",
            ])
        except ToolEnvironmentError:
            return _redirect_back(return_to, {"error": "Collections are unavailable."})
        if not result.ok:
            return _redirect_back(return_to, {"error": _tool_error_body(result, "Rename collection failed.")["message"]})
        return _redirect_back(return_to, {"notice": "Collection renamed."})

    @bp.post("/collections/<collection_id>/delete")
    def delete_collection_form(collection_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return_to = request.form.get("return_to") or "/collections"
        try:
            profile_id = _validate.validate_profile_id(request.form.get("profile"))
            _validate.validate_collection_id(collection_id)
            _require_profile(uid, profile_id)
            require_collection_access(current_app.extensions["collections_root"], uid, profile_id, collection_id)
        except (ValidationError, AuthorizationError) as error:
            return _redirect_back(return_to, {"error": getattr(error, "message", "Invalid input.")})
        if request.form.get("confirm") != "yes":
            return _redirect_back(return_to, {"error": "Deletion requires confirmation."})
        try:
            result = _runner().run("collections", [
                "delete", "--id", collection_id, "--profile-id", profile_id,
                "--collections-root", current_app.extensions["collections_root"], "--profile-root", current_app.extensions["profile_root"],
                "--uid", str(uid), "--output", "json",
            ])
        except ToolEnvironmentError:
            return _redirect_back(return_to, {"error": "Collections are unavailable."})
        if not result.ok:
            return _redirect_back(return_to, {"error": _tool_error_body(result, "Delete collection failed.")["message"]})
        return _redirect_back(return_to, {"notice": "Collection deleted."})

    @bp.post("/collections/<collection_id>/members")
    def members_collection_form(collection_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return_to = request.form.get("return_to") or "/collections"
        action = (request.form.get("action") or "").strip()
        raw_ids = (request.form.get("image_ids") or "").strip()
        try:
            profile_id = _validate.validate_profile_id(request.form.get("profile"))
            _validate.validate_collection_id(collection_id)
            image_ids = _validate.validate_image_id_list(
                raw_ids.split(",") if raw_ids else []
            )
            _require_profile(uid, profile_id)
            require_collection_access(current_app.extensions["collections_root"], uid, profile_id, collection_id)
        except (ValidationError, AuthorizationError) as error:
            return _redirect_back(return_to, {"error": getattr(error, "message", "Invalid input.")})
        if action not in ("add", "remove"):
            return _redirect_back(return_to, {"error": "Unknown collection member action."})
        collections_root = current_app.extensions["collections_root"]
        args = [
            "add-members" if action == "add" else "remove-members",
            "--id", collection_id, "--profile-id", profile_id,
            "--collections-root", collections_root, "--profile-root", current_app.extensions["profile_root"],
            "--uid", str(uid), "--output", "json",
        ]
        for image_id in image_ids:
            args += ["--image-id", str(image_id)]
        try:
            result = _runner().run("collections", args)
        except ToolEnvironmentError:
            return _redirect_back(return_to, {"error": "Collections are unavailable."})
        if not result.ok:
            label = "Add members failed." if action == "add" else "Remove members failed."
            return _redirect_back(return_to, {"error": _tool_error_body(result, label)["message"]})
        verb = "Added" if action == "add" else "Removed"
        return _redirect_back(return_to, {"notice": f"{verb} {len(image_ids)} image{'s' if len(image_ids) != 1 else ''} to the collection."})

    @bp.post("/tags")
    def apply_tags_form():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return_to = request.form.get("return_to") or "/tree"
        raw_ids = (request.form.get("image_ids") or "").strip()
        raw_tags = (request.form.get("tags") or "").strip()
        try:
            profile_id = _validate.validate_profile_id(request.form.get("profile"))
            image_ids = _validate.validate_image_id_list(
                raw_ids.split(",") if raw_ids else []
            )
            tags = _validate.validate_tags(raw_tags)
            record = _require_profile(uid, profile_id)
        except (ValidationError, AuthorizationError) as error:
            return _redirect_back(return_to, {"tag_result": "error", "tag_message": getattr(error, "message", "Invalid input.")})
        runner = _runner()
        tag_csv = ",".join(tags)
        results, errors = [], []
        for image_id in image_ids:
            try:
                result = runner.run("set-tags", [
                    "--config", record.config_path, "--id", str(image_id), "--tags", tag_csv,
                    "--uid", str(uid), "--profile-id", profile_id, "--output", "json",
                ])
            except ToolEnvironmentError:
                errors.append("set-tags unavailable")
                continue
            if result.ok:
                results.append(image_id)
            else:
                errors.append(_tool_error_body(result)["message"])
        if errors and not results:
            message = errors[0] if errors else "Tag operation failed."
            return _redirect_back(return_to, {"tag_result": "error", "tag_message": f"Tags could not be applied: {message}"})
        if errors:
            message = f"Tags applied to {len(results)} of {len(image_ids)} images ({len(errors)} failed)."
            return _redirect_back(return_to, {"tag_result": "error", "tag_message": message})
        message = f"Tags applied to {len(results)} image{'s' if len(results) != 1 else ''}."
        return _redirect_back(return_to, {"tag_result": "ok", "tag_message": message})

    @bp.get("/tree")
    def tree_page():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return _render_tree_shell(uid)

    @bp.get("/collections")
    def collections_page():
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        return _render_collections_shell(uid)


    @bp.get("/images/<int:image_id>")
    def image_bytes(image_id):
        try:
            uid = _authorized_uid()
        except AuthorizationError:
            return redirect(url_for("auth.login"))
        profile_id = request.args.get("profile")
        try:
            record = _require_profile(uid, profile_id)
        except AuthorizationError:
            return render_template(
                "error.html",
                message="You do not have access to this profile.",
                status_code=403,
            ), 403
        cfg = _read_profile_config(record)
        if cfg is None:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        try:
            db = CPigDb(cfg["db_path"], cfg["images_path"])
        except Exception:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        stored = db.get_image_stored_path(image_id)
        if not stored:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        resolved = db.resolve_image_path(stored)
        if resolved is None:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        try:
            final = Path(resolved).resolve()
        except Exception:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        root = None
        if cfg["images_path"]:
            root = Path(cfg["images_path"]).resolve()
            try:
                final.relative_to(root)
            except ValueError:
                return render_template(
                    "error.html",
                    message="The image is unavailable.",
                    status_code=404,
                ), 404
        try:
            size = final.stat().st_size
        except OSError:
            return render_template(
                "error.html",
                message="The image is unavailable.",
                status_code=404,
            ), 404
        if size > MAX_IMAGE_BYTES:
            return render_template(
                "error.html",
                message="The image is too large to serve.",
                status_code=413,
            ), 413
        mimetype = mimetypes.guess_type(final.name)[0] or "application/octet-stream"
        return send_file(final, mimetype=mimetype, max_age=0)

    return bp


def _read_capped(stream, max_bytes):
    """Read *stream* fully, failing closed with PAYLOAD_TOO_LARGE before overflow."""
    data = bytearray()
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > max_bytes:
            raise _validate.ValidationError("Upload exceeds the size cap.", "PAYLOAD_TOO_LARGE")
    return bytes(data)


def _load_profile_image_extensions(record):
    """Best-effort read of the profile's configured image extensions."""
    try:
        import json as _json
        config = _json.loads(Path(record.config_path).read_text(encoding="utf-8"))
        extensions = config.get("image_extensions") if isinstance(config, dict) else None
        if isinstance(extensions, list) and all(isinstance(item, str) for item in extensions):
            if extensions:
                return [item.lower() for item in extensions]
    except Exception:
        pass
    return None


def _looks_like_image(data):
    if len(data) < 8:
        return False
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    if data[:3] == b"\xff\xd8\xff":  # JPEG
        return True
    if data[:4] == b"GIF8":  # GIF87a/89a
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # WebP
        return True
    return False

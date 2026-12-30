"""Shared fixtures for the Photo Tools regression tests.

The tests run the real scripts and library code against a throwaway
workspace in pytest's ``tmp_path``. They require the runtime dependencies
(Pillow, imagehash) and pytest itself — use the virtualenv created by
``install.sh`` (or any python with those packages).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC = PROJECT_ROOT / "src"
SCRIPTS_DIR = SRC / "scripts"
PYTHON = sys.executable  # interpreter running pytest (venv python)

# make the src/ library importable in-process (scripts live in src/scripts)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def make_jpeg(path: Path, date: str, color: str) -> None:
    """Create a small valid JPEG with a DateTimeOriginal EXIF tag."""
    from PIL import Image

    im = Image.new("RGB", (32, 32), color)
    exif = Image.Exif()
    exif[0x9003] = date  # DateTimeOriginal
    im.save(path, exif=exif)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A throwaway workspace with 3 EXIF JPEGs (one identical duplicate)."""
    monkeypatch.chdir(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()

    make_jpeg(photos / "one.jpg", "2023:05:17 10:30:45", "red")
    shutil.copy2(photos / "one.jpg", photos / "two.jpg")  # identical duplicate
    make_jpeg(photos / "three.jpg", "2022:01:01 00:00:00", "blue")

    return tmp_path


@pytest.fixture
def db_workspace(workspace):
    """A workspace with a freshly created, registered image database."""
    import sqlite3

    db_path = workspace / "cpig_database.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE images ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "md5_hash TEXT,"
            "image_hash TEXT,"
            "path TEXT UNIQUE,"
            "creation_date TEXT,"
            "tags TEXT"
            ")"
        )

    conn.close()
    from lib.cpigdb import CPigDb

    db = CPigDb(str(db_path))
    for photo in sorted((workspace / "photos").glob("*.jpg")):
        db.insert_image(str(photo))
    return workspace


def run_script(script, *args, cwd=None):
    """Run a src script in a subprocess (CLI smoke test)."""
    return subprocess.run(
        [PYTHON, str(SCRIPTS_DIR / script), *args],
        cwd=cwd or PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.fixture
def websrv_e2e(tmp_path):
    """Build an isolated web app backed by real tools and temporary photo data."""
    return _build_websrv_e2e(tmp_path, register_existing=True)


@pytest.fixture
def websrv_workflow(tmp_path):
    """Build an isolated app whose profile must be registered through the setup UI."""
    return _build_websrv_e2e(tmp_path, register_existing=False)


def _build_websrv_e2e(tmp_path, register_existing):
    from websrv.app import create_app
    from websrv.csrf import issue_csrf_token
    from websrv.profile_registry import ProfileRegistry
    from websrv.profile_setup import ProfileSetupService, UnknownSetupUserError
    from websrv.profile_tool import ProfileTool
    from websrv.runner import ToolRunner

    profile_root = tmp_path / "profiles"
    profile_root.mkdir()
    (profile_root / "configs").mkdir()
    registry = ProfileRegistry(profile_root)

    catalog_root = tmp_path / "catalogs"
    catalog_root.mkdir()
    (catalog_root / "family").mkdir()
    photo_root = tmp_path / "photos"
    photo_root.mkdir()
    photo_mount_root = photo_root / "family"
    photo_mount_root.mkdir()
    database_path = catalog_root / "family" / "library.db"
    seed_config_path = tmp_path / "seed-config.json"
    seed_config_path.write_text(
        json.dumps({
            "db_path": str(database_path),
            "images_path": str(photo_mount_root),
            "image_extensions": [".jpg", ".jpeg", ".png"],
        }),
        encoding="utf-8",
    )

    runner = ToolRunner(python_executable=PYTHON)
    database_result = runner.run(
        "create-db",
        ["--config", str(seed_config_path), "--output", "json"],
    )
    if not database_result.ok:
        pytest.fail("The temporary end-to-end database could not be initialized.")

    source_photo = tmp_path / "seed-source.jpg"
    make_jpeg(source_photo, "2023:05:17 10:30:45", "red")
    import_result = runner.run(
        "add-image",
        [
            "--config",
            str(seed_config_path),
            "--photo",
            str(source_photo),
            "--output",
            "json",
        ],
    )
    if (
        not import_result.ok
        or not isinstance(import_result.data, dict)
        or import_result.data.get("added") != 1
    ):
        pytest.fail(
            "The temporary end-to-end photo could not be imported: "
            f"{import_result.error or import_result.data}"
        )

    if register_existing:
        profile = registry.register_profile(
            display_name="Test Library",
            owner_uid=1000,
            allowed_uids=[1000],
            catalog_mount_id="test-catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="test-photos",
            photo_root_relative_path="family",
        )
        config_path = Path(profile.config_path)
        config_path.write_text(
            json.dumps({
                "db_path": str(database_path),
                "images_path": str(photo_mount_root),
                "image_extensions": [".jpg", ".jpeg", ".png"],
            }),
            encoding="utf-8",
        )
        profile_id = profile.profile_id
    else:
        (profile_root / "mounts.json").write_text(
            json.dumps({
                "schema_version": 1,
                "mounts": {
                    "test-catalogs": {
                        "kind": "catalog",
                        "root": str(catalog_root),
                    },
                    "test-photos": {
                        "kind": "photos",
                        "root": str(photo_root),
                    },
                },
            }),
            encoding="utf-8",
        )
        users = {"alice": 1000, "bob": 2000}

        def resolve_users(owner_username, allowed_usernames):
            try:
                return users[owner_username], [users[name] for name in allowed_usernames]
            except KeyError as error:
                raise UnknownSetupUserError from error

        setup_service = ProfileSetupService(
            ProfileTool(profile_root),
            is_administrator=lambda uid: uid == 1000,
            resolve_users=resolve_users,
        )
        config_path = seed_config_path
        profile_id = None

    state_roots = {
        "collections_root": tmp_path / "collections",
        "jobs_dir": tmp_path / "jobs",
        "export_dir": tmp_path / "exports",
        "staging_root": tmp_path / "staging",
    }
    for path in state_roots.values():
        path.mkdir()

    credentials = {
        ("alice", "test-password"): 1000,
        ("bob", "test-password"): 2000,
    }
    app = create_app(
        {
            "secret_key": "test-secret-key-for-websrv",
            "max_content_length": 10 * 1024 * 1024,
        },
        auth={
            "verifier": lambda username, password: credentials.get((username, password)),
        },
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(state_roots["collections_root"]),
            "profile_root": str(profile_root),
            "jobs_dir": str(state_roots["jobs_dir"]),
            "export_dir": str(state_roots["export_dir"]),
            "staging_root": str(state_roots["staging_root"]),
            **(
                {
                    "setup_service": setup_service,
                    "admin_group_check": lambda uid, _group: uid == 1000,
                }
                if not register_existing
                else {}
            ),
        },
    )

    context = SimpleNamespace(
        app=app,
        client=app.test_client(),
        profile_id=profile_id,
        config_path=config_path,
        database_path=database_path,
        photo_root=photo_root,
        photo_mount_root=photo_mount_root,
        catalog_root=catalog_root,
        credentials=credentials,
        **state_roots,
    )
    if not register_existing:
        def register_profile():
            cookie = context.client.get_cookie("photo_tools_session")
            if cookie is None:
                pytest.fail("Authenticate before registering a workflow profile.")
            csrf_token = issue_csrf_token(app.config["SECRET_KEY"], cookie.value)
            response = context.client.post(
                "/setup",
                data={
                    "csrf_token": csrf_token,
                    "mode": "register-existing",
                    "display_name": "Workflow Library",
                    "catalog_mount_id": "test-catalogs",
                    "database_relative_path": "family/library.db",
                    "photo_mount_id": "test-photos",
                    "photo_root_relative_path": "family",
                    "owner_username": "alice",
                    "allowed_usernames": "alice",
                    "confirmed": "yes",
                },
                follow_redirects=False,
            )
            if response.status_code != 302 or "/tree?profile=" not in response.headers.get("Location", ""):
                pytest.fail("The workflow profile could not be registered through setup.")
            context.profile_id = response.headers["Location"].split("profile=", 1)[1]
            context.config_path = profile_root / "configs" / f"{context.profile_id}.json"
            return context.profile_id

        context.register_profile = register_profile
    return context

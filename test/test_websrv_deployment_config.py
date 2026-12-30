"""Regression checks for the Docker deployment's data boundaries."""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_compose_requires_separate_operator_data_roots():
    compose = (PROJECT_ROOT / "websrv" / "docker-compose.yml").read_text(
        encoding="utf-8"
    )

    assert "${PHOTO_TOOLS_CATALOG_ROOT:?" in compose
    assert "${PHOTO_TOOLS_PHOTO_ROOT:?" in compose
    assert "target: /mnt/photo-data/catalogs" in compose
    assert "target: /mnt/photo-data/photos" in compose
    assert compose.count("create_host_path: false") == 2
    assert "accounts:/var/lib/photo-tools/accounts" in compose
    assert "profiles:/var/lib/photo-tools/profiles" in compose
    assert "collections:/var/lib/photo-tools/collections" in compose
    assert "home:/home" in compose


def test_compose_defaults_to_local_only_and_checks_health_as_service_user():
    compose = (PROJECT_ROOT / "websrv" / "docker-compose.yml").read_text(
        encoding="utf-8"
    )

    assert 'host_ip: "${PHOTO_TOOLS_BIND_ADDRESS:-127.0.0.1}"' in compose
    assert "/tmp:rw,noexec,nosuid,size=${PHOTO_TOOLS_TMPFS_SIZE:-1g}" in compose
    assert "--reuid=10001" in compose
    assert "/var/run/docker.sock" not in compose
    assert "/etc/passwd" not in compose
    assert "/etc/shadow" not in compose
    assert "user: \"10001:10001\"" not in compose
    assert "PHOTO_TOOLS_STRICT_HTTPS: \"true\"" in compose
    assert "PHOTO_TOOLS_LOG_FILE: stderr" in compose
    assert "PHOTO_TOOLS_THREADS: ${PHOTO_TOOLS_THREADS:-4}" in compose


def test_dockerfile_specific_ignore_excludes_local_state_and_photo_data():
    ignore_file = PROJECT_ROOT / "websrv" / "Dockerfile.dockerignore"
    assert ignore_file.is_file()
    ignored = set(ignore_file.read_text(encoding="utf-8").splitlines())

    assert ".git" in ignored
    assert ".photo_tool_env" in ignored
    assert "test/" in ignored
    assert ".env" in ignored
    assert "*.db" in ignored
    assert "*.sqlite3" in ignored
    assert "*.jpg" in ignored
    assert "*.webp" in ignored


def test_webserver_templates_and_static_assets_are_in_the_built_wheel(tmp_path):
    project_copy = tmp_path / "project"
    project_copy.mkdir()
    shutil.copy2(PROJECT_ROOT / "pyproject.toml", project_copy / "pyproject.toml")
    shutil.copytree(PROJECT_ROOT / "src", project_copy / "src")
    wheel_dir = tmp_path / "dist"
    wheel_dir.mkdir()

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
            str(project_copy),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    wheel_path = next(wheel_dir.glob("photo_tools-*.whl"))
    with zipfile.ZipFile(wheel_path) as wheel:
        contents = set(wheel.namelist())
        assert "scripts/collections_tool.py" in contents
        wheel.extractall(tmp_path / "installed")

    assert "websrv/templates/setup.html" in contents
    assert "websrv/templates/_setup_form.html" in contents
    assert "websrv/templates/admin_profiles.html" in contents
    assert "websrv/templates/no_profile.html" in contents
    assert "websrv/templates/topbar_actions.html" in contents
    assert "websrv/static/css/base.css" in contents
    assert "websrv/static/js/photo-upload.js" in contents
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from flask import Flask; "
            "from websrv.runner import ToolRunner; "
            "runner = ToolRunner(); "
            "assert runner.scripts_dir.is_dir(); "
            "assert (runner.scripts_dir / 'collections_tool.py').is_file(); "
            "app = Flask('websrv'); "
            "response = app.test_client().get('/static/js/photo-upload.js'); "
            "assert response.status_code == 200; "
            "assert b'photo-upload-trigger' in response.data",
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(tmp_path / "installed"),
        },
        capture_output=True,
        text=True,
        check=True,
    )

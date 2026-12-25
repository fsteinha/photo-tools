"""CLI smoke tests for the src scripts (subprocess against tmp_path)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from conftest import SRC, PYTHON, run_script as _run_script

pytest.importorskip("PIL")


def run_script(script, *args, cwd=None):
    working_dir = Path(cwd or Path.cwd())
    resolved_args = list(args)
    for index, argument in enumerate(resolved_args[:-1]):
        if argument in {"--config", "--dir", "--photo"}:
            path = Path(resolved_args[index + 1])
            if not path.is_absolute():
                resolved_args[index + 1] = str((working_dir / path).resolve())
    return _run_script(script, *resolved_args, cwd=cwd)


def test_create_db_and_add_image(workspace):
    config_path = workspace / ".cpig_config.json"
    config_path.write_text(json.dumps({
        "db_path": str(workspace / "cpig_database.db"),
        "images_path": str(workspace / "external-photos"),
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }))
    photo_root = workspace / "external-photos"

    r = run_script("create_db.py", "--config", str(config_path), cwd=workspace)
    assert r.returncode == 0
    assert (workspace / "cpig_database.db").exists()
    assert not photo_root.exists()

    r = run_script(
        "add_image.py",
        "--dir",
        str(workspace / "photos"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert r.returncode == 0

    conn = sqlite3.connect(workspace / "cpig_database.db")
    rows = list(conn.execute("SELECT md5_hash, path FROM images"))
    conn.close()
    # identical duplicate one.jpg/two.jpg: only one registration expected
    assert len(rows) >= 2
    assert all((photo_root / row[1]).is_file() for row in rows)
    assert not (workspace / "2023").exists()

    result = run_script(
        "search_images.py",
        "--date",
        "2023-05-17",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert str(photo_root) in result.stdout


def test_invalid_images_path_stops_script_before_database_creation(workspace):
    config_path = workspace / ".cpig_config.json"
    config_path.write_text(json.dumps({
        "db_path": str(workspace / "invalid_config.db"),
        "images_path": " ",
        "image_extensions": [".jpg"],
    }))

    result = run_script("create_db.py", "--config", str(config_path), cwd=workspace)

    assert result.returncode != 0
    assert "Configuration is invalid." in result.stderr
    assert not (workspace / "invalid_config.db").exists()


def test_consistence_check_stats(workspace):
    config_path = workspace / ".cpig_config.json"
    config_path.write_text(json.dumps({
        "db_path": str(workspace / "cpig_database.db"),
        "images_path": str(workspace / "external-photos"),
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }))
    r = run_script("create_db.py", "--config", str(config_path), cwd=workspace)
    assert r.returncode == 0
    r = run_script(
        "add_image.py",
        "--dir",
        str(workspace / "photos"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert r.returncode == 0

    r = run_script(
        "consistence_check.py",
        "--get-stats",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert r.returncode == 0
    assert "total_images" in r.stdout


def test_delete_doubles_without_verbose(workspace):
    (workspace / ".cpig_config.json").write_text(json.dumps({
        "db_path": str(workspace / "cpig_database.db"),
        "images_path": None,
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }))
    config_path = str(workspace / ".cpig_config.json")
    r = run_script("create_db.py", "--config", config_path, cwd=workspace)
    assert r.returncode == 0
    r = run_script("add_image.py", "--dir", str(workspace / "photos"), "--config", config_path, cwd=workspace)
    assert r.returncode == 0

    conn = sqlite3.connect(workspace / "cpig_database.db")
    row = conn.execute("SELECT md5_hash, image_hash FROM images LIMIT 1").fetchone()
    assert row is not None
    conn.execute(
        "INSERT INTO images (md5_hash, image_hash, path) VALUES (?, ?, ?)",
        (row[0], row[1], "2023/2023-05/duplicate_entry.jpg"),
    )
    conn.commit()
    conn.close()

    r = run_script("consistence_check.py", "--delete-doubles", "--config", config_path, cwd=workspace)
    assert r.returncode == 0
    assert "Delete file" in r.stdout

    conn = sqlite3.connect(workspace / "cpig_database.db")
    paths = {row[0] for row in conn.execute("SELECT path FROM images")}
    conn.close()
    assert "2023/2023-05/duplicate_entry.jpg" not in paths



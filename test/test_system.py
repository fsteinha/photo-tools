"""End-to-end system tests for the Photo Tools framework.

These tests drive the real CLI scripts in subprocesses against a throwaway
workspace in ``tmp_path``, exercising the full pipeline as a user would:
initialize CLI config, create a database, add images (with EXIF-based sorting into
``YYYY/YYYY-MM/``), detect and remove duplicates, and validate database
consistency. Unlike the unit tests in this folder, every test runs the
scripts as programs, not as in-process library calls.
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

from conftest import SRC, PYTHON, run_script as _run_script, make_jpeg

pytest.importorskip("PIL")

EXIF_PHOTOS = [
    ("shot_2023_05.jpg", "2023:05:17 10:30:45", "red"),
    ("shot_2023_05b.jpg", "2023:05:18 11:00:00", "blue"),
    ("shot_2022_01.jpg", "2022:01:01 00:00:00", "green"),
    ("shot_2024_12.jpg", "2024:12:31 23:59:59", "yellow"),
]


def run_script(script, *args, cwd=None):
    working_dir = Path(cwd or Path.cwd())
    resolved_args = list(args)
    for index, argument in enumerate(resolved_args[:-1]):
        if argument in {"--config", "--dir", "--photo"}:
            path = Path(resolved_args[index + 1])
            if not path.is_absolute():
                resolved_args[index + 1] = str((working_dir / path).resolve())
    return _run_script(script, *resolved_args, cwd=cwd)


def _make_no_exif_jpeg(path: Path) -> None:
    """Create a valid JPEG without EXIF data (must be skipped by add_image)."""
    from PIL import Image

    Image.new("RGB", (32, 32), "purple").save(path)


@pytest.fixture
def system_workspace(tmp_path, monkeypatch):
    """Throwaway workspace: 4 EXIF JPEGs (distinct dates/colors) + 1 without EXIF."""
    monkeypatch.chdir(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    for name, date, color in EXIF_PHOTOS:
        make_jpeg(photos / name, date, color)
    _make_no_exif_jpeg(photos / "no_exif.jpg")
    (tmp_path / ".cpig_config.json").write_text(json.dumps({
        "db_path": str(tmp_path / "cpig_database.db"),
        "images_path": None,
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }))
    return tmp_path


def _db_rows(workspace: Path):
    conn = sqlite3.connect(workspace / "cpig_database.db")
    try:
        return list(conn.execute("SELECT md5_hash, image_hash, path FROM images"))
    finally:
        conn.close()


@pytest.mark.parametrize(
    "include_images_path",
    [False, True],
    ids=["legacy-key-missing", "legacy-null"],
)
def test_create_db_and_add_sorts_by_exif(system_workspace, include_images_path):
    config_path = system_workspace / ".cpig_config.json"
    config_data = {
        "db_path": str(system_workspace / "cpig_database.db"),
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }
    if include_images_path:
        config_data["images_path"] = None
    config_path.write_text(json.dumps(config_data))

    r = run_script("create_db.py", "--config", str(config_path), cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert (system_workspace / "cpig_database.db").exists()

    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", str(config_path), cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "4 added" in r.stdout, r.stdout
    assert "1 skipped" in r.stdout, r.stdout

    # images with EXIF must be copied into YYYY/YYYY-MM/ folders
    expected_folders = {
        "2023:05:17 10:30:45": "2023/2023-05",
        "2023:05:18 11:00:00": "2023/2023-05",
        "2022:01:01 00:00:00": "2022/2022-01",
        "2024:12:31 23:59:59": "2024/2024-12",
    }
    for date_str, folder in expected_folders.items():
        assert (system_workspace / folder).is_dir(), f"missing folder {folder}"
        files = list((system_workspace / folder).glob("*.jpg"))
        assert len(files) == 1 or (len(files) == 2 and folder == "2023/2023-05"), (
            f"unexpected files in {folder}: {files}"
        )

    rows = _db_rows(system_workspace)
    assert len(rows) == 4
    for md5, img_hash, rel_path in rows:
        assert md5 and img_hash and md5 != "None"
        folder = Path(rel_path).parent.as_posix()
        assert (system_workspace / rel_path).is_file(), f"missing file {rel_path}"
        year, month = folder.split("/")
        assert month == f"{year}-{int(month.split('-')[1]):02d}"


def test_new_database_and_photo_root_cli_flow(system_workspace):
    config_path = system_workspace / "config" / ".separate-root-config.json"
    db_path = system_workspace / "cpig_database.db"
    photo_root = system_workspace / "external-photos"
    unrelated_cwd = system_workspace / "unrelated-cwd"
    unrelated_cwd.mkdir()

    result = run_script(
        "init_cli.py",
        "--config",
        str(config_path),
        "--db-path",
        str(db_path),
        "--images-path",
        str(photo_root),
        cwd=unrelated_cwd,
    )
    assert result.returncode == 0, result.stderr
    assert config_path.is_file()
    assert config_path.parent.is_dir()
    assert photo_root.is_dir()
    assert not db_path.exists()
    settings = json.loads(config_path.read_text())
    assert settings["db_path"] == str(db_path)
    assert settings["images_path"] == str(photo_root)

    result = run_script("create_db.py", "--config", str(config_path), cwd=system_workspace)
    assert result.returncode == 0, result.stderr
    assert db_path.is_file()
    assert not any(photo_root.iterdir())

    result = run_script(
        "add_image.py",
        "--dir",
        "./photos",
        "--config",
        str(config_path),
        cwd=system_workspace,
    )
    assert result.returncode == 0, result.stderr
    assert photo_root.is_dir()
    assert all(path.is_file() for path in (system_workspace / "photos").iterdir())

    rows = _db_rows(system_workspace)
    assert len(rows) == 4
    for _, _, stored_path in rows:
        assert not Path(stored_path).is_absolute()
        assert (photo_root / stored_path).is_file()
        assert not (system_workspace / stored_path).exists()

    result = run_script(
        "search_images.py",
        "--date",
        "2023-05-17",
        "--config",
        str(config_path),
        cwd=system_workspace,
    )
    assert result.returncode == 0, result.stderr
    assert str(photo_root / "2023/2023-05/2023_05_17__10_30_45.jpg") in result.stdout

    result = run_script("consistence_check.py", "--config", str(config_path), cwd=system_workspace)
    assert result.returncode == 0, result.stderr
    assert "Database is consistent." in result.stdout


def test_reimport_is_skipped(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert len(_db_rows(system_workspace)) == 4

    # adding the same directory again must skip every image (no new rows)
    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert len(_db_rows(system_workspace)) == 4


def test_double_detection_and_delete(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    # simulate a duplicate registration: same MD5, different path
    conn = sqlite3.connect(system_workspace / "cpig_database.db")
    md5 = conn.execute("SELECT md5_hash FROM images LIMIT 1").fetchone()[0]
    conn.execute(
        "INSERT INTO images (md5_hash, image_hash, path) VALUES (?, ?, ?)",
        (md5, "somehash", "2023/2023-05/simulated_double.jpg"),
    )
    conn.commit()
    conn.close()

    # duplicate must be detected
    r = run_script("consistence_check.py", "--check-doubles",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "double files found" in r.stdout, r.stdout

    # duplicate must be deletable (keeps first-registered path)
    r = run_script("consistence_check.py", "--delete-doubles",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "Delete file" in r.stdout, r.stdout

    rows = _db_rows(system_workspace)
    paths = {p for _, _, p in rows}
    assert "2023/2023-05/simulated_double.jpg" not in paths
    # the kept entry still exists and matches its md5
    assert sum(1 for m, _, _ in rows if m == md5) == 1


def test_unregistered_file_detected(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    # a stray image in the workspace root (not in the database)
    stray = system_workspace / "stray.jpg"
    make_jpeg(stray, "2025:01:01 00:00:00", "orange")

    r = run_script("consistence_check.py", "--config", "./.cpig_config.json",
                   cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "consistency check failed" in r.stdout.lower(), r.stdout


def test_lost_file_detected(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    # delete one registered file from disk
    conn = sqlite3.connect(system_workspace / "cpig_database.db")
    path = conn.execute("SELECT path FROM images LIMIT 1").fetchone()[0]
    conn.close()
    (system_workspace / path).unlink()

    r = run_script("consistence_check.py", "--config", "./.cpig_config.json",
                   cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "consistency check failed" in r.stdout.lower(), r.stdout


def test_dryrun_changes_nothing(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    r = run_script("add_image.py", "--dir", "./photos", "--dryrun",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "4 added" in r.stdout, r.stdout

    # no rows, no copied files, no directories
    assert _db_rows(system_workspace) == []
    assert not (system_workspace / "2023").exists()
    assert not (system_workspace / "2024").exists()


def test_search_and_set_tags_cli(system_workspace):
    r = run_script("create_db.py", "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    r = run_script("add_image.py", "--dir", "./photos", "--tags", "family,2023",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout

    # search by exact date: only the 2023-05-17 shot
    r = run_script("search_images.py", "--date", "2023-05-17",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "2023_05_17" in r.stdout, r.stdout
    assert "2023_05_18" not in r.stdout, r.stdout

    # search by tag
    r = run_script("search_images.py", "--tags", "family",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "4 images found" in r.stdout, r.stdout

    # set_tags by filename stem, then re-search
    r = run_script("set_tags.py", "--name", "2023_05_18__11_00_00",
                   "--tags", "vacation",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    r = run_script("search_images.py", "--tags", "vacation",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "2023_05_18" in r.stdout, r.stdout


def test_add_image_aborts_on_outdated_schema(system_workspace):
    # build a legacy (pre-1.0) database by hand
    conn = sqlite3.connect(system_workspace / "cpig_database.db")
    conn.execute(
        "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE)"
    )
    conn.commit()
    conn.close()
    config = system_workspace / ".cpig_config.json"
    config.write_text(json.dumps({
        "db_path": str(system_workspace / "cpig_database.db"),
        "image_extensions": [".jpg"],
    }))

    r = run_script("add_image.py", "--dir", "./photos",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode != 0, r.stdout
    assert "schema is outdated" in r.stdout.lower(), r.stdout

    # repair then add works
    r = run_script("consistence_check.py", "--repair",
                   "--config", "./.cpig_config.json", cwd=system_workspace)
    assert r.returncode == 0, r.stdout
    assert "repaired" in r.stdout.lower(), r.stdout

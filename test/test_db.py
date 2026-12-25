"""Unit tests for src/lib/cpigdb.py."""
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from conftest import make_jpeg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.cpigdb import CPigDb


def _md5_from_db(db):
    import sqlite3
    conn = sqlite3.connect(db.file_name)
    try:
        return conn.execute("SELECT md5_hash FROM images LIMIT 1").fetchone()[0]
    finally:
        conn.close()
@pytest.fixture
def fresh_db(tmp_path):
    db_path = tmp_path / "cpig_database.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)"
        )
    conn.close()
    return CPigDb(str(db_path))


def test_create_database(tmp_path):
    db_path = tmp_path / "new.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)")
        conn.execute("INSERT INTO images (md5_hash, image_hash, path) VALUES ('x', 'y', 'z')")
        conn.execute("SELECT count(*) FROM images")
    conn.close()
    db = CPigDb(str(db_path))
    db.create_database()
    assert db.get_error() == CPigDb.ERROR_STAT_NONE
    assert db_path.exists()


def test_missing_db_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        CPigDb(str(tmp_path / "nope.db"))


def test_insert_image_and_duplicate_skip(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    assert fresh_db.insert_image(str(photo)) is True
    assert fresh_db.insert_image(str(photo)) is False  # duplicate skipped


def test_separate_photo_root_import_dry_run_search_and_delete(fresh_db, tmp_path):
    source_dir = tmp_path / "incoming"
    source_dir.mkdir()
    photo = source_dir / "one.jpg"
    other_photo = source_dir / "two.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    make_jpeg(other_photo, "2023:05:17 10:30:45", "blue")
    photo_root = tmp_path / "external-photos"
    db = CPigDb(fresh_db.file_name, str(photo_root))

    assert db.insert_image(str(photo), dryrun=True) is True
    assert not photo_root.exists()
    assert db.list_all() == []

    assert db.insert_image(str(photo)) is True
    assert db.insert_image(str(other_photo)) is True
    stored_paths = db.list_all()
    assert len(stored_paths) == 2
    assert len(set(stored_paths)) == 2
    assert all((photo_root / path).is_file() for path in stored_paths)
    assert all(not (Path(db.db_path).parent / path).exists() for path in stored_paths)
    assert photo.exists()
    assert other_photo.exists()

    search_result = db.search()
    assert search_result["count"] == 2
    assert all(Path(path).is_relative_to(photo_root) for path in search_result["paths"])
    assert db.consistency_check() is True

    md5 = _md5_from_db(db)
    conn = sqlite3.connect(db.file_name)
    with conn:
        stored_path = conn.execute(
            "SELECT path FROM images WHERE md5_hash=?", (md5,)
        ).fetchone()[0]
    conn.close()
    full_path = photo_root / stored_path
    assert db.delete_file_entry(md5, stored_path) is True
    assert not full_path.exists()


def test_existing_legacy_files_resolve_after_configuring_photo_root(fresh_db, tmp_path):
    relative_path = Path("2023/2023-05/legacy.jpg")
    legacy_file = Path(fresh_db.db_path).parent / relative_path
    legacy_file.parent.mkdir(parents=True)
    make_jpeg(legacy_file, "2023:05:17 10:30:45", "red")
    conn = sqlite3.connect(fresh_db.file_name)
    with conn:
        conn.execute(
            "INSERT INTO images (md5_hash, image_hash, path, creation_date) "
            "VALUES (?, ?, ?, ?)",
            ("legacy-md5", "legacy-hash", relative_path.as_posix(), "2023-05-17"),
        )
    conn.close()

    configured_root = tmp_path / "external-photos"
    db = CPigDb(fresh_db.file_name, str(configured_root))

    assert db.search()["paths"] == [str(legacy_file)]
    assert db.check_lost_files() is True
    assert db.check_unregistered_files() is True
    assert not configured_root.exists()

    assert db.delete_file_entry("legacy-md5", relative_path.as_posix()) is True
    assert not legacy_file.exists()


def test_configured_photo_root_takes_precedence_over_legacy_root(fresh_db, tmp_path):
    relative_path = Path("2023/2023-05/shared.jpg")
    legacy_file = Path(fresh_db.db_path).parent / relative_path
    configured_root = tmp_path / "external-photos"
    configured_file = configured_root / relative_path
    legacy_file.parent.mkdir(parents=True)
    configured_file.parent.mkdir(parents=True)
    make_jpeg(legacy_file, "2023:05:17 10:30:45", "red")
    make_jpeg(configured_file, "2023:05:17 10:30:45", "blue")
    conn = sqlite3.connect(fresh_db.file_name)
    with conn:
        conn.execute(
            "INSERT INTO images (md5_hash, image_hash, path, creation_date) "
            "VALUES (?, ?, ?, ?)",
            ("shared-md5", "shared-hash", relative_path.as_posix(), "2023-05-17"),
        )
    conn.close()

    db = CPigDb(fresh_db.file_name, str(configured_root))

    assert db.search()["paths"] == [str(configured_file)]
    assert db.delete_file_entry("shared-md5", relative_path.as_posix()) is True
    assert not configured_file.exists()
    assert legacy_file.is_file()


def test_unregistered_files_are_found_under_configured_photo_root(fresh_db, tmp_path):
    photo_root = tmp_path / "external-photos"
    unregistered = photo_root / "2023" / "2023-05" / "unregistered.jpg"
    unregistered.parent.mkdir(parents=True)
    make_jpeg(unregistered, "2023:05:17 10:30:45", "red")
    db = CPigDb(fresh_db.file_name, str(photo_root))

    assert db.check_unregistered_files() is False
    assert db.get_unregistered_files() == [str(unregistered)]


def test_insert_unsupported_extension(fresh_db, tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("nope")
    assert fresh_db.insert_image(str(f)) is False


def test_find_doubles_by_md5(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    assert fresh_db.insert_image(str(photo)) is True
    other = tmp_path / "other.jpg"
    # copy bytes so MD5 matches but path differs
    other.write_bytes(photo.read_bytes())
    # insert bypassing the duplicate check
    with sqlite3.connect(fresh_db.file_name) as conn:
        conn.execute(
            "INSERT INTO images (md5_hash, image_hash, path) "
            "VALUES (?, ?, ?)",
            (_md5_from_db(fresh_db), "somehash", "2023/2023-05/other.jpg"),
        )
    conn.close()
    doubles = fresh_db.find_doubles_by_md5()
    assert len(doubles) == 1
    md5, paths = doubles[0]
    assert len(paths) == 2


def test_duplicate_group_keeps_first_path_and_deletes_rest(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    assert fresh_db.insert_image(str(photo)) is True
    md5 = _md5_from_db(fresh_db)
    other = tmp_path / "other.jpg"
    other.write_bytes(photo.read_bytes())
    with sqlite3.connect(fresh_db.file_name) as conn:
        conn.execute(
            "INSERT INTO images (md5_hash, image_hash, path) VALUES (?, ?, ?)",
            (md5, "samehash", "2023/2023-05/other.jpg"),
        )
    conn.close()
    doubles = fresh_db.find_doubles_by_md5()
    _, paths = doubles[0]
    keep = paths[0]
    for path in paths:
        if path == keep:
            continue
        assert fresh_db.delete_file_entry(md5, path) is True
    assert fresh_db.find_doubles_by_md5() == []


def test_delete_file_entry_removes_row(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    md5 = _md5_from_db(fresh_db)
    with closing(sqlite3.connect(fresh_db.file_name)) as conn, conn:
        stored = conn.execute("SELECT path FROM images LIMIT 1").fetchone()[0]
    assert fresh_db.delete_file_entry(md5, stored) is True
    assert fresh_db.find_photo_by_md5(md5) == []


def test_delete_file_entry_reports_filesystem_failure(fresh_db, tmp_path, monkeypatch):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    md5 = _md5_from_db(fresh_db)
    with closing(sqlite3.connect(fresh_db.file_name)) as conn, conn:
        stored = conn.execute("SELECT path FROM images LIMIT 1").fetchone()[0]

    def fail_remove(_path):
        raise OSError("permission denied")

    monkeypatch.setattr("lib.cpigdb.os.remove", fail_remove)
    assert fresh_db.delete_file_entry(md5, stored) is False
    assert fresh_db.get_error() == fresh_db.ERROR_IMAGE_PATH


def test_find_photo_by_md5(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    md5 = _md5_from_db(fresh_db)
    found = fresh_db.find_photo_by_md5(md5)
    assert len(found) == 1
    path, _ = found[0]
    assert path.startswith("2023/2023-05/")
    assert path.endswith(".jpg")


def test_is_image_in_db_by_md5(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    md5 = _md5_from_db(fresh_db)
    assert fresh_db.is_image_in_db_by_md5(md5) is True
    assert fresh_db.is_image_in_db_by_md5("0" * 32) is False


def test_consistency_check_lost_files(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    # remove the copied file to simulate a lost file
    with sqlite3.connect(fresh_db.file_name) as conn:
        row = conn.execute("SELECT path FROM images LIMIT 1").fetchone()
        stored = row[0]
    conn.close()
    os.remove(Path(fresh_db.db_path).parent / stored)
    assert fresh_db.consistency_check() is False


def test_get_stats_counts(fresh_db, tmp_path):
    photo = tmp_path / "one.jpg"
    make_jpeg(photo, "2023:05:17 10:30:45", "red")
    fresh_db.insert_image(str(photo))
    stats = fresh_db.get_stats()
    assert stats["total_images"] == 1
    assert stats["images_with_md5"] == 1
    assert stats["images_with_both_hashes"] == 1

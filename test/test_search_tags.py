"""Unit tests for search/tags and schema repair in lib.cpigdb."""
import sqlite3
import sys
from pathlib import Path

import pytest

from conftest import make_jpeg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.cpigdb import CPigDb, search_image_ids


@pytest.fixture
def populated_db(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    make_jpeg(photos / "a.jpg", "2023:05:17 10:30:45", "red")
    make_jpeg(photos / "b.jpg", "2022:01:01 00:00:00", "blue")
    make_jpeg(photos / "c.jpg", "2023:05:18 11:00:00", "green")
    db_path = tmp_path / "cpig_database.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)")
    conn.close()
    db = CPigDb(str(db_path))
    db.create_database()
    for p in sorted(photos.glob("*.jpg")):
        assert db.insert_image(str(p), tags=["family"]) is True
    return db, tmp_path


def test_insert_stores_date_and_tags(populated_db):
    db, _ = populated_db
    conn = sqlite3.connect(db.file_name)
    try:
        rows = list(conn.execute("SELECT path, creation_date, tags FROM images ORDER BY path"))
    finally:
        conn.close()
    assert len(rows) == 3
    dates = {r[1] for r in rows}
    assert dates == {"2023-05-17", "2022-01-01", "2023-05-18"}
    assert all(r[2] == "family" for r in rows)


def test_search_by_exact_date(populated_db):
    db, _ = populated_db
    result = db.search(date="2023-05-17")
    assert result["count"] == 1
    assert "2023_05_17" in result["paths"][0]


def test_search_by_range(populated_db):
    db, _ = populated_db
    result = db.search(date_from="2023-01-01", date_to="2023-12-31")
    assert result["count"] == 2


def test_search_by_tags(populated_db):
    db, _ = populated_db
    result = db.search(tags=["family"])
    assert result["count"] == 3
    result = db.search(tags=["nonexistent"])
    assert result["count"] == 0


def test_search_image_ids_preserve_filters_and_do_not_resolve_photo_files(
    populated_db,
):
    db, _ = populated_db
    with db._connect() as connection:
        image_id, stored_path = connection.execute(
            "SELECT id, path FROM images WHERE creation_date = ?",
            ("2023-05-17",),
        ).fetchone()
    db._resolve_stored_path(stored_path).unlink()

    result = search_image_ids(
        db.file_name,
        date_from="2023-05-17",
        date_to="2023-05-18",
        tags=["family"],
    )

    assert result == {"ids": [image_id, 3], "count": 2}


def test_search_excludes_rows_without_date(populated_db):
    db, _ = populated_db
    conn = sqlite3.connect(db.file_name)
    try:
        conn.execute("UPDATE images SET creation_date=NULL WHERE path LIKE '%2023_05_17%'")
        conn.commit()
    finally:
        conn.close()
    result = db.search(date="2023-05-17")
    assert result["count"] == 0


def test_set_tags_by_id(populated_db):
    db, _ = populated_db
    assert db.set_tags(1, ["vacation"]) is True
    conn = sqlite3.connect(db.file_name)
    try:
        tags = conn.execute("SELECT tags FROM images WHERE id=1").fetchone()[0]
    finally:
        conn.close()
    assert tags == "vacation"


def test_set_tags_by_name(populated_db):
    db, _ = populated_db
    assert db.set_tags("2023_05_17__10_30_45", ["x", "y"]) is True
    conn = sqlite3.connect(db.file_name)
    try:
        tags = conn.execute("SELECT tags FROM images WHERE path LIKE '%2023_05_17%'").fetchone()[0]
    finally:
        conn.close()
    assert tags == "x,y"


def test_set_tags_unknown_returns_false(populated_db):
    db, _ = populated_db
    assert db.set_tags("999_99_99__99_99_99", ["x"]) is False


def test_schema_status_and_repair(tmp_path):
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE)"
        )
        conn.execute(
            "INSERT INTO images (md5_hash, image_hash, path) VALUES ('a', 'b', "
            "'2023/2023-05/2023_05_17__10_30_45.jpg')"
        )
    conn.close()
    db = CPigDb(str(db_path))
    status = db.get_schema_status()
    assert status["ok"] is False
    assert db.repair_schema() is True
    status = db.get_schema_status()
    assert status["ok"] is True
    conn = sqlite3.connect(db_path)
    try:
        date_val = conn.execute("SELECT creation_date FROM images").fetchone()[0]
        version = conn.execute("SELECT value FROM metadata WHERE key='db_version'").fetchone()[0]
    finally:
        conn.close()
    assert date_val == "2023-05-17"
    assert version == "1.0"


def test_create_database_sets_version(tmp_path):
    db_path = tmp_path / "new.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)")
    conn.close()
    db = CPigDb(str(db_path))
    db.create_database()
    assert db.get_db_version() == "1.0"
    assert db.get_schema_status()["ok"] is True

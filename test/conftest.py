"""Shared fixtures for the Photo Tools regression tests.

The tests run the real scripts and library code against a throwaway
workspace in pytest's ``tmp_path``. They require the runtime dependencies
(Pillow, imagehash) and pytest itself — use the virtualenv created by
``install.sh`` (or any python with those packages).
"""
import shutil
import subprocess
import sys
from pathlib import Path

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

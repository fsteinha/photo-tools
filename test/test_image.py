"""Unit tests for src/lib/image.py (hashes, EXIF, creation time)."""
import sys
from pathlib import Path

import pytest

from conftest import make_jpeg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.image import CImage, CImageMD5, CImageHash, CImageExif, CImageDatetime


def test_md5_computes_hash(tmp_path):
    f = tmp_path / "a.jpg"
    make_jpeg(f, "2023:05:17 10:30:45", "red")
    md5 = CImageMD5().compute(f)
    assert isinstance(md5, str) and len(md5) == 32


def test_image_hash_computes(tmp_path):
    f = tmp_path / "a.jpg"
    make_jpeg(f, "2023:05:17 10:30:45", "red")
    h = CImageHash().compute(f)
    assert h is not None


def test_exif_extracts_datetime(tmp_path):
    f = tmp_path / "a.jpg"
    make_jpeg(f, "2023:05:17 10:30:45", "red")
    exif = CImageExif(f)
    assert exif.exif_data != -1
    assert "DateTimeOriginal" in exif.exif_data


def test_creation_time_fields(tmp_path):
    f = tmp_path / "a.jpg"
    make_jpeg(f, "2023:05:17 10:30:45", "red")
    dt = CImageDatetime(CImageExif(f))
    assert dt.year == "2023"
    assert dt.month == "05"
    assert dt.day == "17"
    assert dt.time == "10:30:45"


def test_creation_time_without_exif_is_safe(tmp_path):
    f = tmp_path / "plain.jpg"
    from PIL import Image
    Image.new("RGB", (16, 16), "red").save(f)
    dt = CImageDatetime({})
    assert dt.date_time is None
    assert dt.year is None


def test_image_requires_creation_time(tmp_path):
    f = tmp_path / "plain.jpg"
    from PIL import Image
    Image.new("RGB", (16, 16), "red").save(f)
    with pytest.raises(ValueError, match="No creation time"):
        CImage(f)


def test_image_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        CImage(tmp_path / "does-not-exist.jpg")


def test_image_copy_to_new_path(tmp_path):
    f = tmp_path / "a.jpg"
    make_jpeg(f, "2023:05:17 10:30:45", "red")
    img = CImage(f)
    new_path = tmp_path / "copy.jpg"
    assert img.copy_to_new_path(str(new_path)) is True
    assert new_path.exists()
    # second copy attempt returns False (target already exists)
    assert img.copy_to_new_path(str(new_path)) is False

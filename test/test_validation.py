"""Tests for the P6-T07 validation layer."""

import pytest

from websrv import validation as v


def test_profile_id_round_trip():
    pid = "11111111-2222-3333-4444-555555555555"
    assert v.validate_profile_id(pid) == pid


def test_profile_id_rejects_path_like():
    with pytest.raises(v.ValidationError):
        v.validate_profile_id("../outside")
    with pytest.raises(v.ValidationError):
        v.validate_profile_id("/etc/passwd")


def test_profile_id_rejects_uppercase_and_spaces():
    with pytest.raises(v.ValidationError):
        v.validate_profile_id("Bad Profile")


def test_collection_id_rejects_traversal():
    with pytest.raises(v.ValidationError):
        v.validate_collection_id("../x")


def test_job_id_pattern():
    assert v.validate_job_id("20260826T000000Z-abcdef01") == "20260826T000000Z-abcdef01"
    with pytest.raises(v.ValidationError):
        v.validate_job_id("not-a-job")


def test_image_id_positive_int():
    assert v.validate_image_id("42") == 42
    with pytest.raises(v.ValidationError):
        v.validate_image_id("0")
    with pytest.raises(v.ValidationError):
        v.validate_image_id("abc")


def test_image_id_list_bounds():
    with pytest.raises(v.ValidationError):
        v.validate_image_id_list([])
    with pytest.raises(v.ValidationError):
        v.validate_image_id_list(list(range(1, 502)))
    with pytest.raises(v.ValidationError):
        v.validate_image_id_list("not-a-list")


def test_name_and_tags_boundaries():
    assert v.validate_name("  Family BBQ  ") == "Family BBQ"
    with pytest.raises(v.ValidationError):
        v.validate_name("")
    with pytest.raises(v.ValidationError):
        v.validate_name("x" * 201)
    assert v.validate_tags("a, b , c") == ["a", "b", "c"]
    with pytest.raises(v.ValidationError):
        v.validate_tags("")
    with pytest.raises(v.ValidationError):
        v.validate_tags("a," * 200)


def test_strategy_whitelist():
    assert v.validate_strategy("date") == "date"
    with pytest.raises(v.ValidationError):
        v.validate_strategy("unknown")


def test_exact_date_validation():
    assert v.validate_date("2024-02-29") == "2024-02-29"
    for value in ("2023-02-29", "2024-2-09", "2024-02-30", "../2024-02-01"):
        with pytest.raises(v.ValidationError):
            v.validate_date(value)


def test_upload_filename_extensions():
    assert v.validate_upload_filename("photo.png") == "photo.png"
    assert v.validate_upload_filename("photo.JPEG") == "photo.JPEG"
    with pytest.raises(v.ValidationError):
        v.validate_upload_filename("photo.exe")
    with pytest.raises(v.ValidationError):
        v.validate_upload_filename("/tmp/photo.png")


def test_upload_bytes_bounds():
    data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 10
    assert v.validate_upload_bytes(data) is data
    with pytest.raises(v.ValidationError) as exc:
        v.validate_upload_bytes(b"")
    assert exc.value.code == "UPLOAD_REJECTED"
    with pytest.raises(v.ValidationError) as exc:
        v.validate_upload_bytes(b"x" * (11 * 1024 * 1024))
    assert exc.value.code == "PAYLOAD_TOO_LARGE"


def test_json_object():
    assert v.validate_json_object({"a": 1}) == {"a": 1}
    with pytest.raises(v.ValidationError):
        v.validate_json_object([1, 2])

"""JSON CLI contract tests using throwaway subprocess workspaces."""

from contextlib import closing
import json
import shutil
import sqlite3
from pathlib import Path

from conftest import run_script


def _write_config(workspace, *, db_path=None, images_path=None):
    config_path = workspace / ".json-cli-config.json"
    config_path.write_text(json.dumps({
        "db_path": db_path or str(workspace / "cpig_database.db"),
        "images_path": images_path or str(workspace / "external-photos"),
        "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
    }))
    return config_path


def _run_json(script, *args, cwd, schema_version=1):
    result = run_script(script, *args, "--output", "json", cwd=cwd)
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == schema_version
    assert result.stdout.strip()
    return result, payload


def test_json_contract_for_all_web_tools(workspace):
    config_path = _write_config(workspace)
    result, payload = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert payload == {
        "schema_version": 1,
        "ok": True,
        "data": {"created": True},
    }

    result, payload = _run_json(
        "add_image.py",
        "--dir",
        str(workspace / "photos"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["data"] == {
        "scanned": 3,
        "added": 2,
        "skipped": 1,
        "dry_run": False,
    }
    assert "Image already exists" in result.stderr

    result, payload = _run_json(
        "search_images.py",
        "--date",
        "2023-05-17",
        "--config",
        str(config_path),
        cwd=workspace,
        schema_version=2,
    )
    assert result.returncode == 0
    assert payload["ok"] is True
    with sqlite3.connect(workspace / "cpig_database.db") as connection:
        image_id = connection.execute(
            "SELECT id FROM images WHERE creation_date = ?",
            ("2023-05-17",),
        ).fetchone()[0]
    assert payload["data"] == {"ids": [image_id], "count": 1}
    assert "paths" not in payload["data"]
    assert str(workspace / "external-photos") not in result.stdout

    result, payload = _run_json(
        "search_images.py",
        "--date",
        "2000-01-01",
        "--config",
        str(config_path),
        cwd=workspace,
        schema_version=2,
    )
    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["data"] == {"ids": [], "count": 0}

    result, payload = _run_json(
        "set_tags.py",
        "--id",
        str(image_id),
        "--tags",
        "family",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert payload["data"] == {"updated": True}

    result, payload = _run_json(
        "consistence_check.py",
        "--get-stats",
        "--get-unregistered-files",
        "--check-doubles",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["data"]["consistent"] is True
    assert payload["data"]["stats"]["total_images"] == 2
    assert payload["data"]["unregistered_files"] == 0
    assert payload["data"]["doubles"]["groups"] == 0


def test_json_errors_use_envelope_and_standard_exit_codes(workspace):
    config_path = _write_config(workspace)

    result, payload = _run_json(
        "set_tags.py",
        "--name",
        "legacy-name",
        "--tags",
        "family",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 2
    assert payload["schema_version"] == 1
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"

    result, payload = _run_json(
        "search_images.py",
        "--date",
        "not-a-date",
        "--config",
        str(config_path),
        cwd=workspace,
        schema_version=2,
    )
    assert result.returncode == 2
    assert payload["schema_version"] == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"

    create_result, _ = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert create_result.returncode == 0
    result, payload = _run_json(
        "set_tags.py",
        "--id",
        "999999",
        "--tags",
        "family",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 3
    assert payload["ok"] is False
    assert payload["error"]["code"] == "IMAGE_NOT_FOUND"


def test_json_tag_update_targets_the_requested_id_with_duplicate_stems(workspace):
    config_path = _write_config(workspace)
    create_result, _ = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert create_result.returncode == 0
    with closing(
        sqlite3.connect(workspace / "cpig_database.db")
    ) as connection, connection:
        connection.executemany(
            "INSERT INTO images (path, creation_date, tags) VALUES (?, ?, ?)",
            [
                ("first/shared.jpg", "2024-01-01", "original"),
                ("second/shared.jpg", "2024-01-02", "original"),
            ],
        )

    result, payload = _run_json(
        "set_tags.py",
        "--id",
        "2",
        "--tags",
        "selected",
        "--config",
        str(config_path),
        cwd=workspace,
    )

    assert result.returncode == 0
    assert payload["data"] == {"updated": True}
    with sqlite3.connect(workspace / "cpig_database.db") as connection:
        tags_by_id = dict(
            connection.execute("SELECT id, tags FROM images ORDER BY id")
        )
    assert tags_by_id == {1: "original", 2: "selected"}


def test_json_config_and_not_found_errors_are_classified(workspace):
    config_path = workspace / "invalid-config.json"
    config_path.write_text(json.dumps({
        "db_path": str(workspace / "ignored.db"),
        "images_path": " ",
    }))
    result, payload = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 2
    assert payload["error"]["code"] == "CONFIG_INVALID"
    assert not (workspace / "ignored.db").exists()

    valid_config = _write_config(workspace, db_path=str(workspace / "missing.db"))
    result, payload = _run_json(
        "search_images.py",
        "--config",
        str(valid_config),
        cwd=workspace,
        schema_version=2,
    )
    assert result.returncode == 4
    assert payload["ok"] is False
    assert payload["error"]["code"] == "OPERATIONAL_ERROR"


def test_json_consistency_failure_returns_domain_exit_code(workspace):
    config_path = _write_config(workspace)
    create_result, _ = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert create_result.returncode == 0
    add_result, _ = _run_json(
        "add_image.py",
        "--photo",
        str(workspace / "photos" / "three.jpg"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert add_result.returncode == 0

    photo = workspace / "external-photos/2022/2022-1/2022_01_01__00_00_00.jpg"
    if not photo.exists():
        photo = next((workspace / "external-photos").rglob("*.jpg"))
    photo.unlink()
    result, payload = _run_json(
        "consistence_check.py",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 3
    assert payload["ok"] is False
    assert payload["error"]["code"] == "CONSISTENCY_FAILED"


def test_json_import_rejects_outdated_schema(workspace):
    config_path = _write_config(workspace)
    with closing(
        sqlite3.connect(workspace / "cpig_database.db")
    ) as connection, connection:
        connection.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY, md5_hash TEXT, "
            "image_hash TEXT, path TEXT UNIQUE)"
        )

    result, payload = _run_json(
        "add_image.py",
        "--dir",
        str(workspace / "photos"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 3
    assert payload["ok"] is False
    assert payload["error"]["code"] == "SCHEMA_OUTDATED"


def test_json_tools_require_existing_absolute_configs(workspace):
    missing_config = workspace / "missing" / "photo-tools.json"
    commands = [
        ("create_db.py", ()),
        ("add_image.py", ("--photo", str(workspace / "photos" / "three.jpg"))),
        ("consistence_check.py", ()),
        ("search_images.py", ()),
        ("set_tags.py", ("--id", "1", "--tags", "family")),
    ]
    for script, args in commands:
        result, payload = _run_json(
            script,
            *args,
            "--config",
            str(missing_config),
            cwd=workspace,
            schema_version=2 if script == "search_images.py" else 1,
        )
        assert result.returncode == 2
        assert payload["ok"] is False
        assert payload["error"]["code"] == "CONFIG_NOT_FOUND"
    assert not missing_config.exists()

    result = run_script(
        "create_db.py",
        "--config",
        str(missing_config),
        cwd=workspace,
    )
    assert result.returncode == 2
    assert not missing_config.exists()


def test_relative_config_and_data_paths_are_rejected(workspace):
    result = run_script(
        "create_db.py",
        "--config",
        "./relative-config.json",
        "--output",
        "json",
        cwd=workspace,
    )
    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert not (workspace / "relative-config.json").exists()

    relative_db_config = _write_config(workspace, db_path="./relative.db")
    result, payload = _run_json(
        "create_db.py",
        "--config",
        str(relative_db_config),
        cwd=workspace,
    )
    assert result.returncode == 2
    assert payload["error"]["code"] == "CONFIG_INVALID"
    assert not (workspace / "relative.db").exists()

    absolute_config = _write_config(workspace)
    _run_json("create_db.py", "--config", str(absolute_config), cwd=workspace)
    result = run_script(
        "add_image.py",
        "--dir",
        "./photos",
        "--config",
        str(absolute_config),
        "--output",
        "json",
        cwd=workspace,
    )
    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"


def test_absolute_config_paths_work_from_an_unrelated_cwd(workspace):
    config_path = _write_config(workspace)
    unrelated_cwd = workspace / "unrelated"
    unrelated_cwd.mkdir()
    create_result, _ = _run_json(
        "create_db.py",
        "--config",
        str(config_path),
        cwd=unrelated_cwd,
    )
    assert create_result.returncode == 0

    add_result, add_payload = _run_json(
        "add_image.py",
        "--photo",
        str(workspace / "photos" / "three.jpg"),
        "--config",
        str(config_path),
        cwd=unrelated_cwd,
    )
    assert add_result.returncode == 0
    assert add_payload["data"]["added"] == 1
    search_result, search_payload = _run_json(
        "search_images.py",
        "--date",
        "2022-01-01",
        "--config",
        str(config_path),
        cwd=unrelated_cwd,
        schema_version=2,
    )
    assert search_result.returncode == 0
    assert search_payload["data"]["count"] == 1


def test_json_consistency_reports_duplicate_deletion(workspace):
    config_path = _write_config(workspace)
    _run_json("create_db.py", "--config", str(config_path), cwd=workspace)
    _run_json(
        "add_image.py",
        "--photo",
        str(workspace / "photos" / "three.jpg"),
        "--config",
        str(config_path),
        cwd=workspace,
    )
    with closing(
        sqlite3.connect(workspace / "cpig_database.db")
    ) as connection, connection:
        md5_hash, image_hash, stored_path = connection.execute(
            "SELECT md5_hash, image_hash, path FROM images"
        ).fetchone()
        original_photo = workspace / "external-photos" / stored_path
        duplicate_photo = original_photo.with_name("duplicate.jpg")
        shutil.copy2(original_photo, duplicate_photo)
        duplicate_relative_path = Path(stored_path).with_name("duplicate.jpg").as_posix()
        connection.execute(
            "INSERT INTO images (md5_hash, image_hash, path) VALUES (?, ?, ?)",
            (md5_hash, image_hash, duplicate_relative_path),
        )

    result, payload = _run_json(
        "consistence_check.py",
        "--delete-doubles",
        "--config",
        str(config_path),
        cwd=workspace,
    )
    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["data"]["deleted_duplicates"] == 1
    assert not duplicate_photo.exists()

"""Subprocess tests for the local CLI setup command."""
import json
import subprocess

import pytest

from conftest import PYTHON, SRC


SETUP_SCRIPT = SRC / "scripts" / "init_cli.py"


def run_setup(config_path, db_path, images_path, cwd):
    return subprocess.run(
        [
            PYTHON,
            str(SETUP_SCRIPT),
            "--config",
            str(config_path),
            "--db-path",
            str(db_path),
            "--images-path",
            str(images_path),
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_setup_creates_config_and_directories_without_database(tmp_path):
    config_path = tmp_path / "configs" / "photo-tools.json"
    db_path = tmp_path / "catalogs" / "nested" / "library.db"
    images_path = tmp_path / "photos" / "library"
    unrelated_cwd = tmp_path / "unrelated"
    unrelated_cwd.mkdir()

    result = run_setup(config_path, db_path, images_path, unrelated_cwd)

    assert result.returncode == 0, result.stderr
    settings = json.loads(config_path.read_text())
    assert settings["db_path"] == str(db_path)
    assert settings["images_path"] == str(images_path)
    assert config_path.parent.is_dir()
    assert db_path.parent.is_dir()
    assert images_path.is_dir()
    assert not db_path.exists()

    original_config = config_path.read_bytes()
    repeated = run_setup(config_path, db_path, images_path, unrelated_cwd)

    assert repeated.returncode == 0, repeated.stderr
    assert "already matches" in repeated.stdout
    assert config_path.read_bytes() == original_config
    assert not db_path.exists()


def test_setup_leaves_existing_database_file_untouched(tmp_path):
    config_path = tmp_path / "config.json"
    db_path = tmp_path / "data" / "library.db"
    images_path = tmp_path / "photos"
    db_path.parent.mkdir()
    db_path.write_bytes(b"existing database content")

    result = run_setup(config_path, db_path, images_path, tmp_path)

    assert result.returncode == 0, result.stderr
    assert db_path.read_bytes() == b"existing database content"
    assert config_path.is_file()
    assert images_path.is_dir()


def test_setup_refuses_conflicting_existing_config_without_side_effects(tmp_path):
    config_path = tmp_path / "config.json"
    db_path = tmp_path / "database.db"
    images_path = tmp_path / "photos"
    first = run_setup(config_path, db_path, images_path, tmp_path)
    assert first.returncode == 0, first.stderr
    original_config = config_path.read_bytes()

    other_db_path = tmp_path / "other" / "database.db"
    other_images_path = tmp_path / "other" / "photos"
    result = run_setup(config_path, other_db_path, other_images_path, tmp_path)

    assert result.returncode == 2
    assert "different paths" in result.stderr
    assert config_path.read_bytes() == original_config
    assert not other_db_path.parent.exists()
    assert not other_images_path.exists()


@pytest.mark.parametrize("relative_option", ["config", "db_path", "images_path"])
def test_setup_rejects_relative_paths(tmp_path, relative_option):
    config_path = tmp_path / "config-dir" / "config.json"
    db_path = tmp_path / "database-dir" / "database.db"
    images_path = tmp_path / "photos"
    paths = {
        "config": config_path,
        "db_path": db_path,
        "images_path": images_path,
    }
    paths[relative_option] = "relative/path"

    result = run_setup(
        paths["config"],
        paths["db_path"],
        paths["images_path"],
        tmp_path,
    )

    assert result.returncode == 2
    assert not config_path.exists()
    assert not config_path.parent.exists()
    assert not db_path.parent.exists()
    assert not images_path.exists()


def test_setup_rejects_file_directory_collisions(tmp_path):
    config_path = tmp_path / "config.json"
    images_path = tmp_path / "photos"
    collision = run_setup(config_path, config_path, images_path, tmp_path)
    assert collision.returncode == 2
    assert "different files" in collision.stderr
    assert not config_path.exists()
    assert not images_path.exists()

    images_file = tmp_path / "photos-file"
    images_file.write_text("not a directory")
    invalid_root = run_setup(
        tmp_path / "other-config.json",
        tmp_path / "other.db",
        images_file,
        tmp_path,
    )
    assert invalid_root.returncode == 2
    assert "not a directory" in invalid_root.stderr
    assert images_file.read_text() == "not a directory"

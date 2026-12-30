"""Unit tests for src/lib/config.py."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.csingleton import CSingletonMeta
from lib.config import Config

SRC = Path(__file__).resolve().parent.parent / "src"


def reset_config():
    CSingletonMeta._instances.pop(Config, None)


@pytest.fixture(autouse=True)
def fresh_config():
    reset_config()
    yield
    reset_config()


def test_missing_config_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = Config(str(tmp_path / "does-not-exist.json"))
    assert cfg.db_path == str(tmp_path / "cpig_database.db")
    assert cfg.image_extensions == Config.VAL_DEFAULT_IMAGE_EXTENSIONS
    assert cfg.get_images_path() is None
    assert cfg.load_successful is False


def test_invalid_json_falls_back_to_defaults(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json")
    cfg = Config(str(bad))
    assert cfg.settings["db_path"] == str(Path.cwd() / "cpig_database.db")
    assert cfg.load_successful is False


def test_valid_config_loads(tmp_path):
    config_file = tmp_path / "cfg.json"
    config_data = {"db_path": str(tmp_path / "mydb.db"), "image_extensions": [".jpg"]}
    config_file.write_text(json.dumps(config_data))
    cfg = Config(str(config_file))
    assert cfg.db_path == str(tmp_path / "mydb.db")
    assert cfg.image_extensions == [".jpg"]
    assert cfg.get_images_path() is None
    assert cfg.load_successful is True
    assert json.loads(config_file.read_text()) == config_data


def test_default_config_path_uses_user_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = Config()
    assert cfg.path_to_cfg == str(tmp_path / ".config" / "photo-tools" / "config.json")


def test_ensure_file_creates_default_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    cfg = Config()
    cfg.ensure_file()
    path = tmp_path / ".config" / "photo-tools" / "config.json"
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["db_path"] == str(tmp_path / "cpig_database.db")
    assert data["images_path"] is None
    assert data["image_extensions"] == Config.VAL_DEFAULT_IMAGE_EXTENSIONS

    reset_config()
    reloaded = Config(str(path))
    assert reloaded.load_successful is True
    assert reloaded.get_images_path() is None


def test_ensure_file_keeps_existing_config(tmp_path):
    existing = tmp_path / "cfg.json"
    existing.write_text(json.dumps({
        "db_path": str(tmp_path / "x.db"),
        "image_extensions": [".jpg"],
    }))
    cfg = Config(str(existing))
    cfg.ensure_file()
    assert cfg.db_path == str(tmp_path / "x.db")


def test_save_and_reload_roundtrip(tmp_path):
    cfg = Config(str(tmp_path / "cfg.json"))
    cfg.make_default_config()
    cfg.db_path = str(tmp_path / "saved.db")
    cfg.images_path = str(tmp_path / "photos")
    cfg.save_config()
    assert (tmp_path / "cfg.json").exists()

    reset_config()
    cfg2 = Config(str(tmp_path / "cfg.json"))
    assert cfg2.db_path == str(tmp_path / "saved.db")
    assert cfg2.get_images_path() == str(tmp_path / "photos")


def test_save_config_can_refuse_to_overwrite(tmp_path):
    config_path = tmp_path / "cfg.json"
    config_path.write_text('{"existing": true}')
    original_content = config_path.read_text()

    cfg = Config(str(config_path))
    cfg.make_default_config()
    cfg.db_path = str(tmp_path / "database.db")
    cfg.images_path = str(tmp_path / "photos")

    with pytest.raises(FileExistsError):
        cfg.save_config(overwrite=False)

    assert config_path.read_text() == original_content


@pytest.mark.parametrize("images_path", ["/mnt/photos", "/tmp/photos"])
def test_images_path_is_preserved_on_load(tmp_path, images_path):
    config_file = tmp_path / "cfg.json"
    config_file.write_text(json.dumps({
        "db_path": str(tmp_path / "mydb.db"),
        "images_path": images_path,
        "image_extensions": [".jpg"],
    }))

    cfg = Config(str(config_file))

    assert cfg.load_successful is True
    assert cfg.get_images_path() == images_path


def test_loading_config_does_not_create_images_path(tmp_path):
    images_path = tmp_path / "photos"
    config_file = tmp_path / "cfg.json"
    config_file.write_text(json.dumps({
        "db_path": str(tmp_path / "mydb.db"),
        "images_path": str(images_path),
        "image_extensions": [".jpg"],
    }))

    cfg = Config(str(config_file))

    assert cfg.load_successful is True
    assert cfg.get_images_path() == str(images_path)
    assert not images_path.exists()


@pytest.mark.parametrize("images_path", ["", "  ", 17, [], False])
def test_invalid_images_path_is_rejected_and_cannot_fall_back(tmp_path, images_path):
    config_file = tmp_path / "invalid.json"
    config_file.write_text(json.dumps({
        "db_path": str(tmp_path / "mydb.db"),
        "images_path": images_path,
        "image_extensions": [".jpg"],
    }))

    cfg = Config(str(config_file))

    assert cfg.load_successful is False
    assert cfg.get_images_path() is None
    with pytest.raises(ValueError, match="refusing to continue with default values"):
        cfg.ensure_file()


def test_saving_invalid_images_path_fails(tmp_path):
    cfg = Config(str(tmp_path / "cfg.json"))
    cfg.make_default_config()
    cfg.images_path = " \t "

    with pytest.raises(ValueError, match="Configuration paths must be absolute"):
        cfg.save_config()


def test_relative_database_path_is_rejected(tmp_path):
    config_file = tmp_path / "relative-db.json"
    config_file.write_text(json.dumps({
        "db_path": "./mydb.db",
        "image_extensions": [".jpg"],
    }))

    cfg = Config(str(config_file))

    assert cfg.load_successful is False
    with pytest.raises(ValueError, match="Configuration is invalid"):
        Config.load_existing(str(config_file))


def test_config_cli_accepts_images_path(tmp_path):
    config_file = tmp_path / "cfg.json"
    images_path = tmp_path / "photos"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(SRC), environment.get("PYTHONPATH")])
    )

    result = subprocess.run(
        [
            sys.executable,
            str(SRC / "lib" / "config.py"),
            "--create",
            "--config",
            str(config_file),
            "--db-path",
            str(tmp_path / "database.db"),
            "--images-path",
            str(images_path),
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(config_file.read_text())["images_path"] == str(images_path)
    assert not images_path.exists()


def test_config_cli_requires_explicit_create_paths(tmp_path):
    environment = os.environ.copy()
    environment["HOME"] = str(tmp_path)
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(SRC), environment.get("PYTHONPATH")])
    )
    result = subprocess.run(
        [sys.executable, str(SRC / "lib" / "config.py")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert not (tmp_path / ".config" / "photo-tools" / "config.json").exists()

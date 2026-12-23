"""Unit tests for src/lib/config.py."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lib.csingleton import CSingletonMeta
from lib.config import Config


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
    assert cfg.db_path == Config.VAL_DEFAULT_DB_PATH
    assert cfg.image_extensions == Config.VAL_DEFAULT_IMAGE_EXTENSIONS


def test_invalid_json_falls_back_to_defaults(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json")
    cfg = Config(str(bad))
    assert cfg.settings["db_path"] == Config.VAL_DEFAULT_DB_PATH


def test_valid_config_loads(tmp_path):
    config_file = tmp_path / "cfg.json"
    config_file.write_text(json.dumps({"db_path": "./mydb.db", "image_extensions": [".jpg"]}))
    cfg = Config(str(config_file))
    assert cfg.db_path == "./mydb.db"
    assert cfg.image_extensions == [".jpg"]


def test_default_config_path_uses_user_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = Config()
    assert cfg.path_to_cfg == str(tmp_path / ".config" / "photo-tools" / "config.json")


def test_ensure_file_creates_default_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = Config()
    cfg.ensure_file()
    path = tmp_path / ".config" / "photo-tools" / "config.json"
    assert path.exists()
    data = json.loads(path.read_text())
    assert data["db_path"] == Config.VAL_DEFAULT_DB_PATH
    assert data["image_extensions"] == Config.VAL_DEFAULT_IMAGE_EXTENSIONS


def test_ensure_file_keeps_existing_config(tmp_path):
    existing = tmp_path / "cfg.json"
    existing.write_text(json.dumps({"db_path": "./x.db", "image_extensions": [".jpg"]}))
    cfg = Config(str(existing))
    cfg.ensure_file()
    assert cfg.db_path == "./x.db"


def test_save_and_reload_roundtrip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = Config(str(tmp_path / "cfg.json"))
    cfg.make_default_config()
    cfg.db_path = "./saved.db"
    cfg.save_config()
    assert (tmp_path / "cfg.json").exists()

    reset_config()
    cfg2 = Config(str(tmp_path / "cfg.json"))
    assert cfg2.db_path == "./saved.db"

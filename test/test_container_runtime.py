"""Tests for fail-closed account restoration and privilege dropping."""

import pytest

from websrv.account_admin import AccountAdminError
from websrv import container_runtime


def test_mount_inventory_is_initialized_with_the_explicit_data_roots(
    monkeypatch,
    tmp_path,
):
    profile_root = tmp_path / "profiles"
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    for path in (profile_root, catalog_root, photo_root):
        path.mkdir()
    monkeypatch.setattr(container_runtime, "_chown_service_file", lambda *_: None)

    container_runtime._initialize_mount_inventory(
        profile_root,
        catalog_root,
        photo_root,
    )

    assert (profile_root / "mounts.json").read_text(encoding="utf-8") == (
        '{"mounts": {"catalogs": {"kind": "catalog", "root": "'
        f'{catalog_root}'
        '"}, "photos": {"kind": "photos", "root": "'
        f'{photo_root}'
        '"}}, "schema_version": 1}\n'
    )
    assert (profile_root / "mounts.json").stat().st_mode & 0o777 == 0o600


def test_mount_inventory_mismatch_fails_closed(monkeypatch, tmp_path):
    profile_root = tmp_path / "profiles"
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    for path in (profile_root, catalog_root, photo_root):
        path.mkdir()
    inventory_path = profile_root / "mounts.json"
    inventory_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(container_runtime, "_chown_service_file", lambda *_: None)

    with pytest.raises(AccountAdminError, match="does not match"):
        container_runtime._initialize_mount_inventory(
            profile_root,
            catalog_root,
            photo_root,
        )


def test_service_refuses_to_start_without_an_active_admin(monkeypatch, tmp_path):
    monkeypatch.setattr(container_runtime, "_is_root", lambda: True)
    monkeypatch.setattr(container_runtime, "restore_accounts", lambda *_: None)
    monkeypatch.setattr(container_runtime, "has_administrator", lambda *_: False)

    with pytest.raises(AccountAdminError, match="No Photo Tools administrator"):
        container_runtime.serve(
            account_root=str(tmp_path / "accounts"),
            home_root=str(tmp_path / "home"),
            profile_root=str(tmp_path / "profiles"),
            collections_root=str(tmp_path / "collections"),
        )


def test_service_executes_gunicorn_after_dropping_to_service_uid(monkeypatch, tmp_path):
    monkeypatch.setattr(container_runtime, "_is_root", lambda: True)
    monkeypatch.setattr(container_runtime, "restore_accounts", lambda *_: None)
    monkeypatch.setattr(container_runtime, "has_administrator", lambda *_: True)
    monkeypatch.setattr(container_runtime, "_prepare_service_directory", lambda *_: None)
    monkeypatch.setattr(container_runtime, "_initialize_mount_inventory", lambda *_: None)
    captured = {}

    def fake_exec(command, environment):
        captured.update(program=command[0], arguments=command, environment=environment)

    monkeypatch.setattr(container_runtime, "_exec_service", fake_exec)
    runtime_home = tmp_path / "runtime-home"
    container_runtime.serve(
        account_root=str(tmp_path / "accounts"),
        home_root=str(tmp_path / "home"),
        profile_root=str(tmp_path / "profiles"),
        collections_root=str(tmp_path / "collections"),
        runtime_home=str(runtime_home),
        staging_root=str(tmp_path / "staging"),
        export_root=str(tmp_path / "exports"),
        threads=8,
    )

    assert captured["program"] == "setpriv"
    assert "--reuid=10001" in captured["arguments"]
    assert "--regid=10001" in captured["arguments"]
    assert "gunicorn" in captured["arguments"]
    assert captured["arguments"][captured["arguments"].index("--workers") + 1] == "1"
    assert captured["arguments"][captured["arguments"].index("--worker-class") + 1] == "gthread"
    assert captured["arguments"][captured["arguments"].index("--threads") + 1] == "8"
    assert captured["environment"]["HOME"] == str(runtime_home)


def test_service_rejects_multiple_workers_for_process_local_sessions():
    with pytest.raises(AccountAdminError, match="Exactly one Gunicorn worker"):
        container_runtime.serve(workers=2)

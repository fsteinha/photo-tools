"""Contract tests for the one-time init and regular Docker start scripts."""

import json
import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
INIT_SCRIPT = PROJECT_ROOT / "tools" / "init.sh"
START_SCRIPT = PROJECT_ROOT / "tools" / "start.sh"


def _environment(tmp_path, *, accounts=None, daemon_error=""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "entry = {'args': args, 'catalog_root': os.environ.get('PHOTO_TOOLS_CATALOG_ROOT'), "
        "'photo_root': os.environ.get('PHOTO_TOOLS_PHOTO_ROOT')}\n"
        "with open(os.environ['FAKE_DOCKER_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(json.dumps(entry) + '\\n')\n"
        "if args and args[0] == 'info':\n"
        "    error = os.environ.get('FAKE_DOCKER_INFO_ERROR', '')\n"
        "    if error:\n"
        "        print(error, file=sys.stderr)\n"
        "        raise SystemExit(1)\n"
        "    print('29.10.2')\n"
        "elif args[:2] == ['compose', 'version']:\n"
        "    if os.environ.get('FAKE_COMPOSE_UNAVAILABLE') == 'true':\n"
        "        print('Compose plugin unavailable', file=sys.stderr)\n"
        "        raise SystemExit(1)\n"
        "    print('Docker Compose version v2.30.0')\n"
        "elif 'run' in args and 'list' in args:\n"
        "    print(os.environ['FAKE_DOCKER_ACCOUNTS'])\n"
        "elif 'ps' in args and '-q' in args:\n"
        "    print('temporary-container-id')\n"
        "elif 'port' in args:\n"
        "    mapping = os.environ.get('FAKE_DOCKER_PORT', '')\n"
        "    if not mapping:\n"
        "        print('No host port is published for web:8000', file=sys.stderr)\n"
        "        raise SystemExit(1)\n"
        "    print(mapping)\n"
        "elif args and args[0] == 'inspect':\n"
        "    print('healthy')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    docker.chmod(0o700)

    home = tmp_path / "home"
    home.mkdir()
    log_path = tmp_path / "docker-calls.jsonl"
    environment = dict(os.environ)
    environment.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "FAKE_DOCKER_LOG": str(log_path),
            "FAKE_DOCKER_INFO_ERROR": daemon_error,
            "FAKE_COMPOSE_UNAVAILABLE": "false",
            "FAKE_DOCKER_PORT": "127.0.0.1:8000",
            "FAKE_DOCKER_ACCOUNTS": json.dumps(
                accounts
                if accounts is not None
                else [{"username": "alice", "administrator": True, "active": True}]
            ),
        }
    )
    environment.pop("PHOTO_TOOLS_CATALOG_ROOT", None)
    environment.pop("PHOTO_TOOLS_PHOTO_ROOT", None)
    environment.pop("PHOTO_TOOLS_COMPOSE_FILE", None)
    environment.pop("PHOTO_TOOLS_COMPOSE_PROJECT", None)
    environment.pop("PHOTO_TOOLS_START_STATE_FILE", None)
    return environment, log_path


def _calls(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


def _run_init(environment, *args):
    return subprocess.run(
        ["/bin/bash", str(INIT_SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        env=environment,
        timeout=15,
        check=False,
    )


def _run_init_interactive(environment, response, *args):
    command = ["/bin/bash", str(INIT_SCRIPT), *map(str, args)]
    master_fd, slave_fd = pty.openpty()
    process = subprocess.Popen(
        command,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        env=environment,
        close_fds=True,
    )
    os.close(slave_fd)
    output = bytearray()
    deadline = time.monotonic() + 15
    try:
        os.write(master_fd, response.encode())
        while True:
            ready, _, _ = select.select([master_fd], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
            if process.poll() is not None and not ready:
                break
            if time.monotonic() >= deadline:
                process.kill()
                raise TimeoutError("Interactive init did not finish.")
        return subprocess.CompletedProcess(
            command,
            process.wait(timeout=1),
            output.decode(errors="replace"),
            output.decode(errors="replace"),
        )
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(master_fd)


def _run_start(environment, *args):
    return subprocess.run(
        ["/bin/bash", str(START_SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        env=environment,
        timeout=15,
        check=False,
    )


def _compose_calls(calls, *needles):
    return [
        entry
        for entry in calls
        if entry["args"][:1] == ["compose"]
        and all(needle in entry["args"] for needle in needles)
    ]


def test_existing_deployment_init_and_start_reuse_project_and_roots(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "catalog root"
    photo_root = tmp_path / "photo root"
    catalog_root.mkdir()
    photo_root.mkdir()
    (catalog_root / "keep.db").write_text("existing catalog", encoding="utf-8")
    (photo_root / "keep.jpg").write_text("existing photo", encoding="utf-8")
    compose_file = tmp_path / "custom compose.yml"
    compose_file.write_text("services:\n  web: {}\n", encoding="utf-8")
    state_file = tmp_path / "private config" / "deployment.json"

    initialized = _run_init(
        environment,
        "--catalog-root",
        catalog_root,
        "--photo-root",
        photo_root,
        "--compose-file",
        compose_file,
        "--project-name",
        "photo",
        "--state-file",
        state_file,
    )

    assert initialized.returncode == 0, initialized.stderr
    settings = json.loads(state_file.read_text(encoding="utf-8"))
    assert settings == {
        "schema_version": 1,
        "compose_file": str(compose_file.resolve()),
        "project_name": "photo",
        "catalog_root": str(catalog_root.resolve()),
        "photo_root": str(photo_root.resolve()),
    }
    assert state_file.stat().st_mode & 0o777 == 0o600
    assert state_file.parent.stat().st_mode & 0o777 == 0o700
    assert compose_file.read_text(encoding="utf-8") == "services:\n  web: {}\n"
    assert (catalog_root / "keep.db").read_text(encoding="utf-8") == "existing catalog"
    assert (photo_root / "keep.jpg").read_text(encoding="utf-8") == "existing photo"
    init_calls = _calls(log_path)
    assert _compose_calls(init_calls, "--project-name", "photo", "up")
    assert _compose_calls(init_calls, "--project-name", "photo", "build")
    assert not _compose_calls(init_calls, "bootstrap")

    environment["PHOTO_TOOLS_CATALOG_ROOT"] = str(tmp_path / "wrong catalog")
    environment["PHOTO_TOOLS_PHOTO_ROOT"] = str(tmp_path / "wrong photos")
    environment["FAKE_DOCKER_PORT"] = "0.0.0.0:18080"
    started = _run_start(environment, "--state-file", state_file)

    assert started.returncode == 0, started.stderr
    start_calls = _calls(log_path)[len(init_calls) :]
    starts = _compose_calls(start_calls, "--file", str(compose_file.resolve()), "--project-name", "photo", "up")
    assert len(starts) == 1
    builds = _compose_calls(
        start_calls,
        "--file",
        str(compose_file.resolve()),
        "--project-name",
        "photo",
        "build",
        "web",
    )
    assert len(builds) == 1
    assert "--build" not in starts[0]["args"]
    assert builds[0]["catalog_root"] == str(catalog_root.resolve())
    assert builds[0]["photo_root"] == str(photo_root.resolve())
    assert starts[0]["catalog_root"] == str(catalog_root.resolve())
    assert starts[0]["photo_root"] == str(photo_root.resolve())
    assert "Photo Tools is healthy." in started.stdout
    assert "Open in your browser: http://localhost:18080" in started.stdout

    environment["FAKE_DOCKER_PORT"] = ""
    without_published_port = _run_start(environment, "--state-file", state_file)
    assert without_published_port.returncode != 0
    assert "browser URL could not be determined" in without_published_port.stderr


def test_fresh_data_root_init_bootstraps_and_start_uses_default_state(tmp_path):
    environment, log_path = _environment(tmp_path, accounts=[])
    data_root = tmp_path / "fresh data"

    initialized = _run_init_interactive(
        environment,
        "photo-admin\n",
        "--data-root",
        data_root,
        "--project-name",
        "fresh-photo",
    )

    assert initialized.returncode == 0, initialized.stdout
    assert (data_root / "catalogs").is_dir()
    assert (data_root / "photos").is_dir()
    state_file = tmp_path / "config" / "photo-tools" / "start.json"
    settings = json.loads(state_file.read_text(encoding="utf-8"))
    assert settings["catalog_root"] == str((data_root / "catalogs").resolve())
    assert settings["photo_root"] == str((data_root / "photos").resolve())
    assert "password" not in state_file.read_text(encoding="utf-8").lower()
    calls = _calls(log_path)
    assert _compose_calls(calls, "bootstrap")
    assert _compose_calls(calls, "--project-name", "fresh-photo", "up")

    started = _run_start(environment)

    assert started.returncode == 0, started.stderr
    assert _compose_calls(_calls(log_path), "--project-name", "fresh-photo", "up")


def test_custom_compose_and_state_file_select_separate_deployment(tmp_path):
    environment, log_path = _environment(tmp_path)
    data_root = tmp_path / "custom deployment data"
    compose_file = tmp_path / "other-compose.yml"
    compose_file.write_text("services:\n  web: {}\n", encoding="utf-8")
    state_file = tmp_path / "test-state.json"

    initialized = _run_init(
        environment,
        "--data-root",
        data_root,
        "--compose-file",
        compose_file,
        "--project-name",
        "photo-test",
        "--state-file",
        state_file,
        "--no-build",
    )
    assert initialized.returncode == 0, initialized.stderr
    assert not (tmp_path / "config" / "photo-tools" / "start.json").exists()

    started = _run_start(environment, "--state-file", state_file, "--no-build")

    assert started.returncode == 0, started.stderr
    matching = _compose_calls(
        _calls(log_path),
        "--file",
        str(compose_file.resolve()),
        "--project-name",
        "photo-test",
        "up",
    )
    assert len(matching) == 2
    assert all("--build" not in entry["args"] for entry in matching)
    assert not _compose_calls(_calls(log_path), "--file", str(compose_file.resolve()), "build")


def test_fresh_explicit_roots_preserve_contents_and_bootstrap(tmp_path):
    environment, log_path = _environment(tmp_path, accounts=[])
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()
    (catalog_root / "existing.db").write_text("keep catalog", encoding="utf-8")
    (photo_root / "existing.jpg").write_text("keep photo", encoding="utf-8")

    initialized = _run_init_interactive(
        environment,
        "photo-admin\n",
        "--catalog-root",
        catalog_root,
        "--photo-root",
        photo_root,
    )

    assert initialized.returncode == 0, initialized.stdout
    settings = json.loads(
        (tmp_path / "config" / "photo-tools" / "start.json").read_text(encoding="utf-8")
    )
    assert settings["catalog_root"] == str(catalog_root.resolve())
    assert settings["photo_root"] == str(photo_root.resolve())
    assert (catalog_root / "existing.db").read_text(encoding="utf-8") == "keep catalog"
    assert (photo_root / "existing.jpg").read_text(encoding="utf-8") == "keep photo"
    assert _compose_calls(_calls(log_path), "bootstrap")


def test_explicit_roots_do_not_create_missing_directories_or_save_state(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "missing catalogs"
    photo_root = tmp_path / "missing photos"
    state_file = tmp_path / "state.json"

    result = _run_init(
        environment,
        "--catalog-root",
        catalog_root,
        "--photo-root",
        photo_root,
        "--state-file",
        state_file,
    )

    assert result.returncode != 0
    assert "must already exist" in result.stderr
    assert not catalog_root.exists()
    assert not photo_root.exists()
    assert not state_file.exists()
    assert not _compose_calls(_calls(log_path), "config")
    assert not _compose_calls(_calls(log_path), "build")
    assert not _compose_calls(_calls(log_path), "run")
    assert not _compose_calls(_calls(log_path), "up")


def test_init_checks_docker_daemon_before_creating_roots_or_saving_state(tmp_path):
    environment, log_path = _environment(tmp_path)
    environment["FAKE_DOCKER_INFO_ERROR"] = (
        "Cannot connect to the Docker daemon at unix:///var/run/docker.sock: "
        "No such file or directory"
    )
    data_root = tmp_path / "not-created"
    state_file = tmp_path / "state.json"

    result = _run_init(
        environment,
        "--data-root",
        data_root,
        "--state-file",
        state_file,
    )

    assert result.returncode != 0
    assert "Docker Engine is not reachable" in result.stderr
    assert "Check that the daemon is running" in result.stderr
    assert not data_root.exists()
    assert not state_file.exists()
    calls = _calls(log_path)
    assert any(entry["args"][0] == "info" for entry in calls)
    assert not _compose_calls(calls, "build")
    assert not _compose_calls(calls, "up")


def test_start_reports_missing_or_insecure_state_without_touching_docker(tmp_path):
    environment, log_path = _environment(tmp_path)
    missing = _run_start(environment)

    assert missing.returncode != 0
    assert "Run bash tools/init.sh first" in missing.stderr
    assert not _calls(log_path)

    state_file = tmp_path / "insecure.json"
    state_file.write_text("{}", encoding="utf-8")
    state_file.chmod(0o644)
    insecure = _run_start(environment, "--state-file", state_file)

    assert insecure.returncode != 0
    assert "not be accessible" in insecure.stderr
    assert not _calls(log_path)


def test_start_rejects_malformed_missing_root_and_unavailable_compose(tmp_path):
    environment, log_path = _environment(tmp_path)
    state_file = tmp_path / "deployment.json"
    state_file.write_text("{", encoding="utf-8")
    state_file.chmod(0o600)
    malformed = _run_start(environment, "--state-file", state_file)
    assert malformed.returncode != 0
    assert "unreadable or malformed" in malformed.stderr
    assert not _calls(log_path)

    compose_file = tmp_path / "compose.yml"
    compose_file.write_text("services:\n  web: {}\n", encoding="utf-8")
    settings = {
        "schema_version": 1,
        "compose_file": str(compose_file),
        "project_name": "photo-test",
        "catalog_root": str(tmp_path / "missing catalogs"),
        "photo_root": str(tmp_path / "missing photos"),
    }
    state_file.write_text(json.dumps(settings), encoding="utf-8")
    missing_root = _run_start(environment, "--state-file", state_file)
    assert missing_root.returncode != 0
    assert "saved catalog/photo directory is unavailable" in missing_root.stderr
    assert not _calls(log_path)

    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()
    settings["catalog_root"] = str(catalog_root)
    settings["photo_root"] = str(photo_root)
    state_file.write_text(json.dumps(settings), encoding="utf-8")
    environment["FAKE_COMPOSE_UNAVAILABLE"] = "true"
    unavailable = _run_start(environment, "--state-file", state_file)
    assert unavailable.returncode != 0
    assert "Docker Compose v2 is unavailable" in unavailable.stderr
    assert not _compose_calls(_calls(log_path), "up")


def test_start_daemon_failure_is_actionable_and_does_not_attempt_privilege_changes(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()
    compose_file = tmp_path / "compose.yml"
    compose_file.write_text("services:\n  web: {}\n", encoding="utf-8")
    state_file = tmp_path / "private" / "state.json"
    initialized = _run_init(
        environment,
        "--catalog-root",
        catalog_root,
        "--photo-root",
        photo_root,
        "--compose-file",
        compose_file,
        "--state-file",
        state_file,
    )
    assert initialized.returncode == 0, initialized.stderr

    log_path.write_text("", encoding="utf-8")
    environment["FAKE_DOCKER_INFO_ERROR"] = "Cannot connect to the Docker daemon"
    failed_start = _run_start(environment, "--state-file", state_file)

    assert failed_start.returncode != 0
    assert "Start Docker using the host service manager or Docker Desktop" in failed_start.stderr
    assert "does not use sudo" in failed_start.stderr
    assert not _compose_calls(_calls(log_path), "up")
    assert not any(entry["args"][0] in ("sudo", "systemctl") for entry in _calls(log_path))

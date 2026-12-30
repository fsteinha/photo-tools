"""Contract tests for the Docker setup script using a command double."""

import json
import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETUP_SCRIPT = PROJECT_ROOT / "websrv" / "docker-setup.sh"


def _environment(
    tmp_path,
    *,
    accounts=None,
    health="healthy",
    docker_info_error="",
    docker_group_exists=True,
    user_groups="photo-test",
    process_groups="photo-test",
    sudo_status=0,
):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['FAKE_DOCKER_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(json.dumps(args) + '\\n')\n"
        "if args and args[0] == 'info':\n"
        "    error = os.environ.get('FAKE_DOCKER_INFO_ERROR', '')\n"
        "    if error:\n"
        "        print(error, file=sys.stderr)\n"
        "        sys.exit(1)\n"
        "    print('29.10.2')\n"
        "elif 'version' in args:\n"
        "    print('Docker Compose version v2.30.0')\n"
        "elif 'run' in args and 'list' in args:\n"
        "    print(os.environ['FAKE_DOCKER_ACCOUNTS'])\n"
        "elif 'ps' in args and '-q' in args:\n"
        "    print('temporary-container-id')\n"
        "elif args and args[0] == 'inspect':\n"
        "    print(os.environ['FAKE_DOCKER_HEALTH'])\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    docker.chmod(0o700)
    getent = bin_dir / "getent"
    getent.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "if sys.argv[1:] == ['group', 'docker'] and os.environ['FAKE_DOCKER_GROUP_EXISTS'] == 'true':\n"
        "    print('docker:x:999:')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(2)\n",
        encoding="utf-8",
    )
    getent.chmod(0o700)
    fake_id = bin_dir / "id"
    fake_id.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "username = os.environ['FAKE_DOCKER_USERNAME']\n"
        "if sys.argv[1:] == ['-un']:\n"
        "    print(username)\n"
        "elif sys.argv[1:] == ['-nG', username]:\n"
        "    print(os.environ['FAKE_DOCKER_USER_GROUPS'])\n"
        "elif sys.argv[1:] == ['-nG']:\n"
        "    print(os.environ['FAKE_DOCKER_PROCESS_GROUPS'])\n"
        "else:\n"
        "    raise SystemExit(1)\n",
        encoding="utf-8",
    )
    fake_id.chmod(0o700)
    sudo = bin_dir / "sudo"
    sudo.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "with open(os.environ['FAKE_SUDO_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "raise SystemExit(int(os.environ['FAKE_SUDO_STATUS']))\n",
        encoding="utf-8",
    )
    sudo.chmod(0o700)
    log_path = tmp_path / "docker-calls.jsonl"
    sudo_log_path = tmp_path / "sudo-calls.jsonl"
    environment = dict(os.environ)
    environment.pop("SUDO_ASKPASS", None)
    environment.update({
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_DOCKER_LOG": str(log_path),
        "FAKE_DOCKER_INFO_ERROR": docker_info_error,
        "FAKE_DOCKER_GROUP_EXISTS": "true" if docker_group_exists else "false",
        "FAKE_DOCKER_USERNAME": "photo-test",
        "FAKE_DOCKER_USER_GROUPS": user_groups,
        "FAKE_DOCKER_PROCESS_GROUPS": process_groups,
        "FAKE_SUDO_LOG": str(sudo_log_path),
        "FAKE_SUDO_STATUS": str(sudo_status),
        "FAKE_DOCKER_ACCOUNTS": json.dumps(accounts if accounts is not None else [
            {"username": "alice", "administrator": True, "active": True}
        ]),
        "FAKE_DOCKER_HEALTH": health,
    })
    return environment, log_path


def _setup_command(tmp_path, *extra_args, data_root=None, root_args=None, build=False):
    if root_args is not None:
        selected_root_args = list(root_args)
    elif data_root is None:
        catalog_root = tmp_path / "catalogs"
        photo_root = tmp_path / "photos"
        catalog_root.mkdir(exist_ok=True)
        photo_root.mkdir(exist_ok=True)
        selected_root_args = ["--catalog-root", str(catalog_root), "--photo-root", str(photo_root)]
    else:
        selected_root_args = ["--data-root", str(data_root)]
    compose_file = tmp_path / "compose.yml"
    compose_file.write_text("services: {}\n", encoding="utf-8")
    command = [
        str(SETUP_SCRIPT),
        *selected_root_args,
        "--compose-file",
        str(compose_file),
        "--project-name",
        "phase10-test",
        "--health-timeout",
        "2",
        *extra_args,
    ]
    if not build:
        command.append("--no-build")
    return command


def _run_setup(tmp_path, environment, *extra_args, data_root=None, root_args=None, build=False):
    return subprocess.run(
        _setup_command(
            tmp_path,
            *extra_args,
            data_root=data_root,
            root_args=root_args,
            build=build,
        ),
        capture_output=True,
        text=True,
        env=environment,
        timeout=10,
        check=False,
    )


def _run_setup_interactive(tmp_path, environment, response, *extra_args, data_root=None):
    command = _setup_command(tmp_path, *extra_args, data_root=data_root)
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
    deadline = time.monotonic() + 10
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
                raise TimeoutError("The interactive setup did not finish.")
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


def _calls(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


def _sudo_calls(environment):
    log_path = Path(environment["FAKE_SUDO_LOG"])
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


def test_setup_reuses_active_admin_and_waits_for_healthy_service(tmp_path):
    environment, log_path = _environment(tmp_path)

    result = _run_setup(tmp_path, environment)

    assert result.returncode == 0, result.stderr
    calls = _calls(log_path)
    assert any("config" in call for call in calls)
    assert any("run" in call and "list" in call for call in calls)
    assert any("up" in call and "-d" in call for call in calls)
    assert not any("bootstrap" in call for call in calls)


def test_setup_uses_shared_build_script_when_building_is_enabled(tmp_path):
    environment, log_path = _environment(tmp_path)

    result = _run_setup(tmp_path, environment, build=True)

    assert result.returncode == 0, result.stderr
    builds = [call for call in _calls(log_path) if "build" in call]
    assert len(builds) == 1
    assert builds[0][-2:] == ["build", "web"]
    assert "Photo Tools is healthy." in result.stdout


def test_setup_creates_catalog_and_photo_roots_under_data_root(tmp_path):
    environment, _ = _environment(tmp_path)
    data_root = tmp_path / "new-data-root"

    result = _run_setup(tmp_path, environment, data_root=data_root)

    assert result.returncode == 0, result.stderr
    assert (data_root / "catalogs").is_dir()
    assert (data_root / "photos").is_dir()
    assert {path.name for path in data_root.iterdir()} == {"catalogs", "photos"}


def test_setup_data_root_rerun_preserves_existing_contents(tmp_path):
    environment, _ = _environment(tmp_path)
    data_root = tmp_path / "data-root"
    catalogs = data_root / "catalogs"
    photos = data_root / "photos"
    catalogs.mkdir(parents=True)
    photos.mkdir()
    catalog_marker = catalogs / "keep.txt"
    photo_marker = photos / "keep.txt"
    catalog_marker.write_text("catalog data", encoding="utf-8")
    photo_marker.write_text("photo data", encoding="utf-8")

    first_result = _run_setup(tmp_path, environment, data_root=data_root)
    second_result = _run_setup(tmp_path, environment, data_root=data_root)

    assert first_result.returncode == 0, first_result.stderr
    assert second_result.returncode == 0, second_result.stderr
    assert catalog_marker.read_text(encoding="utf-8") == "catalog data"
    assert photo_marker.read_text(encoding="utf-8") == "photo data"


def test_setup_data_root_rejects_symlinked_child(tmp_path):
    environment, log_path = _environment(tmp_path)
    data_root = tmp_path / "data-root"
    outside = tmp_path / "outside"
    data_root.mkdir()
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("outside data", encoding="utf-8")
    (data_root / "catalogs").symlink_to(outside, target_is_directory=True)

    result = _run_setup(tmp_path, environment, data_root=data_root)

    assert result.returncode != 0
    assert "must not be a symlink" in result.stderr
    assert marker.read_text(encoding="utf-8") == "outside data"
    assert not any("config" in call for call in _calls(log_path))


def test_setup_data_root_rejects_non_directory_child(tmp_path):
    environment, log_path = _environment(tmp_path)
    data_root = tmp_path / "data-root"
    data_root.mkdir()
    (data_root / "photos").write_text("not a directory", encoding="utf-8")

    result = _run_setup(tmp_path, environment, data_root=data_root)

    assert result.returncode != 0
    assert "exists but is not a directory" in result.stderr
    assert not any("config" in call for call in _calls(log_path))


def test_setup_data_root_rejects_filesystem_root_target(tmp_path):
    environment, log_path = _environment(tmp_path)
    root_link = tmp_path / "filesystem-root"
    root_link.symlink_to("/", target_is_directory=True)

    result = _run_setup(tmp_path, environment, data_root=root_link)

    assert result.returncode != 0
    assert "filesystem root cannot be used" in result.stderr
    assert not any("config" in call for call in _calls(log_path))


def test_setup_explicit_roots_require_both_directories_to_exist(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "missing-catalogs"
    photo_root = tmp_path / "missing-photos"

    result = _run_setup(
        tmp_path,
        environment,
        root_args=["--catalog-root", str(catalog_root), "--photo-root", str(photo_root)],
    )

    assert result.returncode != 0
    assert "must already exist" in result.stderr
    assert not catalog_root.exists()
    assert not photo_root.exists()
    assert not any("config" in call for call in _calls(log_path))


def test_setup_explicit_roots_rejects_incomplete_pair(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    catalog_root.mkdir()

    result = _run_setup(
        tmp_path,
        environment,
        root_args=["--catalog-root", str(catalog_root)],
    )

    assert result.returncode != 0
    assert "Set --photo-root" in result.stderr
    assert not any("config" in call for call in _calls(log_path))


def test_setup_rejects_combining_data_root_and_explicit_roots(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()

    result = _run_setup(
        tmp_path,
        environment,
        "--data-root",
        str(tmp_path / "data-root"),
        root_args=["--catalog-root", str(catalog_root), "--photo-root", str(photo_root)],
    )

    assert result.returncode != 0
    assert "cannot be combined" in result.stderr
    assert not (tmp_path / "data-root").exists()
    assert not any("config" in call for call in _calls(log_path))


def test_setup_rejects_data_root_when_environment_roots_are_set(tmp_path):
    environment, log_path = _environment(tmp_path)
    environment["PHOTO_TOOLS_CATALOG_ROOT"] = str(tmp_path / "catalogs")
    environment["PHOTO_TOOLS_PHOTO_ROOT"] = str(tmp_path / "photos")
    data_root = tmp_path / "data-root"

    result = _run_setup(tmp_path, environment, data_root=data_root)

    assert result.returncode != 0
    assert "cannot be combined" in result.stderr
    assert not data_root.exists()
    assert not any("config" in call for call in _calls(log_path))


def test_setup_rejects_data_root_with_legacy_create_flag(tmp_path):
    environment, log_path = _environment(tmp_path)
    data_root = tmp_path / "data-root"

    result = _run_setup(
        tmp_path,
        environment,
        "--create-data-roots",
        data_root=data_root,
    )

    assert result.returncode != 0
    assert "cannot be combined with --create-data-roots" in result.stderr
    assert not data_root.exists()
    assert not any("config" in call for call in _calls(log_path))


def test_setup_legacy_create_data_roots_still_works(tmp_path):
    environment, _ = _environment(tmp_path)
    catalog_root = tmp_path / "legacy-catalogs"
    photo_root = tmp_path / "legacy-photos"

    result = _run_setup(
        tmp_path,
        environment,
        "--create-data-roots",
        root_args=["--catalog-root", str(catalog_root), "--photo-root", str(photo_root)],
    )

    assert result.returncode == 0, result.stderr
    assert catalog_root.is_dir()
    assert photo_root.is_dir()


def test_setup_explicit_roots_leave_existing_contents_unchanged(tmp_path):
    environment, _ = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()
    catalog_marker = catalog_root / "keep.txt"
    photo_marker = photo_root / "keep.txt"
    catalog_marker.write_text("catalog data", encoding="utf-8")
    photo_marker.write_text("photo data", encoding="utf-8")

    result = _run_setup(
        tmp_path,
        environment,
        root_args=["--catalog-root", str(catalog_root), "--photo-root", str(photo_root)],
    )

    assert result.returncode == 0, result.stderr
    assert catalog_marker.read_text(encoding="utf-8") == "catalog data"
    assert photo_marker.read_text(encoding="utf-8") == "photo data"


def test_setup_accepts_existing_roots_from_environment(tmp_path):
    environment, _ = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    catalog_root.mkdir()
    photo_root.mkdir()
    environment["PHOTO_TOOLS_CATALOG_ROOT"] = str(catalog_root)
    environment["PHOTO_TOOLS_PHOTO_ROOT"] = str(photo_root)

    result = _run_setup(tmp_path, environment, root_args=[])

    assert result.returncode == 0, result.stderr


def test_setup_help_describes_directory_modes(tmp_path):
    result = subprocess.run(
        [str(SETUP_SCRIPT), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--data-root DIR" in result.stdout
    assert "--catalog-root DIR" in result.stdout
    assert "--photo-root DIR" in result.stdout
    assert "--create-data-roots" in result.stdout
    assert "interactive confirmation" in result.stdout


def test_setup_permission_denial_noninteractive_fails_before_side_effects(tmp_path):
    environment, log_path = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
    )
    data_root = tmp_path / "data-root"

    result = _run_setup(tmp_path, environment, data_root=data_root)

    assert result.returncode != 0
    assert "interactive terminal" in result.stderr
    assert "root-equivalent" in result.stderr
    assert not data_root.exists()
    assert not _sudo_calls(environment)
    assert not any(any(arg in call for arg in ("config", "build", "up")) for call in _calls(log_path))


def test_setup_permission_denial_decline_makes_no_changes(tmp_path):
    environment, log_path = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
    )
    data_root = tmp_path / "data-root"

    result = _run_setup_interactive(tmp_path, environment, "n\n", data_root=data_root)

    assert result.returncode != 0
    assert "Would you like to add" in result.stderr
    assert "No changes made" in result.stderr
    assert not data_root.exists()
    assert not _sudo_calls(environment)
    assert not any(any(arg in call for arg in ("config", "build", "up")) for call in _calls(log_path))


def test_setup_permission_denial_approval_adds_group_and_stops(tmp_path):
    environment, log_path = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
    )
    data_root = tmp_path / "data-root"

    result = _run_setup_interactive(tmp_path, environment, "y\n", data_root=data_root)

    assert result.returncode != 0
    assert "root-equivalent" in result.stderr
    assert "Log out and back in" in result.stdout
    assert _sudo_calls(environment) == [["usermod", "-aG", "docker", "photo-test"]]
    assert not data_root.exists()
    assert not any(any(arg in call for arg in ("config", "build", "up")) for call in _calls(log_path))


def test_setup_permission_denial_uses_askpass_when_configured(tmp_path):
    environment, _ = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
    )
    environment["SUDO_ASKPASS"] = "/tmp/configured-askpass"

    result = _run_setup_interactive(tmp_path, environment, "y\n", data_root=tmp_path / "data-root")

    assert result.returncode != 0
    assert _sudo_calls(environment) == [["-A", "usermod", "-aG", "docker", "photo-test"]]


def test_setup_permission_denial_already_group_member_requires_new_login(tmp_path):
    environment, _ = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
        user_groups="photo-test docker",
    )

    result = _run_setup_interactive(tmp_path, environment, "", data_root=tmp_path / "data-root")

    assert result.returncode != 0
    assert "already in the docker group" in result.stderr
    assert "newgrp docker" in result.stderr
    assert not _sudo_calls(environment)


def test_setup_permission_denial_with_active_group_recommends_socket_check(tmp_path):
    environment, _ = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
        user_groups="photo-test docker",
        process_groups="photo-test docker",
    )

    result = _run_setup_interactive(tmp_path, environment, "", data_root=tmp_path / "data-root")

    assert result.returncode != 0
    assert "current process already has docker-group access" in result.stderr
    assert not _sudo_calls(environment)


def test_setup_permission_denial_without_docker_group_reports_admin_action(tmp_path):
    environment, _ = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
        docker_group_exists=False,
    )

    result = _run_setup_interactive(tmp_path, environment, "", data_root=tmp_path / "data-root")

    assert result.returncode != 0
    assert "docker group is unavailable" in result.stderr
    assert not _sudo_calls(environment)


def test_setup_non_permission_docker_error_does_not_offer_group_change(tmp_path):
    environment, _ = _environment(
        tmp_path,
        docker_info_error=(
            "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. "
            "Is the docker daemon running?"
        ),
    )
    data_root = tmp_path / "data-root"

    result = _run_setup_interactive(tmp_path, environment, "y\n", data_root=data_root)

    assert result.returncode != 0
    assert "Check that the daemon is running" in result.stderr
    assert "Would you like to add" not in result.stderr
    assert not data_root.exists()
    assert not _sudo_calls(environment)


def test_setup_permission_denial_sudo_failure_stops_deployment(tmp_path):
    environment, log_path = _environment(
        tmp_path,
        docker_info_error=(
            "permission denied while trying to connect to the docker API "
            "at unix:///var/run/docker.sock"
        ),
        sudo_status=1,
    )
    data_root = tmp_path / "data-root"

    result = _run_setup_interactive(tmp_path, environment, "y\n", data_root=data_root)

    assert result.returncode != 0
    assert "membership was not updated" in result.stderr
    assert _sudo_calls(environment) == [["usermod", "-aG", "docker", "photo-test"]]
    assert not data_root.exists()
    assert not any(any(arg in call for arg in ("config", "build", "up")) for call in _calls(log_path))


def test_setup_does_not_start_without_interactive_first_admin_bootstrap(tmp_path):
    environment, log_path = _environment(tmp_path, accounts=[])

    result = _run_setup(tmp_path, environment)

    assert result.returncode != 0
    assert "interactive terminal" in result.stderr
    calls = _calls(log_path)
    assert not any("up" in call for call in calls)
    assert not any("bootstrap" in call for call in calls)


def test_setup_rejects_overlapping_data_roots(tmp_path):
    environment, log_path = _environment(tmp_path)
    catalog_root = tmp_path / "catalogs"
    photo_root = catalog_root / "photos"
    photo_root.mkdir(parents=True)
    compose_file = tmp_path / "compose.yml"
    compose_file.write_text("services: {}\n", encoding="utf-8")

    result = subprocess.run(
        [
            str(SETUP_SCRIPT),
            "--catalog-root",
            str(catalog_root),
            "--photo-root",
            str(photo_root),
            "--compose-file",
            str(compose_file),
            "--project-name",
            "phase9-test",
        ],
        capture_output=True,
        text=True,
        env=environment,
        timeout=10,
        check=False,
    )

    assert result.returncode != 0
    assert "must not contain one another" in result.stderr
    assert not any("config" in call for call in _calls(log_path))


def test_setup_fails_when_service_never_becomes_healthy(tmp_path):
    environment, _ = _environment(tmp_path, health="starting")

    result = _run_setup(tmp_path, environment)

    assert result.returncode != 0
    assert "did not become healthy" in result.stderr

"""Contract tests for the shared Docker image build script."""

import json
import os
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = PROJECT_ROOT / "websrv" / "docker-build.sh"


def _environment(tmp_path, *, daemon_error=""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['FAKE_DOCKER_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(json.dumps(args) + '\\n')\n"
        "if args and args[0] == 'info' and os.environ.get('FAKE_DOCKER_INFO_ERROR'):\n"
        "    print(os.environ['FAKE_DOCKER_INFO_ERROR'], file=sys.stderr)\n"
        "    raise SystemExit(1)\n"
        "if args[:2] == ['compose', 'version']:\n"
        "    print('Docker Compose version v2.30.0')\n",
        encoding="utf-8",
    )
    docker.chmod(0o700)
    log_path = tmp_path / "docker-calls.jsonl"
    environment = dict(os.environ)
    environment.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAKE_DOCKER_LOG": str(log_path),
            "FAKE_DOCKER_INFO_ERROR": daemon_error,
        }
    )
    return environment, log_path


def _run_build(tmp_path, environment, *arguments):
    compose_file = tmp_path / "compose.yml"
    compose_file.write_text("services:\n  web: {}\n", encoding="utf-8")
    return subprocess.run(
        [
            "/bin/bash",
            str(BUILD_SCRIPT),
            "--compose-file",
            str(compose_file),
            "--project-name",
            "photo-test",
            *arguments,
        ],
        capture_output=True,
        text=True,
        env=environment,
        timeout=10,
        check=False,
    ), compose_file


def _calls(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


def test_build_script_validates_then_builds_selected_service_with_options(tmp_path):
    environment, log_path = _environment(tmp_path)

    result, compose_file = _run_build(
        tmp_path,
        environment,
        "--service",
        "web",
        "--no-cache",
        "--pull",
    )

    assert result.returncode == 0, result.stderr
    calls = _calls(log_path)
    assert calls[:3] == [
        ["info", "--format", "{{.ServerVersion}}"],
        ["compose", "version"],
        [
            "compose",
            "--file",
            str(compose_file),
            "--project-name",
            "photo-test",
            "config",
            "--quiet",
        ],
    ]
    assert calls[-1] == [
        "compose",
        "--file",
        str(compose_file),
        "--project-name",
        "photo-test",
        "build",
        "--no-cache",
        "--pull",
        "web",
    ]


def test_build_script_stops_when_docker_daemon_is_unavailable(tmp_path):
    environment, log_path = _environment(tmp_path, daemon_error="daemon unavailable")

    result, _ = _run_build(tmp_path, environment)

    assert result.returncode != 0
    assert "Docker Engine is not reachable" in result.stderr
    assert all("build" not in call for call in _calls(log_path))


def test_build_script_rejects_invalid_service_before_calling_docker(tmp_path):
    environment, log_path = _environment(tmp_path)

    result, _ = _run_build(tmp_path, environment, "--service", "../web")

    assert result.returncode != 0
    assert "Service name must" in result.stderr
    assert _calls(log_path) == []

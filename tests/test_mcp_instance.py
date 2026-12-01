"""Startup guards: one server per data root, no orphans, clean port conflicts.

These cover the failure that left seven servers running: a re-run that does not
notice the previous one, and an owner that outlives the session that spawned it.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gaxis.mcp.instance import (
    LOCK_ENV,
    InstanceAlreadyRunning,
    PortInUse,
    acquire_instance_lock,
    ensure_port_available,
    lock_path,
    start_orphan_watchdog,
    sweep_stale_locks,
)

from .conftest import TOKEN, free_port


@pytest.fixture(autouse=True)
def _isolated_lock_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    lock_dir = tmp_path / "locks"
    monkeypatch.setenv(LOCK_ENV, str(lock_dir))
    return lock_dir


def _server_env(data_root: Path) -> dict[str, str]:
    env = dict(os.environ) | {
        "GAXIS_MCP_TOKEN": TOKEN,
        "GAXIS_DATA_DIR": str(data_root),
        "GAXIS_KB_ENABLED": "false",
        "GAXIS_MCP_LOCK_DIR": os.environ[LOCK_ENV],
    }
    env.pop("GAXIS_DEBUG", None)
    return env


def _spawn_server(data_root: Path, port: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "gaxis.mcp.server", "--transport", "http", "--port", str(port)],
        env=_server_env(data_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_for_line(proc: subprocess.Popen[str], needle: str, timeout: float = 30.0) -> str:
    """Read stderr until a line contains ``needle``; fail fast if the process exits."""
    assert proc.stderr is not None
    lines: list[str] = []

    def _pump() -> None:
        for line in proc.stderr:
            lines.append(line)

    reader = threading.Thread(target=_pump, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(needle in line for line in lines):
            return "".join(lines)
        if proc.poll() is not None:
            reader.join(timeout=1)
            return "".join(lines)
        time.sleep(0.05)
    raise TimeoutError(f"no line containing {needle!r}; got: {''.join(lines)}")


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover
        proc.kill()
        proc.wait(timeout=10)


def test_second_start_names_the_live_server(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    first_port, second_port = free_port(), free_port()
    first = _spawn_server(data_root, first_port)
    try:
        _wait_for_line(first, "listening on")
        second = subprocess.run(
            [
                sys.executable,
                "-m",
                "gaxis.mcp.server",
                "--transport",
                "http",
                "--port",
                str(second_port),
            ],
            env=_server_env(data_root),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        _stop(first)

    assert second.returncode == 2
    assert "already serves this data root" in second.stderr
    assert str(first.pid) in second.stderr
    assert f"127.0.0.1:{first_port}" in second.stderr


def test_graceful_stop_releases_the_lock(tmp_path: Path) -> None:
    """A clean stop must not leave the lock behind (uvicorn used to re-raise the signal)."""
    data_root = tmp_path / "data"
    port = free_port()
    proc = _spawn_server(data_root, port)
    try:
        _wait_for_line(proc, "listening on")
        path = lock_path(data_root)
        assert path.exists()
        proc.terminate()
        assert proc.wait(timeout=30) == 0
    finally:
        _stop(proc)
    assert not path.exists()


def test_port_conflict_is_a_one_line_refusal(tmp_path: Path) -> None:
    port = free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as squatter:
        squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        squatter.bind(("127.0.0.1", port))
        squatter.listen(1)
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "gaxis.mcp.server",
                "--transport",
                "http",
                "--port",
                str(port),
            ],
            env=_server_env(tmp_path / "data"),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    assert completed.returncode == 2
    assert f"127.0.0.1:{port} is already in use" in completed.stderr
    assert "already in use" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_lock_records_pid_and_endpoint(tmp_path: Path) -> None:
    lock = acquire_instance_lock(tmp_path / "data", port=8770, endpoint="http://h:8770/mcp")
    try:
        record = json.loads(lock_path(tmp_path / "data").read_text(encoding="utf-8"))
        assert record["pid"] == os.getpid()
        assert record["port"] == 8770
        assert record["endpoint"] == "http://h:8770/mcp"
        assert record["data_root"] == str((tmp_path / "data").resolve())
    finally:
        lock.release()
    assert not lock_path(tmp_path / "data").exists()


def test_stale_lock_from_a_killed_server_is_taken_over(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    path = lock_path(data_root)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"pid": 4194304, "port": 8770}), encoding="utf-8")

    lock = acquire_instance_lock(data_root, port=8771, endpoint="http://h:8771/mcp")
    try:
        assert json.loads(path.read_text(encoding="utf-8"))["pid"] == os.getpid()
    finally:
        lock.release()


def test_reused_pid_of_an_unrelated_process_does_not_block(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    path = lock_path(data_root)
    path.parent.mkdir(parents=True)
    # pid 1 is alive but is not a gaxis server: the lock is stale, not a conflict.
    path.write_text(json.dumps({"pid": 1, "port": 8770}), encoding="utf-8")

    lock = acquire_instance_lock(data_root, port=8771, endpoint="http://h:8771/mcp")
    lock.release()


def test_live_lock_held_by_a_server_blocks(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    holder = subprocess.Popen(
        # argv is padded so /proc/<pid>/cmdline looks like ours
        [sys.executable, "-c", "import time; time.sleep(60)", "gaxis-mcp"],
        text=True,
    )
    try:
        path = lock_path(data_root)
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps({"pid": holder.pid, "port": 8770, "endpoint": "http://h:8770/mcp"}),
            encoding="utf-8",
        )
        with pytest.raises(InstanceAlreadyRunning) as caught:
            acquire_instance_lock(data_root, port=8771, endpoint="http://h:8771/mcp")
        assert str(holder.pid) in str(caught.value)
        assert "http://h:8770/mcp" in str(caught.value)
    finally:
        holder.kill()
        holder.wait(timeout=10)


def test_server_exits_when_its_parent_dies(tmp_path: Path) -> None:
    """The orphan case, end to end: kill the spawner, the server must follow."""

    spawner = tmp_path / "spawner.py"
    spawner.write_text(
        "import subprocess, sys, time\n"
        "proc = subprocess.Popen(\n"
        "    sys.argv[1:], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL\n"
        ")\n"
        "print(proc.pid, flush=True)\n"
        "time.sleep(300)\n",
        encoding="utf-8",
    )
    port = free_port()
    env = _server_env(tmp_path / "data") | {"PYTHONPATH": str(Path(__file__).parents[1] / "src")}
    parent = subprocess.Popen(
        [
            sys.executable,
            str(spawner),
            sys.executable,
            "-m",
            "gaxis.mcp.server",
            "--transport",
            "http",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    server_pid = 0
    try:
        assert parent.stdout is not None
        server_pid = int(parent.stdout.readline().strip())
        _wait_for_port(port)
        parent.kill()
        parent.wait(timeout=10)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and _alive(server_pid):
            time.sleep(0.2)
        assert not _alive(server_pid), "orphaned gaxis-mcp kept running after its parent died"
    finally:
        if parent.poll() is None:  # pragma: no cover
            parent.kill()
            parent.wait(timeout=10)
        if server_pid and _alive(server_pid):  # pragma: no cover - keep the suite clean
            os.kill(server_pid, 9)


def test_watchdog_fires_when_the_parent_changes() -> None:
    calls: list[int] = []
    ppids = iter([42, 42, 1])
    stop = start_orphan_watchdog(
        interval_s=0.01,
        getppid=lambda: next(ppids, 1),
        hard_exit=lambda: calls.append(1),
    )
    deadline = time.monotonic() + 5
    while not calls and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.set()
    assert calls == [1]


def _wait_for_port(port: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"nothing listening on {port}")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_port_probe_reports_the_occupant(tmp_path: Path) -> None:
    port = free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as squatter:
        squatter.bind(("127.0.0.1", port))
        squatter.listen(1)
        with pytest.raises(PortInUse) as caught:
            ensure_port_available("127.0.0.1", port)
    assert f":{port}" in str(caught.value)


def test_port_probe_passes_on_a_free_port() -> None:
    ensure_port_available("127.0.0.1", free_port())


def test_sweep_removes_only_dead_owners(tmp_path: Path) -> None:
    directory = tmp_path / "locks"
    directory.mkdir()
    dead = directory / "dead.json"
    dead.write_text(json.dumps({"pid": 4194304}), encoding="utf-8")
    holder = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", "gaxis-mcp"], text=True
    )
    try:
        live = directory / "live.json"
        live.write_text(json.dumps({"pid": holder.pid}), encoding="utf-8")

        assert sweep_stale_locks(directory) == 1
        assert not dead.exists()
        assert live.exists()
    finally:
        holder.kill()
        holder.wait(timeout=10)

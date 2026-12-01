"""Startup guards for the HTTP transport: one instance per data root, no orphans.

Two servers over one data root are always a bug: they race on ``ops/queue.db``,
``kb/state.json`` and the ``renders/`` tree. A host that re-runs ``gaxis-mcp``
without noticing it already has one gets a silent second listener on the next
free port instead of an error, and that listener outlives the session that
started it. Both failures are cheap to detect before serving, so we do:

- :func:`acquire_instance_lock` — a lock file keyed by the resolved data root,
  carrying pid/port/endpoint so a second start can name the live server.
- :func:`ensure_port_available` — a real bind probe, so an occupied port is a
  one-line error with a hint instead of a uvicorn traceback.
- :func:`start_orphan_watchdog` — exit when the parent that spawned us is gone,
  so an MCP server cannot keep running after its host has died.

Every refusal raises :class:`StartupRefused`; ``main()`` prints it and exits 2,
matching the missing-token path.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import json
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOCK_ENV = "GAXIS_MCP_LOCK_DIR"
WATCHDOG_INTERVAL_S = 2.0
# How the server shows up in /proc/<pid>/cmdline: installed script or ``python -m``.
_SERVER_TOKENS = ("gaxis-mcp", "gaxis.mcp.server")


class StartupRefused(RuntimeError):
    """A start we refuse to perform. ``main()`` prints this and exits 2."""


class InstanceAlreadyRunning(StartupRefused):
    """Another gaxis-mcp already owns this data root."""

    def __init__(self, record: dict[str, Any]) -> None:
        self.record = record
        endpoint = record.get("endpoint") or f"127.0.0.1:{record.get('port')}"
        super().__init__(
            f"another gaxis-mcp (pid {record.get('pid')}) already serves this data root at "
            f"{endpoint}; stop it first (kill {record.get('pid')}) or point GAXIS_DATA_DIR "
            "elsewhere. Two servers over one data root corrupt the queue and the KB state."
        )


class PortInUse(StartupRefused):
    """The requested port is already bound."""

    def __init__(self, host: str, port: int) -> None:
        super().__init__(
            f"{host}:{port} is already in use; run `ss -tlnp | grep :{port}` to see the owner, "
            "or pass another --port"
        )


def lock_dir() -> Path:
    """Runtime dir for lock files: ``$GAXIS_MCP_LOCK_DIR``, then ``$XDG_RUNTIME_DIR``."""
    override = os.environ.get(LOCK_ENV)
    if override:
        return Path(override).expanduser()
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    base = Path(runtime) if runtime else Path("/tmp")  # noqa: S108 - documented fallback
    return base / "gaxis-mcp"


def lock_path(data_root: Path) -> Path:
    digest = hashlib.sha256(str(Path(data_root).resolve()).encode()).hexdigest()[:16]
    return lock_dir() / f"{digest}.json"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - other user, still alive
        return True
    return True


def _cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:  # pragma: no cover - non-Linux or already gone
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace")


def _owned_by_gaxis_mcp(pid: int) -> bool:
    """Guard against pid reuse: an unrelated process must not block a start."""
    cmdline = _cmdline(pid)
    return not cmdline or any(token in cmdline for token in _SERVER_TOKENS)


def _read_record(path: Path) -> dict[str, Any] | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _live_owner(record: dict[str, Any] | None) -> bool:
    """True only when the record names a running server (not a dead pid, not a reused one)."""
    pid = record.get("pid") if record else None
    return isinstance(pid, int) and _pid_alive(pid) and _owned_by_gaxis_mcp(pid)


def sweep_stale_locks(directory: Path | None = None) -> int:
    """Drop lock files whose owner is gone; returns how many were removed.

    SIGKILLed servers cannot unlink their own lock, so the runtime dir would grow one
    file per crash. Only a *dead* pid is removed: a live pid is left alone even when its
    cmdline does not look like ours, because proving pid reuse wrong is not this sweep's
    job — a conflicting start re-reads and takes over that file anyway.
    """
    removed = 0
    for entry in (directory or lock_dir()).glob("*.json"):
        record = _read_record(entry)
        pid = record.get("pid") if record else None
        if isinstance(pid, int) and _pid_alive(pid):
            continue
        with contextlib.suppress(OSError):  # raced with its owner
            entry.unlink()
            removed += 1
    return removed


@dataclass
class InstanceLock:
    """A held lock file. ``release()`` is idempotent and never steals another's file."""

    path: Path
    record: dict[str, Any]

    def release(self) -> None:
        current = _read_record(self.path)
        if current is None or current.get("pid") != self.record.get("pid"):
            return
        with contextlib.suppress(OSError):  # already removed
            self.path.unlink()

    def describe(self) -> str:
        """One-line identity for the startup banner."""
        return f"pid {self.record.get('pid')}, data root {self.record.get('data_root')}"


def acquire_instance_lock(data_root: Path, *, port: int | None, endpoint: str) -> InstanceLock:
    """Take the per-data-root lock, or refuse with the live owner's coordinates."""
    path = lock_path(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_record(path)
    if existing is not None:
        pid = existing.get("pid")
        if isinstance(pid, int) and _pid_alive(pid) and _owned_by_gaxis_mcp(pid):
            raise InstanceAlreadyRunning(existing)
        # Stale: the owner was killed hard (SIGKILL) and could not unlink.
        with contextlib.suppress(OSError):  # race with another starter
            path.unlink()
    record: dict[str, Any] = {
        "pid": os.getpid(),
        "port": port,
        "endpoint": endpoint,
        "data_root": str(Path(data_root).resolve()),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    sweep_stale_locks(path.parent)
    lock = InstanceLock(path=path, record=record)
    atexit.register(lock.release)
    return lock


def ensure_port_available(host: str, port: int) -> None:
    """Bind-probe the port so a conflict is a clean error, not a uvicorn traceback."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError as exc:
            raise PortInUse(host, port) from exc


def start_orphan_watchdog(
    *,
    interval_s: float = WATCHDOG_INTERVAL_S,
    getppid: Callable[[], int] = os.getppid,
    hard_exit: Callable[[], None] | None = None,
) -> threading.Event:
    """Exit when our parent dies.

    A signal we never received is the usual reason a server outlives its host.
    Reparenting to init (or to the user manager) is observable, so the watchdog
    polls the parent pid and asks uvicorn to shut down: SIGTERM to ourselves,
    which uvicorn turns into a graceful stop.
    """
    parent = getppid()
    stop = threading.Event()

    def _shutdown() -> None:
        print(
            f"gaxis-mcp: parent {parent} is gone; shutting down (pid {os.getpid()})",
            file=sys.stderr,
            flush=True,
        )
        os.kill(os.getpid(), signal.SIGTERM)

    def _loop() -> None:
        while not stop.wait(interval_s):
            if getppid() == parent:
                continue
            (hard_exit or _shutdown)()
            return

    thread = threading.Thread(target=_loop, name="gaxis-orphan-watchdog", daemon=True)
    thread.start()
    return stop

"""Single-instance PID lockfile and zero-console Windows game process watcher."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

DEFAULT_GAME_PROCESS_NAME = "PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe"


def default_pid_file(ipc_dir: Path) -> Path:
    """Return PID lockfile path (`%LOCALAPPDATA%/TipsyGoddessMCP/server.pid` by default)."""
    return ipc_dir.parent / "server.pid"


def is_pid_running(pid: int) -> bool:
    """Check whether a process ID is currently alive without spawning subprocesses."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            # Error 5 (ACCESS_DENIED) means process exists but owned by elevated user
            return ctypes.get_last_error() == 5
        try:
            exit_code = wintypes.DWORD(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_process_name_running(process_name: str) -> bool:
    """Zero-subprocess, zero-console Windows Toolhelp32 check for an executable name."""
    target = process_name.strip().lower()
    if not target:
        return False
    if sys.platform != "win32":
        return False

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    MAX_PATH = 260

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * MAX_PATH),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE or not snapshot:
        return False
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return False
        while True:
            if entry.szExeFile.lower() == target:
                return True
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
        return False
    finally:
        kernel32.CloseHandle(snapshot)


def is_server_healthy(host: str, port: int, *, timeout: float = 0.4) -> bool:
    """Return True if an existing Tipsy Goddess MCP server answers GET /health."""
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    try:
        resp = httpx.get(f"http://{check_host}:{port}/health", timeout=timeout)
        return resp.status_code == 200 and resp.json().get("status") == "ok"
    except Exception:
        return False


class SingleInstanceLock:
    """Manages `%LOCALAPPDATA%/TipsyGoddessMCP/server.pid` to prevent duplicate instances."""

    def __init__(self, pid_file: Path, *, host: str = "127.0.0.1", port: int = 47651) -> None:
        self.pid_file = pid_file
        self.host = host
        self.port = port
        self._acquired = False
        self._pid = os.getpid()

    def read_existing_pid(self) -> int | None:
        if not self.pid_file.is_file():
            return None
        try:
            first_line = self.pid_file.read_text(encoding="utf-8").strip().splitlines()[0]
            return int(first_line.strip())
        except (OSError, IndexError, ValueError):
            return None

    def acquire(self) -> tuple[bool, int | None]:
        """Try to claim the PID lockfile.

        Returns `(True, None)` if acquired, or `(False, existing_pid)` if another live
        instance is already running.
        """
        existing_pid = self.read_existing_pid()
        if existing_pid is not None and existing_pid != self._pid:
            if is_pid_running(existing_pid):
                logger.info(
                    "Tipsy Goddess MCP server already running (pid=%d, pid_file=%s)",
                    existing_pid,
                    self.pid_file,
                )
                return False, existing_pid

        # Also check if a live server is already bound on this port without a PID file
        if is_server_healthy(self.host, self.port):
            logger.info(
                "Tipsy Goddess MCP server already healthy on %s:%d",
                self.host,
                self.port,
            )
            return False, existing_pid

        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.pid_file.with_name(f"{self.pid_file.name}.{self._pid}.tmp")
        tmp.write_text(f"{self._pid}\n", encoding="utf-8")
        os.replace(tmp, self.pid_file)
        self._acquired = True
        return True, None

    def release(self) -> None:
        if not self._acquired:
            return
        self._acquired = False
        try:
            current = self.read_existing_pid()
            if current == self._pid:
                self.pid_file.unlink(missing_ok=True)
        except OSError:
            pass


class AutoExitWatcher:
    """Monitors the target game process and triggers graceful server shutdown after exit."""

    def __init__(
        self,
        *,
        on_exit: Callable[[], None],
        process_name: str = DEFAULT_GAME_PROCESS_NAME,
        grace_seconds: float = 15.0,
        exit_delay_seconds: float = 3.0,
        poll_interval_seconds: float = 0.5,
        probe: Callable[[], bool] | None = None,
    ) -> None:
        self.on_exit = on_exit
        self.process_name = process_name
        self.grace_seconds = max(0.0, grace_seconds)
        self.exit_delay_seconds = max(0.0, exit_delay_seconds)
        self.poll_interval_seconds = max(0.02, poll_interval_seconds)
        self._probe = probe or (lambda: is_process_name_running(self.process_name))
        self._task: asyncio.Task[None] | None = None
        self.triggered: bool = False

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._run(), name="auto-exit-watcher")

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _run(self) -> None:
        started_at = time.monotonic()
        saw_game = False
        missing_since: float | None = None

        while True:
            now = time.monotonic()
            running = False
            try:
                running = bool(self._probe())
            except Exception:
                logger.exception("Error probing game process '%s'", self.process_name)

            if running:
                saw_game = True
                missing_since = None
            else:
                past_grace = (now - started_at) >= self.grace_seconds
                if saw_game or past_grace:
                    if missing_since is None:
                        missing_since = now
                    elif (now - missing_since) >= self.exit_delay_seconds:
                        logger.info(
                            "Game process '%s' not running for %.1fs (saw_game=%s); shutting down MCP server.",
                            self.process_name,
                            now - missing_since,
                            saw_game,
                        )
                        self.triggered = True
                        self.on_exit()
                        return

            await asyncio.sleep(self.poll_interval_seconds)

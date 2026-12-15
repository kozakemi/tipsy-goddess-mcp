"""CLI entry point supporting Dual Streamable HTTP and single-seat stdio modes."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import uvicorn

from mcp_server.app import create_app
from mcp_server.config import AppConfig, load_config
from mcp_server.data_loader import DataLoader
from mcp_server.ipc_bridge import IPCBridge
from mcp_server.launcher import (
    DEFAULT_GAME_PROCESS_NAME,
    AutoExitWatcher,
    SingleInstanceLock,
    default_pid_file,
)
from mcp_server.protocol import Seat
from mcp_server.seat_server import build_seat_server


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tipsy-goddess-mcp",
        description=(
            "Bidirectional MCP Server for PUKEY GODDESS SHOT TRICK "
            "(Streamable HTTP /mcp/player + /mcp/goddess, or --stdio --seat player|goddess)."
        ),
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to TOML configuration file (defaults to config.toml / config.example.toml).",
    )
    parser.add_argument(
        "--ipc-dir",
        type=Path,
        default=None,
        help="Override shared IPC directory path.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override data directory containing rules.md, personas, and catalog.",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Override HTTP bind host (default from config: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Override HTTP bind port (default from config: 47651).",
    )
    parser.add_argument(
        "--omniscient",
        action="store_true",
        default=False,
        help="Enable debug.omniscient Fog-of-War bypass mode.",
    )
    parser.add_argument(
        "--pure-battle",
        action="store_true",
        default=False,
        help="Enable Pure Battle Mode (continuous duel loop; does NOT enable fast-forward).",
    )
    parser.add_argument(
        "--fast-forward",
        action="store_true",
        default=False,
        help="Opt-in AI-vs-AI fast-forward / cutscene auto-skip mode (default: false).",
    )
    parser.add_argument(
        "--hell",
        "--goddess-can-peek",
        dest="goddess_can_peek",
        action="store_true",
        default=False,
        help="Enable Hell Mode (goddess.can_peek = true) in control.json.",
    )
    parser.add_argument(
        "--shuffle-hold",
        type=float,
        default=None,
        help="Optional hold (seconds) after shuffle before player_turn opens (default: 0.0).",
    )
    parser.add_argument(
        "--no-public-history",
        action="store_true",
        default=False,
        help="Disable A4 public_history fields.",
    )
    parser.add_argument(
        "--no-voice",
        action="store_true",
        default=False,
        help="Disable Femme Soule voice resolution & playback.",
    )
    parser.add_argument(
        "--match-log-dir",
        type=Path,
        default=None,
        help="Directory for A3 JSONL per-match dialogue/peek/truth-check logs.",
    )
    parser.add_argument(
        "--auto-exit-with-game",
        action="store_true",
        default=False,
        help="Automatically shut down the MCP server shortly after the game process exits.",
    )
    parser.add_argument(
        "--game-process",
        type=str,
        default=DEFAULT_GAME_PROCESS_NAME,
        help=f"Executable name monitored by --auto-exit-with-game (default: {DEFAULT_GAME_PROCESS_NAME}).",
    )
    parser.add_argument(
        "--auto-exit-grace",
        type=float,
        default=15.0,
        help="Startup grace window (seconds) before --auto-exit-with-game triggers if game not yet seen.",
    )
    parser.add_argument(
        "--auto-exit-delay",
        type=float,
        default=3.0,
        help="Seconds after game process disappears before graceful server shutdown.",
    )
    parser.add_argument(
        "--pid-file",
        type=Path,
        default=None,
        help="Custom single-instance PID lockfile path (default: <ipc_dir>/../server.pid).",
    )
    parser.add_argument(
        "--no-pid-lock",
        action="store_true",
        default=False,
        help="Disable single-instance PID lockfile check.",
    )
    parser.add_argument(
        "--turn-timeout",
        type=float,
        default=None,
        help="Override turn decision timeout in seconds.",
    )
    parser.add_argument(
        "--stdio",
        action="store_true",
        default=False,
        help="Run as a stdio MCP server for a single seat (requires --seat).",
    )
    parser.add_argument(
        "--seat",
        choices=("player", "goddess"),
        default=None,
        help="Seat to expose when running with --stdio ('player' or 'goddess').",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
        help="Logging verbosity (always sent to stderr so stdio JSON-RPC stays clean).",
    )
    return parser


async def run_stdio_seat(config: AppConfig, seat: Seat) -> None:
    """Run a single-seat MCP server over stdin/stdout with connect/disconnect lease lifecycle."""
    data_loader = DataLoader(config.resolved_data_dir())
    bridge = IPCBridge(config, data_loader=data_loader)
    mcp = build_seat_server(seat, bridge, data_loader)
    client_id = f"stdio-{seat}-{os.getpid()}"

    await bridge.start()
    try:
        await bridge.claim_seat(seat, client_id=client_id)
        await mcp.run_stdio_async()
    finally:
        await bridge.disconnect_client(seat, client_id=client_id)
        await bridge.stop()


def _log_server_build() -> None:
    """The deployed Lua mod and the Python checkout can change independently."""
    root = Path(__file__).resolve().parents[1]
    logger = logging.getLogger(__name__)
    git = shutil.which("git")
    if not git or not (root / ".git").exists():
        logger.info("MCP build=unversioned")
        return

    try:
        revision = subprocess.check_output(
            [git, "describe", "--always", "--abbrev=12", "--exclude=*", "--dirty"],
            cwd=root,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("MCP build unavailable (%s)", exc)
        return
    logger.info("MCP build=%s", revision.decode("ascii").strip())


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    # Always log to stderr so --stdio stdout remains pure MCP JSON-RPC
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    _log_server_build()
    config = load_config(args.config)
    if args.ipc_dir is not None:
        config.ipc.dir = str(args.ipc_dir)
    if args.data_dir is not None:
        config.server.data_dir = str(args.data_dir)
    if args.host is not None:
        config.server.host = args.host
    if args.port is not None:
        config.server.port = args.port
    if args.omniscient:
        config.debug.omniscient = True
    if args.pure_battle:
        config.game.pure_battle_mode = True
    if args.fast_forward:
        config.game.fast_forward = True
    if args.goddess_can_peek:
        config.goddess.can_peek = True
    if args.shuffle_hold is not None:
        config.goddess.shuffle_window_hold_seconds = max(0.0, args.shuffle_hold)
    if args.no_public_history:
        config.info.public_history = False
    if args.no_voice:
        config.voice.enabled = False
    if args.match_log_dir is not None:
        config.logging.match_log_dir = str(args.match_log_dir)
    if args.turn_timeout is not None:
        config.turn.timeout_seconds = args.turn_timeout

    if args.stdio:
        if args.seat is None:
            parser.error("--stdio requires --seat player or --seat goddess")
        asyncio.run(run_stdio_seat(config, args.seat))
        return 0

    pid_lock: SingleInstanceLock | None = None
    if not args.no_pid_lock:
        pid_path = args.pid_file or default_pid_file(config.resolved_ipc_dir())
        pid_lock = SingleInstanceLock(
            pid_path, host=config.server.host, port=config.server.port
        )
        acquired, existing_pid = pid_lock.acquire()
        if not acquired:
            logging.getLogger(__name__).info(
                "Existing MCP server instance detected (pid=%s); exiting cleanly.",
                existing_pid,
            )
            return 0

    server_ref: dict[str, uvicorn.Server | None] = {"server": None}

    def _trigger_shutdown() -> None:
        srv = server_ref.get("server")
        if srv is not None:
            srv.should_exit = True

    watcher: AutoExitWatcher | None = None
    if args.auto_exit_with_game:
        watcher = AutoExitWatcher(
            on_exit=_trigger_shutdown,
            process_name=args.game_process,
            grace_seconds=args.auto_exit_grace,
            exit_delay_seconds=args.auto_exit_delay,
        )

    app = create_app(
        config,
        shutdown_callback=_trigger_shutdown,
        auto_exit_watcher=watcher,
    )
    uv_config = uvicorn.Config(
        app,
        host=config.server.host,
        port=config.server.port,
        log_level=args.log_level.lower(),
    )
    server = uvicorn.Server(uv_config)
    server_ref["server"] = server
    try:
        server.run()
    finally:
        if pid_lock is not None:
            pid_lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

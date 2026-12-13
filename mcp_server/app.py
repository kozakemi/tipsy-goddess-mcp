"""Dual-endpoint Streamable HTTP Starlette application (/mcp/player & /mcp/goddess)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from mcp.server.streamable_http import StreamableHTTPServerTransport
from mcp.server.streamable_http_manager import (
    StreamableHTTPASGIApp,
    StreamableHTTPSessionManager,
)
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from mcp_server.config import AppConfig
from mcp_server.data_loader import DataLoader
from mcp_server.ipc_bridge import IPCBridge
from mcp_server.launcher import AutoExitWatcher
from mcp_server.protocol import Seat
from mcp_server.seat_server import build_seat_server

logger = logging.getLogger(__name__)

_LOCALHOST_CLIENTS: frozenset[str] = frozenset(
    {"127.0.0.1", "::1", "localhost", "testclient"}
)


class SeatStreamableHTTPSessionManager(StreamableHTTPSessionManager):
    """StreamableHTTPSessionManager wired to claim/release a seat on connect/disconnect."""

    def __init__(
        self,
        *args: Any,
        seat: Seat,
        bridge: IPCBridge,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._seat: Seat = seat
        self._bridge = bridge

    async def _serve_opening_request(
        self,
        http_transport: StreamableHTTPServerTransport,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        session_id = http_transport.mcp_session_id
        assert session_id is not None
        # Claim seat proactively as the opening initialize request is served,
        # and revert if session establishment fails.
        await self._bridge.claim_seat(self._seat, client_id=session_id)
        await super()._serve_opening_request(http_transport, scope, receive, send)
        if session_id not in self._server_instances:
            await self._bridge.disconnect_client(self._seat, client_id=session_id)

    async def _discard_session(
        self,
        session_id: str,
        transport: StreamableHTTPServerTransport,
    ) -> None:
        await super()._discard_session(session_id, transport)
        await self._bridge.disconnect_client(self._seat, client_id=session_id)


def create_app(
    config: AppConfig,
    *,
    base_dir: Path | None = None,
    bridge: IPCBridge | None = None,
    json_response: bool = False,
    shutdown_callback: Callable[[], None] | None = None,
    auto_exit_watcher: AutoExitWatcher | None = None,
) -> Starlette:
    """Build the dual-endpoint Streamable HTTP ASGI application."""
    data_loader = DataLoader(config.resolved_data_dir(base_dir=base_dir))
    active_bridge = (
        bridge if bridge is not None else IPCBridge(config, data_loader=data_loader)
    )

    player_mcp = build_seat_server("player", active_bridge, data_loader)
    goddess_mcp = build_seat_server("goddess", active_bridge, data_loader)

    security_settings: TransportSecuritySettings | None = None
    if config.server.host in ("127.0.0.1", "localhost", "::1"):
        security_settings = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[
                "127.0.0.1:*",
                "localhost:*",
                "[::1]:*",
                "testserver",
                "testserver:*",
            ],
            allowed_origins=[
                "http://127.0.0.1:*",
                "http://localhost:*",
                "http://[::1]:*",
                "http://testserver",
                "http://testserver:*",
            ],
        )

    player_manager = SeatStreamableHTTPSessionManager(
        app=player_mcp._lowlevel_server,
        seat="player",
        bridge=active_bridge,
        json_response=json_response,
        stateless=False,
        security_settings=security_settings,
    )
    goddess_manager = SeatStreamableHTTPSessionManager(
        app=goddess_mcp._lowlevel_server,
        seat="goddess",
        bridge=active_bridge,
        json_response=json_response,
        stateless=False,
        security_settings=security_settings,
    )

    player_asgi = StreamableHTTPASGIApp(player_manager)
    goddess_asgi = StreamableHTTPASGIApp(goddess_manager)

    async def health(_request: Request) -> JSONResponse:
        alive = active_bridge.is_bridge_alive
        snap = active_bridge.latest_snapshot if alive else None
        return JSONResponse(
            {
                "status": "ok",
                "pid": os.getpid(),
                "server_session_id": active_bridge.server_session_id,
                "ipc_dir": str(active_bridge.ipc_dir),
                "bridge_connected": alive,
                "bridge_session_id": snap.bridge_session_id if snap else None,
                "omniscient_debug": active_bridge.omniscient,
                "pure_battle_mode": active_bridge.pure_battle_mode,
                "pure_battle": active_bridge.pure_battle_config.model_dump(),
                "fast_forward": active_bridge.fast_forward,
                "goddess_can_peek": active_bridge.goddess_can_peek,
                "shuffle_window_hold_seconds": active_bridge.shuffle_window_hold_seconds,
                "public_history": active_bridge.public_history,
                "voice_enabled": active_bridge.voice_enabled,
                "directives_enabled": active_bridge.directives_enabled,
                "ui_settings_ack_seq": active_bridge.ui_settings_ack_seq,
                "seats": {
                    "player": {
                        "claimed": active_bridge.is_seat_claimed("player"),
                        "engaged": active_bridge.is_seat_engaged("player"),
                    },
                    "goddess": {
                        "claimed": active_bridge.is_seat_claimed("goddess"),
                        "engaged": active_bridge.is_seat_engaged("goddess"),
                    },
                },
                "endpoints": {
                    "player": "/mcp/player",
                    "goddess": "/mcp/goddess",
                },
            }
        )

    async def shutdown_endpoint(request: Request) -> JSONResponse:
        client_host = request.client.host if request.client else ""
        if client_host not in _LOCALHOST_CLIENTS:
            return JSONResponse(
                {"ok": False, "error": "Shutdown is restricted to localhost."},
                status_code=403,
            )
        app.state.shutdown_requested = True
        cb = getattr(app.state, "shutdown_callback", None)
        if cb is not None:
            loop = asyncio.get_running_loop()
            loop.call_soon(cb)
        return JSONResponse({"ok": True, "shutting_down": True, "pid": os.getpid()})

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        await active_bridge.start()
        if auto_exit_watcher is not None:
            auto_exit_watcher.start()
        try:
            async with player_manager.run(), goddess_manager.run():
                yield
        finally:
            if auto_exit_watcher is not None:
                await auto_exit_watcher.stop()
            await active_bridge.stop()

    routes = [
        Route("/health", endpoint=health, methods=["GET"]),
        Route("/shutdown", endpoint=shutdown_endpoint, methods=["POST"]),
        Route("/mcp/player", endpoint=player_asgi),
        Route("/mcp/player/", endpoint=player_asgi),
        Route("/mcp/goddess", endpoint=goddess_asgi),
        Route("/mcp/goddess/", endpoint=goddess_asgi),
    ]

    app = Starlette(routes=routes, lifespan=lifespan)
    # Expose internals on app.state for clean test inspection & shutdown wiring
    app.state.bridge = active_bridge
    app.state.config = config
    app.state.player_mcp = player_mcp
    app.state.goddess_mcp = goddess_mcp
    app.state.player_manager = player_manager
    app.state.goddess_manager = goddess_manager
    app.state.shutdown_callback = shutdown_callback
    app.state.shutdown_requested = False
    app.state.auto_exit_watcher = auto_exit_watcher
    return app

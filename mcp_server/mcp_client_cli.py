"""Real Streamable HTTP MCP Client CLI for Tipsy Goddess AI Duelists.

Uses the official `mcp.client.streamable_http.streamable_http_client` + `ClientSession`
so external agents can drive `/mcp/player` or `/mcp/goddess` with minimal shell overhead
and accurate round-trip latency telemetry.

Three modes:
1. Persistent daemon (keeps MCP seat continuously claimed across separate shell calls):
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/player --daemon --control-port 18765
     python -m mcp_server.mcp_client_cli --via-port 18765 --compact --tool wait_for_turn --args '{"timeout_seconds":30}'
     python -m mcp_server.mcp_client_cli --via-port 18765 --tool select_glass --args '{"glass_index":0,"dialogue":"干杯！"}'
     python -m mcp_server.mcp_client_cli --via-port 18765 --shutdown

2. Interactive JSONL stdin/stdout REPL (persistent session over pipe):
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/goddess --interactive

3. One-shot command (connects, runs one MCP call, disconnects):
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/player --tool get_state
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/player --list-tools
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/player --get-prompt darling_persona
     python -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/player --read-resource game://rules
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route


def _extract_tool_payload(result: Any) -> Any:
    if getattr(result, "structuredContent", None) is not None:
        return dict(result.structuredContent)
    texts: list[str] = []
    for item in getattr(result, "content", []):
        txt = getattr(item, "text", None)
        if txt is not None:
            texts.append(txt)
    joined = "\n".join(texts)
    if not joined:
        return {}
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return {"text": joined}


def _compact_directives(directives: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "mode", "pending_deal", "active", "goddess_allowed_positions",
        "conflicting_native_cards", "forced_rule_proposal",
    )
    result = {key: directives[key] for key in keys if directives.get(key) not in (None, [])}
    hypnosis = directives.get("hypnosis", {})
    if hypnosis.get("active_effect"):
        result["hypnosis"] = {"active_effect": hypnosis["active_effect"]}
    return result


def _compact_tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep action receipts and decision details that the turn brief doesn't cover."""
    out = dict(payload)
    out.pop("quick_rules", None)
    if "next_turn" in out:
        out["next_turn"] = _compact_tool_result(out["next_turn"])

    state = out.get("state")
    if isinstance(state, dict):
        # peek returns a snapshot without a brief or top-level actions.
        if "legal_actions" not in out and "legal_actions" in state:
            out["legal_actions"] = state["legal_actions"]
        brief_state = {
            key: state[key]
            for key in ("game", "state_seq", "takeover_paused", "takeover_hotkey")
            if key in state
        }
        fields_by_side = {
            "player": ("hand", "hand_count", "skill_item_choices", "souls", "intoxication_stage"),
            "goddess": (
                "active_rules", "pending_rule_proposal", "rule_proposal_options",
                "shuffle_peek_memory", "souls", "intoxication_stage",
            ),
        }
        for side, fields in fields_by_side.items():
            view = state.get(side, {})
            brief_state[side] = {key: view[key] for key in fields if view.get(key) not in (None, [])}
        if "directives" in state:
            brief_state["directives"] = _compact_directives(state["directives"])
        out["state"] = brief_state
    if out.get("directives") is not None:
        out["directives"] = _compact_directives(out["directives"])
    if "legal_actions" in out:
        out["legal_actions"] = [
            {key: value for key, value in action.items() if key != "voice_options"}
            for action in out["legal_actions"]
        ]
    return out


async def _execute_mcp_op(
    session: ClientSession, req: dict[str, Any], *, compact: bool = False
) -> dict[str, Any]:
    """Execute a single MCP operation against an already-initialized ClientSession."""
    t0 = time.monotonic()
    op = req.get("op")
    if op is None:
        if "tool" in req:
            op = "tool"
        elif "resource" in req:
            op = "resource"
        elif "prompt" in req:
            op = "prompt"
        elif req.get("list_tools"):
            op = "list_tools"
        else:
            return {
                "ok": False,
                "error": "Request must specify 'tool', 'resource', 'prompt', or 'list_tools'.",
                "client_elapsed_ms": 0.0,
            }

    try:
        if op == "list_tools":
            tools = (await session.list_tools()).tools
            prompts = (await session.list_prompts()).prompts
            resources = (await session.list_resources()).resources
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            return {
                "ok": True,
                "client_elapsed_ms": elapsed,
                "tools": [t.name for t in tools],
                "prompts": [p.name for p in prompts],
                "resources": [str(r.uri) for r in resources],
            }

        if op == "tool":
            name = str(req["tool"])
            raw_args = req.get("args")
            if raw_args is None and "arguments" in req:
                raw_args = req.get("arguments")
            args = raw_args or {}
            if not isinstance(args, dict):
                raise ValueError("'args' must be a JSON object")
            raw_res = await session.call_tool(name, args)
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            payload = _extract_tool_payload(raw_res)
            if req.get("compact", compact) and isinstance(payload, dict):
                payload = _compact_tool_result(payload)
            return {
                "ok": True,
                "tool": name,
                "client_elapsed_ms": elapsed,
                "result": payload,
            }

        if op == "resource":
            uri = str(req["resource"])
            res = await session.read_resource(uri)
            text = res.contents[0].text if res.contents else ""
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            return {
                "ok": True,
                "resource": uri,
                "client_elapsed_ms": elapsed,
                "text": text,
            }

        if op == "prompt":
            name = str(req["prompt"])
            res = await session.get_prompt(name)
            text = res.messages[0].content.text if res.messages else ""
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            return {
                "ok": True,
                "prompt": name,
                "client_elapsed_ms": elapsed,
                "text": text,
            }

        return {
            "ok": False,
            "error": f"Unknown op: {op}",
            "client_elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "client_elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        }


async def _run_oneshot(url: str, req: dict[str, Any]) -> dict[str, Any]:
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            return await _execute_mcp_op(session, req)


async def _run_interactive(url: str, *, compact: bool) -> int:
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            info = await _execute_mcp_op(session, {"op": "list_tools"})
            print(
                json.dumps(
                    {
                        "ready": True,
                        "url": url,
                        "tools": info.get("tools", []),
                        "prompts": info.get("prompts", []),
                        "resources": info.get("resources", []),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )

            loop = asyncio.get_running_loop()
            while True:
                line = await loop.run_in_executor(None, sys.stdin.readline)
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as exc:
                    print(
                        json.dumps({"ok": False, "error": f"Invalid JSON: {exc}"}),
                        flush=True,
                    )
                    continue
                if req.get("quit") or req.get("op") == "quit":
                    print(json.dumps({"ok": True, "quit": True}), flush=True)
                    break
                resp = await _execute_mcp_op(session, req, compact=compact)
                print(json.dumps(resp, ensure_ascii=False), flush=True)
    return 0


async def _run_daemon(url: str, control_host: str, control_port: int, *, compact: bool) -> int:
    """Keep a persistent Streamable HTTP ClientSession open behind a local JSON endpoint."""
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            meta = await _execute_mcp_op(session, {"op": "list_tools"})
            op_lock = asyncio.Lock()
            server_holder: dict[str, uvicorn.Server | None] = {"server": None}

            async def status_handler(_request: Request) -> JSONResponse:
                return JSONResponse(
                    {
                        "ok": True,
                        "url": url,
                        "tools": meta.get("tools", []),
                        "prompts": meta.get("prompts", []),
                        "resources": meta.get("resources", []),
                    }
                )

            async def call_handler(request: Request) -> JSONResponse:
                body = await request.json()
                async with op_lock:
                    resp = await _execute_mcp_op(session, body, compact=compact)
                return JSONResponse(resp)

            async def shutdown_handler(_request: Request) -> JSONResponse:
                srv = server_holder.get("server")
                if srv is not None:
                    srv.should_exit = True
                return JSONResponse({"ok": True, "shutting_down": True})

            ctrl_app = Starlette(
                routes=[
                    Route("/status", status_handler, methods=["GET"]),
                    Route("/call", call_handler, methods=["POST"]),
                    Route("/shutdown", shutdown_handler, methods=["POST"]),
                ]
            )
            uv_cfg = uvicorn.Config(
                ctrl_app,
                host=control_host,
                port=control_port,
                log_level="warning",
            )
            server = uvicorn.Server(uv_cfg)
            server_holder["server"] = server
            print(
                json.dumps(
                    {
                        "ready": True,
                        "mode": "daemon",
                        "url": url,
                        "control_url": f"http://{control_host}:{control_port}",
                        "tools": meta.get("tools", []),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            await server.serve()
    return 0


async def _call_via_daemon(
    control_host: str,
    control_port: int,
    req: dict[str, Any],
    *,
    shutdown: bool = False,
    status_only: bool = False,
    timeout: float = 180.0,
) -> dict[str, Any]:
    base = f"http://{control_host}:{control_port}"
    effective_timeout = float(timeout)
    req_args = req.get("args") if isinstance(req, dict) else None
    if isinstance(req_args, dict):
        for key in ("timeout_seconds", "wait_timeout_seconds"):
            raw_val = req_args.get(key)
            if isinstance(raw_val, (int, float)) and raw_val > 0:
                effective_timeout = max(effective_timeout, float(raw_val) + 30.0)
    async with httpx.AsyncClient(timeout=effective_timeout) as client:
        if shutdown:
            r = await client.post(f"{base}/shutdown")
            return r.json()
        if status_only:
            r = await client.get(f"{base}/status")
            return r.json()
        r = await client.post(f"{base}/call", json=req)
        return r.json()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tipsy-goddess-client",
        description="Lightweight real Streamable HTTP MCP client CLI for Tipsy Goddess.",
    )
    parser.add_argument(
        "--url",
        type=str,
        default="http://127.0.0.1:47651/mcp/player",
        help="Target MCP Streamable HTTP endpoint (/mcp/player or /mcp/goddess).",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        default=False,
        help="Run persistent MCP session daemon listening on --control-port.",
    )
    parser.add_argument(
        "--control-host",
        type=str,
        default="127.0.0.1",
        help="Loopback bind/connect host for daemon mode (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--control-port",
        type=int,
        default=18765,
        help="Loopback port for --daemon mode (default: 18765).",
    )
    parser.add_argument(
        "--via-port",
        type=int,
        default=None,
        help="Send command through an already-running --daemon on this loopback port.",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        default=False,
        help="Run persistent interactive JSONL stdin/stdout session.",
    )
    parser.add_argument("--tool", type=str, default=None, help="MCP tool name to call.")
    parser.add_argument(
        "--args",
        type=str,
        default="{}",
        help="JSON object, '-' for UTF-8 stdin, or '@path' for a UTF-8 JSON file.",
    )
    parser.add_argument(
        "--compact",
        action=argparse.BooleanOptionalAction,
        help="Show turn briefs, events and decisions without full snapshots or voice lists.",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        default=False,
        help="List available tools, prompts, and resources.",
    )
    parser.add_argument(
        "--read-resource",
        type=str,
        default=None,
        help="Read an MCP resource URI (e.g. game://rules or game://catalog).",
    )
    parser.add_argument(
        "--get-prompt",
        type=str,
        default=None,
        help="Fetch an MCP prompt (e.g. darling_persona or femme_soule_persona).",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        default=False,
        help="Query daemon status (requires --via-port).",
    )
    parser.add_argument(
        "--shutdown",
        action="store_true",
        default=False,
        help="Cleanly shut down a running --daemon and release its MCP seat.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="HTTP timeout in seconds when calling --via-port (default: 180; auto-padded +30s above args.timeout_seconds).",
    )
    return parser


def _build_request(args: argparse.Namespace) -> dict[str, Any]:
    if args.list_tools:
        return {"op": "list_tools"}
    if args.read_resource:
        return {"op": "resource", "resource": args.read_resource}
    if args.get_prompt:
        return {"op": "prompt", "prompt": args.get_prompt}
    if args.tool:
        source = args.args or "{}"
        if source == "-":
            source = sys.stdin.read().removeprefix("\ufeff")
        elif source.startswith("@"):
            source = Path(source[1:]).read_text(encoding="utf-8-sig")
        parsed_args = json.loads(source)
        if not isinstance(parsed_args, dict):
            raise ValueError("--args must decode to a JSON object")
        req = {"op": "tool", "tool": args.tool, "args": parsed_args}
        if args.compact is not None:
            req["compact"] = args.compact
        return req
    return {"op": "list_tools"}


def main(argv: list[str] | None = None) -> int:
    # Ensure UTF-8 stdio on Windows PowerShell for Chinese/Japanese dialogue
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")

    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.daemon:
        return asyncio.run(
            _run_daemon(args.url, args.control_host, args.control_port, compact=bool(args.compact))
        )

    if args.interactive:
        return asyncio.run(_run_interactive(args.url, compact=bool(args.compact)))

    control_only = args.via_port is not None and (args.shutdown or args.status)
    try:
        req = {} if control_only else _build_request(args)
    except (OSError, ValueError) as exc:
        parser.error(f"Invalid --args: {exc}. Use UTF-8 JSON via --args @file or --args -.")

    if args.via_port is not None:
        resp = asyncio.run(
            _call_via_daemon(
                args.control_host,
                args.via_port,
                req,
                shutdown=args.shutdown,
                status_only=args.status,
                timeout=args.timeout,
            )
        )
        print(json.dumps(resp, ensure_ascii=False))
        return 0 if resp.get("ok", True) else 1

    resp = asyncio.run(_run_oneshot(args.url, req))
    print(json.dumps(resp, ensure_ascii=False))
    return 0 if resp.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Zero-dependency OBS WebSocket v5 controller & auto-stop recorder for Tipsy Goddess.

Connects to OBS Studio (ws://127.0.0.1:4455), sets up a clean game-only capture
scene (`TipsyGoddess_Live`) with WGC window capture + game-only WASAPI audio
(muting mic/desktop audio cleanly and restoring on stop), verifies capture via
GetSourceScreenshot, starts recording with exact wall-clock sync metadata, and
can auto-stop recording cleanly after `match_ended` in the JSONL match log.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCENE_NAME = "TipsyGoddess_Live"
VIDEO_SOURCE_NAME = "TipsyGoddess_Window"
AUDIO_SOURCE_NAME = "TipsyGoddess_GameAudio"


class SimpleWSClient:
    """Minimal RFC 6455 text WebSocket client over localhost TCP (zero third-party deps)."""

    def __init__(self, host: str = "127.0.0.1", port: int = 4455, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._handshake()

    def _handshake(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed prematurely")
            buf += chunk
        header = buf.split(b"\r\n\r\n", 1)[0].decode("utf-8", errors="replace")
        if " 101 " not in header.splitlines()[0]:
            raise ConnectionError(f"WebSocket handshake failed: {header.splitlines()[0]}")
        self._leftover = buf.split(b"\r\n\r\n", 1)[1]

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._leftover:
            take = min(n, len(self._leftover))
            out.extend(self._leftover[:take])
            self._leftover = self._leftover[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("WebSocket connection closed")
            out.extend(chunk)
        return bytes(out)

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])  # FIN=1, opcode=text
        length = len(payload)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack("!Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _send_pong(self, payload: bytes) -> None:
        header = bytearray([0x8A])  # FIN=1, opcode=pong
        length = len(payload)
        mask = os.urandom(4)
        header.append(0x80 | length)
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length) if length else b""
            if mask is not None:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:  # Close
                raise ConnectionError("WebSocket closed by OBS")
            if opcode == 0x9:  # Ping
                self._send_pong(payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            fragments.append(payload)
            if fin:
                return b"".join(fragments).decode("utf-8")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


class OBSClient:
    """OBS WebSocket v5 RPC client."""

    def __init__(self, host: str = "127.0.0.1", port: int = 4455, password: str = "") -> None:
        self.ws = SimpleWSClient(host, port, timeout=15.0)
        hello = json.loads(self.ws.recv_text())
        if hello.get("op") != 0:
            raise RuntimeError(f"Expected OBS Hello (op=0), got: {hello}")
        ident_data: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = (hello.get("d") or {}).get("authentication")
        if auth and password:
            secret = base64.b64encode(
                hashlib.sha256((password + auth["salt"]).encode("utf-8")).digest()
            ).decode("ascii")
            auth_resp = base64.b64encode(
                hashlib.sha256((secret + auth["challenge"]).encode("utf-8")).digest()
            ).decode("ascii")
            ident_data["authentication"] = auth_resp
        self.ws.send_text(json.dumps({"op": 1, "d": ident_data}))
        identified = json.loads(self.ws.recv_text())
        if identified.get("op") != 2:
            raise RuntimeError(f"OBS Identify failed: {identified}")

    def call(self, request_type: str, request_data: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = str(uuid.uuid4())
        payload: dict[str, Any] = {
            "op": 6,
            "d": {
                "requestType": request_type,
                "requestId": req_id,
            },
        }
        if request_data:
            payload["d"]["requestData"] = request_data
        self.ws.send_text(json.dumps(payload, ensure_ascii=False))
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("op") == 7 and (msg.get("d") or {}).get("requestId") == req_id:
                d = msg["d"]
                status = d.get("requestStatus") or {}
                if not status.get("result"):
                    raise RuntimeError(
                        f"OBS request {request_type} failed: code={status.get('code')} comment={status.get('comment')}"
                    )
                return d.get("responseData") or {}

    def try_call(self, request_type: str, request_data: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any] | str]:
        try:
            return True, self.call(request_type, request_data)
        except Exception as exc:
            return False, str(exc)

    def close(self) -> None:
        self.ws.close()


def _find_obs_window_string(
    obs: OBSClient,
    input_name: str,
    exe_match: str = "PUKEY_GODDESS_SHOT_TRICK",
    title_match: str = "酒鬼女神",
) -> str | None:
    ok, data = obs.try_call(
        "GetInputPropertiesListPropertyItems",
        {"inputName": input_name, "propertyName": "window"},
    )
    if not ok or not isinstance(data, dict):
        return None
    items = data.get("propertyItems") or []
    # Pass 1: exact UnrealWindow + game title / exe match (never match UE4SS debug console)
    for item in items:
        val = str(item.get("itemValue") or "")
        name = str(item.get("itemName") or "")
        if "ue4ss" in val.lower() or "ue4ss" in name.lower():
            continue
        if "unrealwindow" in val.lower() and (
            exe_match.lower() in val.lower() or title_match in val or title_match in name
        ):
            return val
    # Pass 2: title match without UE4SS
    for item in items:
        val = str(item.get("itemValue") or "")
        name = str(item.get("itemName") or "")
        if "ue4ss" in val.lower() or "ue4ss" in name.lower():
            continue
        if title_match in val or title_match in name:
            return val
    # Pass 3: exe match without UE4SS/ConsoleWindowClass
    for item in items:
        val = str(item.get("itemValue") or "")
        name = str(item.get("itemName") or "")
        if "ue4ss" in val.lower() or "consolewindowclass" in val.lower():
            continue
        if exe_match.lower() in val.lower() or exe_match.lower() in name.lower():
            return val
    return None


def cmd_setup(obs: OBSClient, args: argparse.Namespace) -> dict[str, Any]:
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_path = out_dir / "obs_session_state.json"

    prev_scene = (obs.call("GetCurrentProgramScene") or {}).get("currentProgramSceneName")

    # 1. Create or reuse dedicated scene
    scenes = [s["sceneName"] for s in (obs.call("GetSceneList").get("scenes") or [])]
    if SCENE_NAME not in scenes:
        obs.call("CreateScene", {"sceneName": SCENE_NAME})
    obs.call("SetCurrentProgramScene", {"sceneName": SCENE_NAME})

    # 2. Ensure window_capture input exists & points to the game window (WGC method=2, cursor=false)
    inputs = {i["inputName"]: i for i in (obs.call("GetInputList").get("inputs") or [])}
    video_settings = {
        "method": 2,       # Windows 10/11 Graphics Capture (WGC) - crisp DX12 capture
        "cursor": False,   # Clean video without stray mouse cursor
        "priority": 2,     # Match executable name
        "force_sdr": False,
    }
    if VIDEO_SOURCE_NAME not in inputs:
        obs.call(
            "CreateInput",
            {
                "sceneName": SCENE_NAME,
                "inputName": VIDEO_SOURCE_NAME,
                "inputKind": "window_capture",
                "inputSettings": video_settings,
                "sceneItemEnabled": True,
            },
        )
    else:
        # Ensure it's in our scene
        items = obs.call("GetSceneItemList", {"sceneName": SCENE_NAME}).get("sceneItems") or []
        if not any(it.get("sourceName") == VIDEO_SOURCE_NAME for it in items):
            obs.call("CreateSceneItem", {"sceneName": SCENE_NAME, "sourceName": VIDEO_SOURCE_NAME})

    # Discover exact OBS window identifier from live properties list
    win_val = _find_obs_window_string(obs, VIDEO_SOURCE_NAME, args.exe_match)
    if win_val:
        video_settings["window"] = win_val
    obs.call("SetInputSettings", {"inputName": VIDEO_SOURCE_NAME, "inputSettings": video_settings, "overlay": True})

    # Fit video item cleanly to canvas (1920x1080)
    video_cfg = obs.call("GetVideoSettings")
    base_w = float(video_cfg.get("baseWidth") or 1920)
    base_h = float(video_cfg.get("baseHeight") or 1080)
    item_id = obs.call(
        "GetSceneItemId",
        {"sceneName": SCENE_NAME, "sourceName": VIDEO_SOURCE_NAME},
    )["sceneItemId"]
    obs.call(
        "SetSceneItemTransform",
        {
            "sceneName": SCENE_NAME,
            "sceneItemId": item_id,
            "sceneItemTransform": {
                "positionX": 0.0,
                "positionY": 0.0,
                "boundsType": "OBS_BOUNDS_SCALE_INNER",
                "boundsWidth": base_w,
                "boundsHeight": base_h,
                "boundsAlignment": 0,
            },
        },
    )

    # 3. Ensure application-only audio capture exists (no mic/system noise)
    audio_settings = {
        "priority": 2,
    }
    if win_val:
        audio_settings["window"] = win_val
    if AUDIO_SOURCE_NAME not in inputs:
        ok_aud, aud_res = obs.try_call(
            "CreateInput",
            {
                "sceneName": SCENE_NAME,
                "inputName": AUDIO_SOURCE_NAME,
                "inputKind": "wasapi_process_output_capture",
                "inputSettings": audio_settings,
                "sceneItemEnabled": True,
            },
        )
    else:
        ok_aud = True
        items = obs.call("GetSceneItemList", {"sceneName": SCENE_NAME}).get("sceneItems") or []
        if not any(it.get("sourceName") == AUDIO_SOURCE_NAME for it in items):
            obs.call("CreateSceneItem", {"sceneName": SCENE_NAME, "sourceName": AUDIO_SOURCE_NAME})
        obs.call("SetInputSettings", {"inputName": AUDIO_SOURCE_NAME, "inputSettings": audio_settings, "overlay": True})

    # Mute any global mic / desktop audio inputs while recording game-only audio, saving prior mute state
    saved_mutes: dict[str, bool] = {}
    if ok_aud:
        all_inputs = obs.call("GetInputList").get("inputs") or []
        for inp in all_inputs:
            kind = str(inp.get("inputKind") or "")
            name = str(inp.get("inputName") or "")
            if name == AUDIO_SOURCE_NAME:
                obs.try_call("SetInputMute", {"inputName": name, "inputMuted": False})
                continue
            if kind in ("wasapi_input_capture", "wasapi_output_capture"):
                ok_m, m_data = obs.try_call("GetInputMute", {"inputName": name})
                if ok_m and isinstance(m_data, dict):
                    saved_mutes[name] = bool(m_data.get("inputMuted"))
                    obs.try_call("SetInputMute", {"inputName": name, "inputMuted": True})

    # 4. Set record directory to our match_logs/live_record folder
    obs.call("SetRecordDirectory", {"recordDirectory": str(out_dir)})

    # 5. Wait briefly for WGC frame and capture verification screenshot
    time.sleep(1.0)
    shot_path = out_dir / "obs_preview_verify.png"
    obs.call(
        "SaveSourceScreenshot",
        {
            "sourceName": SCENE_NAME,
            "imageFormat": "png",
            "imageFilePath": str(shot_path),
            "imageWidth": 1280,
            "imageHeight": 720,
        },
    )

    state = {
        "prev_scene": prev_scene,
        "scene_name": SCENE_NAME,
        "video_source": VIDEO_SOURCE_NAME,
        "audio_source": AUDIO_SOURCE_NAME,
        "matched_window": win_val,
        "game_audio_ok": ok_aud,
        "saved_mutes": saved_mutes,
        "record_dir": str(out_dir),
        "preview_screenshot": str(shot_path),
        "video_settings": video_cfg,
    }
    meta_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state


def _restore_audio_mutes(obs: OBSClient, out_dir: Path) -> None:
    meta_path = out_dir / "obs_session_state.json"
    if not meta_path.exists():
        return
    try:
        state = json.loads(meta_path.read_text(encoding="utf-8"))
        for name, was_muted in (state.get("saved_mutes") or {}).items():
            obs.try_call("SetInputMute", {"inputName": name, "inputMuted": bool(was_muted)})
    except Exception:
        pass


def cmd_start(obs: OBSClient, args: argparse.Namespace) -> dict[str, Any]:
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    status = obs.call("GetRecordStatus")
    if status.get("outputActive"):
        return {"already_recording": True, "status": status}

    wall_before = time.time()
    obs.call("StartRecord")
    wall_after = time.time()
    wall_ts = (wall_before + wall_after) / 2.0

    # Wait briefly to confirm active
    time.sleep(0.4)
    status = obs.call("GetRecordStatus")
    meta = {
        "record_start_wall_ts": wall_ts,
        "record_start_iso": datetime.fromtimestamp(wall_ts, tz=timezone.utc).isoformat(),
        "out_dir": str(out_dir),
        "status": status,
    }
    (out_dir / "recording_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return meta


def cmd_stop(obs: OBSClient, args: argparse.Namespace) -> dict[str, Any]:
    out_dir = Path(args.out_dir).resolve()
    status = obs.call("GetRecordStatus")
    res: dict[str, Any] = {"was_recording": bool(status.get("outputActive"))}
    if status.get("outputActive"):
        stop_data = obs.call("StopRecord")
        wall_end = time.time()
        res["outputPath"] = stop_data.get("outputPath")
        res["record_end_wall_ts"] = wall_end
        res["record_end_iso"] = datetime.fromtimestamp(wall_end, tz=timezone.utc).isoformat()
        meta_path = out_dir / "recording_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        meta.update(res)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _restore_audio_mutes(obs, out_dir)
    return res


def cmd_watch_stop(args: argparse.Namespace) -> dict[str, Any]:
    """Background watcher: stops OBS cleanly N seconds after match_ended appears in a new JSONL log."""
    out_dir = Path(args.out_dir).resolve()
    meta_path = out_dir / "recording_meta.json"
    start_ts = time.time()
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            start_ts = float(meta.get("record_start_wall_ts") or start_ts)
        except Exception:
            pass

    existing_ended: set[tuple[str, int]] = set()
    for p in out_dir.glob("*.jsonl"):
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            for idx, line in enumerate(lines):
                if '"match_ended"' in line:
                    existing_ended.add((p.name, idx))
        except Exception:
            pass

    deadline = time.monotonic() + float(args.max_wait_seconds)
    detected: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        for p in sorted(out_dir.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                if p.stat().st_mtime < start_ts - 5.0:
                    continue
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                for idx, line in enumerate(lines):
                    if '"match_ended"' in line and (p.name, idx) not in existing_ended:
                        detected = {
                            "jsonl_file": str(p),
                            "line_index": idx,
                            "detected_wall_ts": time.time(),
                        }
                        try:
                            detected["record"] = json.loads(line)
                        except Exception:
                            pass
                        break
            except Exception:
                pass
            if detected:
                break
        if detected:
            break
        time.sleep(0.5)

    if not detected:
        return {"stopped": False, "reason": "timeout"}

    time.sleep(float(args.post_roll_seconds))
    obs = OBSClient(args.host, args.port, args.password)
    try:
        stop_res = cmd_stop(obs, args)
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        meta["match_ended_event"] = detected
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"stopped": True, "detected": detected, "stop": stop_res}
    finally:
        obs.close()


def cmd_auto_record(args: argparse.Namespace) -> dict[str, Any]:
    """Wait for Player seat claim (or Turn 1 start), start OBS recording immediately, then auto-stop after match_ended."""
    import urllib.request

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ipc_dir = Path.home() / "AppData" / "Local" / "TipsyGoddessMCP" / "ipc"

    start_deadline = time.monotonic() + float(args.max_wait_seconds)
    trigger_reason = None
    while time.monotonic() < start_deadline:
        # Trigger 1: Player seat engaged via /mcp/player (fallback to claimed if older /health)
        try:
            with urllib.request.urlopen("http://127.0.0.1:47651/health", timeout=2) as r:
                h = json.loads(r.read().decode("utf-8"))
                player_seat = (h.get("seats") or {}).get("player") or {}
                if "engaged" in player_seat:
                    if player_seat.get("engaged"):
                        trigger_reason = "player_seat_engaged"
                        break
                elif player_seat.get("claimed"):
                    trigger_reason = "player_seat_claimed"
                    break
        except Exception:
            pass
        # Trigger 2: Match advanced to Turn 1+ (in case human plays directly)
        if not getattr(args, "wait_player_claim", False):
            try:
                files = sorted(ipc_dir.glob("state_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
                if files:
                    st = json.loads(files[0].read_text(encoding="utf-8"))
                    g = st.get("game") or {}
                    if (g.get("turn_number") or 0) >= 1 or g.get("phase") in (
                        "player_turn",
                        "goddess_turn",
                        "player_select_glass",
                    ):
                        trigger_reason = f"game_active:{g.get('phase')}:t{g.get('turn_number')}"
                        break
            except Exception:
                pass
        time.sleep(0.2)

    if not trigger_reason:
        return {"started": False, "reason": "wait_start_timeout"}

    obs = OBSClient(args.host, args.port, args.password)
    try:
        start_meta = cmd_start(obs, args)
        meta_path = out_dir / "recording_meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["trigger_reason"] = trigger_reason
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        obs.close()

    print(
        json.dumps({"started": True, "trigger_reason": trigger_reason, "start": start_meta}, ensure_ascii=False),
        flush=True,
    )
    stop_res = cmd_watch_stop(args)
    return {"started": True, "trigger_reason": trigger_reason, "start": start_meta, "watch_stop": stop_res}


def cmd_status(obs: OBSClient, args: argparse.Namespace) -> dict[str, Any]:
    return {
        "version": obs.call("GetVersion"),
        "scene": obs.call("GetCurrentProgramScene"),
        "record_status": obs.call("GetRecordStatus"),
        "record_dir": obs.call("GetRecordDirectory"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="OBS WebSocket v5 controller for Tipsy Goddess")
    parser.add_argument("action", choices=["setup", "start", "stop", "watch-stop", "auto-record", "status"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4455)
    parser.add_argument("--password", default="")
    parser.add_argument(
        "--out-dir",
        default=str(Path("match_logs") / "live_record"),
    )
    parser.add_argument("--exe-match", default="PUKEY_GODDESS_SHOT_TRICK")
    parser.add_argument("--post-roll-seconds", type=float, default=10.0)
    parser.add_argument("--max-wait-seconds", type=float, default=3600.0)
    parser.add_argument("--wait-player-claim", action="store_true")
    args = parser.parse_args()

    if args.action == "watch-stop":
        res = cmd_watch_stop(args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.action == "auto-record":
        res = cmd_auto_record(args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    obs = OBSClient(args.host, args.port, args.password)
    try:
        if args.action == "setup":
            res = cmd_setup(obs, args)
        elif args.action == "start":
            res = cmd_start(obs, args)
        elif args.action == "stop":
            res = cmd_stop(obs, args)
        else:
            res = cmd_status(obs, args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        obs.close()


if __name__ == "__main__":
    raise SystemExit(main())

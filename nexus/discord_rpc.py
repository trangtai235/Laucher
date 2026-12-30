import json
import os
import struct
import threading
import time
import uuid
from typing import Optional

DEFAULT_DISCORD_CLIENT_ID = "1357924680135792468"


def encode_ipc_frame(opcode: int, payload: dict) -> bytes:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return struct.pack("<II", int(opcode), len(raw)) + raw


def decode_ipc_frame(data: bytes) -> tuple[int, dict]:
    if len(data) < 8:
        raise ValueError("IPC frame too short")
    opcode, length = struct.unpack("<II", data[:8])
    body = data[8:8 + length]
    return opcode, json.loads(body.decode("utf-8"))


def build_activity_payload(title: str, start_ts: int, pid: Optional[int] = None) -> dict:
    return {
        "cmd": "SET_ACTIVITY",
        "args": {
            "pid": int(pid if pid is not None else os.getpid()),
            "activity": {
                "details": f"Đang chơi {title}"[:128],
                "state": "Nexus Game Launcher",
                "timestamps": {"start": int(start_ts)},
            },
        },
        "nonce": uuid.uuid4().hex,
    }


class DiscordRPCClient:
    """Zero-dependency Discord Rich Presence over Windows named pipes (best-effort, non-blocking)."""

    def __init__(self, client_id: str = DEFAULT_DISCORD_CLIENT_ID):
        self.client_id = str(client_id or DEFAULT_DISCORD_CLIENT_ID).strip()
        self._lock = threading.Lock()
        self._pipe = None
        self._enabled = True

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self.clear()

    def _connect_locked(self) -> bool:
        if self._pipe is not None:
            return True
        if os.name != "nt":
            return False
        for i in range(10):
            pipe_path = rf"\\.\pipe\discord-ipc-{i}"
            try:
                f = open(pipe_path, "r+b", buffering=0)
                hs = encode_ipc_frame(0, {"v": 1, "client_id": self.client_id})
                f.write(hs)
                # Read handshake reply header best-effort
                hdr = f.read(8)
                if hdr and len(hdr) == 8:
                    _, ln = struct.unpack("<II", hdr)
                    if ln > 0:
                        f.read(ln)
                self._pipe = f
                return True
            except Exception:
                continue
        return False

    def _send_async(self, payload: dict) -> None:
        def _worker():
            with self._lock:
                try:
                    if not self._connect_locked():
                        return
                    self._pipe.write(encode_ipc_frame(1, payload))
                    hdr = self._pipe.read(8)
                    if hdr and len(hdr) == 8:
                        _, ln = struct.unpack("<II", hdr)
                        if ln > 0:
                            self._pipe.read(ln)
                except Exception:
                    self._close_locked()

        threading.Thread(target=_worker, daemon=True).start()

    def set_playing(self, title: str, start_ts: Optional[int] = None) -> None:
        if not self._enabled or not title:
            return
        ts = int(start_ts if start_ts is not None else time.time())
        self._send_async(build_activity_payload(title, ts))

    def clear(self) -> None:
        payload = {
            "cmd": "SET_ACTIVITY",
            "args": {"pid": os.getpid(), "activity": None},
            "nonce": uuid.uuid4().hex,
        }
        with self._lock:
            if self._pipe is None:
                return
        self._send_async(payload)

    def _close_locked(self) -> None:
        if self._pipe is not None:
            try:
                self._pipe.close()
            except Exception:
                pass
            self._pipe = None

    def close(self) -> None:
        with self._lock:
            self._close_locked()

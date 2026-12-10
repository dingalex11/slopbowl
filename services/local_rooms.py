"""In-memory sessions for offline in-person rooms.

The normal online/in-person paths use Firebase identity and Firestore room metadata.
That is correct for cloud rooms, but it makes a local human-reader match depend on the
network. A local room is deliberately separate: it has a random room code, a random
session token held only by the moderator station, and no Firestore document.

Tokens are stored as SHA-256 digests so a process dump or a debug view cannot replay
one. The registry is process-local; room snapshots (``services.room_snapshots``) are
what let the match survive a server restart.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from core.config import PROJECT_ROOT

LOCAL_ROOM_PREFIX = "local-"
LOCAL_ROOM_TTL_SECONDS = 12 * 60 * 60
# Digests, not tokens: the session token itself never touches the disk.
LOCAL_ROOM_REGISTRY_PATH = PROJECT_ROOT / "data" / "local_rooms.json"


@dataclass(frozen=True)
class LocalRoom:
    room_id: str
    owner_uid: str
    mode: str
    token_digest: str
    created_at: float


_LOCK = threading.Lock()
_ROOMS: dict[str, LocalRoom] = {}
_REGISTRY_LOADED = False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _read_registry_locked() -> None:
    """Restore sessions after a process restart, without restoring any raw token."""
    global _REGISTRY_LOADED
    if _REGISTRY_LOADED:
        return
    _REGISTRY_LOADED = True
    try:
        raw = json.loads(LOCAL_ROOM_REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return
    if not isinstance(raw, dict):
        return
    for room_id, item in raw.items():
        if not isinstance(room_id, str) or not isinstance(item, dict):
            continue
        try:
            room = LocalRoom(
                room_id=room_id,
                owner_uid=str(item["owner_uid"]),
                mode=str(item["mode"]),
                token_digest=str(item["token_digest"]),
                created_at=float(item["created_at"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if room.mode in {"in_person", "in_person_ai"}:
            _ROOMS[room_id] = room


def _save_registry_locked() -> None:
    try:
        LOCAL_ROOM_REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {room_id: asdict(room) for room_id, room in _ROOMS.items()}
        fd, temporary = tempfile.mkstemp(
            prefix=".local-rooms-", suffix=".tmp", dir=str(LOCAL_ROOM_REGISTRY_PATH.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, LOCAL_ROOM_REGISTRY_PATH)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    except OSError:
        # The in-memory session still works for this process; a disk failure must not
        # prevent a moderator from starting a match.
        pass


def _purge_expired(now: float | None = None) -> None:
    now = time.time() if now is None else now
    expired = [
        room_id
        for room_id, room in _ROOMS.items()
        if now - room.created_at > LOCAL_ROOM_TTL_SECONDS
    ]
    for room_id in expired:
        _ROOMS.pop(room_id, None)
    if expired:
        _save_registry_locked()


def create_local_room(*, mode: str = "in_person", owner_uid: str | None = None) -> tuple[dict, str]:
    """Allocate a local room and return ``(room_payload, token)``.

    The caller must send ``token`` only to the station that created the room. The
    token is never persisted in Firestore and is not accepted by cloud room routes.
    """
    if mode not in {"in_person", "in_person_ai"}:
        raise ValueError("Local rooms support in-person modes only")
    if owner_uid is not None and (not isinstance(owner_uid, str) or not owner_uid):
        raise ValueError("Invalid local owner")
    now = time.time()
    with _LOCK:
        _read_registry_locked()
        _purge_expired(now)
        for _ in range(8):
            room_id = LOCAL_ROOM_PREFIX + secrets.token_hex(4)
            if room_id in _ROOMS:
                continue
            token = secrets.token_urlsafe(32)
            room = LocalRoom(
                room_id=room_id,
                owner_uid=owner_uid or ("local-" + secrets.token_hex(6)),
                mode=mode,
                token_digest=_digest(token),
                created_at=now,
            )
            _ROOMS[room_id] = room
            _save_registry_locked()
            return {"room_id": room_id, "mode": mode, "local": True, "owner_uid": room.owner_uid}, token
    raise RuntimeError("Could not allocate a local room")


def get_local_room(room_id: str) -> LocalRoom | None:
    if not isinstance(room_id, str):
        return None
    with _LOCK:
        _read_registry_locked()
        _purge_expired()
        return _ROOMS.get(room_id)


def is_local_room(room_id: str) -> bool:
    return get_local_room(room_id) is not None


def verify_local_token(room_id: str, token: str) -> LocalRoom | None:
    if not isinstance(token, str) or not token or len(token) > 256:
        return None
    room = get_local_room(room_id)
    if room is None:
        return None
    return room if secrets.compare_digest(room.token_digest, _digest(token)) else None


def delete_local_room(room_id: str) -> None:
    with _LOCK:
        _read_registry_locked()
        _ROOMS.pop(room_id, None)
        _save_registry_locked()

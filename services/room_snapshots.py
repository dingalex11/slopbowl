"""Atomic on-disk snapshots for in-person room recovery.

A live match is held in memory by ``ScienceBowlModerator``. A page refresh can ask the
server for its state, but a process restart would otherwise erase the match. These
snapshots are deliberately local files, not Firestore writes: they must work in an
offline human-reader room. Only the server writes them; the browser receives a
recovered copy over the authenticated room socket.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from core.config import ROOM_SNAPSHOT_DIR


def _path(room_id: str) -> Path:
    # Room ids are validated before they reach this module, but path joining must still
    # never allow a caller to escape the snapshot directory.
    safe = "".join(char for char in room_id if char.isalnum() or char in "-_")
    if not safe or safe != room_id:
        raise ValueError("Invalid room id for snapshot")
    return ROOM_SNAPSHOT_DIR / f"{safe}.json"


def save(room_id: str, snapshot: dict[str, Any]) -> None:
    ROOM_SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    target = _path(room_id)
    fd, temporary = tempfile.mkstemp(prefix=f".{room_id}-", suffix=".tmp", dir=str(ROOM_SNAPSHOT_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def load(room_id: str) -> dict[str, Any] | None:
    try:
        with _path(room_id).open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (FileNotFoundError, OSError, ValueError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def delete(room_id: str) -> None:
    try:
        _path(room_id).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass

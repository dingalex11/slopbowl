import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "slopbowl-fe316")


def _app_env():
    explicit = os.getenv("APP_ENV")
    if explicit:
        return explicit.strip().lower()
    # Render sets RENDER=true on every service. Default a hosted service to
    # production so local-room creation is loopback-only unless APP_ENV says otherwise.
    if os.getenv("RENDER", "").strip().lower() in {"1", "true", "yes"}:
        return "production"
    return "development"


APP_ENV = _app_env()
MAX_ROOMS = int(os.getenv("MAX_ROOMS", "100"))
# Rooms close after this much time with no player action (10 minutes by default).
ROOM_IDLE_TTL_SECONDS = int(os.getenv("ROOM_IDLE_TTL_SECONDS", "600"))
ROOM_REAP_INTERVAL_SECONDS = int(os.getenv("ROOM_REAP_INTERVAL_SECONDS", "30"))
INBOUND_QUEUE_SIZE = int(os.getenv("INBOUND_QUEUE_SIZE", "256"))
OUTBOUND_QUEUE_SIZE = int(os.getenv("OUTBOUND_QUEUE_SIZE", "512"))
MAX_WEBSOCKET_MESSAGE_BYTES = 1024 * 1024
MAX_FRAME_BYTES = 256 * 1024
MAX_AUDIO_BYTES = 700 * 1024
MAX_QUESTIONS_PER_BANK = 500

# Offline in-person rooms do not use Firebase. The token-authenticated local route is
# loopback-only in production; development/test hosts may opt into LAN access.
LOCAL_MODE_ENABLED = os.getenv("LOCAL_MODE_ENABLED", "1").lower() not in {"0", "false", "no"}
LOCAL_MODE_ALLOW_LAN = os.getenv("LOCAL_MODE_ALLOW_LAN", "0").lower() in {"1", "true", "yes"}
AUTH_VERIFY_TIMEOUT_SECONDS = float(os.getenv("AUTH_VERIFY_TIMEOUT_SECONDS", "8"))
ROOM_SNAPSHOT_DIR = PROJECT_ROOT / "data" / "room_snapshots"
CHALLENGE_RETENTION_DAYS = int(os.getenv("CHALLENGE_RETENTION_DAYS", "30"))

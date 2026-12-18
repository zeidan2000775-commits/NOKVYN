"""NOKVYN Configuration Loader — keeps all secrets strictly on the backend."""

from __future__ import annotations

import base64
import json
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"
BRAND_DIR = BASE_DIR / "brand"
DATA_DIR = Path(os.environ.get("NOKVYN_DATA_DIR", str(BACKEND_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()


def _ensure_local_secrets() -> tuple[bytes, str]:
    """Load or generate strong local AES-256 master key & HMAC session secret."""
    env_master = os.environ.get("NOKVYN_MASTER_KEY", "").strip()
    env_session = os.environ.get("NOKVYN_SESSION_SECRET", "").strip()
    secrets_file = DATA_DIR / ".secrets.local"

    stored: dict[str, str] = {}
    if secrets_file.exists():
        try:
            stored = json.loads(secrets_file.read_text(encoding="utf-8"))
        except Exception:
            stored = {}

    changed = False
    if env_master:
        master_b64 = env_master
    elif "master_key" in stored:
        master_b64 = stored["master_key"]
    else:
        master_b64 = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        stored["master_key"] = master_b64
        changed = True

    if env_session:
        session_secret = env_session
    elif "session_secret" in stored:
        session_secret = stored["session_secret"]
    else:
        session_secret = secrets.token_urlsafe(48)
        stored["session_secret"] = session_secret
        changed = True

    if changed:
        secrets_file.write_text(json.dumps(stored, indent=2), encoding="utf-8")
        try:
            os.chmod(secrets_file, 0o600)
        except OSError:
            pass

    raw_key = base64.urlsafe_b64decode(master_b64.encode("ascii"))
    if len(raw_key) != 32:
        # Derive exact 32-byte key if user supplied a custom string
        import hashlib
        raw_key = hashlib.sha256(raw_key).digest()
    return raw_key, session_secret


MASTER_KEY_BYTES, SESSION_SECRET = _ensure_local_secrets()

HOST = os.environ.get("NOKVYN_HOST", "127.0.0.1")
PORT = int(os.environ.get("NOKVYN_PORT", "8000"))
BASE_URL = os.environ.get("NOKVYN_BASE_URL", f"http://{HOST}:{PORT}").rstrip("/")
DB_PATH = Path(os.environ.get("NOKVYN_DB_PATH", str(DATA_DIR / "nokvyn.db")))

# Official Google / YouTube credentials (read dynamically so runtime env updates work)
def get_google_config() -> dict[str, str]:
    return {
        "client_id": os.environ.get("GOOGLE_CLIENT_ID", "").strip(),
        "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", "").strip(),
        "redirect_uri": os.environ.get(
            "GOOGLE_REDIRECT_URI", f"{BASE_URL}/api/auth/google/callback"
        ).strip(),
        "youtube_api_key": os.environ.get("YOUTUBE_API_KEY", "").strip(),
    }


def get_ai_config() -> dict[str, str]:
    return {
        "gemini_api_key": os.environ.get("GEMINI_API_KEY", "").strip(),
        "gemini_model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip(),
    }

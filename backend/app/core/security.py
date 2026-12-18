"""NOKVYN Security Layer — AES-256-GCM encryption, scrypt hashing, signed sessions, and rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import MASTER_KEY_BYTES, SESSION_SECRET

SESSION_COOKIE_NAME = "nokvyn_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days
ELEVATED_TTL_SECONDS = 60 * 30  # 30 minutes for Dashboard/Vault unlock


def hash_secret(plain: str) -> str:
    """Hash a password or PIN with scrypt and a 16-byte random salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        plain.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
    )
    return f"scrypt${base64.b64encode(salt).decode('ascii')}${base64.b64encode(dk).decode('ascii')}"


def verify_secret(plain: str, stored: str) -> bool:
    """Constant-time verification of a scrypt-hashed secret."""
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, salt_b64, dk_b64 = stored.split("$", 2)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(dk_b64.encode("ascii"))
        actual = hashlib.scrypt(
            plain.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def encrypt_text(plaintext: str, key: bytes = MASTER_KEY_BYTES) -> str:
    """Encrypt UTF-8 plaintext with AES-256-GCM and a fresh 96-bit nonce."""
    nonce = secrets.token_bytes(12)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_text(token: str, key: bytes = MASTER_KEY_BYTES) -> str:
    """Decrypt an AES-256-GCM token produced by encrypt_text."""
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, ciphertext = raw[:12], raw[12:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")


def encrypt_with_passphrase(plaintext: str, passphrase: str) -> str:
    """Encrypt backup archive using a user-supplied passphrase (scrypt + AES-256-GCM)."""
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    payload = encrypt_text(plaintext, key=key)
    return json.dumps({
        "format": "NOKVYN_ENCRYPTED_BACKUP_V1",
        "kdf": "scrypt",
        "cipher": "AES-256-GCM",
        "salt": base64.b64encode(salt).decode("ascii"),
        "payload": payload,
    }, ensure_ascii=False, indent=2)


def decrypt_with_passphrase(blob: str, passphrase: str) -> str:
    """Decrypt a backup archive created by encrypt_with_passphrase."""
    data = json.loads(blob)
    if data.get("format") != "NOKVYN_ENCRYPTED_BACKUP_V1":
        raise ValueError("Unsupported backup format")
    salt = base64.b64decode(data["salt"].encode("ascii"))
    key = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return decrypt_text(data["payload"], key=key)


def _sign(payload_b64: str) -> str:
    return hmac.new(
        SESSION_SECRET.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def create_signed_token(claims: dict[str, Any], ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    body = dict(claims)
    body["iat"] = int(time.time())
    body["exp"] = int(time.time()) + ttl_seconds
    body["jti"] = secrets.token_hex(8)
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    return f"{payload_b64}.{_sign(payload_b64)}"


def verify_signed_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.rsplit(".", 1)
        expected = _sign(payload_b64)
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


class SlidingWindowRateLimiter:
    """Simple in-memory rate limiter for auth & PIN endpoints."""

    def __init__(self, max_attempts: int = 8, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def check_and_record(self, key: str) -> bool:
        now = time.time()
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        self._hits[key] = recent
        if len(recent) >= self.max_attempts:
            return False
        self._hits[key].append(now)
        return True

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)


auth_rate_limiter = SlidingWindowRateLimiter(max_attempts=10, window_seconds=300)

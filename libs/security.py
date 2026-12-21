"""Password hashing (PBKDF2), API key hashing and two-step sign-in codes (stdlib only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from urllib.parse import quote


def hash_password(password: str, iterations: int = 120_000) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# ---------- API keys: keyed hash (HMAC-SHA256 with a server-side secret) ----------
def hash_api_key(key: str) -> str:
    pepper = os.getenv("KEY_PEPPER", "dev-pepper-change-me").encode()
    return hmac.new(pepper, key.encode("utf-8"), hashlib.sha256).hexdigest()


def legacy_hash_api_key(key: str) -> str:
    """Unkeyed SHA-256 used before migration 0008; accepted once, then upgraded."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


# ---------- two-step sign-in: TOTP (RFC 6238, HMAC-SHA1, 30 s steps) ----------
def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret: str, at: float | None = None, digits: int = 6, step: int = 30) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int((time.time() if at is None else at) // step)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    code = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % 10 ** digits).zfill(digits)


def verify_totp(secret: str, code: str, at: float | None = None, window: int = 1) -> bool:
    now = time.time() if at is None else at
    code = (code or "").strip().replace(" ", "")
    return any(hmac.compare_digest(totp(secret, now + d * 30).encode(), code.encode()) for d in range(-window, window + 1))


def otpauth_uri(secret: str, username: str, issuer: str = "CloudWaste") -> str:
    return f"otpauth://totp/{issuer}:{quote(username)}?secret={secret}&issuer={issuer}"

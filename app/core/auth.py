"""
Authentication & Authorization Utilities
=========================================
Location: app/core/auth.py

Pure-stdlib implementation — no external JWT/bcrypt packages required.

Password hashing: PBKDF2-HMAC-SHA256, 260,000 iterations (NIST recommended).
Token format:     HS256 JWT (manually encoded to avoid python-jose dependency).
"""
import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone

from app.core.config import settings

# ── Role hierarchy ─────────────────────────────────────────────────────────────
ROLE_VIEWER   = "viewer"    # read-only
ROLE_REVIEWER = "reviewer"  # viewer + approve/reject HITL
ROLE_ANALYST  = "analyst"   # reviewer + run pipeline, upload files
ROLE_ADMIN    = "admin"     # all access + user management

ROLE_HIERARCHY: dict[str, int] = {
    ROLE_VIEWER:   0,
    ROLE_REVIEWER: 1,
    ROLE_ANALYST:  2,
    ROLE_ADMIN:    3,
}

ALL_ROLES = list(ROLE_HIERARCHY.keys())


def role_meets_requirement(user_role: str, required: str) -> bool:
    """Return True if user_role is at least as privileged as required."""
    return ROLE_HIERARCHY.get(user_role, -1) >= ROLE_HIERARCHY.get(required, 999)


# ── Password hashing ───────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    """Hash password with PBKDF2-HMAC-SHA256 + random 32-byte salt."""
    salt = uuid.uuid4().hex  # 32 hex chars
    dk   = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
    return f"pbkdf2$sha256$260000${salt}${base64.b64encode(dk).decode()}"


def verify_password(plain: str, stored: str) -> bool:
    """Constant-time compare of plain password against stored PBKDF2 hash."""
    try:
        scheme, algo, iters, salt, digest = stored.split("$")
        if scheme != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac(algo, plain.encode(), salt.encode(), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), digest)
    except Exception:
        return False


# ── JWT (HS256, pure stdlib) ───────────────────────────────────────────────────

def _b64url_enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_dec(s: str) -> bytes:
    pad = (4 - len(s) % 4) % 4
    return base64.urlsafe_b64decode(s + "=" * pad)


def _sign(signing_input: bytes) -> str:
    key = settings.JWT_SECRET_KEY.encode()
    raw = hmac.digest(key, signing_input, hashlib.sha256)
    return _b64url_enc(raw)


def create_access_token(payload: dict) -> str:
    """Create a signed HS256 JWT with exp and iat claims."""
    now = datetime.now(timezone.utc)
    claims = {
        **payload,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)).timestamp()),
    }
    header = _b64url_enc(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body   = _b64url_enc(json.dumps(claims).encode())
    sig    = _sign(f"{header}.{body}".encode())
    return f"{header}.{body}.{sig}"


def decode_access_token(token: str) -> dict:
    """Verify and decode a JWT. Raises ValueError on failure."""
    try:
        header, body, sig = token.split(".")
    except ValueError:
        raise ValueError("Malformed JWT — expected 3 dot-separated parts")

    expected = _sign(f"{header}.{body}".encode())
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid JWT signature")

    claims = json.loads(_b64url_dec(body))
    now    = int(datetime.now(timezone.utc).timestamp())
    if claims.get("exp", 0) < now:
        raise ValueError("JWT token has expired")

    return claims

"""Autenticação e autorização do RadioPlan Local (Fase 3 / Marco 9).

Usa exclusivamente a stdlib do Python:
- hashlib.scrypt (salt 16 B) + hmac.compare_digest
- secrets.token_urlsafe(32) + hashlib.sha256 para sessões e códigos de reset
Zero dependências externas.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

AUTH_MODES = ("local", "multiuser")
SESSION_COOKIE_NAME = "radioplan_session"
SESSION_ABS_TTL_S = 7 * 86400       # 7 dias
SESSION_IDLE_TTL_S = 24 * 3600      # 24 horas
RESET_CODE_TTL_S = 30 * 60          # 30 minutos
SESSION_TOUCH_INTERVAL_S = 60       # throttle de escrita de last_seen_at

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
PASSWORD_MIN_LEN = 8
PASSWORD_MAX_LEN = 128

RESOLUTION_ORDER = ("rapida", "media", "alta", "ultra", "maxima")

# Parâmetros scrypt equilibrados (16 MiB, seguro e rápido em LXC/testes)
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAXMEM = 64 * 1024 * 1024


class BootstrapAlreadyDoneError(RuntimeError):
    """Já existe pelo menos um usuário/admin no banco (HTTP 409)."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_from_dt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def dt_from_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def resolve_auth_mode(override: str | None = None) -> str:
    raw = (override if override is not None else os.environ.get("RADIOPLAN_AUTH_MODE", "local")).strip().lower()
    if not raw:
        return "local"
    if raw not in AUTH_MODES:
        raise ValueError(f"RADIOPLAN_AUTH_MODE inválido: {raw!r} (esperado: local ou multiuser)")
    return raw


def resolve_cookie_secure() -> bool:
    raw = (os.environ.get("RADIOPLAN_COOKIE_SECURE") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def resolve_user_max_resolution() -> str:
    raw = (os.environ.get("RADIOPLAN_USER_MAX_RESOLUTION") or "alta").strip().lower()
    if raw not in RESOLUTION_ORDER:
        return "alta"
    return raw


def normalize_username(raw: str) -> str:
    u = (raw or "").strip().lower()
    if not USERNAME_RE.fullmatch(u):
        raise ValueError("username inválido: use 3 a 32 caracteres (a-z, 0-9, '.', '_', '-').")
    return u


def validate_password(password: str) -> str:
    if not isinstance(password, str):
        raise ValueError("senha inválida.")
    if len(password) < PASSWORD_MIN_LEN:
        raise ValueError(f"senha deve ter pelo menos {PASSWORD_MIN_LEN} caracteres.")
    if len(password) > PASSWORD_MAX_LEN:
        raise ValueError(f"senha deve ter no máximo {PASSWORD_MAX_LEN} caracteres.")
    return password


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=_SCRYPT_DKLEN,
    )
    return "$".join(["scrypt", str(_SCRYPT_N), str(_SCRYPT_R), str(_SCRYPT_P), salt.hex(), dk.hex()])


def verify_password(password: str, stored_hash: str) -> bool:
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False
    if len(password) > PASSWORD_MAX_LEN:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return False
    if len(salt) < 8 or len(expected) < 16:
        return False
    try:
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MAXMEM,
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(dk, expected)


# Hash dummy para manter custo constante no login quando o usuário não existe (anti-enumeração).
_DUMMY_PASSWORD_HASH = hash_password("radioplan-dummy-timing-guard-2026")


def verify_password_dummy(password: str) -> None:
    """Executa scrypt dummy para evitar enumeração por tempo em login inexistente."""
    verify_password(password if len(password) <= PASSWORD_MAX_LEN else password[:PASSWORD_MAX_LEN], _DUMMY_PASSWORD_HASH)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def generate_reset_code() -> str:
    return secrets.token_urlsafe(12)


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def session_expiry_iso(now: datetime | None = None) -> str:
    base = now or utc_now()
    return iso_from_dt(base + timedelta(seconds=SESSION_ABS_TTL_S))


def reset_code_expiry_iso(now: datetime | None = None) -> str:
    base = now or utc_now()
    return iso_from_dt(base + timedelta(seconds=RESET_CODE_TTL_S))


def is_session_valid(session: dict[str, Any], now: datetime | None = None) -> bool:
    cur = now or utc_now()
    exp = dt_from_iso(session.get("expires_at"))
    if exp is None or exp <= cur:
        return False
    last_seen = dt_from_iso(session.get("last_seen_at"))
    if last_seen is None or (cur - last_seen).total_seconds() > SESSION_IDLE_TTL_S:
        return False
    return True


def is_admin(user: dict[str, Any] | None) -> bool:
    return bool(user and user.get("role") == "admin" and user.get("status") == "active")


def can_read(user: dict[str, Any] | None, resource: dict[str, Any]) -> bool:
    if bool(resource.get("is_public")):
        return True
    if user is None:
        return False
    if is_admin(user):
        return True
    return resource.get("owner_id") is not None and int(resource["owner_id"]) == int(user["id"])


def can_write(user: dict[str, Any] | None, resource: dict[str, Any]) -> bool:
    if user is None:
        return False
    if is_admin(user):
        return True
    return resource.get("owner_id") is not None and int(resource["owner_id"]) == int(user["id"])


def resolution_allowed(resolution: str, user: dict[str, Any], max_user_resolution: str | None = None) -> bool:
    if is_admin(user):
        return True
    max_res = max_user_resolution or resolve_user_max_resolution()
    if resolution not in RESOLUTION_ORDER or max_res not in RESOLUTION_ORDER:
        return False
    return RESOLUTION_ORDER.index(resolution) <= RESOLUTION_ORDER.index(max_res)


def sanitize_user(user: dict[str, Any], *, csrf_token: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(user["id"]),
        "username": str(user["username"]),
        "email": str(user.get("email") or ""),
        "display_name": str(user.get("display_name") or ""),
        "role": str(user["role"]),
        "status": str(user["status"]),
        "home_site_id": user.get("home_site_id"),
        "created_at": user.get("created_at"),
        "approved_at": user.get("approved_at"),
        "approved_by": user.get("approved_by"),
        "last_login_at": user.get("last_login_at"),
    }
    if csrf_token is not None:
        out["csrf_token"] = csrf_token
    return out

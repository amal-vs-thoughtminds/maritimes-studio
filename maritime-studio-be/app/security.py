"""Encryption for secrets stored in the database (provider keys, tool tokens)."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

PREFIX = "enc:"
MASK = "••••"


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    secret = settings.app_secret
    if not secret:
        path = settings.secret_file
        try:
            with open(path) as f:
                secret = f.read().strip()
        except FileNotFoundError:
            secret = secrets.token_urlsafe(48)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(secret)
            except OSError:
                pass  # read-only filesystem: the secret lives for this process only
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(value: str) -> str:
    if not value or value.startswith(PREFIX):
        return value
    return PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    if not value or not value.startswith(PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken as e:
        raise ValueError("A stored secret can't be decrypted because APP_SECRET changed. Re-enter the credential.") from e


def mask(value: str | None) -> str | None:
    """Mask a (possibly encrypted) secret for display. Never reveals more than the last 4 characters."""
    if not value:
        return None
    if value.startswith(PREFIX):
        try:
            value = decrypt(value)
        except ValueError:
            return MASK + "????"
    return MASK + value[-4:] if len(value) > 8 else MASK + "••••"


def is_mask(value: str | None) -> bool:
    return bool(value) and value.startswith(MASK)

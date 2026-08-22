"""
Symmetric encryption for secrets at rest (OAuth refresh/access tokens).

Uses Fernet (AES-128-CBC + HMAC) keyed by settings.encryption_key. The key must
be a urlsafe-base64 32-byte Fernet key:

    python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Tokens are encrypted before they touch the DB (api/repos/connections.py) and
decrypted only in memory when building a provider client.
"""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet

from api.core.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = settings.encryption_key
    if not key:
        raise RuntimeError(
            "ENCRYPTION_KEY is not set — cannot encrypt/decrypt connection tokens. "
            "Generate one with: "
            'python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(plaintext: str) -> str:
    """Encrypt a UTF-8 string → urlsafe token string."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    """Decrypt a token produced by encrypt() → original string."""
    return _fernet().decrypt(token.encode()).decode()

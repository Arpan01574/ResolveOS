import secrets
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must have 12 to 256 characters")
    return _hasher.hash(password)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(32))


def verify(password: str, encoded: str | None) -> bool:
    if not 12 <= len(password) <= 256:
        return False
    try:
        matched = _hasher.verify(encoded or dummy_hash(), password)
    except (InvalidHashError, VerificationError, UnicodeError):
        return False
    return encoded is not None and matched

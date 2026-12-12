from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from resolveos.core.config import Settings
from resolveos.core.errors import Failure
from resolveos.domain.schemas import Token


def issue_token(settings: Settings, user_id: UUID) -> Token:
    now = datetime.now(UTC)
    ttl = timedelta(minutes=settings.jwt_minutes)
    encoded = jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + ttl,
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return Token(access_token=encoded, expires_in=int(ttl.total_seconds()))


def subject(settings: Settings, token: str) -> UUID:
    try:
        if len(token) > 4096:
            raise ValueError
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iat", "exp", "aud", "iss"], "strict_aud": True},
        )
        if (
            type(claims["iat"]) is not int
            or type(claims["exp"]) is not int
            or not 0 < claims["exp"] - claims["iat"] <= settings.jwt_minutes * 60
        ):
            raise ValueError
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise Failure(401, "invalid_credentials") from None

import hashlib
import hmac
import os
from datetime import (
    datetime,
    timedelta,
    timezone,
)
import jwt
from dotenv import load_dotenv


class InvalidAccessTokenError(Exception):
    """Raised when an access token is invalid or expired."""


load_dotenv()

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
JWT_ALGORITHM = os.getenv(
    "JWT_ALGORITHM",
    "HS256",
)
ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv(
        "ACCESS_TOKEN_EXPIRE_MINUTES",
        "60",
    )
)

if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY is not configured.")


def password_mark(
    password_hash: str,
) -> str:
    """Ties a token to the password it was issued for, so changing the password ends every open session."""
    return hmac.new(
        JWT_SECRET_KEY.encode(),
        password_hash.encode(),
        hashlib.sha256,
    ).hexdigest()[:24]


def create_access_token(
    user_id: int,
    password_hash: str,
) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "pwd": password_mark(password_hash),
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(
    token: str,
) -> tuple[int, str]:
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
        )
        subject = payload.get("sub")
        if subject is None:
            raise InvalidAccessTokenError("Invalid access token.")

        return int(subject), str(payload.get("pwd", ""))

    except (
        jwt.ExpiredSignatureError,
        jwt.InvalidTokenError,
        ValueError,
    ) as exc:
        raise InvalidAccessTokenError("Invalid or expired access token.") from exc

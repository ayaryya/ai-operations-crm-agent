import hmac
from fastapi import (
    Depends,
    HTTPException,
    status,
    Request,
)
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.user import UserModel
from app.repositories.user_repository import (
    UserRepository,
)
from app.security.tokens import (
    InvalidAccessTokenError,
    decode_access_token,
    password_mark,
)
from app.security.permissions import (
    Permission,
    has_permission,
)

bearer_scheme = HTTPBearer(
    auto_error=False,
)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> UserModel:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    try:
        user_id, mark = decode_access_token(credentials.credentials)

    except InvalidAccessTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        ) from exc

    repository = UserRepository(db)
    user = repository.get_by_id(user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    if not hmac.compare_digest(mark, password_mark(user.password_hash)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The password has changed. Sign in again.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    request.state.audit_actor = f"user:{user.id}"
    return user


def require_permission(
    permission: Permission,
):
    def dependency(
        current_user: UserModel = Depends(get_current_user),
    ) -> UserModel:
        if not has_permission(
            current_user,
            permission,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=("You do not have permission to perform this action."),
            )

        return current_user

    return dependency

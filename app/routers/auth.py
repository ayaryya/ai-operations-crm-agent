from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
    Request,
)
from sqlalchemy.orm import Session
from app.database import get_db
from app.repositories.user_repository import (
    UserRepository,
)
from app.schemas.auth import (
    LoginRequest,
    TokenResponse,
)
from app.security.passwords import (
    PasswordHasher,
)
from app.security.tokens import (
    create_access_token,
)
from app.services.auth_service import (
    AuthService,
    InactiveUserError,
    InvalidCredentialsError,
)
from app.models.user import UserModel
from app.schemas.auth import (
    CurrentUserResponse,
    LoginRequest,
    TokenResponse,
)
from app.security.auth_dependencies import (
    get_current_user,
)

router = APIRouter(
    prefix="/auth",
    tags=["Auth"],
)


@router.post(
    "/login",
    response_model=TokenResponse,
)
def login(
    http_request: Request,
    request: LoginRequest,
    db: Session = Depends(get_db),
):
    repository = UserRepository(db)
    password_hasher = PasswordHasher()
    service = AuthService(
        repository=repository,
        password_hasher=password_hasher,
    )

    try:
        user = service.authenticate(
            email=request.email,
            password=request.password,
        )

    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    except InactiveUserError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    http_request.state.audit_actor = f"user:{user.id}"
    access_token = create_access_token(
        user_id=user.id,
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


@router.get(
    "/me",
    response_model=CurrentUserResponse,
)
def get_me(
    current_user: UserModel = Depends(get_current_user),
):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role.value,
        "is_active": current_user.is_active,
        "employee_id": current_user.employee_id,
    }

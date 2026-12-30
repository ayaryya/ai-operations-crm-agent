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
    ChangePasswordRequest,
    CurrentUserResponse,
    LoginRequest,
    TokenResponse,
)
from app.routers.users import run_user_action
from app.services.user_service import UserService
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
        password_hash=user.password_hash,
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


@router.post(
    "/password",
    response_model=TokenResponse,
)
def change_password(
    request: ChangePasswordRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ends the account's other sessions; the new token keeps this one open."""
    service = UserService(
        UserRepository(db),
        PasswordHasher(),
        current_user,
    )
    user = run_user_action(
        service.change_own_password,
        request.current_password,
        request.new_password,
    )
    return {
        "access_token": create_access_token(
            user_id=user.id,
            password_hash=user.password_hash,
        ),
        "token_type": "bearer",
    }

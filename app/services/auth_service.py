from app.models.user import UserModel
from app.repositories.user_repository import (
    UserRepository,
)
from app.security.passwords import (
    PasswordHasher,
)


class InvalidCredentialsError(Exception):
    """Raised when email or password is incorrect."""


class InactiveUserError(Exception):
    """Raised when the user account is inactive."""


class AuthService:
    def __init__(
        self,
        repository: UserRepository,
        password_hasher: PasswordHasher,
    ):
        self.repository = repository
        self.password_hasher = password_hasher

    def authenticate(
        self,
        email: str,
        password: str,
    ) -> UserModel:
        email = email.strip().lower()
        if not email or not password:
            raise InvalidCredentialsError("Invalid email or password.")

        user = self.repository.get_by_email(email)

        if user is None:
            raise InvalidCredentialsError("Invalid email or password.")

        password_is_valid = self.password_hasher.verify(
            password=password,
            password_hash=user.password_hash,
        )

        if not password_is_valid:
            raise InvalidCredentialsError("Invalid email or password.")

        if not user.is_active:
            raise InactiveUserError("User account is inactive.")

        return user

from argon2 import (
    PasswordHasher as Argon2PasswordHasher,
)
from argon2.exceptions import (
    InvalidHashError,
    VerifyMismatchError,
)


class PasswordHasher:
    def __init__(self):
        self._hasher = Argon2PasswordHasher()

    def hash(
        self,
        password: str,
    ) -> str:
        if not password:
            raise ValueError("Password cannot be empty.")

        return self._hasher.hash(password)

    def verify(
        self,
        password: str,
        password_hash: str,
    ) -> bool:
        try:
            return self._hasher.verify(
                password_hash,
                password,
            )

        except (
            VerifyMismatchError,
            InvalidHashError,
        ):
            return False

    def needs_rehash(
        self,
        password_hash: str,
    ) -> bool:
        return self._hasher.check_needs_rehash(password_hash)

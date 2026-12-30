from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.account import AccountModel


class AccountRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def add(
        self,
        name: str,
    ) -> AccountModel:
        """Added to the caller's transaction."""
        account = AccountModel(name=name)
        self.db.add(account)
        self.db.flush()
        return account

    def find_by_name(
        self,
        name: str,
    ) -> AccountModel | None:
        statement = select(AccountModel).where(AccountModel.name.ilike(name.strip()))
        return self.db.scalar(statement)

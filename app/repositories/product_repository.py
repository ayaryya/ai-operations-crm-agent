from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.product import ProductModel


class ProductRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def find_by_name(
        self,
        name: str,
    ) -> ProductModel | None:
        statement = select(ProductModel).where(ProductModel.name.ilike(name.strip()))
        return self.db.scalar(statement)

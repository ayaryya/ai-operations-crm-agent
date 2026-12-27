from decimal import Decimal
from sqlalchemy import Numeric, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class ProductModel(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )
    name: Mapped[str] = mapped_column(
        String(200),
        unique=True,
        nullable=False,
        index=True,
    )
    series: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    sales_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

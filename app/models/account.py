from decimal import Decimal
from sqlalchemy import ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class AccountModel(Base):
    __tablename__ = "accounts"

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
    sector: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    year_established: Mapped[int | None] = mapped_column(
        nullable=True,
    )
    revenue: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2),
        nullable=True,
    )
    employee_count: Mapped[int | None] = mapped_column(
        nullable=True,
    )
    office_location: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )
    parent_account_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "accounts.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

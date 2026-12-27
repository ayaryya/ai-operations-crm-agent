from datetime import date
from decimal import Decimal
from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class OpportunityModel(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        CheckConstraint(
            "deal_stage IN ('Prospecting', 'Engaging', 'Won', 'Lost')",
            name="ck_opportunities_deal_stage",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )
    external_id: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        index=True,
    )
    employee_id: Mapped[int] = mapped_column(
        ForeignKey(
            "employees.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey(
            "products.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "accounts.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )
    deal_stage: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        index=True,
    )
    engage_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )
    close_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )
    close_value: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2),
        nullable=True,
    )

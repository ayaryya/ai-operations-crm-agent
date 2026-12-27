from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


class EmployeeModel(Base):
    __tablename__ = "employees"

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
    role: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    regional_office: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    manager_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "employees.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )
    manager: Mapped["EmployeeModel | None"] = relationship(
        remote_side="EmployeeModel.id",
        back_populates="direct_reports",
    )
    direct_reports: Mapped[list["EmployeeModel"]] = relationship(
        back_populates="manager",
    )

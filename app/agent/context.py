from pydantic import BaseModel
from app.models.user import UserModel


class AgentUserContext(BaseModel):
    user_id: int
    role: str
    employee_id: int | None

    @classmethod
    def from_user(
        cls,
        user: UserModel,
    ) -> "AgentUserContext":
        return cls(
            user_id=user.id,
            role=user.role.value,
            employee_id=user.employee_id,
        )

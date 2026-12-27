from app.models.user import (
    UserModel,
    UserRole,
)


def get_opportunity_employee_scope(
    user: UserModel,
) -> set[int] | None:
    if user.role == UserRole.ADMIN:
        return None

    if user.role == UserRole.SALES_MANAGER:
        # Temporary: managers can currently access all opportunities.
        # Later, when team relationships are implemented, this will return only the employee IDs belonging to the manager's team.
        return None

    if user.role == UserRole.SALES_AGENT:
        if user.employee_id is None:
            return set()

        return {user.employee_id}

    return set()

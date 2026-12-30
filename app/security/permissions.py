from enum import Enum
from app.models.user import (
    UserModel,
    UserRole,
)


class Permission(str, Enum):
    OPPORTUNITY_READ = "crm.opportunity.read"
    ANALYTICS_READ = "crm.analytics.read"
    LEAD_READ = "crm.lead.read"
    LEAD_CREATE = "crm.lead.create"
    USER_MANAGE = "crm.user.manage"
    OPPORTUNITY_UPDATE = "crm.opportunity.update"
    OPPORTUNITY_ASSIGN = "crm.opportunity.assign"
    LEAD_UPDATE = "crm.lead.update"
    LEAD_ASSIGN = "crm.lead.assign"
    APPOINTMENT_READ = "crm.appointment.read"
    APPOINTMENT_CREATE = "crm.appointment.create"
    LEAD_CONVERT = "crm.lead.convert"
    APPOINTMENT_SYNC = "crm.appointment.sync"
    APPOINTMENT_UPDATE = "crm.appointment.update"
    EMAIL_PREPARE = "crm.email.prepare"
    EMAIL_APPROVE = "crm.email.approve"


ROLE_PERMISSIONS: dict[
    UserRole,
    set[Permission],
] = {
    UserRole.ADMIN: {
        Permission.USER_MANAGE,
        Permission.LEAD_READ,
        Permission.OPPORTUNITY_READ,
        Permission.ANALYTICS_READ,
        Permission.LEAD_CREATE,
        Permission.OPPORTUNITY_UPDATE,
        Permission.OPPORTUNITY_ASSIGN,
        Permission.LEAD_UPDATE,
        Permission.LEAD_ASSIGN,
        Permission.APPOINTMENT_READ,
        Permission.APPOINTMENT_CREATE,
        Permission.LEAD_CONVERT,
        Permission.APPOINTMENT_SYNC,
        Permission.APPOINTMENT_UPDATE,
        Permission.EMAIL_PREPARE,
        Permission.EMAIL_APPROVE,
    },
    UserRole.SALES_MANAGER: {
        Permission.LEAD_READ,
        Permission.OPPORTUNITY_READ,
        Permission.LEAD_CREATE,
        Permission.OPPORTUNITY_UPDATE,
        Permission.OPPORTUNITY_ASSIGN,
        Permission.LEAD_UPDATE,
        Permission.LEAD_ASSIGN,
        Permission.APPOINTMENT_READ,
        Permission.APPOINTMENT_CREATE,
        Permission.LEAD_CONVERT,
        Permission.APPOINTMENT_SYNC,
        Permission.APPOINTMENT_UPDATE,
        Permission.EMAIL_PREPARE,
        Permission.EMAIL_APPROVE,
    },
    UserRole.SALES_AGENT: {
        Permission.LEAD_READ,
        Permission.OPPORTUNITY_READ,
        Permission.LEAD_CREATE,
        Permission.OPPORTUNITY_UPDATE,
        Permission.LEAD_UPDATE,
        Permission.APPOINTMENT_READ,
        Permission.APPOINTMENT_CREATE,
        Permission.LEAD_CONVERT,
        Permission.APPOINTMENT_SYNC,
        Permission.APPOINTMENT_UPDATE,
        Permission.EMAIL_PREPARE,
        Permission.EMAIL_APPROVE,
    },
    UserRole.EMPLOYEE: set(),
}


def has_permission(
    user: UserModel,
    permission: Permission,
) -> bool:
    permissions = ROLE_PERMISSIONS.get(
        user.role,
        set(),
    )
    return permission in permissions

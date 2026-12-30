from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.user import UserModel
from app.security.auth_dependencies import require_permission
from app.security.permissions import Permission
from app.services.dashboard_service import build_dashboard

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
)


@router.get("")
def dashboard(
    current_user: UserModel = Depends(require_permission(Permission.LEAD_READ)),
    db: Session = Depends(get_db),
):
    return build_dashboard(db, current_user)

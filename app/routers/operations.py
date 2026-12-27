from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.user import UserModel, UserRole
from app.security.auth_dependencies import get_current_user
from app.services.reconciliation_service import build_reconciliation_report

router = APIRouter(prefix="/operations", tags=["Operations"])


@router.get("/reconciliation")
def reconciliation(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return build_reconciliation_report(db, limit=limit, offset=offset)


@router.get("/health-status")
def health_status(current_user: UserModel = Depends(get_current_user)):
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator access required.")
    import json
    import os
    from pathlib import Path
    from datetime import datetime, timezone

    try:
        path = Path(os.getenv("MONITOR_STATE_PATH", "/monitor-state/status.json"))
        report = json.loads(path.read_text(encoding="utf-8"))
        checked = datetime.fromisoformat(report["checked_at"])
        age = (datetime.now(timezone.utc) - checked).total_seconds()
        if not 0 <= age <= 180:
            raise ValueError("stale monitor state")
        return {"monitor_status": "current", **report}
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=503, detail="Local monitoring status is missing or stale."
        )

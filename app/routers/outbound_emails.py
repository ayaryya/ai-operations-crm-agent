from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.user import UserModel
from app.security.auth_dependencies import (
    get_current_user,
)
from app.integrations.n8n.client import (
    N8NClient,
    N8NIntegrationError,
)
from app.integrations.n8n.email_dispatch_service import (
    EmailAutomationService,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
    EmailStateConflict,
)
from app.services.outbound_email_service import (
    EmailApprovalError,
    EmailNotFoundError,
    EmailPermissionDeniedError,
    OutboundEmailService,
)

router = APIRouter(
    prefix="/emails",
    tags=["Emails"],
)


def build_email_service(
    *,
    db: Session,
    current_user: UserModel,
):
    repository = OutboundEmailRepository(db)
    lead_repository = LeadRepository(db)
    service = OutboundEmailService(
        repository=repository,
        lead_repository=lead_repository,
        current_user=current_user,
    )
    return repository, service


@router.get("/{email_id}")
def get_email(
    email_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    repository, service = build_email_service(
        db=db,
        current_user=current_user,
    )
    email = repository.get_by_id(email_id)
    if email is None:
        raise HTTPException(
            status_code=404,
            detail="Email not found.",
        )

    if not service._can_manage_email(email):
        raise HTTPException(
            status_code=403,
            detail="Access denied.",
        )

    return {
        "automation_archived": email.automation_archived_at is not None,
        "id": email.id,
        "lead_id": email.lead_id,
        "recipient_email": (email.recipient_email),
        "subject": email.subject,
        "body": email.body,
        "status": email.status.value,
        "created_at": email.created_at,
    }


@router.post("/{email_id}/approve")
async def approve_email(
    email_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    repository, service = build_email_service(
        db=db,
        current_user=current_user,
    )

    try:
        email = service.approve_email(email_id=email_id)
        automation = EmailAutomationService(
            n8n_client=N8NClient(),
            repository=repository,
        )
        email = await automation.dispatch(email_id=email.id)

    except EmailNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except EmailPermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except (EmailApprovalError, EmailStateConflict) as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except N8NIntegrationError as exc:
        # An uncertain dispatch remains SENDING until reconciled.
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc

    return {
        "approved": True,
        "email_id": email.id,
        "status": email.status.value,
        "automation_started": True,
    }


@router.post("/{email_id}/reject")
def reject_email(
    email_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    _, service = build_email_service(
        db=db,
        current_user=current_user,
    )

    try:
        email = service.reject_email(email_id=email_id)

    except EmailNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except EmailPermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except (EmailApprovalError, EmailStateConflict) as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    return {
        "rejected": True,
        "email_id": email.id,
        "status": email.status.value,
    }

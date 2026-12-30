from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.outbound_email import (
    OutboundEmailStatus,
)
from app.models.user import UserModel
from app.security.permissions import (
    Permission,
    has_permission,
)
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
    EmailValidationError,
    OutboundEmailService,
)

router = APIRouter(
    prefix="/emails",
    tags=["Emails"],
)


class DraftRequest(BaseModel):
    subject: str = Field(
        min_length=1,
        max_length=500,
    )
    body: str = Field(
        min_length=1,
        max_length=20000,
    )


class CreateDraftRequest(DraftRequest):
    lead_id: int = Field(gt=0)


class ApproveRequest(BaseModel):
    version: str = Field(
        max_length=64,
        description="The version that was read, so an unseen edit is never sent.",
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


def serialize_email(email) -> dict:
    return {
        "automation_archived": email.automation_archived_at is not None,
        "id": email.id,
        "lead_id": email.lead_id,
        "recipient_email": (email.recipient_email),
        "subject": email.subject,
        "body": email.body,
        "status": email.status.value,
        "created_at": email.created_at,
        "version": email.updated_at.isoformat(),
    }


@router.get("")
def list_emails(
    status: OutboundEmailStatus | None = None,
    include_archived: bool = False,
    limit: int = Query(
        default=25,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
    ),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    _, service = build_email_service(
        db=db,
        current_user=current_user,
    )

    try:
        rows, total = service.list_emails(
            status=status,
            include_archived=include_archived,
            limit=limit,
            offset=offset,
        )

    except EmailPermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    can_edit = has_permission(
        current_user,
        Permission.EMAIL_PREPARE,
    )
    can_approve = has_permission(
        current_user,
        Permission.EMAIL_APPROVE,
    )
    return {
        "count": len(rows),
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                **serialize_email(email),
                "lead_name": lead_name,
                "can_decide": (
                    can_approve
                    and email.status == OutboundEmailStatus.PENDING_APPROVAL
                    and email.automation_archived_at is None
                ),
                "can_rewrite": (
                    can_edit
                    and email.status
                    in (
                        OutboundEmailStatus.FAILED,
                        OutboundEmailStatus.REJECTED,
                    )
                    and email.automation_archived_at is None
                ),
                "can_edit": (
                    can_edit
                    and email.status == OutboundEmailStatus.PENDING_APPROVAL
                    and email.automation_archived_at is None
                ),
            }
            for email, lead_name in rows
        ],
    }


def run_draft_action(action, **kwargs):
    try:
        return serialize_email(action(**kwargs))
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
    except EmailValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
    except EmailStateConflict as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.post(
    "",
    status_code=201,
)
def create_draft(
    request: CreateDraftRequest,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    """Only a draft: it still waits for approval on the Emails page."""
    return run_draft_action(
        build_email_service(
            db=db,
            current_user=current_user,
        )[1].prepare_email,
        **request.model_dump(),
    )


@router.post("/{email_id}/edit")
def edit_draft(
    email_id: int,
    request: DraftRequest,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    return run_draft_action(
        build_email_service(
            db=db,
            current_user=current_user,
        )[1].edit_email,
        email_id=email_id,
        **request.model_dump(),
    )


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

    return serialize_email(email)


@router.post("/{email_id}/approve")
async def approve_email(
    email_id: int,
    request: ApproveRequest | None = None,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    repository, service = build_email_service(
        db=db,
        current_user=current_user,
    )

    try:
        email = service.approve_email(
            email_id=email_id,
            seen_version=request.version if request else None,
        )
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

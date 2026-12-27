from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from sqlalchemy.orm import Session
from app.database import get_db
from app.repositories.opportunity_repository import (
    OpportunityRepository,
)
from app.schemas.opportunity import (
    OpportunityDetailsResponse,
    OpportunityListResponse,
)
from app.services.opportunity_service import (
    OpportunityNotFoundError,
    OpportunityService,
)
from app.models.user import UserModel
from app.security.auth_dependencies import (
    require_permission,
)
from app.security.permissions import (
    Permission,
)

router = APIRouter(
    prefix="/opportunities",
    tags=["Opportunities"],
)


@router.get(
    "",
    response_model=OpportunityListResponse,
)
def list_opportunities(
    deal_stage: str | None = None,
    product: str | None = None,
    sales_agent: str | None = None,
    account: str | None = None,
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
    ),
    current_user: UserModel = Depends(require_permission(Permission.OPPORTUNITY_READ)),
    db: Session = Depends(get_db),
):
    repository = OpportunityRepository(db)
    service = OpportunityService(
        repository=repository,
        current_user=current_user,
    )
    opportunities = service.list_opportunities(
        deal_stage=deal_stage,
        product=product,
        sales_agent=sales_agent,
        account=account,
        limit=limit,
        offset=offset,
    )
    total = service.count_opportunities(
        deal_stage=deal_stage,
        product=product,
        sales_agent=sales_agent,
        account=account,
    )
    return {
        "items": opportunities,
        "count": len(opportunities),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/{external_id}",
    response_model=OpportunityDetailsResponse,
)
def get_opportunity(
    external_id: str,
    current_user: UserModel = Depends(require_permission(Permission.OPPORTUNITY_READ)),
    db: Session = Depends(get_db),
):
    repository = OpportunityRepository(db)
    service = OpportunityService(
        repository=repository,
        current_user=current_user,
    )
    try:
        return service.get_opportunity_details(external_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except OpportunityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

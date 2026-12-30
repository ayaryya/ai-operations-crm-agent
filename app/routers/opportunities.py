from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from decimal import Decimal
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from typing import Literal
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.models.account import AccountModel
from app.models.product import ProductModel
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
    OpportunityPermissionError,
    OpportunityService,
    OpportunityStageError,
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


class StageRequest(BaseModel):
    deal_stage: Literal["Engaging", "Won", "Lost"]
    close_value: float | None = None


@router.get("/choices")
def list_deal_choices(
    current_user: UserModel = Depends(require_permission(Permission.LEAD_CONVERT)),
    db: Session = Depends(get_db),
):
    """Product and company names for turning a lead into a deal."""
    return {
        "products": list(
            db.scalars(select(ProductModel.name).order_by(ProductModel.name))
        ),
        "accounts": list(
            db.scalars(select(AccountModel.name).order_by(AccountModel.name))
        ),
    }


class ProductRequest(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=200,
    )
    sales_price: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )


@router.post(
    "/products",
    status_code=201,
)
def add_product(
    request: ProductRequest,
    current_user: UserModel = Depends(require_permission(Permission.USER_MANAGE)),
    db: Session = Depends(get_db),
):
    name = " ".join(request.name.split())
    if not name:
        raise HTTPException(
            status_code=400,
            detail="Enter the product name.",
        )
    product = ProductModel(
        name=name,
        sales_price=request.sales_price,
    )
    try:
        if (
            db.scalar(
                select(ProductModel.id).where(
                    func.lower(ProductModel.name) == name.lower()
                )
            )
            is not None
        ):
            raise HTTPException(
                status_code=409,
                detail="This product already exists.",
            )
        db.add(product)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This product already exists.",
        ) from exc
    return {"id": product.id}


@router.post(
    "/{external_id}/stage",
    response_model=OpportunityDetailsResponse,
)
def change_opportunity_stage(
    external_id: str,
    request: StageRequest,
    current_user: UserModel = Depends(
        require_permission(Permission.OPPORTUNITY_UPDATE)
    ),
    db: Session = Depends(get_db),
):
    service = OpportunityService(
        repository=OpportunityRepository(db),
        current_user=current_user,
    )
    try:
        deal = service.change_stage(
            external_id=external_id,
            deal_stage=request.deal_stage,
            close_value=request.close_value,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
    except OpportunityPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc
    except OpportunityNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc
    except OpportunityStageError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc
    return {**deal, "next_stages": service.next_stages(deal["deal_stage"])}


@router.get(
    "",
    response_model=OpportunityListResponse,
)
def list_opportunities(
    deal_stage: str | None = None,
    product: str | None = None,
    sales_agent: str | None = None,
    account: str | None = None,
    search: str | None = Query(
        default=None,
        max_length=100,
    ),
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
        search=search,
        limit=limit,
        offset=offset,
    )
    total = service.count_opportunities(
        deal_stage=deal_stage,
        product=product,
        sales_agent=sales_agent,
        account=account,
        search=search,
    )
    opportunities = [
        {**deal, "next_stages": service.next_stages(deal["deal_stage"])}
        for deal in opportunities
    ]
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

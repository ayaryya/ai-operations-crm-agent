from datetime import date
from pydantic import BaseModel


class OpportunityDetailsResponse(BaseModel):
    external_id: str
    sales_agent: str
    product: str
    account: str | None
    deal_stage: str
    engage_date: date | None
    close_date: date | None
    close_value: int | float | None
    next_stages: list[str] = []


class OpportunityListResponse(BaseModel):
    items: list[OpportunityDetailsResponse]
    count: int
    total: int
    limit: int
    offset: int

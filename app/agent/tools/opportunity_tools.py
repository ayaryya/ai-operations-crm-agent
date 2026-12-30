from pydantic import BaseModel, Field
from app.services.opportunity_service import OpportunityService


class SearchOpportunitiesArguments(BaseModel):
    deal_stage: str | None = None
    product: str | None = None
    sales_agent: str | None = None
    account: str | None = None
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class GetOpportunityArguments(BaseModel):
    external_id: str


def search_opportunities(
    service: OpportunityService,
    **kwargs,
) -> dict:
    arguments = SearchOpportunitiesArguments(**kwargs)
    if bool(arguments.product) != bool(arguments.account):
        # A bare name ("deals with Cancity") may be a company or a product; use the reading that finds something.
        found = lambda **names: service.count_opportunities(
            deal_stage=arguments.deal_stage,
            sales_agent=arguments.sales_agent,
            **names,
        )
        swapped = {"product": arguments.account, "account": arguments.product}
        if not found(product=arguments.product, account=arguments.account) and found(
            **swapped
        ):
            arguments = arguments.model_copy(update=swapped)
    opportunities = service.list_opportunities(
        deal_stage=arguments.deal_stage,
        product=arguments.product,
        sales_agent=arguments.sales_agent,
        account=arguments.account,
        limit=arguments.limit,
        offset=arguments.offset,
    )
    total = service.count_opportunities(
        deal_stage=arguments.deal_stage,
        product=arguments.product,
        sales_agent=arguments.sales_agent,
        account=arguments.account,
    )
    return {
        "items": opportunities,
        "count": len(opportunities),
        "total": total,
        "limit": arguments.limit,
        "offset": arguments.offset,
    }


def get_opportunity_details(
    service: OpportunityService,
    **kwargs,
) -> dict:
    arguments = GetOpportunityArguments(**kwargs)
    return service.get_opportunity_details(
        external_id=arguments.external_id,
    )


def update_opportunity_stage(
    service: OpportunityService,
    external_id: str,
    deal_stage: str,
    close_value=None,
) -> dict:
    return service.change_stage(
        external_id=external_id,
        deal_stage=deal_stage,
        close_value=close_value,
    )


SEARCH_OPPORTUNITIES_TOOL = {
    "type": "function",
    "function": {
        "name": "search_opportunities",
        "description": (
            "Search CRM opportunities using optional filters such as deal stage, product, sales agent, and account."
        ),
        "parameters": SearchOpportunitiesArguments.model_json_schema(),
    },
}


GET_OPPORTUNITY_DETAILS_TOOL = {
    "type": "function",
    "function": {
        "name": "get_opportunity_details",
        "description": (
            "Get the full CRM details of one opportunity using its external opportunity ID."
        ),
        "parameters": GetOpportunityArguments.model_json_schema(),
    },
}

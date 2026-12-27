from app.services.lead_conversion_service import (
    LeadConversionService,
)


def convert_lead_to_opportunity(
    service: LeadConversionService,
    lead_id: int,
    product_name: str,
    account_name: str | None = None,
) -> dict:
    lead, opportunity = service.convert(
        lead_id=lead_id,
        product_name=product_name,
        account_name=account_name,
    )
    return {
        "lead": {
            "id": lead.id,
            "status": lead.status.value,
            "converted_opportunity_id": (lead.converted_opportunity_id),
        },
        "opportunity": {
            "id": opportunity.id,
            "external_id": (opportunity.external_id),
            "deal_stage": (opportunity.deal_stage),
            "employee_id": (opportunity.employee_id),
            "product_id": (opportunity.product_id),
            "account_id": (opportunity.account_id),
        },
    }

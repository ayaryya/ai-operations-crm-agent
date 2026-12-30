from uuid import uuid4
from sqlalchemy.orm import Session
from app.models.lead import LeadStatus
from app.security.data_scope import get_opportunity_employee_scope
from app.models.user import UserModel
from app.repositories.account_repository import (
    AccountRepository,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.repositories.opportunity_repository import (
    OpportunityRepository,
)
from app.repositories.product_repository import (
    ProductRepository,
)
from app.security.permissions import (
    Permission,
    has_permission,
)


class LeadConversionError(Exception):
    pass


class LeadConversionPermissionError(Exception):
    pass


class LeadConversionProductNotFoundError(Exception):
    pass


class LeadConversionAccountNotFoundError(Exception):
    pass


class LeadConversionService:
    def __init__(
        self,
        db: Session,
        lead_repository: LeadRepository,
        opportunity_repository: OpportunityRepository,
        product_repository: ProductRepository,
        account_repository: AccountRepository,
        current_user: UserModel,
    ):
        self.db = db
        self.lead_repository = lead_repository
        self.opportunity_repository = opportunity_repository
        self.product_repository = product_repository
        self.account_repository = account_repository
        self.current_user = current_user

    def convert(
        self,
        *,
        lead_id: int,
        product_name: str,
        account_name: str | None = None,
        create_account: bool = False,
    ):
        if not has_permission(
            self.current_user,
            Permission.LEAD_CONVERT,
        ):
            raise LeadConversionPermissionError(
                "You do not have permission to convert leads."
            )

        try:
            lead = self.lead_repository.get_by_id_for_update(lead_id)
            if lead is None:
                raise LeadConversionError("Lead not found.")

            if lead.converted_opportunity_id is not None:
                raise LeadConversionError("Lead has already been converted.")

            if lead.status != LeadStatus.QUALIFIED:
                raise LeadConversionError("Only qualified leads can be converted.")

            if lead.assigned_employee_id is None:
                raise LeadConversionError("Lead must be assigned before conversion.")

            scope = get_opportunity_employee_scope(self.current_user, self.db)
            if scope is not None and lead.assigned_employee_id not in scope:
                raise LeadConversionPermissionError(
                    "You cannot convert a lead assigned to another sales agent."
                )

            product_name = product_name.strip()
            if not product_name:
                raise LeadConversionError("Product name is required.")

            product = self.product_repository.find_by_name(product_name)
            if product is None:
                raise LeadConversionProductNotFoundError("Product not found.")

            account = None
            if account_name is not None:
                account_name = account_name.strip()
                if account_name:
                    account = self.account_repository.find_by_name(account_name)
                    if account is None and create_account:
                        account = self.account_repository.add(account_name)
                    if account is None:
                        raise LeadConversionAccountNotFoundError("Account not found.")

            external_id = "LEAD-" + uuid4().hex[:12].upper()
            opportunity = self.opportunity_repository.create_from_lead(
                external_id=external_id,
                employee_id=(lead.assigned_employee_id),
                product_id=product.id,
                account_id=(account.id if account is not None else None),
            )

            self.lead_repository.mark_converted(
                lead=lead,
                opportunity_id=opportunity.id,
            )
            self.db.commit()
            self.db.refresh(opportunity)
            self.db.refresh(lead)
            return lead, opportunity

        except Exception:
            self.db.rollback()
            raise

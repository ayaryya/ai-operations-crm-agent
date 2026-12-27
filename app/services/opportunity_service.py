from app.repositories.opportunity_repository import (
    OpportunityRepository,
)
from app.models.user import UserModel
from app.security.data_scope import (
    get_opportunity_employee_scope,
)


class OpportunityNotFoundError(Exception):
    """Raised when an opportunity cannot be found."""


class OpportunityService:
    def __init__(
        self,
        repository: OpportunityRepository,
        current_user: UserModel,
    ):
        self.repository = repository
        self.current_user = current_user

    def _allowed_employee_ids(
        self,
    ) -> set[int] | None:
        return get_opportunity_employee_scope(self.current_user)

    def get_opportunity_details(
        self,
        external_id: str,
    ) -> dict:
        external_id = external_id.strip()
        if not external_id:
            raise ValueError("Opportunity ID cannot be empty.")

        # Ask repository for database data
        opportunity = self.repository.get_details_by_external_id(
            external_id=external_id,
            allowed_employee_ids=(self._allowed_employee_ids()),
        )
        if opportunity is None:
            raise OpportunityNotFoundError("Opportunity not found.")

        return opportunity

    def list_opportunities(
        self,
        deal_stage: str | None = None,
        product: str | None = None,
        sales_agent: str | None = None,
        account: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict]:
        if deal_stage is not None:
            deal_stage = deal_stage.strip() or None

        if product is not None:
            product = product.strip() or None

        if sales_agent is not None:
            sales_agent = sales_agent.strip() or None

        if account is not None:
            account = account.strip() or None

        return self.repository.list_opportunities(
            deal_stage=deal_stage,
            product=product,
            sales_agent=sales_agent,
            account=account,
            limit=limit,
            offset=offset,
            allowed_employee_ids=(self._allowed_employee_ids()),
        )

    def count_opportunities(
        self,
        deal_stage: str | None = None,
        product: str | None = None,
        sales_agent: str | None = None,
        account: str | None = None,
    ) -> int:
        if deal_stage is not None:
            deal_stage = deal_stage.strip() or None

        if product is not None:
            product = product.strip() or None

        if sales_agent is not None:
            sales_agent = sales_agent.strip() or None

        if account is not None:
            account = account.strip() or None

        return self.repository.count_opportunities(
            deal_stage=deal_stage,
            product=product,
            sales_agent=sales_agent,
            account=account,
            allowed_employee_ids=(self._allowed_employee_ids()),
        )

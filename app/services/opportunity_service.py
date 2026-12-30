import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from app.security.permissions import (
    Permission,
    has_permission,
)
from app.models.user import UserRole
from app.repositories.opportunity_repository import (
    OpportunityRepository,
)
from app.models.user import UserModel
from app.security.data_scope import (
    get_opportunity_employee_scope,
)


class OpportunityNotFoundError(Exception):
    """Raised when an opportunity cannot be found."""


class OpportunityPermissionError(Exception):
    """Raised when the user may not change this opportunity."""


class OpportunityStageError(Exception):
    """Raised when the opportunity cannot move to the requested stage."""


MAX_CLOSE_VALUE = Decimal("999999999999.99")


class OpportunityService:
    # A closed deal can only be reopened, and only by a manager, so that a mistake can be corrected.
    NEXT_STAGES = {
        "Prospecting": (
            "Engaging",
            "Won",
            "Lost",
        ),
        "Engaging": (
            "Won",
            "Lost",
        ),
        "Won": ("Engaging",),
        "Lost": ("Engaging",),
    }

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
        return get_opportunity_employee_scope(self.current_user, self.repository.db)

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
        search: str | None = None,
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
            search=(search or "").strip() or None,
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
        search: str | None = None,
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
            search=(search or "").strip() or None,
            allowed_employee_ids=(self._allowed_employee_ids()),
        )

    def next_stages(
        self,
        deal_stage: str,
    ) -> list[str]:
        if not has_permission(
            self.current_user,
            Permission.OPPORTUNITY_UPDATE,
        ):
            return []
        if deal_stage in (
            "Won",
            "Lost",
        ) and self.current_user.role not in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            return []
        return list(self.NEXT_STAGES.get(deal_stage, ()))

    @staticmethod
    def _close_value(
        value,
    ) -> Decimal:
        try:
            amount = Decimal(
                str(value if value is not None else "").replace(",", "").strip()
            ).quantize(Decimal("0.01"))
        except InvalidOperation as exc:
            raise ValueError("Enter the value of the deal.") from exc
        if not 0 < amount <= MAX_CLOSE_VALUE:
            raise ValueError("The value of a won deal must be more than zero.")
        return amount

    def change_stage(
        self,
        *,
        external_id: str,
        deal_stage: str,
        close_value=None,
    ) -> dict:
        """Won needs a value; Lost is stored with zero, like the existing records."""
        if not has_permission(
            self.current_user,
            Permission.OPPORTUNITY_UPDATE,
        ):
            raise OpportunityPermissionError(
                "You do not have permission to update opportunities."
            )
        deal_stage = str(deal_stage or "").strip().capitalize()
        if deal_stage not in self.NEXT_STAGES:
            raise ValueError("The stage must be Engaging, Won or Lost.")
        closed_value = (
            self._close_value(close_value)
            if deal_stage == "Won"
            else Decimal(0)
            if deal_stage == "Lost"
            else None
        )
        db = self.repository.db
        try:
            opportunity = self.repository.get_for_update(
                external_id.strip(),
                self._allowed_employee_ids(),
            )
            if opportunity is None:
                raise OpportunityNotFoundError("Opportunity not found.")
            if deal_stage not in self.next_stages(opportunity.deal_stage):
                raise OpportunityStageError(
                    f"An opportunity in {opportunity.deal_stage} cannot move to {deal_stage}."
                )
            today = datetime.now(ZoneInfo(os.getenv("APP_TIMEZONE", "UTC"))).date()
            opportunity.deal_stage = deal_stage
            opportunity.engage_date = opportunity.engage_date or today
            opportunity.close_value = closed_value
            opportunity.close_date = None if closed_value is None else today
            db.commit()
        except Exception:
            db.rollback()
            raise
        return self.get_opportunity_details(external_id)

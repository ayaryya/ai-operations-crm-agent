from app.security.proposals import proposal
from starlette.concurrency import run_in_threadpool
from fastapi import Request
from fastapi import (
    APIRouter,
    Depends,
)
from sqlalchemy.orm import Session
from app.agent.crm_agent import AgentDecision, CRMAgent
from app.agent.crm_tool_executor import (
    CRMToolExecutor,
)
from app.agent.ollama_client import (
    OllamaClient,
)
from app.repositories.opportunity_repository import (
    OpportunityRepository,
)
from app.schemas.assistant import (
    AssistantRequest,
    AssistantResponse,
)
from app.services.opportunity_service import (
    OpportunityService,
)
from app.agent.tools.safe_sql_executor import (
    SafeSQLExecutor,
)
from app.agent.tools.sql_analytics_tool import (
    SQLAnalyticsTool,
)
from app.database import (
    analytics_engine,
    get_db,
)
from app.models.user import UserModel
from app.security.auth_dependencies import (
    get_current_user,
)
from app.agent.context import (
    AgentUserContext,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.services.lead_service import (
    LeadService,
)
from app.repositories.employee_repository import (
    EmployeeRepository,
)
from app.repositories.appointment_repository import (
    AppointmentRepository,
)
from app.services.appointment_service import (
    AppointmentService,
)
from app.repositories.account_repository import (
    AccountRepository,
)
from app.repositories.product_repository import (
    ProductRepository,
)
from app.services.lead_conversion_service import (
    LeadConversionService,
)
from app.integrations.n8n.client import (
    N8NClient,
)
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
)
from app.services.outbound_email_service import (
    OutboundEmailService,
)
from app.integrations.n8n.notification_service import (
    NotificationAutomationService,
)

router = APIRouter(
    prefix="/assistant",
    tags=["Assistant"],
)


@router.post(
    "",
    response_model=AssistantResponse,
)
async def assistant(
    http: Request,
    request: AssistantRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_context = AgentUserContext.from_user(current_user)
    repository = OpportunityRepository(db)
    service = OpportunityService(
        repository=repository,
        current_user=current_user,
    )
    employee_repository = EmployeeRepository(db)
    lead_repository = LeadRepository(db)
    appointment_repository = AppointmentRepository(db)

    automation_service = None
    notification_service = None
    try:
        n8n_client = N8NClient()
        automation_service = AppointmentAutomationService(
            n8n_client=n8n_client,
            appointment_repository=(appointment_repository),
            lead_repository=(lead_repository),
        )
        notification_service = NotificationAutomationService(
            n8n_client=n8n_client,
        )
    except RuntimeError:
        automation_service = None
        notification_service = None

    product_repository = ProductRepository(db)
    account_repository = AccountRepository(db)
    lead_conversion_service = LeadConversionService(
        db=db,
        lead_repository=lead_repository,
        opportunity_repository=repository,
        product_repository=product_repository,
        account_repository=account_repository,
        current_user=current_user,
    )
    appointment_service = AppointmentService(
        repository=appointment_repository,
        lead_repository=lead_repository,
        current_user=current_user,
    )
    lead_service = LeadService(
        repository=lead_repository,
        employee_repository=employee_repository,
        current_user=current_user,
    )
    llm = OllamaClient()
    safe_sql_executor = SafeSQLExecutor(
        engine=analytics_engine,
        max_rows=100,
        timeout_ms=5000,
    )
    sql_analytics_tool = SQLAnalyticsTool(
        llm=llm,
        sql_executor=safe_sql_executor,
    )
    outbound_email_repository = OutboundEmailRepository(db)
    email_service = OutboundEmailService(
        repository=(outbound_email_repository),
        lead_repository=(lead_repository),
        current_user=current_user,
    )
    tool_executor = CRMToolExecutor(
        opportunity_service=service,
        lead_service=lead_service,
        notification_service=notification_service,
        appointment_service=appointment_service,
        lead_conversion_service=lead_conversion_service,
        sql_analytics_tool=sql_analytics_tool,
        current_user=current_user,
        automation_service=automation_service,
        email_service=email_service,
        lead_repository=lead_repository,
    )
    agent = CRMAgent(
        llm=llm,
        tool_executor=tool_executor,
        user_context=user_context,
    )
    limiter = getattr(http.app.state, "rate_limiter", None)
    client = limiter.client if limiter is not None else None
    confirmed = None
    if request.confirm:
        action = request.confirm.model_dump(exclude={"token"})
        await run_in_threadpool(
            proposal, current_user.id, action, client, request.confirm.token
        )
        confirmed = AgentDecision(action="tool", **action)
    result = await agent.run(
        message=request.message, history=request.history, confirmed=confirmed
    )
    if pending := result.get("confirmation"):
        pending["token"] = await run_in_threadpool(
            proposal, current_user.id, pending, client
        )
    return result

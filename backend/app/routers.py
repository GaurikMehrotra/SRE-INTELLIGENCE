"""Router registry. Each module exposes a thin FastAPI router over its service layer."""

from fastapi import APIRouter

from app.modules.actions.router import router as actions_router
from app.modules.admin.router import router as admin_router
from app.modules.admin.webhooks import router as webhooks_router
from app.modules.ai.router import router as ai_router
from app.modules.alerts.router import router as alerts_router
from app.modules.auth.router import router as auth_router
from app.modules.correlation.router import router as correlation_router
from app.modules.deployments.router import router as deployments_router
from app.modules.evaluation.router import router as evaluation_router
from app.modules.incidents.router import router as incidents_router
from app.modules.notifications.router import router as notifications_router
from app.modules.orgs.router import invites_router
from app.modules.orgs.router import router as orgs_router
from app.modules.postmortems.router import router as postmortems_router
from app.modules.runbooks.router import router as runbooks_router
from app.modules.services.router import router as services_router
from app.modules.telemetry.router import router as telemetry_router

api_router = APIRouter()
for r in (
    auth_router,
    invites_router,
    orgs_router,
    services_router,
    telemetry_router,
    deployments_router,
    alerts_router,
    incidents_router,
    correlation_router,
    notifications_router,
    ai_router,
    actions_router,
    postmortems_router,
    runbooks_router,
    evaluation_router,
    admin_router,
):
    api_router.include_router(r)

webhook_router = APIRouter()
webhook_router.include_router(webhooks_router)

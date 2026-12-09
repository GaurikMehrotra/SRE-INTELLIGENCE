"""Router registry. Each module exposes a thin FastAPI router over its service layer."""

from fastapi import APIRouter

from app.modules.admin.webhooks import router as webhooks_router
from app.modules.auth.router import router as auth_router
from app.modules.deployments.router import router as deployments_router
from app.modules.orgs.router import invites_router
from app.modules.orgs.router import router as orgs_router
from app.modules.services.router import router as services_router
from app.modules.telemetry.router import router as telemetry_router

api_router = APIRouter()
for r in (auth_router, invites_router, orgs_router, services_router, telemetry_router, deployments_router):
    api_router.include_router(r)

webhook_router = APIRouter()
webhook_router.include_router(webhooks_router)

"""Router registry. Each module exposes a thin FastAPI router over its service layer."""

from fastapi import APIRouter

from app.modules.auth.router import router as auth_router
from app.modules.orgs.router import invites_router
from app.modules.orgs.router import router as orgs_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(invites_router)
api_router.include_router(orgs_router)

webhook_router = APIRouter(prefix="/webhooks", tags=["webhooks"])

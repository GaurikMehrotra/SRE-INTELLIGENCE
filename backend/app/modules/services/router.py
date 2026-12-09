from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Query

from app.core.deps import TenantContext, require
from app.core.rbac import P
from app.modules.services import service
from app.modules.services.schemas import (
    BlastRadius,
    DependencyChangeOut,
    DependencyCreate,
    DependencyOut,
    DiscoveryResult,
    ServiceCreate,
    ServiceHealth,
    ServiceOut,
    ServiceUpdate,
    Topology,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["services"])


@router.get("/services", response_model=list[ServiceOut])
async def list_services(
    q: str | None = Query(None, max_length=100),
    status: str | None = None,
    team_id: uuid.UUID | None = None,
    ctx: TenantContext = require(P.SERVICES_READ),
) -> list[ServiceOut]:
    return await service.list_services(ctx, q=q, status=status, team_id=team_id)


@router.post("/services", response_model=ServiceOut, status_code=201)
async def create_service(body: ServiceCreate, ctx: TenantContext = require(P.SERVICES_WRITE)) -> ServiceOut:
    svc = await service.create_service(ctx, body)
    await ctx.db.commit()
    return await service.service_out(ctx, svc)


@router.get("/services/{service_id}", response_model=ServiceOut)
async def get_service(service_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_READ)) -> ServiceOut:
    return await service.service_out(ctx, await service.get_service(ctx.db, ctx.org_id, service_id))


@router.patch("/services/{service_id}", response_model=ServiceOut)
async def update_service(
    service_id: uuid.UUID, body: ServiceUpdate, ctx: TenantContext = require(P.SERVICES_WRITE)
) -> ServiceOut:
    svc = await service.update_service(ctx, service_id, body)
    await ctx.db.commit()
    return await service.service_out(ctx, svc)


@router.delete("/services/{service_id}", status_code=204, response_model=None)
async def delete_service(service_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_WRITE)) -> None:
    await service.delete_service(ctx, service_id)
    await ctx.db.commit()


@router.get("/services/{service_id}/health", response_model=ServiceHealth)
async def service_health(
    service_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_READ)
) -> ServiceHealth:
    return await service.service_health(ctx, service_id)


@router.get("/services/{service_id}/health/history")
async def health_history(
    service_id: uuid.UUID, hours: int = Query(6, ge=1, le=168), ctx: TenantContext = require(P.SERVICES_READ)
) -> list[dict[str, Any]]:
    return await service.health_history(ctx, service_id, hours)


@router.get("/services/{service_id}/dependencies", response_model=list[DependencyOut])
async def service_dependencies(
    service_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_READ)
) -> list[DependencyOut]:
    return await service.service_dependencies(ctx, service_id)


@router.get("/services/{service_id}/blast-radius", response_model=BlastRadius)
async def blast_radius(service_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_READ)) -> BlastRadius:
    return await service.blast_radius(ctx.db, ctx.org_id, service_id)


@router.get("/topology", response_model=Topology)
async def topology(ctx: TenantContext = require(P.SERVICES_READ)) -> Topology:
    return await service.topology(ctx)


@router.post("/topology/discover", response_model=DiscoveryResult)
async def discover(ctx: TenantContext = require(P.SERVICES_WRITE)) -> DiscoveryResult:
    from app.modules.audit import service as audit

    result = await service.discover_dependencies(ctx.db, ctx.org)
    await audit.record(
        ctx.db,
        "topology.discovered",
        ctx=ctx,
        resource_type="topology",
        summary=f"Dependency discovery: {result.edges_added} added, {result.edges_deactivated} removed",
        metadata=result.model_dump(),
    )
    await ctx.db.commit()
    return result


@router.get("/dependencies/changes", response_model=list[DependencyChangeOut])
async def dependency_changes(
    limit: int = Query(100, ge=1, le=500), ctx: TenantContext = require(P.SERVICES_READ)
) -> list[DependencyChangeOut]:
    return await service.dependency_changes(ctx, limit)


@router.post("/dependencies", response_model=DependencyOut, status_code=201)
async def add_dependency(
    body: DependencyCreate, ctx: TenantContext = require(P.SERVICES_WRITE)
) -> DependencyOut:
    out = await service.add_dependency(ctx, body.source_service_id, body.target_service_id, body.protocol)
    await ctx.db.commit()
    return out


@router.delete("/dependencies/{dependency_id}", status_code=204, response_model=None)
async def remove_dependency(dependency_id: uuid.UUID, ctx: TenantContext = require(P.SERVICES_WRITE)) -> None:
    await service.remove_dependency(ctx, dependency_id)
    await ctx.db.commit()

"""Chaos controller: scenario catalogue, simulated deployments and sandbox remediation endpoints.

Every mutating endpoint requires ``Authorization: Bearer $CHAOS_TOKEN``. SENTINEL's sandbox remediation uses
the ``/sandbox/*`` endpoints; the evaluation harness and the demo guide use ``/scenarios``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from sentinel_demo.config import CONFIG

log = logging.getLogger("chaos")
logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","service":"chaos-controller","message":"%(message)s"}')

SERVICES = ["api-gateway", "user-service", "order-service", "payment-service", "inventory-service",
            "notification-service", "partner-api"]
DEPLOY_WEBHOOK_URL = os.environ.get("SENTINEL_DEPLOY_WEBHOOK_URL", "")
DEPLOY_WEBHOOK_TOKEN = os.environ.get("SENTINEL_DEPLOY_WEBHOOK_TOKEN", "")

# Each scenario: list of (service, fault, params). "deploy" entries perform a simulated deployment.
SCENARIOS: dict[str, dict[str, Any]] = {
    "increased_latency": {
        "title": "Increased latency in order-service",
        "faults": [("order-service", "latency", {"delay_ms": 1800, "probability": 0.9})],
    },
    "elevated_error_rate": {
        "title": "Elevated error rate in order-service",
        "faults": [("order-service", "errors", {"rate": 0.35, "route": "/orders",
                                                 "message": "unhandled exception in order pipeline"})],
    },
    "database_slowdown": {
        "title": "Database slowdown (all DB clients)",
        "faults": [(s, "db_slowdown", {"delay_ms": 900}) for s in
                   ("order-service", "inventory-service", "payment-service", "user-service")],
    },
    "downstream_api_outage": {
        "title": "Downstream partner API outage",
        "faults": [("partner-api", "outage", {})],
    },
    "cpu_saturation": {
        "title": "CPU saturation in inventory-service",
        "faults": [("inventory-service", "cpu_burn", {"threads": 3})],
    },
    "memory_pressure": {
        "title": "Memory pressure in user-service",
        "faults": [("user-service", "memory_pressure", {"target_ratio": 0.9})],
    },
    "connection_exhaustion": {
        "title": "Database connection exhaustion in inventory-service",
        "faults": [("inventory-service", "connection_exhaustion", {"hold": 10})],
    },
    "network_degradation": {
        "title": "Network degradation on payment-service egress",
        "faults": [("payment-service", "network_degradation", {"delay_ms": 400, "jitter_ms": 300, "timeout_rate": 0.2})],
    },
    "bad_deployment": {
        "title": "Bad deployment of payment-service 2.3.0",
        "deploy": {"service": "payment-service", "version": "2.3.0",
                   "change_summary": "Refactor currency handling in charge handler",
                   "defect": {"rate": 0.45, "route": "/charge",
                              "message": "KeyError: 'currency_code' in ChargeHandler.build_request (release 2.3.0)"}},
        "faults": [],
    },
    "multiple_failures": {
        "title": "Partner outage + CPU saturation",
        "faults": [("partner-api", "outage", {}), ("inventory-service", "cpu_burn", {"threads": 3})],
    },
    "clock_skew": {
        "title": "Clock skew on order-service logs (+5 min) with latency",
        "faults": [("order-service", "clock_skew", {"offset_seconds": 300}),
                   ("order-service", "latency", {"delay_ms": 1500, "probability": 0.9})],
    },
    "noisy_logs": {
        "title": "Noisy logs on api-gateway during an order-service error spike",
        "faults": [("api-gateway", "noisy_logs", {"per_second": 30}),
                   ("order-service", "errors", {"rate": 0.3, "route": "/orders", "message": "unhandled exception"})],
    },
    "missing_telemetry": {
        "title": "Telemetry drop on inventory-service during latency",
        "faults": [("inventory-service", "telemetry_drop", {}),
                   ("inventory-service", "latency", {"delay_ms": 1500, "probability": 0.9})],
    },
}

app = FastAPI(title="chaos-controller", docs_url="/docs")
_versions: dict[str, list[str]] = {}
_active: dict[str, dict[str, Any]] = {}


def _auth(authorization: str | None) -> None:
    if not CONFIG.chaos_token or authorization != f"Bearer {CONFIG.chaos_token}":
        raise HTTPException(status_code=401, detail="invalid token")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {CONFIG.chaos_token}"}


async def _svc(method: str, service: str, path: str, **kw: Any) -> dict[str, Any]:
    if service not in SERVICES:
        raise HTTPException(status_code=404, detail=f"unknown service {service}")
    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.request(method, f"{CONFIG.url_for(service)}{path}", headers=_headers(), **kw)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"{service} unreachable: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=resp.text[:300])
    return resp.json()


async def _notify_deployment(service: str, version: str, previous: str, summary: str, status: str = "succeeded") -> bool:
    if not DEPLOY_WEBHOOK_URL:
        return False
    now = datetime.now(UTC).isoformat()
    payload = {"service": service, "version": version, "previous_version": previous, "environment": "demo",
               "status": status, "deployed_by": "chaos-controller", "commit_sha": f"{abs(hash(version)) % 16**7:07x}",
               "change_summary": summary, "started_at": now, "finished_at": now,
               "external_id": f"demo-{service}-{version}-{int(time.time())}"}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(DEPLOY_WEBHOOK_URL, json=payload,
                                  headers={"Authorization": f"Bearer {DEPLOY_WEBHOOK_TOKEN}"})
        log.info(f"deployment webhook {service} {version}: HTTP {r.status_code}")
        return r.status_code < 300
    except httpx.HTTPError as exc:
        log.warning(f"deployment webhook failed: {exc}")
        return False


class ScenarioIn(BaseModel):
    duration_seconds: int = Field(900, ge=30, le=3600)


class DeployIn(BaseModel):
    service: str
    version: str
    change_summary: str = ""
    defect: dict[str, Any] | None = None


class TargetIn(BaseModel):
    service: str
    fault_type: str | None = None


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/scenarios")
async def scenarios() -> dict[str, Any]:
    return {"scenarios": [{"id": k, "title": v["title"],
                           "faults": [{"service": s, "type": t, "params": p} for s, t, p in v["faults"]],
                           "deploy": v.get("deploy")} for k, v in SCENARIOS.items()],
            "active": _active}


@app.get("/state")
async def state(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)

    async def one(s: str) -> dict[str, Any]:
        try:
            return await _svc("GET", s, "/chaos")
        except HTTPException as exc:
            return {"service": s, "error": exc.detail}

    return {"services": await asyncio.gather(*(one(s) for s in SERVICES)), "active_scenarios": _active}


async def deploy_service(body: DeployIn) -> dict[str, Any]:
    res = await _svc("POST", body.service, "/chaos/deploy", json={"version": body.version, "defect": body.defect})
    _versions.setdefault(body.service, [res["previous_version"]]).append(body.version)
    await _notify_deployment(body.service, body.version, res["previous_version"], body.change_summary)
    return res


@app.post("/scenarios/{scenario_id}/start")
async def start(scenario_id: str, body: ScenarioIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    sc = SCENARIOS.get(scenario_id)
    if sc is None:
        raise HTTPException(status_code=404, detail="unknown scenario")
    applied = []
    if sc.get("deploy"):
        d = sc["deploy"]
        applied.append({"deploy": await deploy_service(DeployIn(**d))})
    for service, ftype, params in sc["faults"]:
        applied.append(await _svc("POST", service, "/chaos/faults",
                                  json={"type": ftype, "params": params, "duration_seconds": body.duration_seconds}))
    _active[scenario_id] = {"started_at": datetime.now(UTC).isoformat(), "duration_seconds": body.duration_seconds}
    log.info(f"scenario started: {scenario_id}")
    return {"scenario": scenario_id, "applied": applied}


@app.post("/scenarios/stop-all")
async def stop_all(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    for s in SERVICES:
        try:
            await _svc("DELETE", s, "/chaos/faults")
        except HTTPException:
            continue
    # Roll back any defective release to the original version.
    for service, history in list(_versions.items()):
        if len(history) > 1:
            await deploy_service(DeployIn(service=service, version=history[0], change_summary="Restore baseline release"))
            _versions[service] = [history[0]]
    _active.clear()
    return {"status": "cleared"}


@app.post("/deployments")
async def deploy(body: DeployIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    return await deploy_service(body)


# --- sandbox remediation (called by SENTINEL after human approval) -------------------------------------------
@app.post("/sandbox/rollback")
async def rollback(body: TargetIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    history = _versions.get(body.service, [])
    if len(history) < 2:
        state_ = await _svc("GET", body.service, "/chaos")
        return {"service": body.service, "result": "no_previous_release", "version": state_["version"],
                "message": "No earlier release recorded by the controller; nothing to roll back."}
    target = history[-2]
    res = await deploy_service(DeployIn(service=body.service, version=target,
                                        change_summary=f"Rollback to {target} (approved in SENTINEL)"))
    _versions[body.service] = history[:-2] + [target]
    return {"service": body.service, "result": "rolled_back", "from": res["previous_version"], "to": target}


@app.post("/sandbox/restart")
async def restart(body: TargetIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Simulated restart: clears in-process faults (memory, CPU threads, held connections)."""
    _auth(authorization)
    res = await _svc("DELETE", body.service, "/chaos/faults")
    return {"service": body.service, "result": "restarted", "remaining_faults": res["faults"]}


@app.post("/sandbox/clear-fault")
async def clear_fault(body: TargetIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth(authorization)
    params = {"fault_type": body.fault_type} if body.fault_type else None
    res = await _svc("DELETE", body.service, "/chaos/faults", params=params)
    return {"service": body.service, "result": "cleared", "remaining_faults": res["faults"]}

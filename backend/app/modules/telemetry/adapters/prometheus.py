from __future__ import annotations

from datetime import datetime
from typing import Any

from app.modules.telemetry.adapters.base import BaseAdapter

MAX_POINTS = 11_000


class PrometheusAdapter(BaseAdapter):
    kind = "prometheus"

    async def query(self, expr: str, at: datetime | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"query": expr}
        if at is not None:
            params["time"] = at.timestamp()
        data = await self.get_json("/api/v1/query", params)
        return ((data or {}).get("data") or {}).get("result") or []

    async def query_range(
        self, expr: str, start: datetime, end: datetime, step: int
    ) -> tuple[list[dict[str, Any]], int]:
        span = (end - start).total_seconds()
        step = max(step, int(span // MAX_POINTS) + 1)
        data = await self.get_json(
            "/api/v1/query_range",
            {
                "query": expr,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": step,
            },
        )
        return ((data or {}).get("data") or {}).get("result") or [], step

    async def ready(self) -> float:
        return await self.ping("/-/ready")

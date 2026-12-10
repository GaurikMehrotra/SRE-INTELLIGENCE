from __future__ import annotations

from datetime import datetime
from typing import Any

from app.modules.telemetry.adapters.base import BaseAdapter


def traceql_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class TempoAdapter(BaseAdapter):
    kind = "tempo"

    async def search(self, traceql: str, start: datetime, end: datetime, limit: int) -> list[dict[str, Any]]:
        data = await self.get_json(
            "/api/search",
            {
                "q": traceql,
                "start": int(start.timestamp()),
                "end": int(end.timestamp()),
                "limit": limit,
                "spss": 10,
            },
        )
        return (data or {}).get("traces") or []

    async def trace(self, trace_id: str) -> dict[str, Any] | None:
        return await self.get_json(f"/api/traces/{trace_id}")

    async def ready(self) -> float:
        return await self.ping("/ready")

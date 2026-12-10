from __future__ import annotations

from datetime import datetime
from typing import Any

from app.modules.telemetry.adapters.base import BaseAdapter


def logql_string(value: str) -> str:
    """Escape a user-provided literal for a LogQL double-quoted string (never interpreted as LogQL)."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


class LokiAdapter(BaseAdapter):
    kind = "loki"

    async def query_range(
        self, query: str, start: datetime, end: datetime, limit: int, direction: str = "backward"
    ) -> list[dict[str, Any]]:
        data = await self.get_json(
            "/loki/api/v1/query_range",
            {
                "query": query,
                "start": int(start.timestamp() * 1e9),
                "end": int(end.timestamp() * 1e9),
                "limit": limit,
                "direction": direction,
            },
        )
        return ((data or {}).get("data") or {}).get("result") or []

    async def ready(self) -> float:
        return await self.ping("/ready")

"""In-process fault injection state for one demo service.

Faults are explicit, time-boxed (default 15 minutes) and only reachable through the token-protected
``/chaos`` endpoints that the chaos controller (or SENTINEL's sandbox remediation) calls.
"""

from __future__ import annotations

import asyncio
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any

FAULT_TYPES = {
    "latency": "Adds delay to inbound requests (params: delay_ms, probability, route)",
    "errors": "Returns HTTP 500 for a fraction of requests (params: rate, route, message)",
    "db_slowdown": "Slows every database query (params: delay_ms)",
    "outage": "Returns HTTP 503 for every request except /health (params: route)",
    "cpu_burn": "Saturates CPU with busy threads (params: threads)",
    "memory_pressure": "Allocates memory up to a share of the container limit (params: target_ratio)",
    "connection_exhaustion": "Holds database pool connections (params: hold)",
    "network_degradation": "Delays/drops outbound calls (params: delay_ms, jitter_ms, timeout_rate)",
    "bad_release": "Release defect: errors on one route (params: rate, route, message)",
    "clock_skew": "Shifts emitted log timestamps (params: offset_seconds)",
    "noisy_logs": "Emits high-volume irrelevant WARN logs (params: per_second)",
    "telemetry_drop": "Stops exporting traces/logs and serving /metrics",
}


@dataclass
class Fault:
    type: str
    params: dict[str, Any]
    started_at: float
    expires_at: float

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "params": self.params, "started_at": self.started_at,
                "expires_at": self.expires_at, "remaining_seconds": max(0, int(self.expires_at - time.time()))}


@dataclass
class FaultState:
    faults: dict[str, Fault] = field(default_factory=dict)
    _cpu_stop: threading.Event | None = None
    _memory: list[bytearray] = field(default_factory=list)
    _held: list[Any] = field(default_factory=list)

    def active(self, ftype: str) -> Fault | None:
        f = self.faults.get(ftype)
        if f and f.expires_at < time.time():
            self.faults.pop(ftype, None)
            self._stop_side_effects(ftype)
            return None
        return f

    def list(self) -> list[dict[str, Any]]:
        for t in list(self.faults):
            self.active(t)
        return [f.as_dict() for f in self.faults.values()]

    def set(self, ftype: str, params: dict[str, Any], duration_seconds: int) -> Fault:
        if ftype not in FAULT_TYPES:
            raise ValueError(f"unknown fault type {ftype}")
        duration_seconds = max(10, min(duration_seconds, 3600))
        fault = Fault(ftype, params, time.time(), time.time() + duration_seconds)
        self.clear(ftype)
        self.faults[ftype] = fault
        return fault

    def clear(self, ftype: str | None = None) -> None:
        types = [ftype] if ftype else list(self.faults)
        for t in types:
            if self.faults.pop(t, None) is not None:
                self._stop_side_effects(t)

    # -- side effects ------------------------------------------------------------------------------
    def start_cpu(self, threads: int) -> None:
        self._cpu_stop = threading.Event()
        stop = self._cpu_stop

        def burn() -> None:
            x = 0
            while not stop.is_set():
                for i in range(20000):
                    x = (x * 31 + i) % 1000003

        for _ in range(max(1, min(threads, 4))):
            threading.Thread(target=burn, daemon=True).start()

    def grow_memory(self, target_bytes: int, current_rss: int) -> None:
        need = target_bytes - current_rss
        chunk = 8 * 1024 * 1024
        while need > 0:
            block = bytearray(min(chunk, need))
            for i in range(0, len(block), 4096):  # touch pages so RSS really grows
                block[i] = 1
            self._memory.append(block)
            need -= len(block)

    def _stop_side_effects(self, ftype: str) -> None:
        if ftype == "cpu_burn" and self._cpu_stop is not None:
            self._cpu_stop.set()
            self._cpu_stop = None
        elif ftype == "memory_pressure":
            self._memory.clear()
        elif ftype == "connection_exhaustion":
            held, self._held = self._held, []
            for release in held:
                release()

    # -- request-path hooks ------------------------------------------------------------------------
    async def before_request(self, route: str) -> tuple[int, str] | None:
        """Return (status, message) to short-circuit the request, or None to continue."""
        if (f := self.active("outage")) and (not f.params.get("route") or f.params["route"] == route):
            return 503, "service unavailable (outage)"
        if (f := self.active("latency")) and (not f.params.get("route") or f.params["route"] == route):
            if random.random() < float(f.params.get("probability", 1.0)):
                await asyncio.sleep(float(f.params.get("delay_ms", 1500)) / 1000)
        for name in ("errors", "bad_release"):
            if (f := self.active(name)) and (not f.params.get("route") or f.params["route"] == route):
                if random.random() < float(f.params.get("rate", 0.3)):
                    return 500, str(f.params.get("message", "internal error"))
        return None

    async def before_db(self) -> None:
        if f := self.active("db_slowdown"):
            await asyncio.sleep(float(f.params.get("delay_ms", 800)) / 1000)

    async def before_outbound(self) -> None:
        if f := self.active("network_degradation"):
            delay = float(f.params.get("delay_ms", 300)) + random.uniform(0, float(f.params.get("jitter_ms", 200)))
            await asyncio.sleep(delay / 1000)
            if random.random() < float(f.params.get("timeout_rate", 0.15)):
                raise TimeoutError("network degradation: simulated packet loss")


FAULTS = FaultState()

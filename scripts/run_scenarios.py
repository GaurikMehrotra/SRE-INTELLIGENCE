"""Drive end-to-end incident scenarios against a running SENTINEL demo stack and record what happened.

For each chaos scenario: inject the fault, wait for SENTINEL to raise an alert and open an incident on its
own, run correlation, request an AI analysis, run a read-only diagnostic, propose a remediation (which must
wait for human approval), approve it, resolve the incident and draft a postmortem. Every step records the
API's actual response; nothing is assumed.

Usage:
  SENTINEL_URL=http://127.0.0.1:8000 CHAOS_URL=http://127.0.0.1:8095 CHAOS_TOKEN=... \
  DEMO_EMAIL=admin@sentinel.dev DEMO_PASSWORD=... APPROVER_EMAIL=... APPROVER_PASSWORD=... \
  python scripts/run_scenarios.py out.json [scenario ...]
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any

import httpx

API = os.environ.get("SENTINEL_URL", "http://127.0.0.1:8000") + "/api/v1"
CHAOS = os.environ.get("CHAOS_URL", "http://127.0.0.1:8095")
CHAOS_TOKEN = os.environ["CHAOS_TOKEN"]
DETECT_TIMEOUT = int(os.environ.get("DETECT_TIMEOUT_SECONDS", "480"))

# scenario -> (service whose incident we expect, remediation to propose)
SCENARIOS: dict[str, tuple[str, dict[str, Any]]] = {
    "downstream_api_outage": (
        "partner-api",
        {"action_type": "clear_fault", "params": {"service": "partner-api"}},
    ),
    "database_slowdown": (
        "order-service",
        {"action_type": "clear_fault", "params": {"service": "order-service"}},
    ),
    "memory_pressure": (
        "user-service",
        {"action_type": "restart_service", "params": {"service": "user-service"}},
    ),
    "bad_deployment": (
        "payment-service",
        {
            "action_type": "rollback_deployment",
            "params": {"service": "payment-service"},
        },
    ),
    "elevated_error_rate": (
        "order-service",
        {"action_type": "clear_fault", "params": {"service": "order-service"}},
    ),
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Sentinel:
    def __init__(self, email: str, password: str, *, register: bool = False) -> None:
        self.c = httpx.Client(base_url=API, timeout=60)
        r = self.c.post("/auth/login", json={"email": email, "password": password})
        if r.status_code == 401 and register:
            r = self.c.post(
                "/auth/register",
                json={"email": email, "password": password, "full_name": "Approver"},
            )
        r.raise_for_status()
        self.refresh()

    def refresh(self) -> None:
        self.c.headers["X-CSRF-Token"] = self.c.cookies.get("sentinel_csrf") or ""
        me = self.c.get("/auth/me").json()
        self.org = next(
            (m["org_id"] for m in me["memberships"] if m["org_slug"] == "demo"), ""
        )

    def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        for attempt in range(3):
            try:
                return self.c.request(method, f"/orgs/{self.org}{path}", **kw)
            except httpx.ConnectError:
                # Nothing reached the server, so any method may be retried.
                if attempt == 2:
                    raise
            except (httpx.RemoteProtocolError, httpx.ReadTimeout):
                # Polling every 5 s races uvicorn's 5 s keep-alive timeout: the server can close
                # the idle connection just as it is reused. An overloaded laptop can also leave a
                # read unanswered past the client timeout. Only reads are safe to send again.
                if method != "GET" or attempt == 2:
                    raise
            time.sleep(1)
        raise AssertionError("unreachable")

    def req(self, method: str, path: str, **kw: Any) -> httpx.Response:
        r = self._send(method, path, **kw)
        if (
            r.status_code == 401
        ):  # access token expired during a long run: rotate it once, no new login
            self.c.post("/auth/refresh").raise_for_status()
            self.c.headers["X-CSRF-Token"] = self.c.cookies.get("sentinel_csrf") or ""
            r = self._send(method, path, **kw)
        return r

    def items(self, path: str) -> list[dict[str, Any]]:
        r = self.req("GET", path)
        r.raise_for_status()
        body = r.json()
        return body["items"] if isinstance(body, dict) and "items" in body else body


def approver_for(admin: Sentinel) -> Sentinel:
    """A second person with the incident-commander role: remediation needs four eyes."""
    ap = Sentinel(
        os.environ["APPROVER_EMAIL"], os.environ["APPROVER_PASSWORD"], register=True
    )
    if not ap.org:
        inv = admin.req(
            "POST",
            "/invitations",
            json={"email": os.environ["APPROVER_EMAIL"], "role": "incident_commander"},
        )
        inv.raise_for_status()
        token = inv.json()["accept_url"].split("token=")[-1]
        ap.c.post("/auth/invitations/accept", json={"token": token}).raise_for_status()
        ap.refresh()
    return ap


def chaos(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {CHAOS_TOKEN}"}
    r = httpx.request(method, CHAOS + path, headers=headers, json=body, timeout=60)
    return {"status": r.status_code, "body": r.json() if r.content else None}


def wait_for(fn, timeout: float, interval: float = 5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


def run(s: Sentinel, approver: Sentinel, scenario: str) -> dict[str, Any]:
    target, remediation = SCENARIOS[scenario]
    out: dict[str, Any] = {
        "scenario": scenario,
        "expected_service": target,
        "steps": {},
    }
    st = out["steps"]
    before = {i["id"] for i in s.items("/incidents?limit=100")}
    t0 = time.monotonic()
    # Faults expire on their own after 15 minutes even if this script dies.
    st["fault_injected"] = {
        "at": now(),
        **chaos("POST", f"/scenarios/{scenario}/start", {"duration_seconds": 900}),
    }
    if st["fault_injected"]["status"] >= 300:
        out["result"] = "fault injection failed"
        return out

    def new_incident():
        for i in s.items("/incidents?limit=100"):
            if i["id"] not in before and i["status"] not in ("resolved", "closed"):
                return i
        return None

    inc = wait_for(new_incident, DETECT_TIMEOUT)
    since = st["fault_injected"]["at"][:19]
    alerts = [
        a
        for a in s.items("/alerts?limit=100")
        if (a.get("received_at") or "")[:19] >= since
    ]
    keys = (
        "title",
        "severity",
        "source",
        "status",
        "service_name",
        "signal",
        "value",
        "threshold",
        "received_at",
    )
    st["alerts"] = [
        {k: a.get(k) for k in keys} | {"incident_number": a.get("incident_number")}
        for a in alerts
    ]
    if not inc:
        st["incident"] = {"opened": False, "waited_seconds": DETECT_TIMEOUT}
        st["fault_stopped"] = chaos("POST", "/scenarios/stop-all")
        out["result"] = "no incident opened"
        return out
    detail = s.req("GET", f"/incidents/{inc['id']}").json()
    affected = [x.get("name") for x in detail.get("services", [])]
    st["incident"] = {
        "opened": True,
        "seconds_from_fault": round(time.monotonic() - t0),
        "title": inc["title"],
        "severity": inc["severity"],
        "impacted_services": affected,
    }
    iid = inc["id"]

    # Correlation (auto-run is checked first; a manual run is requested if none exists yet).
    runs = s.items(f"/incidents/{iid}/correlation/runs")
    if not runs:
        s.req("POST", f"/incidents/{iid}/correlate")
    done = wait_for(
        lambda: next(
            (
                r
                for r in s.items(f"/incidents/{iid}/correlation/runs")
                if r["status"] in ("succeeded", "failed")
            ),
            None,
        ),
        240,
    )
    corr = s.req("GET", f"/incidents/{iid}/correlation").json() if done else {}
    ev = s.items(f"/incidents/{iid}/evidence")
    st["correlation"] = {
        "status": done and done["status"],
        "duration_ms": done and done.get("duration_ms"),
        "services_considered": done and done.get("services_considered"),
        "candidate_causes": [
            {
                k: c.get(k)
                for k in ("service", "kind", "summary", "score", "confidence")
                if k in c
            }
            for c in (done or {}).get("candidate_causes", [])[:5]
        ],
        "gaps": [
            g.get("code") or g.get("kind") or g for g in (done or {}).get("gaps", [])
        ],
        "evidence_by_kind": _count(ev, "kind"),
        "deployments_in_window": [
            e.get("title")
            for e in ev
            if "deploy" in str(e.get("kind", "")) or "deploy" in str(e.get("title", ""))
        ][:3],
        "correlation_keys": sorted(corr.keys()) if isinstance(corr, dict) else None,
    }
    cands = (done or {}).get("candidate_causes") or []
    top = cands[0].get("service") if cands else None
    st["correlation"]["top_candidate"] = top
    st["correlation"]["fault_service_ranked_first"] = top == target

    # AI analysis: records the real outcome, including refusal or abstention when no provider is configured.
    r = s.req("POST", f"/incidents/{iid}/ai/analyses", json={"purpose": "hypotheses"})
    ai: dict[str, Any] = {"request_status": r.status_code}
    if r.status_code < 300:
        aid = r.json()["id"]
        res = wait_for(
            lambda: (
                lambda a: a if a["status"] not in ("pending", "running") else None
            )(s.req("GET", f"/incidents/{iid}/ai/analyses/{aid}").json()),
            180,
        )
        if res:
            ai.update(
                {
                    k: res.get(k)
                    for k in (
                        "status",
                        "provider",
                        "abstained",
                        "abstain_reason",
                        "error_code",
                    )
                }
            )
            ai["citations"] = len(res.get("citations") or [])
            ai["validation_issues"] = [
                v.get("code") for v in res.get("validation_issues") or []
            ]
    else:
        ai["error"] = r.json().get("error")
    st["ai_analysis"] = ai

    # Read-only diagnostic: runs without approval.
    r = s.req(
        "POST",
        "/actions",
        json={
            "action_type": "check_service_health",
            "params": {"service": target},
            "incident_id": iid,
        },
    )
    diag = r.json()
    diag = (
        wait_for(lambda: _settled(s, diag), 90) or diag if r.status_code < 300 else diag
    )
    st["diagnostic"] = {"http": r.status_code, **_action_summary(diag)}

    # Remediation proposal: must stay pending until a human approves it.
    body = {
        **remediation,
        "incident_id": iid,
        "justification": f"Integration scenario {scenario}",
    }
    r = s.req("POST", "/actions", json=body)
    prop = r.json()
    rem: dict[str, Any] = {"http": r.status_code, "proposed": _action_summary(prop)}
    if r.status_code < 300:
        time.sleep(10)
        rem["after_10s_without_approval"] = _action_summary(
            s.req("GET", f"/actions/{prop['id']}").json()
        )
        own = s.req(
            "POST",
            f"/actions/{prop['id']}/approve",
            json={"comment": "self-approval attempt"},
        )
        rem["self_approval"] = {
            "http": own.status_code,
            "code": (own.json().get("error") or {}).get("code"),
        }
        a = approver.req(
            "POST",
            f"/actions/{prop['id']}/approve",
            json={"comment": "Approved by second reviewer"},
        )
        rem["approve_http"] = a.status_code
        rem["approve_error"] = a.json().get("error") if a.status_code >= 300 else None
        final = wait_for(lambda: _settled(s, prop), 120)
        rem["final"] = _action_summary(
            final or s.req("GET", f"/actions/{prop['id']}").json()
        )
    st["remediation"] = rem

    st["fault_stopped"] = {"at": now(), **chaos("POST", "/scenarios/stop-all")}

    # Resolve and draft the postmortem.
    for status in ("investigating", "identified", "monitoring", "resolved"):
        payload: dict[str, Any] = {
            "status": status,
            "reason": f"integration run: {status}",
        }
        if status == "resolved":
            payload["resolution_summary"] = (
                f"Fault from scenario {scenario} removed; signals returned to baseline."
            )
        r = s.req("POST", f"/incidents/{iid}/status", json=payload)
        st.setdefault("status_changes", []).append({status: r.status_code})
    r = s.req("POST", f"/incidents/{iid}/postmortem", json={"use_ai": False})
    pm = r.json() if r.content else {}
    st["postmortem"] = {
        "http": r.status_code,
        "status": pm.get("status"),
        "timeline_items": len(pm.get("timeline") or []),
        "sections_filled": sorted(
            k for k, v in pm.items() if isinstance(v, str) and v.strip()
        )[:12],
    }
    tl = s.items(f"/incidents/{iid}/timeline")
    st["timeline_event_types"] = _count(tl, "event_type") or _count(tl, "kind")
    out["incident_id"] = iid
    out["result"] = "completed"
    return out


def _count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    c: dict[str, int] = {}
    for r in rows:
        k = str(r.get(key))
        c[k] = c.get(k, 0) + 1
    return c if any(k != "None" for k in c) else {}


def _settled(s: Sentinel, action: dict[str, Any]):
    a = s.req("GET", f"/actions/{action['id']}").json()
    return (
        a
        if a.get("status")
        in ("succeeded", "failed", "rejected", "cancelled", "expired")
        else None
    )


def _action_summary(a: dict[str, Any] | None) -> dict[str, Any]:
    if not a:
        return {}
    keys = ("action_type", "category", "mode", "risk_level", "status", "error")
    s = {k: a.get(k) for k in keys if k in a}
    if isinstance(a.get("result"), dict):
        s["result_keys"] = sorted(a["result"].keys())[:8]
        s["result_excerpt"] = json.dumps(a["result"])[:240]
    if "error" in a and isinstance(a["error"], dict):
        s["error"] = a["error"]
    return s


def quiesce(s: Sentinel) -> None:
    """Start each scenario from a clean slate: no firing alerts and no open incident to group into."""
    wait_for(lambda: not s.items("/alerts?limit=100&status=firing"), 300, 10)
    for i in s.items("/incidents?limit=100"):
        if i["status"] not in ("resolved", "closed"):
            r = s.req(
                "POST",
                f"/incidents/{i['id']}/status",
                json={
                    "status": "resolved",
                    "reason": "integration run: reset between scenarios",
                    "resolution_summary": "Leftover from an earlier scenario; signals back to baseline.",
                },
            )
            print(
                f"  resolved leftover incident #{i.get('number')}: {r.status_code}",
                flush=True,
            )


def main() -> None:
    s = Sentinel(os.environ["DEMO_EMAIL"], os.environ["DEMO_PASSWORD"])
    approver = approver_for(s)
    names = sys.argv[2:] or list(SCENARIOS)
    results = []
    for name in names:
        print(f"[{now()}] {name}", flush=True)
        quiesce(s)
        res = run(s, approver, name)
        results.append(res)
        print(json.dumps(res, indent=1, default=str), flush=True)
        # Let the signals return to baseline before the next scenario.
        wait_for(
            lambda: not [a for a in s.items("/alerts?limit=100&status=firing")], 300, 10
        )
        with open(sys.argv[1], "w") as fh:
            json.dump(results, fh, indent=1, default=str)


if __name__ == "__main__":
    main()

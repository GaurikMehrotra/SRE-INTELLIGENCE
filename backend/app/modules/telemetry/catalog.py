"""Signal catalogue: the only metric expressions SENTINEL executes against Prometheus.

Templates receive ``{sel}`` (tenant + service matchers, always including the tenant selector) and ``{w}``
(range window). Users choose signals, never raw PromQL, so tenant scoping and cost bounds cannot be bypassed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,119}$")


@dataclass(frozen=True)
class Signal:
    key: str
    label: str
    unit: str  # ratio | seconds | bytes | rps | count | cores
    template: str
    description: str
    group_by: str = "service"
    higher_is_worse: bool = True


_REQ = "sentinel_http_requests_total"
_DUR = "sentinel_http_request_duration_seconds_bucket"
_DEP = "sentinel_dependency_requests_total"

SIGNALS: dict[str, Signal] = {
    s.key: s
    for s in [
        Signal(
            "request_rate",
            "Request rate",
            "rps",
            f"sum by (service) (rate({_REQ}{{{{{{sel}}}}}}[{{w}}]))",
            "Inbound HTTP requests per second",
            higher_is_worse=False,
        ),
        Signal(
            "error_rate",
            "Error rate",
            "ratio",
            f'sum by (service) (rate({_REQ}{{{{{{sel}},status_class="5xx"}}}}[{{w}}])) / '
            f"clamp_min(sum by (service) (rate({_REQ}{{{{{{sel}}}}}}[{{w}}])), 1e-9)",
            "Share of requests answered with 5xx",
        ),
        Signal(
            "availability",
            "Availability",
            "ratio",
            f'1 - (sum by (service) (rate({_REQ}{{{{{{sel}},status_class="5xx"}}}}[{{w}}])) / '
            f"clamp_min(sum by (service) (rate({_REQ}{{{{{{sel}}}}}}[{{w}}])), 1e-9))",
            "Share of requests that did not fail with 5xx",
            higher_is_worse=False,
        ),
        Signal(
            "latency_p50",
            "Latency p50",
            "seconds",
            f"histogram_quantile(0.50, sum by (service, le) (rate({_DUR}{{{{{{sel}}}}}}[{{w}}])))",
            "Median latency",
        ),
        Signal(
            "latency_p95",
            "Latency p95",
            "seconds",
            f"histogram_quantile(0.95, sum by (service, le) (rate({_DUR}{{{{{{sel}}}}}}[{{w}}])))",
            "95th percentile latency",
        ),
        Signal(
            "latency_p99",
            "Latency p99",
            "seconds",
            f"histogram_quantile(0.99, sum by (service, le) (rate({_DUR}{{{{{{sel}}}}}}[{{w}}])))",
            "99th percentile latency",
        ),
        Signal(
            "cpu_usage",
            "CPU usage",
            "cores",
            "max by (service) (rate(process_cpu_seconds_total{{{sel}}}[{w}]))",
            "Process CPU in cores (1.0 = one full core)",
        ),
        Signal(
            "memory_usage",
            "Memory (RSS)",
            "bytes",
            "max by (service) (process_resident_memory_bytes{{{sel}}})",
            "Resident set size",
        ),
        Signal(
            "memory_utilization",
            "Memory utilization",
            "ratio",
            "max by (service) (process_resident_memory_bytes{{{sel}}}) / "
            "max by (service) (sentinel_memory_limit_bytes{{{sel}}})",
            "RSS as a share of the configured memory limit",
        ),
        Signal(
            "db_connections_in_use",
            "DB connections in use",
            "count",
            'max by (service) (sentinel_db_pool_connections{{{sel},state="in_use"}})',
            "Checked-out pool connections",
        ),
        Signal(
            "db_connections_saturation",
            "DB pool saturation",
            "ratio",
            'max by (service) (sentinel_db_pool_connections{{{sel},state="in_use"}}) / '
            'clamp_min(max by (service) (sentinel_db_pool_connections{{{sel},state="max"}}), 1)',
            "In-use connections / pool size",
        ),
        Signal(
            "dependency_error_rate",
            "Dependency error rate",
            "ratio",
            f'sum by (service, target) (rate({_DEP}{{{{{{sel}},outcome!="success"}}}}[{{w}}])) / '
            f"clamp_min(sum by (service, target) (rate({_DEP}{{{{{{sel}}}}}}[{{w}}])), 1e-9)",
            "Failed or timed-out outbound calls per dependency",
            group_by="service,target",
        ),
        Signal(
            "dependency_latency_p95",
            "Dependency latency p95",
            "seconds",
            "histogram_quantile(0.95, sum by (service, target, le) "
            "(rate(sentinel_dependency_duration_seconds_bucket{{{sel}}}[{w}])))",
            "95th percentile outbound call latency per dependency",
            group_by="service,target",
        ),
        Signal(
            "queue_depth",
            "Queue depth",
            "count",
            "max by (service) (sentinel_queue_depth{{{sel}}})",
            "Messages waiting",
        ),
        Signal(
            "request_rate_drop",
            "Traffic vs 30 min ago",
            "ratio",
            f"sum by (service) (rate({_REQ}{{{{{{sel}}}}}}[{{w}}])) / "
            f"clamp_min(sum by (service) (rate({_REQ}{{{{{{sel}}}}}}[{{w}}] offset 30m)), 1e-9)",
            "Current request rate relative to 30 minutes ago",
            higher_is_worse=False,
        ),
        Signal(
            "up",
            "Scrape health",
            "ratio",
            "max by (service) (up{{{sel}}})",
            "1 if Prometheus can scrape the service",
            higher_is_worse=False,
        ),
    ]
}


def promql_regex_literal(name: str) -> str:
    """Escape a validated name for a regex inside a PromQL double-quoted string ('.' -> '\\\\.')."""
    return name.replace(".", "\\\\.")


def selector(tenant_label: str, tenant: str, services: list[str] | None) -> str:
    for name in services or []:
        if not NAME_RE.match(name):
            raise ValueError(f"invalid service name {name!r}")
    if not NAME_RE.match(tenant) or not re.match(r"^[a-z_][a-z0-9_]*$", tenant_label):
        raise ValueError("invalid tenant selector")
    sel = f'{tenant_label}="{tenant}"'
    if services:
        sel += ',service=~"' + "|".join(promql_regex_literal(s) for s in services) + '"'
    return sel


def build(
    signal: str, *, tenant_label: str, tenant: str, services: list[str] | None, window_seconds: int
) -> str:
    spec = SIGNALS.get(signal)
    if spec is None:
        raise ValueError(f"unknown signal {signal!r}")
    w = f"{max(30, min(int(window_seconds), 3600))}s"
    return spec.template.format(sel=selector(tenant_label, tenant, services), w=w)

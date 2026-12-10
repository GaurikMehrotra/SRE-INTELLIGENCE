# API performance measurements

Measured on 2026-12-10 with `scripts/perf_api.py`. These numbers describe one small machine running one API
process; they are not a capacity or scalability claim.

## Conditions

| Item | Value |
|---|---|
| Host | Cloud development container, 4 vCPU, 16 GB RAM (shared, not dedicated) |
| API | `uvicorn app.main:app`, **one process, no `--workers`**, `SENTINEL_ENV=development`, OpenTelemetry export off |
| Database | PostgreSQL 16 on the same host, RLS enforced, app role `sentinel_app` |
| Redis | Same host (rate limits, caches) |
| Client | Same host, `httpx` async, cookie session with CSRF header, keep-alive |
| Data | One org; 1 service; ~200 incidents before the run, growing to ~1,300 as the POST case runs |
| Method | Per endpoint and concurrency level: 20 warm-up requests, then 300 measured requests |
| Quota | The benchmark org's `api_rate_limit_per_minute` raised to 1,000,000 (see below) |

## Results (milliseconds, requests per second)

| Endpoint | Concurrency | p50 | p95 | p99 | max | req/s | errors |
|---|---|---|---|---|---|---|---|
| `GET /orgs/{org}/incidents` | 1 | 20.8 | 29.0 | 46.8 | 207.6 | 44.4 | 0 |
| `GET /orgs/{org}/incidents?q` | 1 | 16.3 | 20.5 | 25.9 | 28.0 | 59.6 | 0 |
| `GET /orgs/{org}/services` | 1 | 14.6 | 18.4 | 21.3 | 28.1 | 67.3 | 0 |
| `GET /orgs/{org}/alerts` | 1 | 11.3 | 15.0 | 16.8 | 20.1 | 85.4 | 0 |
| `GET /orgs/{org}/audit-events` | 1 | 11.6 | 15.4 | 18.6 | 24.7 | 83.4 | 0 |
| `GET /auth/me` | 1 | 5.7 | 7.7 | 9.5 | 10.1 | 168.1 | 0 |
| `POST /orgs/{org}/incidents` | 1 | 28.5 | 37.1 | 46.2 | 49.4 | 34.1 | 0 |
| `GET /orgs/{org}/incidents` | 10 | 141.4 | 171.4 | 336.4 | 341.6 | 67.4 | 0 |
| `GET /orgs/{org}/incidents?q` | 10 | 105.5 | 132.1 | 142.2 | 144.1 | 92.4 | 0 |
| `GET /orgs/{org}/services` | 10 | 87.7 | 112.0 | 176.3 | 221.2 | 109.2 | 0 |
| `GET /orgs/{org}/alerts` | 10 | 73.3 | 84.6 | 90.2 | 95.5 | 134.6 | 0 |
| `GET /orgs/{org}/audit-events` | 10 | 72.7 | 91.5 | 175.4 | 190.8 | 132.4 | 0 |
| `GET /auth/me` | 10 | 33.2 | 53.8 | 121.2 | 138.1 | 271.6 | 0 |
| `POST /orgs/{org}/incidents` | 10 | 135.1 | 480.8 | 844.1 | 1034.2 | 54.2 | 0 |
| `GET /orgs/{org}/incidents` | 25 | 360.3 | 595.1 | 741.3 | 989.6 | 62.6 | 0 |
| `GET /orgs/{org}/incidents?q` | 25 | 271.9 | 532.1 | 599.4 | 604.1 | 81.5 | 0 |
| `GET /orgs/{org}/services` | 25 | 196.3 | 457.5 | 527.8 | 553.0 | 106.6 | 0 |
| `GET /orgs/{org}/alerts` | 25 | 185.1 | 396.0 | 479.3 | 546.4 | 116.0 | 0 |
| `GET /orgs/{org}/audit-events` | 25 | 182.6 | 425.5 | 509.4 | 541.3 | 117.7 | 0 |
| `GET /auth/me` | 25 | 88.3 | 251.3 | 358.0 | 361.9 | 232.1 | 0 |
| `POST /orgs/{org}/incidents` | 25 | 414.4 | 1363.5 | 2102.9 | 2373.2 | 47.0 | 0 |

A second, independent run (fresh org, same conditions) had 0 errors and the same shape. Its figures were
typically 10–30 % higher at concurrency 10–25: for example, `GET incidents` p95 was 200 ms versus 171 ms at
concurrency 10, and incident creation p95 was 1.51 s versus 1.36 s at concurrency 25. The host is shared, so
treat single figures as ±30 %.

## What the numbers show

- At concurrency 1, every read endpoint answers in under 30 ms at p95; `/auth/me` in under 8 ms.
- Throughput levels off at roughly 60–135 req/s for database-backed reads and about 270 req/s for
  `/auth/me`. Beyond that, extra concurrency only adds queueing: p95 rises from tens of ms at concurrency 1 to
  400–600 ms at concurrency 25. This is the ceiling of a single Python process on a shared 4-vCPU host.
  Production runs several API replicas (see `docs/deployment/DEPLOYMENT.md`); that scaling was **not measured**.
- Incident creation is the slowest path under contention (p95 1.36 s at concurrency 25). Each create writes the
  incident, its service links, a timeline entry and an audit event in one transaction.
- **Rate limiting works under load.** The first run used the default org quota of 1,200 requests/minute; once
  it was exhausted the API answered `429` (verified in the access log), at 60–90 ms, without errors or
  slow-downs elsewhere. The figures above come from a second run with that quota lifted for the benchmark org.

## Not measured here

Telemetry ingestion, log search and trace retrieval against real Loki and Tempo, correlation, and AI latency
were not measured. The observability binaries could not be run in this environment, and no LLM provider
key was available.

## Reproduce

```bash
PERF_OWNER_DSN=postgresql://sentinel:<owner-password>@127.0.0.1:5432/<disposable-db> python scripts/perf_api.py /tmp/perf.json
```

The script targets `PERF_API_URL` (default `http://127.0.0.1:8000/api/v1`). With `PERF_OWNER_DSN` set, it
lifts the benchmark org's quota through `psql`, so point it only at a disposable database.

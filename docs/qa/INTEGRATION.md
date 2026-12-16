# Integration test against a real observability stack (Phase 19)

Date: 2026-12-10. Branch `archive/sentinel-platform`. This run used real Prometheus, Alertmanager, Loki, Tempo and
OpenTelemetry Collector binaries, the real SENTINEL API, Celery worker and beat, PostgreSQL 16, Redis, and the
seven demo services with the load generator (8 requests/s) and chaos controller. Docker was not available, so
every component ran natively in one Linux container (4 vCPU, 16 GB, shared).

Results are reported exactly as recorded by `scripts/run_scenarios.py`. Where a result is partial or a check
could not be completed, it says so.

## 1. Safety controls

The user set nine conditions for running third-party binaries. How each was met:

| # | Requirement | What was done | Status |
|---|---|---|---|
| 1 | Official upstream releases, checksums or signatures | All five binaries were downloaded from the projects' GitHub release pages (table below). Each archive's SHA-256 matched the checksum file published with the release, and matched again before the second start. For the OTel Collector, the cosign signature over its checksum file verified against the certificate shipped with the release, and a tampered file was rejected. Full Sigstore chain and transparency-log verification could not run, because the network policy blocks `tuf-repo-cdn.sigstore.dev`. Prometheus, Alertmanager, Loki and Tempo publish checksums only. | Met (checksums); signature partial for OTel |
| 2 | Unprivileged, isolated | `scripts/integration/sandbox.sh` runs each binary as `nobody` with no capabilities (effective and bounding sets empty), `no_new_privs`, an empty environment (`env -i`), a private mount namespace in which `/home`, `/root`, the agent session directory (added through `SANDBOX_HIDE`) and secret mounts are replaced by empty read-only filesystems. Verified from inside the sandbox: uid 65534, CapEff/CapBnd 0, NoNewPrivs 1, four environment variables, the repository and `.env.example` unreadable. | Met |
| 3 | Localhost only | Every listener in the configs is `127.0.0.1` (Prometheus, Alertmanager, Loki HTTP/gRPC, Tempo HTTP/gRPC/OTLP/memberlist, collector receivers, health and self-metrics). A scan of `/proc/net/tcp` during the run found no SENTINEL listener on a non-loopback address. The first scan found the demo services and the worker metrics server on `0.0.0.0`; that was fixed (D14) and the app tier restarted before the scenarios. | Met |
| 4 | No unrestricted outbound network | `scripts/integration/firewall.sh` adds iptables owner rules: `nobody` may reach only the listed local ports on `127.0.0.1`; everything else, including IPv6, is rejected. Verified blocked: external DNS and HTTPS, the agent proxy, PostgreSQL and Redis. Loki analytics and Tempo usage reporting are disabled. | Met |
| 5 | No secrets or personal files exposed | See 2. The tools receive no environment variables. Alertmanager's config holds only the public development webhook token from `.env.example`. | Met |
| 6 | Configuration reviewed | All configs in `scripts/integration/conf/` were reviewed before starting. The collector exports only to Tempo (`127.0.0.1:4417`) and Loki (`127.0.0.1:3100`). Prometheus has no `remote_write`. Alertmanager sends only to the local SENTINEL API. A search for wildcard binds and non-local endpoints found none. | Met |
| 7 | Temporary data, time-outs, resource limits | Data lives under `/tmp/sentinel-obs/data` (owned by `nobody`, mode 700). Each process has a wall-clock limit (`timeout`), 6 GiB address space, 8,192 open files, 4,096 processes, no core dumps, and runs at lower priority. | Met |
| 8 | Clean-up | See §5. | Met |
| 9 | No safety control bypassed | None was. When the Sigstore root of trust was blocked, verification stopped at the level described in 1. Grafana's download host returned 403, so Grafana was not used. | Met |

One deviation: before the sandbox existed, `prometheus --version`, `promtool check config` and
`amtool check-config` were run once as root, outside the sandbox, to check configuration syntax. These commands
only parse files and start no listener; the binaries' checksums had already been verified.

### Binaries

| Component | Version | Source | SHA-256 (archive) |
|---|---|---|---|
| Prometheus | 2.55.1 | github.com/prometheus/prometheus/releases | `19700bdd42ec31ee162e4079ebda4cd0a44432df4daa637141bdbea4b1cd8927` |
| Alertmanager | 0.27.0 | github.com/prometheus/alertmanager/releases | `23c3f5a3c73de91dbaec419f3c492bef636deb02680808e5d842e6553aa16074` |
| Loki | 3.3.2 | github.com/grafana/loki/releases | `dd2dbf4d91a607a87207ffc20ae92370c1b1e22e66688a90f723a11549e8bd69` |
| Tempo | 2.6.1 | github.com/grafana/tempo/releases | `5f9e6e26e983030f81860893f8387f5ec19c0a193c66e1a2f0da4b3723e800f6` |
| OTel Collector (contrib) | 0.116.0 | github.com/open-telemetry/opentelemetry-collector-releases/releases | `59e53bef012a5503c925aaba4d25e8acdf4d0fb60949551123daa4806700bf56` |
| Grafana | 11.4.0 | dl.grafana.com | Not downloaded (HTTP 403). Not tested. |

## 2. Telemetry paths verified

- Prometheus scraped every target (11, all `up`): the seven demo services, the SENTINEL API, the SENTINEL
  worker, the collector's self-metrics and Prometheus itself.
- Loki received logs from all seven services through the collector (`service_name` label present for each).
- Tempo received traces (for example, api-gateway request traces), which SENTINEL's dependency discovery and
  correlation read.
- Alertmanager delivered to SENTINEL's webhook. Its own startup alerts created incidents, which were later
  resolved.
- SENTINEL's rule engine (every 30 s) read Prometheus directly. Correlation read Prometheus, Loki and Tempo.

## 3. Scenario results

`scripts/run_scenarios.py` ran five chaos scenarios back to back on the demo organisation. For each it injected
the fault and waited for SENTINEL to open an incident on its own. It then recorded the alerts and the correlation
run, requested an AI analysis, and ran a read-only diagnostic. Next it proposed a remediation, waited 10 s to
confirm nothing ran unapproved, tried to approve it as the proposer, and approved it as a second user with the
incident-commander role. Finally it stopped the fault, walked the incident to `resolved`, and generated the
postmortem draft. Between scenarios it waited for alerts to clear and resolved any leftover incident.

The suite ran twice. Run 1 found defects D13 and D15 (see `AUDIT.md`). Run 2 is on the final code and is the
result of record; its raw output is in [`integration-results-2026-12-10.json`](integration-results-2026-12-10.json).

### Run 2 (final code)

| Scenario | Fault | Incident opened after | Alerts → incidents | Correlation | Ranked first | Fault service first? |
|---|---|---|---|---|---|---|
| downstream_api_outage | partner-api down | 101 s, SEV-1 | 9 → 1 | succeeded, 256 ms | partner-api (external, 0.50; next 0.43) | Yes |
| database_slowdown | +900 ms on all four DB clients | 126 s, SEV-1 | 7 → 1 | succeeded, 289 ms | payment-service (deployment, 0.60) | No: see below |
| memory_pressure | user-service memory | 75 s, SEV-3 | 1 → 1 | succeeded, 144 ms | user-service (resource, 0.54) | Yes |
| bad_deployment | payment-service 2.2.9 → 2.3.0 | 80 s, SEV-1 | 2 → 1 | succeeded, 257 ms | payment-service (deployment, 0.78) | Yes |
| elevated_error_rate | order-service errors | 136 s, SEV-1 | 4 → 1 | succeeded, 230 ms | order-service (dependency, 0.43) | Yes |

The same in all five scenarios:

- **Diagnostic** (`check_service_health`, read-only) succeeded and reported the faulty service as degraded or
  down.
- **Remediation** (`clear_fault`, `restart_service` or `rollback_deployment`, sandbox mode) was still
  `pending_approval` after 10 s. The proposer's own approval was refused with HTTP 403 `self_approval`. The second
  user's approval returned 200, and the action finished `succeeded` (fault cleared, service restarted, or rolled
  back 2.3.0 → 2.2.9).
- **AI analysis** returned status `disabled`: no LLM provider was configured, and the platform said so rather
  than inventing an answer. The LLM path was therefore not exercised (`AUDIT.md` K3).
- **Status changes** investigating → identified → monitoring → resolved each returned 200. The **postmortem
  draft** was created (201) with 12–28 timeline items built from recorded events.

**Root cause ranked first: 4 of 5.** `database_slowdown` slows the shared database, which every client sees as
its own latency. `demo-db` is registered but not instrumented, and the engine has no dependency-latency signal,
so it cannot name the database (`AUDIT.md` K7). In run 2, payment-service also had deployments from the previous
batch's `bad_deployment` within the 30-minute window. With a real latency symptom, that put payment-service
first. This is partly an artefact of running scenarios back to back, but the underlying miss (K7) is real.

### Run 1 (before the D15 fix)

| Scenario | Incident opened after | Alerts → incidents | Ranked first | Fault service first? |
|---|---|---|---|---|
| downstream_api_outage | 111 s | 9 → 1 | partner-api (three-way tie at 0.50, settled by dependency depth) | Yes |
| database_slowdown | 121 s | 6 → 1 | inventory-service (latency, 0.70) | No (K7) |
| memory_pressure | 106 s | 1 → 1 | user-service (resource, 0.75) | Yes |
| bad_deployment | 116 s | 8 → 1 | payment-service (deployment, 0.78) | Yes |
| elevated_error_rate | 131 s | 5 → 1 | payment-service (deployment, 0.75) | No: defect D15 |

Remediation, diagnostics, AI status, status changes and postmortems behaved as in run 2.

### Earlier attempts and the defects they found

- A first attempt on older code split the downstream outage's alerts across two incidents (D11) and broke a
  score tie alphabetically (D12). It also left one correlation run stuck in `queued` (D13). All three were fixed
  with regression tests before the runs above.
- In run 1's `elevated_error_rate`, three payment-service deployments (bad deploy, rollback, re-deploy) stacked
  three bonuses on a service with no symptoms (D15). After the fix, run 2 ranked order-service first, with
  payment-service no longer a candidate.
- Screenshots of the run exposed run-together rationale text in the console (D16).

### Behaviour worth knowing

- **Detection latency** was 75–136 s, which is what the rules ask for: most use a 1–2 minute `for` window, and
  the rule engine runs every 30 s.
- **Alerts after resolution.** Prometheus-side rules with `for: 2m` kept firing for up to about two minutes after
  a fault was cleared. By then the incident had been resolved, so they opened a new, short-lived incident. The
  driver resolved these as leftovers (#8, #10, #13, #15, #22, #23). Re-attaching such alerts to a recently
  resolved incident would be an improvement (`AUDIT.md` K8).

## 4. Other checks run against this stack

- Playwright end-to-end suite against the production build served on `127.0.0.1:3000`: **12/12 passed**. That
  includes the layout and accessibility sweep (20 pages × 3 viewports × 2 themes). One test assumed no telemetry
  backends; it was corrected to accept an explicit empty state.
- README screenshots (`docs/screenshots/`) were captured from incident #16 of run 2.

## 5. Clean-up

After testing:

- All processes were stopped, and no process owned by `nobody` remained.
- `firewall.sh down` removed the iptables and ip6tables rules; none with the `sentinel-obs` comment remained.
- `/tmp/sentinel-obs` (binaries, configs, data, logs), the downloaded archives, checksum files, the Sigstore
  and demo virtualenvs, and the stack's data and logs were deleted.
- The `sentinel_int` database was dropped and the Redis databases used by the run were flushed.

## 6. Reproducing

Linux, root (only for `unshare`, `setpriv` and iptables; the tools themselves run as `nobody`):

1. Download the five archives from the release pages above, check each against the release's checksum file, and
   put the binaries in `$OBS_ROOT/bin` (root-owned, 755).
2. Copy `scripts/integration/conf` to `$OBS_ROOT/conf`. Create `$OBS_ROOT/data/{prom,am,loki,tempo/wal,tempo/blocks,home}`
   owned by `nobody` (mode 700), and `$OBS_ROOT/logs`. Copy `sandbox.sh` to `$OBS_ROOT`.
3. `scripts/integration/firewall.sh up`, then `scripts/integration/start-obs.sh`.
4. Start PostgreSQL, Redis, the API, a worker, beat and the demo services on `127.0.0.1` (`HOST=127.0.0.1`,
   `SENTINEL_WORKER_METRICS_ADDR=127.0.0.1`), pointing at Prometheus `:9090`, Loki `:3100`, Tempo `:3200` and
   the collector `:4318`. Run `seed-demo`.
5. `python scripts/run_scenarios.py results.json` with `CHAOS_TOKEN`, `DEMO_EMAIL`, `DEMO_PASSWORD`,
   `APPROVER_EMAIL` and `APPROVER_PASSWORD` set.
6. Stop everything, then run `scripts/integration/firewall.sh down` and delete `$OBS_ROOT`.

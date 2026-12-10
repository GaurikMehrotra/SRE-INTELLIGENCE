"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Pencil, Plus, Rocket, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { toast } from "sonner";
import { TimeSeriesChart } from "@/components/charts/timeseries";
import { ServiceFormDialog } from "@/components/services/service-form";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader, Stat } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Query, Spinner } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { api, unwrap, type S } from "@/lib/api/client";
import { loose, useServices } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, fmtMs, fmtValue, timeAgo } from "@/lib/utils";

type HistoryPoint = { t: string; status: string; request_rate: number | null; error_rate: number | null; p95_ms: number | null; cpu: number | null; memory_bytes: number | null };
type HealthDep = { target: string; error_rate: number | null; p95_seconds: number | null };

function HealthTab({ service }: { service: S<"ServiceOut"> }) {
  const { orgId } = useOrg();
  const [hours, setHours] = useState(6);
  const health = useQuery({
    queryKey: ["service-health", orgId, service.id],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/services/{service_id}/health", { params: { path: { org_id: orgId, service_id: service.id } } })),
    refetchInterval: 30_000,
  });
  const history = useQuery({
    queryKey: ["service-history", orgId, service.id, hours],
    queryFn: async () =>
      loose<HistoryPoint[]>(
        await unwrap(
          api.GET("/api/v1/orgs/{org_id}/services/{service_id}/health/history", {
            params: { path: { org_id: orgId, service_id: service.id }, query: { hours } },
          }),
        ),
      ),
  });
  const series = (key: keyof HistoryPoint, scale = 1) => [
    {
      name: service.name,
      points: (history.data ?? []).map((p) => ({ t: Date.parse(p.t) / 1000, v: p[key] == null ? null : Number(p[key]) * scale })),
    },
  ];
  return (
    <div className="space-y-5">
      <Query q={health}>
        {(h) => {
          const s = h.signals;
          return (
            <>
              {!h.telemetry_available && (
                <p role="status" className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-warning">
                  The metrics backend could not be queried; health is unknown. Check the Prometheus integration.
                </p>
              )}
              <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
                <Stat label="Status" value={<StatusBadge status={h.status} />} hint={`evaluated ${timeAgo(h.evaluated_at)}`} />
                <Stat label="Request rate" value={fmtValue(s.request_rate, "rps")} />
                <Stat label="Error rate" value={fmtValue(s.error_rate, "ratio")} tone={(s.error_rate ?? 0) > 0.05 ? "danger" : undefined} />
                <Stat label="Latency p95" value={fmtValue(s.latency_p95, "seconds")} hint={`p50 ${fmtValue(s.latency_p50, "seconds")} · p99 ${fmtValue(s.latency_p99, "seconds")}`} />
                <Stat label="CPU" value={fmtValue(s.cpu_usage, "cores")} />
                <Stat label="Memory" value={fmtValue(s.memory_usage, "bytes")} hint={s.memory_utilization != null ? `${fmtValue(s.memory_utilization, "ratio")} of limit` : undefined} />
              </div>
              {h.reasons.length > 0 && (
                <Card>
                  <CardHeader title="Why this status" />
                  <CardBody>
                    <ul className="list-disc space-y-1 pl-5 text-sm">
                      {h.reasons.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  </CardBody>
                </Card>
              )}
              {loose<HealthDep[]>(h.dependencies).length > 0 && (
                <Card>
                  <CardHeader title="Outgoing call health" description="Measured from client-side metrics" />
                  <Table label="Outgoing dependency health">
                    <THead>
                      <tr>
                        <Th>Target</Th>
                        <Th>Error rate</Th>
                        <Th>p95</Th>
                      </tr>
                    </THead>
                    <tbody>
                      {loose<HealthDep[]>(h.dependencies).map((d) => (
                        <Tr key={d.target}>
                          <Td className="font-mono">{d.target}</Td>
                          <Td>{fmtValue(d.error_rate, "ratio")}</Td>
                          <Td>{fmtValue(d.p95_seconds, "seconds")}</Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Table>
                </Card>
              )}
            </>
          );
        }}
      </Query>
      <Card>
        <CardHeader
          title="Health history"
          description="Snapshots recorded by the health worker"
          actions={
            <Select aria-label="History window" value={hours} onChange={(e) => setHours(Number(e.target.value))} className="w-36">
              {[1, 6, 24, 72].map((h) => (
                <option key={h} value={h}>
                  Last {h} h
                </option>
              ))}
            </Select>
          }
        />
        <CardBody>
          <Query q={history} empty={<EmptyState title="No snapshots in this window" description="The maintenance worker records a snapshot every minute once telemetry is available." />}>
            {() => (
              <div className="grid gap-6 lg:grid-cols-2">
                <div>
                  <h3 className="mb-1 text-sm font-medium">Error rate</h3>
                  <TimeSeriesChart series={series("error_rate")} unit="ratio" label="Error rate history" height={200} />
                </div>
                <div>
                  <h3 className="mb-1 text-sm font-medium">Latency p95</h3>
                  <TimeSeriesChart series={series("p95_ms", 0.001)} unit="seconds" label="Latency p95 history" height={200} />
                </div>
                <div>
                  <h3 className="mb-1 text-sm font-medium">Request rate</h3>
                  <TimeSeriesChart series={series("request_rate")} unit="rps" label="Request rate history" height={200} />
                </div>
                <div>
                  <h3 className="mb-1 text-sm font-medium">CPU</h3>
                  <TimeSeriesChart series={series("cpu")} unit="cores" label="CPU history" height={200} />
                </div>
              </div>
            )}
          </Query>
        </CardBody>
      </Card>
    </div>
  );
}

function DependenciesTab({ service }: { service: S<"ServiceOut"> }) {
  const { orgId, base } = useOrg();
  const deps = useQuery({
    queryKey: ["service-deps", orgId, service.id],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/services/{service_id}/dependencies", { params: { path: { org_id: orgId, service_id: service.id } } })),
  });
  const blast = useQuery({
    queryKey: ["blast", orgId, service.id],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/services/{service_id}/blast-radius", { params: { path: { org_id: orgId, service_id: service.id } } })),
  });
  return (
    <div className="grid gap-5 xl:grid-cols-2">
      <Card className="xl:col-span-2">
        <CardHeader title="Direct dependencies" description="Edges touching this service, from discovery and manual registration" />
        <Query q={deps} empty={<EmptyState title="No dependencies recorded" description="Run discovery on the dependency graph page." />}>
          {(rows) => (
            <Table label="Dependencies">
              <THead>
                <tr>
                  <Th>Direction</Th>
                  <Th>Service</Th>
                  <Th>Protocol</Th>
                  <Th>Health</Th>
                  <Th>Error rate</Th>
                  <Th>p95</Th>
                  <Th>Calls</Th>
                  <Th>Source</Th>
                  <Th>Last seen</Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((d) => {
                  const outgoing = d.source_service_id === service.id;
                  const otherId = outgoing ? d.target_service_id : d.source_service_id;
                  return (
                    <Tr key={d.id} className={d.is_active ? "" : "opacity-60"}>
                      <Td>{outgoing ? "calls →" : "← called by"}</Td>
                      <Td>
                        <Link className="text-primary hover:underline" href={`${base}/services/${otherId}`}>
                          {outgoing ? d.target : d.source}
                        </Link>
                        {!d.is_active && <Badge className="ml-1">inactive</Badge>}
                      </Td>
                      <Td>{d.protocol}</Td>
                      <Td>
                        <StatusBadge status={d.health} />
                      </Td>
                      <Td>{fmtValue(d.error_rate, "ratio")}</Td>
                      <Td>{fmtMs(d.p95_ms)}</Td>
                      <Td>{d.call_count}</Td>
                      <Td>{d.discovered_from}</Td>
                      <Td className="whitespace-nowrap">{timeAgo(d.last_seen_at)}</Td>
                    </Tr>
                  );
                })}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
      <Query q={blast}>
        {(b) => (
          <>
            <Card>
              <CardHeader title="Upstream impact" description={`Services that call ${b.name}, directly or transitively. Impact score ${b.impact_score.toFixed(2)}.`} />
              <ImpactList items={b.upstream_impact} empty="Nothing depends on this service." />
            </Card>
            <Card>
              <CardHeader title="Downstream suspects" description="Services this one depends on; candidates when it degrades." />
              <ImpactList items={b.downstream_suspects} empty="This service has no recorded dependencies." />
              {b.note && <p className="px-4 pb-3 text-xs text-fg-muted">{b.note}</p>}
            </Card>
          </>
        )}
      </Query>
    </div>
  );
}

function ImpactList({ items, empty }: { items: S<"ImpactedService">[]; empty: string }) {
  const { base } = useOrg();
  if (!items.length) return <p className="px-4 py-6 text-sm text-fg-muted">{empty}</p>;
  return (
    <ul className="divide-y divide-border text-sm">
      {items.map((i) => (
        <li key={i.service_id} className="flex flex-wrap items-center gap-2 px-4 py-2">
          <Link href={`${base}/services/${i.service_id}`} className="font-medium text-primary hover:underline">
            {i.name}
          </Link>
          <StatusBadge status={i.status} />
          <span className="text-xs text-fg-muted">
            tier {i.tier} · depth {i.depth}
          </span>
          <span className="w-full truncate font-mono text-xs text-fg-muted">{i.path.join(" → ")}</span>
        </li>
      ))}
    </ul>
  );
}

function DeploymentsTab({ service }: { service: S<"ServiceOut"> }) {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ version: "", previous_version: service.current_version ?? "", change_summary: "", commit_sha: "", status: "succeeded" as const });
  const q = useQuery({
    queryKey: ["deployments", orgId, service.id],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/deployments", { params: { path: { org_id: orgId }, query: { service_id: service.id, limit: 50 } } })),
  });
  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/deployments", {
          params: { path: { org_id: orgId } },
          body: {
            service: service.name,
            version: f.version,
            previous_version: f.previous_version || null,
            change_summary: f.change_summary,
            commit_sha: f.commit_sha || null,
            status: f.status,
            environment: service.environment,
          },
        }),
      ),
    onSuccess: () => {
      toast.success("Deployment recorded");
      setOpen(false);
      qc.invalidateQueries({ queryKey: ["deployments", orgId] });
      qc.invalidateQueries({ queryKey: ["service", orgId, service.id] });
    },
  });
  return (
    <Card>
      <CardHeader
        title="Deployments"
        description="Change events correlate with incidents during investigation."
        actions={
          can(P.DEPLOYMENTS_WRITE) && (
            <Button size="sm" onClick={() => setOpen(true)}>
              <Rocket className="h-3.5 w-3.5" /> Record deployment
            </Button>
          )
        }
      />
      <Query q={q} empty={<EmptyState title="No deployments recorded" />}>
        {(rows) => (
          <Table label="Deployments">
            <THead>
              <tr>
                <Th>Version</Th>
                <Th>Status</Th>
                <Th>By</Th>
                <Th>Commit</Th>
                <Th>Summary</Th>
                <Th>Source</Th>
                <Th>Started</Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((d) => (
                <Tr key={d.id}>
                  <Td className="whitespace-nowrap font-mono text-xs">
                    {d.previous_version ? `${d.previous_version} → ` : ""}
                    {d.version}
                  </Td>
                  <Td>
                    <StatusBadge status={d.status} />
                  </Td>
                  <Td>{d.deployed_by || "—"}</Td>
                  <Td className="font-mono text-xs">{d.commit_sha?.slice(0, 10) ?? "—"}</Td>
                  <Td className="max-w-md">{d.change_summary || "—"}</Td>
                  <Td>{d.source}</Td>
                  <Td className="whitespace-nowrap">{fmtDate(d.started_at)}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Query>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title={`Record deployment of ${service.name}`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="deploy-form" loading={create.isPending}>
              Record
            </Button>
          </>
        }
      >
        <form
          id="deploy-form"
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <Field label="Version">{(p) => <Input {...p} required value={f.version} onChange={(e) => setF({ ...f, version: e.target.value })} />}</Field>
          <Field label="Previous version">{(p) => <Input {...p} value={f.previous_version} onChange={(e) => setF({ ...f, previous_version: e.target.value })} />}</Field>
          <Field label="Status">
            {(p) => (
              <Select {...p} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as typeof f.status })}>
                {["started", "succeeded", "failed", "rolled_back"].map((s) => (
                  <option key={s} value={s}>
                    {s.replace("_", " ")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Commit SHA">{(p) => <Input {...p} value={f.commit_sha} onChange={(e) => setF({ ...f, commit_sha: e.target.value })} />}</Field>
          <Field label="Change summary" className="sm:col-span-2">
            {(p) => <Textarea {...p} rows={3} value={f.change_summary} onChange={(e) => setF({ ...f, change_summary: e.target.value })} />}
          </Field>
        </form>
      </Dialog>
    </Card>
  );
}

function AddDependency({ service }: { service: S<"ServiceOut"> }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const services = useServices();
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState("");
  const [protocol, setProtocol] = useState<"http" | "grpc" | "sql" | "queue" | "other">("http");
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/dependencies", {
          params: { path: { org_id: orgId } },
          body: { source_service_id: service.id, target_service_id: target, protocol },
        }),
      ),
    onSuccess: () => {
      toast.success("Dependency added");
      setOpen(false);
      qc.invalidateQueries({ queryKey: ["service-deps", orgId, service.id] });
      qc.invalidateQueries({ queryKey: ["blast", orgId, service.id] });
      qc.invalidateQueries({ queryKey: ["topology", orgId] });
    },
  });
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <Plus className="h-4 w-4" /> Add dependency
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title={`${service.name} depends on…`}
        footer={
          <Button disabled={!target} loading={m.isPending} onClick={() => m.mutate()}>
            Add
          </Button>
        }
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Target service">
            {(p) => (
              <Select {...p} value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">Select…</option>
                {services.data
                  ?.filter((s) => s.id !== service.id)
                  .map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
              </Select>
            )}
          </Field>
          <Field label="Protocol">
            {(p) => (
              <Select {...p} value={protocol} onChange={(e) => setProtocol(e.target.value as typeof protocol)}>
                {["http", "grpc", "sql", "queue", "other"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      </Dialog>
    </>
  );
}

export default function ServiceDetailPage({ params }: { params: Promise<{ serviceId: string }> }) {
  const { serviceId } = use(params);
  const { orgId, base, can } = useOrg();
  const router = useRouter();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const q = useQuery({
    queryKey: ["service", orgId, serviceId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/services/{service_id}", { params: { path: { org_id: orgId, service_id: serviceId } } })),
  });
  const del = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/orgs/{org_id}/services/{service_id}", { params: { path: { org_id: orgId, service_id: serviceId } } })),
    onSuccess: () => {
      toast.success("Service deleted");
      qc.invalidateQueries({ queryKey: ["services", orgId] });
      router.replace(`${base}/services`);
    },
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const s = q.data;
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link href={`${base}/services`} className="hover:underline">
            Services
          </Link>
        }
        title={
          <span className="flex flex-wrap items-center gap-2">
            {s.display_name || s.name} <StatusBadge status={s.status} />
          </span>
        }
        description={s.description || undefined}
        actions={
          can(P.SERVICES_WRITE) && (
            <>
              <AddDependency service={s} />
              <Button variant="secondary" onClick={() => setEditing(true)}>
                <Pencil className="h-4 w-4" /> Edit
              </Button>
              <ConfirmButton
                title={`Delete ${s.name}?`}
                description="The service, its dependency edges and alert rules scoped to it are removed. Historical incidents keep their references."
                confirmLabel="Delete service"
                danger
                requireText={s.name}
                loading={del.isPending}
                onConfirm={() => del.mutateAsync()}
                trigger={(open) => (
                  <Button variant="danger" onClick={open}>
                    <Trash2 className="h-4 w-4" /> Delete
                  </Button>
                )}
              />
            </>
          )
        }
      />
      <Card className="mb-5">
        <CardBody>
          <Kv
            items={[
              ["Name", <span key="n" className="font-mono">{s.name}</span>],
              ["Kind / tier", `${s.kind.replace("_", " ")} · tier ${s.tier}`],
              ["Environment", s.environment],
              ["Team", s.team_name ?? "—"],
              ["Current version", s.current_version ?? "—"],
              ["Open incidents / firing alerts", `${s.open_incidents ?? 0} / ${s.firing_alerts ?? 0}`],
              ["Tags", s.tags.length ? s.tags.map((t) => <Badge key={t} className="mr-1">{t}</Badge>) : "—"],
              [
                "Links",
                <span key="l" className="flex flex-wrap gap-3">
                  {[
                    ["Repository", s.repository_url],
                    ["Dashboard", s.dashboard_url],
                    ["Health check", s.health_url],
                  ]
                    .filter(([, u]) => u)
                    .map(([l, u]) => (
                      <a key={l} href={u!} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-primary hover:underline">
                        {l} <ExternalLink className="h-3 w-3" aria-hidden />
                      </a>
                    ))}
                  {!s.repository_url && !s.dashboard_url && !s.health_url && "—"}
                </span>,
              ],
              ["Last seen in telemetry", fmtDate(s.last_seen_at)],
            ]}
          />
          <div className="mt-3 flex flex-wrap gap-3 text-sm">
            <Link className="text-primary hover:underline" href={`${base}/incidents?service=${s.id}`}>
              Incidents for this service
            </Link>
            <Link className="text-primary hover:underline" href={`${base}/alerts?service=${s.id}`}>
              Alerts
            </Link>
            <Link className="text-primary hover:underline" href={`${base}/metrics?service=${s.name}`}>
              Metrics
            </Link>
            <Link className="text-primary hover:underline" href={`${base}/logs?service=${s.name}`}>
              Logs
            </Link>
            <Link className="text-primary hover:underline" href={`${base}/traces?service=${s.name}`}>
              Traces
            </Link>
          </div>
        </CardBody>
      </Card>
      <Tabs
        tabs={[
          { value: "health", label: "Health", content: <HealthTab service={s} /> },
          { value: "deps", label: "Dependencies & blast radius", content: <DependenciesTab service={s} /> },
          { value: "deploys", label: "Deployments", content: <DeploymentsTab service={s} /> },
        ]}
      />
      {editing && <ServiceFormDialog open={editing} onOpenChange={setEditing} service={s} />}
    </>
  );
}

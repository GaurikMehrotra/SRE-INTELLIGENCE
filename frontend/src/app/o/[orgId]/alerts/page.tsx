"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellOff, Check, CheckCheck, Plus } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { toast } from "sonner";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap, type S } from "@/lib/api/client";
import { useServices, useUrlState } from "@/lib/hooks";
import { P, SEVERITIES, type Severity } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, fmtNumber, timeAgo } from "@/lib/utils";

const LIMIT = 50;
type Alert = S<"AlertOut">;

function useAlertMutations() {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const done = (msg: string) => () => {
    toast.success(msg);
    qc.invalidateQueries({ queryKey: ["alerts", orgId] });
    qc.invalidateQueries({ queryKey: ["overview", orgId] });
  };
  const p = (id: string) => ({ params: { path: { org_id: orgId, alert_id: id } } });
  return {
    ack: useMutation({ mutationFn: (id: string) => unwrap(api.POST("/api/v1/orgs/{org_id}/alerts/{alert_id}/acknowledge", p(id))), onSuccess: done("Alert acknowledged") }),
    resolve: useMutation({
      mutationFn: (v: { id: string; reason: string }) => unwrap(api.POST("/api/v1/orgs/{org_id}/alerts/{alert_id}/resolve", { ...p(v.id), body: { reason: v.reason } })),
      onSuccess: done("Alert resolved"),
    }),
    suppress: useMutation({
      mutationFn: (v: { id: string; minutes: number; reason: string }) =>
        unwrap(api.POST("/api/v1/orgs/{org_id}/alerts/{alert_id}/suppress", { ...p(v.id), body: { minutes: v.minutes, reason: v.reason } })),
      onSuccess: done("Alert suppressed"),
    }),
  };
}

function AlertDialog({ alert, onClose }: { alert: Alert; onClose: () => void }) {
  const { base, can } = useOrg();
  const m = useAlertMutations();
  const [mode, setMode] = useState<"resolve" | "suppress" | null>(null);
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState(60);
  const active = alert.status === "firing" || alert.status === "pending";
  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      wide
      title={alert.title}
      description={alert.description || undefined}
      footer={
        can(P.ALERTS_MANAGE) &&
        active && (
          <>
            {!alert.acknowledged_at && (
              <Button variant="secondary" loading={m.ack.isPending} onClick={() => m.ack.mutateAsync(alert.id).then(onClose)}>
                <Check className="h-4 w-4" /> Acknowledge
              </Button>
            )}
            <Button variant="secondary" onClick={() => setMode("suppress")}>
              <BellOff className="h-4 w-4" /> Suppress
            </Button>
            <Button onClick={() => setMode("resolve")}>
              <CheckCheck className="h-4 w-4" /> Resolve
            </Button>
          </>
        )
      }
    >
      <div className="space-y-4">
        <Kv
          items={[
            ["Status", <StatusBadge key="s" status={alert.status} />],
            [
              "Severity",
              <span key="v" className="flex flex-wrap items-center gap-2">
                <SeverityBadge severity={alert.severity} />
                {alert.base_severity !== alert.severity && <span className="text-xs text-fg-muted">base {alert.base_severity}</span>}
              </span>,
            ],
            ["Severity reasoning", alert.severity_reasons.length ? alert.severity_reasons.join(" · ") : "—"],
            ["Service", alert.service_name ?? "—"],
            ["Signal / value", alert.signal ? `${alert.signal} = ${fmtNumber(alert.value, 4)} (threshold ${fmtNumber(alert.threshold, 4)})` : "—"],
            ["Source", alert.source],
            ["Occurrences", `${alert.occurrence_count} · first ${fmtDate(alert.starts_at)} · last ${timeAgo(alert.last_seen_at)}`],
            ["Acknowledged", alert.acknowledged_at ? fmtDate(alert.acknowledged_at) : "—"],
            ["Suppressed until", alert.suppressed_until ? fmtDate(alert.suppressed_until) : "—"],
            [
              "Incident",
              alert.incident_id ? (
                <Link key="i" className="text-primary hover:underline" href={`${base}/incidents/${alert.incident_id}`}>
                  #{alert.incident_number}
                </Link>
              ) : (
                "—"
              ),
            ],
            ["Fingerprint", <code key="f" className="text-xs">{alert.fingerprint}</code>],
          ]}
        />
        {Object.keys(alert.labels ?? {}).length > 0 && (
          <div className="flex flex-wrap gap-1">
            {Object.entries(alert.labels).map(([k, v]) => (
              <Badge key={k} className="font-mono">
                {k}={String(v)}
              </Badge>
            ))}
          </div>
        )}
        {mode && (
          <div className="space-y-3 rounded-md border border-border p-3">
            {mode === "suppress" && (
              <Field label="Suppress for (minutes)" hint="5 minutes to 7 days">
                {(p) => <Input {...p} type="number" min={5} max={10080} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />}
              </Field>
            )}
            <Field label={mode === "suppress" ? "Reason (required)" : "Reason"}>{(p) => <Textarea {...p} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
            <Button
              loading={m.resolve.isPending || m.suppress.isPending}
              disabled={mode === "suppress" && reason.trim().length < 3}
              onClick={() =>
                (mode === "resolve" ? m.resolve.mutateAsync({ id: alert.id, reason }) : m.suppress.mutateAsync({ id: alert.id, minutes, reason })).then(onClose)
              }
            >
              Confirm {mode}
            </Button>
          </div>
        )}
      </div>
    </Dialog>
  );
}

function ManualAlert({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const services = useServices();
  const [f, setF] = useState({ title: "", description: "", severity: "SEV-3" as Severity, service_id: "", simulated: false, auto_create_incident: true });
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/alerts", { params: { path: { org_id: orgId } }, body: { ...f, service_id: f.service_id || null } })),
    onSuccess: (a) => {
      toast.success(a.incident_id ? `Alert raised and attached to incident #${a.incident_number}` : "Alert raised");
      onOpenChange(false);
      qc.invalidateQueries({ queryKey: ["alerts", orgId] });
      qc.invalidateQueries({ queryKey: ["incidents", orgId] });
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Raise manual alert"
      description="For signals SENTINEL can't see, such as a customer report. Severity is still scored deterministically."
      footer={
        <Button type="submit" form="manual-alert" loading={m.isPending}>
          Raise alert
        </Button>
      }
    >
      <form
        id="manual-alert"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Title" className="sm:col-span-2">
          {(p) => <Input {...p} required minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}
        </Field>
        <Field label="Severity">
          {(p) => (
            <Select {...p} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value as Severity })}>
              {SEVERITIES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Service">
          {(p) => (
            <Select {...p} value={f.service_id} onChange={(e) => setF({ ...f, service_id: e.target.value })}>
              <option value="">None</option>
              {services.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}
        </Field>
        <Checkbox label="Open or attach to an incident" checked={f.auto_create_incident} onChange={(e) => setF({ ...f, auto_create_incident: e.target.checked })} />
        <Checkbox label="Simulated (drill / test)" checked={f.simulated} onChange={(e) => setF({ ...f, simulated: e.target.checked })} />
      </form>
    </Dialog>
  );
}

function Alerts() {
  const { orgId, base, can } = useOrg();
  const url = useUrlState();
  const services = useServices();
  const m = useAlertMutations();
  const [selected, setSelected] = useState<Alert | null>(null);
  const [creating, setCreating] = useState(false);
  const f = {
    q: url.get("q"),
    status: url.get("status"),
    severity: url.get("severity"),
    source: url.get("source"),
    service: url.get("service"),
    incident: url.get("incident"),
    offset: Number(url.get("offset") || 0),
  };
  const q = useQuery({
    queryKey: ["alerts", orgId, f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/alerts", {
          params: {
            path: { org_id: orgId },
            query: {
              q: f.q || null,
              status: f.status ? [f.status] : null,
              severity: f.severity ? [f.severity] : null,
              source: f.source ? [f.source] : null,
              service_id: f.service || null,
              incident_id: f.incident || null,
              limit: LIMIT,
              offset: f.offset,
            },
          },
        }),
      ),
    refetchInterval: 15_000,
    placeholderData: (prev) => prev,
  });
  const reset = { offset: null };
  return (
    <>
      <PageHeader
        title="Alerts"
        description="Deduplicated alerts from rules, Alertmanager, webhooks and responders."
        actions={
          can(P.ALERTS_MANAGE) && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> Raise alert
            </Button>
          )
        }
      />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <Input aria-label="Search alerts" placeholder="Search…" defaultValue={f.q} className="max-w-xs" onChange={(e) => url.set({ q: e.target.value, ...reset })} />
          <Select aria-label="Status" value={f.status} onChange={(e) => url.set({ status: e.target.value, ...reset })} className="w-36">
            <option value="">All statuses</option>
            {["firing", "pending", "resolved", "suppressed"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Severity" value={f.severity} onChange={(e) => url.set({ severity: e.target.value, ...reset })} className="w-32">
            <option value="">All severities</option>
            {SEVERITIES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Source" value={f.source} onChange={(e) => url.set({ source: e.target.value, ...reset })} className="w-40">
            <option value="">All sources</option>
            {["sentinel_rules", "alertmanager", "webhook", "manual", "simulated"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Service" value={f.service} onChange={(e) => url.set({ service: e.target.value, ...reset })} className="w-44">
            <option value="">All services</option>
            {services.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          {f.incident && (
            <Button size="sm" variant="secondary" onClick={() => url.set({ incident: null, ...reset })}>
              Incident filter ✕
            </Button>
          )}
        </div>
        <Query q={q} loading={<TableSkeleton />} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No alerts match" />}>
          {(page) => (
            <>
              <Table label="Alerts">
                <THead>
                  <tr>
                    <Th>Severity</Th>
                    <Th>Alert</Th>
                    <Th>Status</Th>
                    <Th>Service</Th>
                    <Th>Source</Th>
                    <Th>Count</Th>
                    <Th>Incident</Th>
                    <Th>Last seen</Th>
                    <Th>
                      <span className="sr-only">Actions</span>
                    </Th>
                  </tr>
                </THead>
                <tbody>
                  {page.items.map((a) => (
                    <Tr key={a.id}>
                      <Td>
                        <SeverityBadge severity={a.severity} />
                      </Td>
                      <Td className="min-w-64">
                        <button className="text-left font-medium text-primary hover:underline" onClick={() => setSelected(a)}>
                          {a.title}
                        </button>
                        {a.acknowledged_at && a.status === "firing" && <Badge className="ml-2">acknowledged</Badge>}
                      </Td>
                      <Td>
                        <StatusBadge status={a.status} />
                      </Td>
                      <Td>{a.service_name ?? "—"}</Td>
                      <Td>{a.source}</Td>
                      <Td>{a.occurrence_count}</Td>
                      <Td>
                        {a.incident_id ? (
                          <Link className="text-primary hover:underline" href={`${base}/incidents/${a.incident_id}`}>
                            #{a.incident_number}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </Td>
                      <Td className="whitespace-nowrap text-fg-muted">{timeAgo(a.last_seen_at)}</Td>
                      <Td className="text-right">
                        {can(P.ALERTS_MANAGE) && a.status === "firing" && !a.acknowledged_at && (
                          <Button size="sm" variant="secondary" loading={m.ack.isPending && m.ack.variables === a.id} onClick={() => m.ack.mutate(a.id)}>
                            Ack
                          </Button>
                        )}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination total={page.total} limit={page.limit} offset={page.offset} onChange={(o) => url.set({ offset: o || null })} />
            </>
          )}
        </Query>
      </Card>
      {selected && <AlertDialog alert={selected} onClose={() => setSelected(null)} />}
      {creating && <ManualAlert open={creating} onOpenChange={setCreating} />}
    </>
  );
}

export default function AlertsPage() {
  return (
    <Suspense>
      <Alerts />
    </Suspense>
  );
}

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { Switch } from "@/components/ui/switch";
import { EmptyState, Query } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { api, errorMessage, unwrap, type S } from "@/lib/api/client";
import { downloadFile } from "@/lib/download";
import { useUrlState } from "@/lib/hooks";
import { P, SEVERITIES, type Severity } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtBytes, fmtDate } from "@/lib/utils";

const ZONES: string[] = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : ["UTC"];

function General() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["org", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: orgId } } })) });
  const [name, setName] = useState("");
  const [tz, setTz] = useState("UTC");
  useEffect(() => {
    if (q.data) {
      setName(q.data.name);
      setTz(String((q.data.settings as Record<string, unknown>)?.timezone ?? "UTC"));
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/v1/orgs/{org_id}", { params: { path: { org_id: orgId } }, body: { name, timezone: tz } })),
    onSuccess: (o) => {
      toast.success("Organisation updated");
      qc.setQueryData(["org", orgId], o);
      qc.invalidateQueries({ queryKey: ["me"] });
    },
  });
  const editable = can(P.ORG_UPDATE);
  return (
    <Query q={q}>
      {(o) => (
        <Card>
          <CardBody className="space-y-5">
            <Kv
              items={[
                ["Slug", <code key="s">{o.slug}</code>],
                ["Plan", o.plan],
                ["Status", <StatusBadge key="st" status={o.status} />],
                ["Telemetry tenant", <code key="t">{o.telemetry_tenant}</code>],
                ["Created", fmtDate(o.created_at)],
              ]}
            />
            <form
              className="grid gap-4 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                save.mutate();
              }}
            >
              <Field label="Name">{(p) => <Input {...p} required minLength={2} disabled={!editable} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
              <Field label="Default timezone">
                {(p) => (
                  <Select {...p} disabled={!editable} value={tz} onChange={(e) => setTz(e.target.value)}>
                    {(ZONES.includes(tz) ? ZONES : [tz, ...ZONES]).map((z) => (
                      <option key={z}>{z}</option>
                    ))}
                  </Select>
                )}
              </Field>
              {editable && (
                <div>
                  <Button type="submit" loading={save.isPending}>
                    Save
                  </Button>
                </div>
              )}
            </form>
          </CardBody>
        </Card>
      )}
    </Query>
  );
}

function Policies() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["policies", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/policies", { params: { path: { org_id: orgId } } })) });
  const [p, setP] = useState<S<"PoliciesOut"> | null>(null);
  useEffect(() => {
    if (q.data) setP(q.data);
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => unwrap(api.PUT("/api/v1/orgs/{org_id}/policies", { params: { path: { org_id: orgId } }, body: p! })),
    onSuccess: (d) => {
      toast.success("Policies saved");
      qc.setQueryData(["policies", orgId], d);
    },
  });
  const ed = can(P.ORG_UPDATE);
  if (!p) return <Query q={q}>{() => null}</Query>;
  const ip = p.incident_policy;
  const ap = p.alert_policy;
  const setIp = (patch: Partial<typeof ip>) => setP({ ...p, incident_policy: { ...ip, ...patch } });
  const setAp = (patch: Partial<typeof ap>) => setP({ ...p, alert_policy: { ...ap, ...patch } });
  return (
    <Card>
      <CardBody>
        <form
          className="space-y-6"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <fieldset className="grid gap-4 sm:grid-cols-3" disabled={!ed}>
            <legend className="mb-2 text-sm font-semibold">Incidents</legend>
            <Field label="Auto-create incidents at or above">
              {(fp) => (
                <Select {...fp} value={ip.auto_create_min_severity ?? "SEV-2"} onChange={(e) => setIp({ auto_create_min_severity: e.target.value as Severity })}>
                  {SEVERITIES.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Alert grouping window (min)" hint="1–240">
              {(fp) => <Input {...fp} type="number" min={1} max={240} value={ip.grouping_window_minutes ?? 15} onChange={(e) => setIp({ grouping_window_minutes: Number(e.target.value) })} />}
            </Field>
            <Field label="Acknowledgement timeout (min)" hint="Escalates when exceeded. 1–1440">
              {(fp) => <Input {...fp} type="number" min={1} max={1440} value={ip.ack_timeout_minutes ?? 15} onChange={(e) => setIp({ ack_timeout_minutes: Number(e.target.value) })} />}
            </Field>
            <fieldset className="sm:col-span-3">
              <legend className="mb-1 text-sm font-medium">Postmortem required for</legend>
              <div className="flex flex-wrap gap-4">
                {SEVERITIES.map((s) => (
                  <Checkbox
                    key={s}
                    label={s}
                    checked={(ip.require_postmortem_severities ?? []).includes(s)}
                    onChange={(e) =>
                      setIp({
                        require_postmortem_severities: e.target.checked ? [...(ip.require_postmortem_severities ?? []), s] : (ip.require_postmortem_severities ?? []).filter((x) => x !== s),
                      })
                    }
                  />
                ))}
              </div>
            </fieldset>
            <Checkbox className="sm:col-span-3" label="Run correlation automatically when an incident opens" checked={!!ip.auto_correlate} onChange={(e) => setIp({ auto_correlate: e.target.checked })} />
            <Checkbox
              className="sm:col-span-3"
              label="Allow proposers to approve their own remediation actions (not recommended — disables four-eyes review)"
              checked={!!ip.allow_self_approval}
              onChange={(e) => setIp({ allow_self_approval: e.target.checked })}
            />
          </fieldset>
          <fieldset className="grid gap-4 sm:grid-cols-3" disabled={!ed}>
            <legend className="mb-2 text-sm font-semibold">Alert rules</legend>
            <Field label="Resolve after N healthy evaluations" hint="1–20">
              {(fp) => <Input {...fp} type="number" min={1} max={20} value={ap.resolve_after_evaluations ?? 2} onChange={(e) => setAp({ resolve_after_evaluations: Number(e.target.value) })} />}
            </Field>
            <Field label="No-data after N empty evaluations" hint="1–50">
              {(fp) => <Input {...fp} type="number" min={1} max={50} value={ap.no_data_evaluations ?? 3} onChange={(e) => setAp({ no_data_evaluations: Number(e.target.value) })} />}
            </Field>
          </fieldset>
          {ed && (
            <Button type="submit" loading={save.isPending}>
              Save policies
            </Button>
          )}
        </form>
      </CardBody>
    </Card>
  );
}

/** Generic editor for a flat object of integer/number settings with per-field bounds. */
function NumberSettings<T extends Record<string, unknown>>({
  data,
  fields,
  onSave,
  saving,
  editable,
  footer,
}: {
  data: T;
  fields: { key: keyof T & string; label: string; min: number; max: number; step?: number; hint?: string }[];
  onSave: (v: Partial<T>) => void;
  saving: boolean;
  editable: boolean;
  footer?: ReactNode;
}) {
  const [v, setV] = useState<Record<string, number>>(() => Object.fromEntries(fields.map((f) => [f.key, Number(data[f.key])])));
  return (
    <form
      className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(v as Partial<T>);
      }}
    >
      {fields.map((f) => (
        <Field key={f.key} label={f.label} hint={f.hint ?? `${f.min}–${f.max.toLocaleString()}`}>
          {(p) => <Input {...p} type="number" required disabled={!editable} min={f.min} max={f.max} step={f.step ?? 1} value={v[f.key]} onChange={(e) => setV({ ...v, [f.key]: Number(e.target.value) })} />}
        </Field>
      ))}
      <div className="sm:col-span-2 lg:col-span-3">
        {footer}
        {editable && (
          <Button type="submit" loading={saving}>
            Save
          </Button>
        )}
      </div>
    </form>
  );
}

function Retention() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["retention", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/retention", { params: { path: { org_id: orgId } } })) });
  const save = useMutation({
    mutationFn: (body: S<"RetentionUpdate">) => unwrap(api.PUT("/api/v1/orgs/{org_id}/retention", { params: { path: { org_id: orgId } }, body })),
    onSuccess: (d) => {
      toast.success("Retention saved");
      qc.setQueryData(["retention", orgId], d);
    },
  });
  return (
    <Card>
      <CardHeader title="Data retention" description="The maintenance worker purges data older than these limits daily." />
      <CardBody>
        <Query q={q}>
          {(r) => (
            <NumberSettings
              key={r.updated_at}
              data={r}
              editable={can(P.ORG_UPDATE)}
              saving={save.isPending}
              onSave={(v) => save.mutate(v)}
              footer={<p className="mb-3 text-xs text-fg-muted">Last purge: {fmtDate(r.last_purge_at)}</p>}
              fields={[
                { key: "incidents_days", label: "Incidents (days)", min: 30, max: 3650 },
                { key: "evidence_snapshot_days", label: "Evidence snapshots (days)", min: 7, max: 3650 },
                { key: "alerts_days", label: "Alerts (days)", min: 7, max: 3650 },
                { key: "ai_requests_days", label: "AI request logs (days)", min: 30, max: 3650 },
                { key: "audit_days", label: "Audit log (days)", min: 90, max: 3650 },
                { key: "health_snapshots_days", label: "Health snapshots (days)", min: 1, max: 90 },
                { key: "evaluation_days", label: "Evaluation runs (days)", min: 30, max: 3650 },
              ]}
            />
          )}
        </Query>
      </CardBody>
    </Card>
  );
}

function Quotas() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["quotas", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/quotas", { params: { path: { org_id: orgId } } })) });
  const save = useMutation({
    mutationFn: (body: S<"QuotaUpdate">) => unwrap(api.PUT("/api/v1/orgs/{org_id}/quotas", { params: { path: { org_id: orgId } }, body })),
    onSuccess: (d) => {
      toast.success("Quotas saved");
      qc.setQueryData(["quotas", orgId], d);
      qc.invalidateQueries({ queryKey: ["usage", orgId] });
      qc.invalidateQueries({ queryKey: ["ai-status", orgId] });
    },
  });
  return (
    <Card>
      <CardHeader title="Quotas & budgets" description="Hard limits enforced by the API. AI requests are refused once a monthly budget is spent." />
      <CardBody>
        <Query q={q}>
          {(r) => (
            <NumberSettings
              key={r.updated_at}
              data={r}
              editable={can(P.ORG_UPDATE)}
              saving={save.isPending}
              onSave={(v) => save.mutate(v)}
              fields={[
                { key: "max_services", label: "Max services", min: 1, max: 10000 },
                { key: "max_members", label: "Max members", min: 1, max: 10000 },
                { key: "max_alert_rules", label: "Max alert rules", min: 1, max: 10000 },
                { key: "max_api_keys", label: "Max API keys", min: 0, max: 500 },
                { key: "ai_monthly_token_budget", label: "AI tokens / month", min: 0, max: 10_000_000_000 },
                { key: "ai_monthly_cost_budget_usd", label: "AI cost / month (USD)", min: 0, max: 1_000_000, step: 0.01 },
                { key: "ai_max_output_tokens", label: "AI max output tokens", min: 64, max: 16000 },
                { key: "api_rate_limit_per_minute", label: "API requests / minute", min: 10, max: 100_000 },
                { key: "telemetry_max_range_hours", label: "Telemetry max range (h)", min: 1, max: 744 },
                { key: "telemetry_max_log_lines", label: "Max log lines per query", min: 10, max: 5000 },
                { key: "telemetry_max_traces", label: "Max traces per search", min: 1, max: 500 },
              ]}
            />
          )}
        </Query>
      </CardBody>
    </Card>
  );
}

function Flags() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["flags", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/feature-flags", { params: { path: { org_id: orgId } } })) });
  const m = useMutation({
    mutationFn: (flags: Record<string, boolean | null>) => unwrap(api.PUT("/api/v1/orgs/{org_id}/feature-flags", { params: { path: { org_id: orgId } }, body: { flags } })),
    onSuccess: (d) => qc.setQueryData(["flags", orgId], d),
  });
  const ed = can(P.ORG_UPDATE);
  return (
    <Card>
      <CardHeader title="Feature flags" description="Override platform defaults for this organisation." />
      <Query q={q}>
        {(flags) => (
          <ul className="divide-y divide-border">
            {flags.map((f) => (
              <li key={f.key} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
                <Switch checked={f.enabled} disabled={!ed || m.isPending} label={f.key} onCheckedChange={(v) => m.mutate({ [f.key]: v })} />
                <div className="min-w-0 flex-1">
                  <p className="font-mono text-xs font-medium">{f.key}</p>
                  <p className="text-fg-muted">{f.description}</p>
                </div>
                {f.overridden ? (
                  <>
                    <Badge tone="info">overridden (default {f.default_enabled ? "on" : "off"})</Badge>
                    {ed && (
                      <Button size="sm" variant="ghost" onClick={() => m.mutate({ [f.key]: null })}>
                        Reset
                      </Button>
                    )}
                  </>
                ) : (
                  <Badge>default</Badge>
                )}
              </li>
            ))}
          </ul>
        )}
      </Query>
    </Card>
  );
}

function Exports() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["exports", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: orgId } } })),
    enabled: can(P.DATA_EXPORT),
    refetchInterval: (query) => (query.state.data?.some((e) => ["queued", "running"].includes(e.status)) ? 3000 : false),
  });
  const create = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: orgId } } })),
    onSuccess: () => {
      toast.success("Export queued");
      qc.invalidateQueries({ queryKey: ["exports", orgId] });
    },
  });
  if (!can(P.DATA_EXPORT)) return <EmptyState title="Data export requires the owner or administrator role" />;
  return (
    <Card>
      <CardHeader
        title="Data export"
        description="A ZIP of this organisation's data as JSON, generated in the background. Downloads expire."
        actions={
          <Button loading={create.isPending} onClick={() => create.mutate()}>
            Request export
          </Button>
        }
      />
      <Query q={q} empty={<EmptyState title="No exports yet" />}>
        {(rows) => (
          <Table label="Exports">
            <THead>
              <tr>
                <Th>Requested</Th>
                <Th>Status</Th>
                <Th>Size</Th>
                <Th>Expires</Th>
                <Th>
                  <span className="sr-only">Download</span>
                </Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((e) => (
                <Tr key={e.id}>
                  <Td>{fmtDate(e.created_at)}</Td>
                  <Td>
                    <StatusBadge status={e.status} />
                    {e.error && <p className="text-xs text-danger">{e.error}</p>}
                  </Td>
                  <Td>{fmtBytes(e.size_bytes)}</Td>
                  <Td>{fmtDate(e.expires_at)}</Td>
                  <Td className="text-right">
                    {e.status === "completed" && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => downloadFile(`/api/v1/orgs/${orgId}/exports/${e.id}/download`, `sentinel-export-${e.id}.zip`).catch((err) => toast.error(errorMessage(err)))}
                      >
                        <Download className="h-3.5 w-3.5" /> Download
                      </Button>
                    )}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Query>
    </Card>
  );
}

function DangerZone() {
  const { orgId, can, membership } = useOrg();
  const qc = useQueryClient();
  const router = useRouter();
  const org = useQuery({ queryKey: ["org", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: orgId } } })) });
  const request = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/deletion", { params: { path: { org_id: orgId } }, body: { confirm_slug: membership.org_slug } })),
    onSuccess: (o) => {
      toast.success("Deletion scheduled");
      qc.setQueryData(["org", orgId], o);
      qc.invalidateQueries({ queryKey: ["me"] });
    },
  });
  const cancel = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/orgs/{org_id}/deletion", { params: { path: { org_id: orgId } } })),
    onSuccess: (o) => {
      toast.success("Deletion cancelled");
      qc.setQueryData(["org", orgId], o);
      qc.invalidateQueries({ queryKey: ["me"] });
      router.refresh();
    },
  });
  if (!can(P.ORG_DELETE)) return <EmptyState title="Only the owner can delete the organisation" />;
  const pending = !!org.data?.deletion_requested_at;
  return (
    <Card className="border-danger/40">
      <CardHeader title="Delete organisation" description="Deletion is scheduled with a grace period during which it can be cancelled. Afterwards all data is purged permanently." />
      <CardBody>
        {pending ? (
          <div className="space-y-3 text-sm">
            <p>
              Deletion was requested {fmtDate(org.data?.deletion_requested_at)}. The organisation is read-only until it is purged.
            </p>
            <Button variant="secondary" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              Cancel deletion
            </Button>
          </div>
        ) : (
          <ConfirmButton
            title={`Delete ${membership.org_name}?`}
            description="All incidents, services, telemetry configuration, members and audit history will be purged after the grace period."
            danger
            requireText={membership.org_slug}
            confirmLabel="Schedule deletion"
            loading={request.isPending}
            onConfirm={() => request.mutateAsync()}
            trigger={(open) => (
              <Button variant="danger" onClick={open}>
                Delete organisation…
              </Button>
            )}
          />
        )}
      </CardBody>
    </Card>
  );
}

export default function SettingsPage() {
  const url = useUrlState();
  return (
    <>
      <PageHeader title="Organisation settings" />
      <Tabs
        value={url.get("tab") || "general"}
        onValueChange={(v) => url.set({ tab: v === "general" ? null : v })}
        tabs={[
          { value: "general", label: "General", content: <General /> },
          { value: "policies", label: "Policies", content: <Policies /> },
          { value: "retention", label: "Retention", content: <Retention /> },
          { value: "quotas", label: "Quotas", content: <Quotas /> },
          { value: "flags", label: "Feature flags", content: <Flags /> },
          { value: "exports", label: "Data export", content: <Exports /> },
          { value: "danger", label: "Danger zone", content: <DangerZone /> },
        ]}
      />
    </>
  );
}

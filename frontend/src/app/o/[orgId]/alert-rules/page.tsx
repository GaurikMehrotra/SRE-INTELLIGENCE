"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { Switch } from "@/components/ui/switch";
import { EmptyState, Query, Spinner, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, errorMessage, unwrap, type S } from "@/lib/api/client";
import { useServices, useTelemetryCatalog } from "@/lib/hooks";
import { P, SEVERITIES, type Severity } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtValue, timeAgo } from "@/lib/utils";

type Rule = S<"AlertRuleOut">;
type Cmp = "gt" | "gte" | "lt" | "lte";
const CMP: Record<Cmp, string> = { gt: ">", gte: "≥", lt: "<", lte: "≤" };

function RuleForm({ rule, onDone }: { rule?: Rule; onDone: () => void }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const services = useServices();
  const catalog = useTelemetryCatalog();
  const [f, setF] = useState({
    name: rule?.name ?? "",
    description: rule?.description ?? "",
    enabled: rule?.enabled ?? true,
    service_id: rule?.service_id ?? "",
    signal: rule?.signal ?? "error_rate",
    comparator: (rule?.comparator ?? "gt") as Cmp,
    threshold: rule?.threshold ?? 0.05,
    window_seconds: rule?.window_seconds ?? 300,
    for_seconds: rule?.for_seconds ?? 120,
    severity: (rule?.severity ?? "SEV-3") as Severity,
    auto_create_incident: rule?.auto_create_incident ?? true,
    alert_on_no_data: rule?.alert_on_no_data ?? false,
  });
  const sig = catalog.data?.find((s) => s.key === f.signal);
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, service_id: f.service_id || null, threshold: Number(f.threshold) };
      return rule
        ? unwrap(api.PATCH("/api/v1/orgs/{org_id}/alert-rules/{rule_id}", { params: { path: { org_id: orgId, rule_id: rule.id } }, body }))
        : unwrap(api.POST("/api/v1/orgs/{org_id}/alert-rules", { params: { path: { org_id: orgId } }, body }));
    },
    onSuccess: () => {
      toast.success(rule ? "Rule updated" : "Rule created");
      qc.invalidateQueries({ queryKey: ["alert-rules", orgId] });
      onDone();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onDone()}
      wide
      title={rule ? `Edit ${rule.name}` : "New alert rule"}
      description="Rules are evaluated every minute by the detection worker against Prometheus. Thresholds use the signal's base unit (ratios as 0–1, latency in seconds)."
      footer={
        <Button type="submit" form="rule-form" loading={save.isPending}>
          {rule ? "Save" : "Create rule"}
        </Button>
      }
    >
      <form
        id="rule-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="Name">{(p) => <Input {...p} required minLength={3} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
        <Field label="Service scope">
          {(p) => (
            <Select {...p} value={f.service_id} onChange={(e) => setF({ ...f, service_id: e.target.value })}>
              <option value="">All services (evaluated per service)</option>
              {services.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Signal" hint={sig?.description}>
          {(p) => (
            <Select {...p} value={f.signal} onChange={(e) => setF({ ...f, signal: e.target.value })}>
              {catalog.data?.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label} ({s.unit})
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid grid-cols-[96px_1fr] gap-2">
          <Field label="Condition">
            {(p) => (
              <Select {...p} value={f.comparator} onChange={(e) => setF({ ...f, comparator: e.target.value as Cmp })}>
                {(Object.keys(CMP) as Cmp[]).map((c) => (
                  <option key={c} value={c}>
                    {CMP[c]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Threshold" hint={sig ? `= ${fmtValue(Number(f.threshold), sig.unit)}` : undefined}>
            {(p) => <Input {...p} type="number" step="any" required value={f.threshold} onChange={(e) => setF({ ...f, threshold: e.target.value as unknown as number })} />}
          </Field>
        </div>
        <Field label="Evaluation window (s)" hint="30–3600">
          {(p) => <Input {...p} type="number" min={30} max={3600} value={f.window_seconds} onChange={(e) => setF({ ...f, window_seconds: Number(e.target.value) })} />}
        </Field>
        <Field label="Pending for (s) before firing" hint="0–3600">
          {(p) => <Input {...p} type="number" min={0} max={3600} value={f.for_seconds} onChange={(e) => setF({ ...f, for_seconds: Number(e.target.value) })} />}
        </Field>
        <Field label="Base severity" hint="Adjusted deterministically by service tier and blast radius">
          {(p) => (
            <Select {...p} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value as Severity })}>
              {SEVERITIES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
          )}
        </Field>
        <div className="flex flex-col justify-end gap-2">
          <Checkbox label="Enabled" checked={f.enabled} onChange={(e) => setF({ ...f, enabled: e.target.checked })} />
          <Checkbox label="Open incidents automatically" checked={f.auto_create_incident} onChange={(e) => setF({ ...f, auto_create_incident: e.target.checked })} />
          <Checkbox label="Alert when there is no data" checked={f.alert_on_no_data} onChange={(e) => setF({ ...f, alert_on_no_data: e.target.checked })} />
        </div>
        <Field label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}
        </Field>
      </form>
    </Dialog>
  );
}

function Preview({ rule, onClose }: { rule: Rule; onClose: () => void }) {
  const { orgId } = useOrg();
  const catalog = useTelemetryCatalog();
  const unit = catalog.data?.find((s) => s.key === rule.signal)?.unit ?? "";
  const q = useQuery({
    queryKey: ["rule-preview", orgId, rule.id],
    queryFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/alert-rules/{rule_id}/preview", { params: { path: { org_id: orgId, rule_id: rule.id } } })),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} wide title={`Preview: ${rule.name}`} description="Evaluates the rule now against live metrics without creating alerts.">
      {q.isPending ? (
        <Spinner label="Evaluating" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(q.error)}
        </p>
      ) : (
        <div className="space-y-3 text-sm">
          <pre className="overflow-x-auto rounded bg-muted p-3 text-xs">{q.data.promql}</pre>
          {!q.data.telemetry_available && <p className="text-warning">Metrics backend unavailable{q.data.detail ? `: ${q.data.detail}` : ""}.</p>}
          {q.data.results.length === 0 ? (
            <p className="text-fg-muted">No series returned{q.data.detail ? ` — ${q.data.detail}` : ""}.</p>
          ) : (
            <Table label="Preview results">
              <THead>
                <tr>
                  <Th>Service</Th>
                  <Th>Current value</Th>
                  <Th>Would breach</Th>
                </tr>
              </THead>
              <tbody>
                {q.data.results.map((r) => (
                  <Tr key={r.service}>
                    <Td className="font-mono">{r.service}</Td>
                    <Td>{fmtValue(r.value, unit)}</Td>
                    <Td>{r.breach ? <Badge tone="danger">yes</Badge> : <Badge tone="success">no</Badge>}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      )}
    </Dialog>
  );
}

export default function AlertRulesPage() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const catalog = useTelemetryCatalog();
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const [preview, setPreview] = useState<Rule | null>(null);
  const q = useQuery({
    queryKey: ["alert-rules", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/alert-rules", { params: { path: { org_id: orgId } } })),
    refetchInterval: 30_000,
  });
  const toggle = useMutation({
    mutationFn: (r: Rule) => unwrap(api.PATCH("/api/v1/orgs/{org_id}/alert-rules/{rule_id}", { params: { path: { org_id: orgId, rule_id: r.id } }, body: { enabled: !r.enabled } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-rules", orgId] }),
  });
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/alert-rules/{rule_id}", { params: { path: { org_id: orgId, rule_id: id } } })),
    onSuccess: () => {
      toast.success("Rule deleted");
      qc.invalidateQueries({ queryKey: ["alert-rules", orgId] });
    },
  });
  const canWrite = can(P.ALERT_RULES_WRITE);
  const unit = (k: string) => catalog.data?.find((s) => s.key === k)?.unit ?? "";
  return (
    <>
      <PageHeader
        title="Alert rules"
        description="Threshold rules over golden signals. Each rule keeps per-service state (ok → pending → firing)."
        actions={
          canWrite && (
            <Button onClick={() => setEditing("new")}>
              <Plus className="h-4 w-4" /> New rule
            </Button>
          )
        }
      />
      <Card>
        <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title="No alert rules" description="Create a rule, or send alerts from Alertmanager via an integration." />}>
          {(rules) => (
            <Table label="Alert rules">
              <THead>
                <tr>
                  <Th>Enabled</Th>
                  <Th>Rule</Th>
                  <Th>Condition</Th>
                  <Th>Severity</Th>
                  <Th>Scope</Th>
                  <Th>State</Th>
                  <Th>Evaluated</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </THead>
              <tbody>
                {rules.map((r) => {
                  const firing = r.states?.filter((s) => s.state === "firing") ?? [];
                  const pending = r.states?.filter((s) => s.state === "pending") ?? [];
                  return (
                    <Tr key={r.id}>
                      <Td>
                        <Switch checked={r.enabled} disabled={!canWrite || toggle.isPending} label={`Enable ${r.name}`} onCheckedChange={() => toggle.mutate(r)} />
                      </Td>
                      <Td className="min-w-48">
                        <p className="font-medium">{r.name}</p>
                        {r.description && <p className="text-xs text-fg-muted">{r.description}</p>}
                      </Td>
                      <Td className="whitespace-nowrap font-mono text-xs">
                        {r.signal} {CMP[r.comparator as Cmp] ?? r.comparator} {fmtValue(r.threshold, unit(r.signal))}
                        <span className="block text-fg-muted">
                          over {r.window_seconds}s, for {r.for_seconds}s
                        </span>
                      </Td>
                      <Td>
                        <SeverityBadge severity={r.severity} />
                      </Td>
                      <Td>{r.service_name ?? "all services"}</Td>
                      <Td>
                        {firing.length > 0 ? (
                          <span title={firing.map((s) => s.service_name).join(", ")}>
                            <StatusBadge status="firing" label={`firing (${firing.length})`} />
                          </span>
                        ) : pending.length > 0 ? (
                          <StatusBadge status="pending" label={`pending (${pending.length})`} />
                        ) : (
                          <StatusBadge status={r.enabled ? "ok" : "disabled"} />
                        )}
                      </Td>
                      <Td className="whitespace-nowrap text-fg-muted">{timeAgo(r.last_evaluated_at)}</Td>
                      <Td>
                        <div className="flex justify-end gap-1">
                          <Button size="icon" variant="ghost" aria-label={`Preview ${r.name}`} onClick={() => setPreview(r)}>
                            <Eye className="h-4 w-4" />
                          </Button>
                          {canWrite && (
                            <>
                              <Button size="icon" variant="ghost" aria-label={`Edit ${r.name}`} onClick={() => setEditing(r)}>
                                <Pencil className="h-4 w-4" />
                              </Button>
                              <ConfirmButton
                                title={`Delete ${r.name}?`}
                                description="Open alerts from this rule are resolved."
                                danger
                                confirmLabel="Delete"
                                onConfirm={() => del.mutateAsync(r.id)}
                                trigger={(open) => (
                                  <Button size="icon" variant="ghost" aria-label={`Delete ${r.name}`} onClick={open}>
                                    <Trash2 className="h-4 w-4" />
                                  </Button>
                                )}
                              />
                            </>
                          )}
                        </div>
                      </Td>
                    </Tr>
                  );
                })}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
      {editing && <RuleForm rule={editing === "new" ? undefined : editing} onDone={() => setEditing(null)} />}
      {preview && <Preview rule={preview} onClose={() => setPreview(null)} />}
    </>
  );
}

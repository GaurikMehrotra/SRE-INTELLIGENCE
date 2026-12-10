"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Pencil, Plus, RotateCw, Trash2, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { Switch } from "@/components/ui/switch";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { api, unwrap, type S } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { P, ROLES, type RoleValue } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

type Kind = S<"IntegrationCreate">["kind"];
type Integration = S<"IntegrationOut">;

const KINDS: { value: Kind; label: string; group: string; secret?: string; help: string }[] = [
  { value: "prometheus", label: "Prometheus", group: "Telemetry", secret: "Bearer token or password (optional)", help: "Metrics for health, alert rules and correlation." },
  { value: "loki", label: "Loki", group: "Telemetry", secret: "Bearer token or password (optional)", help: "Logs for the log explorer and correlation." },
  { value: "tempo", label: "Tempo", group: "Telemetry", secret: "Bearer token or password (optional)", help: "Traces for search, waterfall and dependency discovery." },
  { value: "grafana", label: "Grafana", group: "Telemetry", help: "Records where your Grafana lives for responders (shown in this list; SENTINEL does not generate dashboard links)." },
  { value: "llm", label: "LLM provider", group: "AI", secret: "API key (required)", help: "Enables the AI assistant for this organisation. The key is encrypted at rest and never shown again." },
  { value: "alertmanager_webhook", label: "Alertmanager webhook", group: "Inbound", help: "Point an Alertmanager receiver at the generated URL." },
  { value: "alert_webhook", label: "Generic alert webhook", group: "Inbound", help: "POST JSON alerts from any tool." },
  { value: "deployment_webhook", label: "Deployment webhook", group: "Inbound", help: "Send deployment events from CI/CD for change correlation." },
  { value: "sandbox_controller", label: "Sandbox controller", group: "Actions", help: "Executes approved remediations against sandbox services only." },
];
const TELEMETRY = ["prometheus", "loki", "tempo"];
const URL_ONLY = ["grafana", "sandbox_controller"];

type Cfg = Record<string, string | number>;

function defaults(kind: Kind): Cfg {
  if (TELEMETRY.includes(kind)) return { base_url: "", auth_type: "none", username: "", tenant_header: "", tenant_label: "" };
  if (kind === "llm") return { provider: "anthropic", model: "", base_url: "", max_output_tokens: 2000, timeout_seconds: 60, price_per_1k_input: 0.003, price_per_1k_output: 0.015 };
  if (URL_ONLY.includes(kind)) return { base_url: "" };
  return {};
}

function cleanConfig(kind: Kind, c: Cfg): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(c)) {
    if (v === "" || v === null) continue;
    out[k] = v;
  }
  if (kind === "llm") for (const k of ["max_output_tokens", "timeout_seconds", "price_per_1k_input", "price_per_1k_output"]) if (k in out) out[k] = Number(out[k]);
  return out;
}

function ConfigFields({ kind, cfg, set }: { kind: Kind; cfg: Cfg; set: (c: Cfg) => void }) {
  const input = (key: string, label: string, opts: { type?: string; hint?: string; required?: boolean; step?: string } = {}) => (
    <Field key={key} label={label} hint={opts.hint}>
      {(p) => <Input {...p} type={opts.type ?? "text"} step={opts.step} required={opts.required} value={String(cfg[key] ?? "")} onChange={(e) => set({ ...cfg, [key]: e.target.value })} />}
    </Field>
  );
  if (TELEMETRY.includes(kind))
    return (
      <>
        {input("base_url", "Base URL", { type: "url", required: true, hint: "Must be reachable from the SENTINEL API and workers" })}
        <Field label="Authentication">
          {(p) => (
            <Select {...p} value={String(cfg.auth_type)} onChange={(e) => set({ ...cfg, auth_type: e.target.value })}>
              <option value="none">None</option>
              <option value="bearer">Bearer token</option>
              <option value="basic">Basic</option>
            </Select>
          )}
        </Field>
        {cfg.auth_type === "basic" && input("username", "Username", { required: true })}
        {input("tenant_header", "Tenant header", { hint: "e.g. X-Scope-OrgID for multi-tenant Loki/Tempo/Mimir" })}
        {input("tenant_label", "Tenant label", { hint: "Label that isolates this organisation's series, if shared" })}
      </>
    );
  if (kind === "llm")
    return (
      <>
        <Field label="Provider">
          {(p) => (
            <Select {...p} value={String(cfg.provider)} onChange={(e) => set({ ...cfg, provider: e.target.value })}>
              <option value="anthropic">Anthropic</option>
              <option value="openai">OpenAI</option>
              <option value="openai_compatible">OpenAI-compatible endpoint</option>
            </Select>
          )}
        </Field>
        {input("model", "Model ID", { required: true })}
        {cfg.provider === "openai_compatible" && input("base_url", "Base URL", { type: "url", required: true })}
        {input("max_output_tokens", "Max output tokens", { type: "number", hint: "64–16000" })}
        {input("timeout_seconds", "Timeout (s)", { type: "number", hint: "5–300" })}
        {input("price_per_1k_input", "Price per 1k input tokens (USD)", { type: "number", step: "0.0001", hint: "Used for budget accounting" })}
        {input("price_per_1k_output", "Price per 1k output tokens (USD)", { type: "number", step: "0.0001" })}
      </>
    );
  if (URL_ONLY.includes(kind)) return input("base_url", "Base URL", { type: "url", required: true });
  return <p className="text-sm text-fg-muted sm:col-span-2">No configuration needed. A webhook URL and token are generated when you save; the token is shown once.</p>;
}

function IntegrationDialog({ item, onClose, onCreated }: { item?: Integration; onClose: () => void; onCreated: (i: S<"IntegrationCreated">) => void }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const [kind, setKind] = useState<Kind>((item?.kind as Kind) ?? "prometheus");
  const [name, setName] = useState(item?.name ?? "");
  const [cfg, setCfg] = useState<Cfg>(() => (item ? { ...defaults(item.kind as Kind), ...(item.config as Cfg) } : defaults("prometheus")));
  const [secret, setSecret] = useState("");
  const spec = KINDS.find((k) => k.value === kind)!;
  const m = useMutation({
    mutationFn: () =>
      item
        ? unwrap(
            api.PATCH("/api/v1/orgs/{org_id}/integrations/{integration_id}", {
              params: { path: { org_id: orgId, integration_id: item.id } },
              body: { name, config: cleanConfig(kind, cfg), secret: secret || null },
            }),
          )
        : unwrap(api.POST("/api/v1/orgs/{org_id}/integrations", { params: { path: { org_id: orgId } }, body: { kind, name, config: cleanConfig(kind, cfg), secret: secret || null } })),
    onSuccess: (r) => {
      toast.success(item ? "Integration updated" : "Integration created");
      qc.invalidateQueries({ queryKey: ["integrations", orgId] });
      qc.invalidateQueries({ queryKey: ["integrations-effective", orgId] });
      qc.invalidateQueries({ queryKey: ["ai-status", orgId] });
      if (!item && "webhook_token" in r && r.webhook_token) onCreated(r as S<"IntegrationCreated">);
      onClose();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      wide
      title={item ? `Edit ${item.name}` : "Add integration"}
      description={spec.help}
      footer={
        <Button type="submit" form="integration-form" loading={m.isPending}>
          Save
        </Button>
      }
    >
      <form
        id="integration-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Type">
          {(p) => (
            <Select
              {...p}
              disabled={!!item}
              value={kind}
              onChange={(e) => {
                const k = e.target.value as Kind;
                setKind(k);
                setCfg(defaults(k));
              }}
            >
              {["Telemetry", "AI", "Inbound", "Actions"].map((g) => (
                <optgroup key={g} label={g}>
                  {KINDS.filter((k) => k.group === g).map((k) => (
                    <option key={k.value} value={k.value}>
                      {k.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Name">{(p) => <Input {...p} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <ConfigFields kind={kind} cfg={cfg} set={setCfg} />
        {spec.secret && (
          <Field label={spec.secret} hint={item?.has_secret ? "A secret is stored. Leave blank to keep it." : "Stored encrypted; never displayed again."}>
            {(p) => <Input {...p} type="password" autoComplete="off" required={kind === "llm" && !item?.has_secret} value={secret} onChange={(e) => setSecret(e.target.value)} />}
          </Field>
        )}
      </form>
    </Dialog>
  );
}

function TokenReveal({ data, onClose }: { data: S<"IntegrationCreated">; onClose: () => void }) {
  const copy = (v: string) => navigator.clipboard.writeText(v).then(() => toast.success("Copied"));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Webhook credentials" description="Copy the token now — it is shown only once. Send it as “Authorization: Bearer <token>” or the X-Sentinel-Token header.">
      <div className="space-y-3">
        {[
          ["Webhook URL", data.webhook_url ?? ""],
          ["Token", data.webhook_token ?? ""],
        ].map(([l, v]) => (
          <div key={l}>
            <p className="mb-1 text-sm font-medium">{l}</p>
            <div className="flex gap-2">
              <Input readOnly aria-label={l} value={v} className="font-mono text-xs" />
              <Button variant="secondary" aria-label={`Copy ${l}`} onClick={() => copy(v)}>
                <Copy className="h-4 w-4" />
              </Button>
            </div>
          </div>
        ))}
      </div>
    </Dialog>
  );
}

function IntegrationsTab() {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Integration | "new" | null>(null);
  const [reveal, setReveal] = useState<S<"IntegrationCreated"> | null>(null);
  const q = useQuery({ queryKey: ["integrations", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/integrations", { params: { path: { org_id: orgId } } })) });
  const effective = useQuery({
    queryKey: ["integrations-effective", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/integrations/effective", { params: { path: { org_id: orgId } } })),
  });
  const path = (id: string) => ({ params: { path: { org_id: orgId, integration_id: id } } });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["integrations", orgId] });
    qc.invalidateQueries({ queryKey: ["integrations-effective", orgId] });
  };
  const test = useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/v1/orgs/{org_id}/integrations/{integration_id}/test", path(id))),
    onSuccess: (r) => {
      if (r.ok) toast.success(`Connection OK${r.latency_ms != null ? ` (${Math.round(r.latency_ms)} ms)` : ""}: ${r.detail}`);
      else toast.error(`Check failed: ${r.detail}`);
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: (i: Integration) => unwrap(api.PATCH("/api/v1/orgs/{org_id}/integrations/{integration_id}", { ...path(i.id), body: { enabled: !i.enabled } })),
    onSuccess: refresh,
  });
  const rotate = useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/v1/orgs/{org_id}/integrations/{integration_id}/rotate-webhook-token", path(id))),
    onSuccess: (r) => {
      setReveal(r);
      refresh();
    },
  });
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/integrations/{integration_id}", path(id))),
    onSuccess: () => {
      toast.success("Integration deleted");
      refresh();
    },
  });
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader
          title="Integrations"
          description="Per-organisation connections. When none is configured for a kind, the platform default (if any) is used."
          actions={
            <Button onClick={() => setEditing("new")}>
              <Plus className="h-4 w-4" /> Add integration
            </Button>
          }
        />
        <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title="No integrations configured" description="Platform defaults apply where available." />}>
          {(rows) => (
            <Table label="Integrations">
              <THead>
                <tr>
                  <Th>Enabled</Th>
                  <Th>Integration</Th>
                  <Th>Status</Th>
                  <Th>Last check / received</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((i) => {
                  const inbound = i.kind.endsWith("_webhook");
                  return (
                    <Tr key={i.id}>
                      <Td>
                        <Switch checked={i.enabled} label={`Enable ${i.name}`} disabled={toggle.isPending} onCheckedChange={() => toggle.mutate(i)} />
                      </Td>
                      <Td className="min-w-56">
                        <p className="font-medium">{i.name}</p>
                        <p className="text-xs text-fg-muted">
                          {KINDS.find((k) => k.value === i.kind)?.label ?? i.kind}
                          {typeof (i.config as Cfg).base_url === "string" && ` · ${(i.config as Cfg).base_url}`}
                          {i.kind === "llm" && ` · ${(i.config as Cfg).provider}/${(i.config as Cfg).model}`}
                        </p>
                        {i.webhook_url && <code className="block truncate text-xs text-fg-muted">{i.webhook_url}</code>}
                      </Td>
                      <Td>
                        <StatusBadge status={i.status} />
                        {i.last_error && <p className="max-w-xs truncate text-xs text-danger" title={i.last_error}>{i.last_error}</p>}
                      </Td>
                      <Td className="whitespace-nowrap text-xs text-fg-muted">{inbound ? `received ${timeAgo(i.last_received_at)}` : `checked ${timeAgo(i.last_check_at)}`}</Td>
                      <Td>
                        <div className="flex justify-end gap-1">
                          {!inbound && (
                            <Button size="sm" variant="secondary" loading={test.isPending && test.variables === i.id} onClick={() => test.mutate(i.id)}>
                              <Zap className="h-3.5 w-3.5" /> Test
                            </Button>
                          )}
                          {inbound && (
                            <ConfirmButton
                              title="Rotate webhook token?"
                              description="The current token stops working immediately. Update the sender with the new one."
                              confirmLabel="Rotate"
                              onConfirm={() => rotate.mutateAsync(i.id)}
                              trigger={(open) => (
                                <Button size="sm" variant="secondary" onClick={open}>
                                  <RotateCw className="h-3.5 w-3.5" /> Rotate token
                                </Button>
                              )}
                            />
                          )}
                          <Button size="icon" variant="ghost" aria-label={`Edit ${i.name}`} onClick={() => setEditing(i)}>
                            <Pencil className="h-4 w-4" />
                          </Button>
                          <ConfirmButton
                            title={`Delete ${i.name}?`}
                            description="SENTINEL falls back to the platform default for this kind, if one exists."
                            danger
                            confirmLabel="Delete"
                            onConfirm={() => del.mutateAsync(i.id)}
                            trigger={(open) => (
                              <Button size="icon" variant="ghost" aria-label={`Delete ${i.name}`} onClick={open}>
                                <Trash2 className="h-4 w-4" />
                              </Button>
                            )}
                          />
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
      <Card>
        <CardHeader title="Effective sources" description="What each capability is actually using right now" />
        <Query q={effective}>
          {(rows) => (
            <ul className="divide-y divide-border text-sm">
              {rows.map((s) => (
                <li key={s.kind} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                  <span className="w-40 font-medium">{s.kind}</span>
                  <Badge tone={s.source === "not_configured" ? "warning" : s.source === "integration" ? "success" : "info"}>{s.source.replace(/_/g, " ")}</Badge>
                  <span className="min-w-0 flex-1 truncate text-fg-muted">{s.detail}</span>
                </li>
              ))}
            </ul>
          )}
        </Query>
      </Card>
      {editing && <IntegrationDialog item={editing === "new" ? undefined : editing} onClose={() => setEditing(null)} onCreated={setReveal} />}
      {reveal && <TokenReveal data={reveal} onClose={() => setReveal(null)} />}
    </div>
  );
}

function ApiKeysTab() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [role, setRole] = useState<RoleValue>("engineer");
  const [days, setDays] = useState("90");
  const [created, setCreated] = useState<S<"ApiKeyCreated"> | null>(null);
  const q = useQuery({
    queryKey: ["api-keys", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/api-keys", { params: { path: { org_id: orgId } } })),
    enabled: can(P.API_KEYS_MANAGE),
  });
  const create = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/api-keys", { params: { path: { org_id: orgId } }, body: { name, role, expires_in_days: days ? Number(days) : null } })),
    onSuccess: (k) => {
      setOpen(false);
      setName("");
      setCreated(k);
      qc.invalidateQueries({ queryKey: ["api-keys", orgId] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/api-keys/{key_id}", { params: { path: { org_id: orgId, key_id: id } } })),
    onSuccess: () => {
      toast.success("Key revoked");
      qc.invalidateQueries({ queryKey: ["api-keys", orgId] });
    },
  });
  if (!can(P.API_KEYS_MANAGE)) return <EmptyState title="Only administrators can manage API keys" />;
  return (
    <Card>
      <CardHeader
        title="API keys"
        description="For automation. Send as “Authorization: Bearer snl_…”. A key acts with the role you choose, capped at your own."
        actions={
          <Button onClick={() => setOpen(true)}>
            <KeyRound className="h-4 w-4" /> Create key
          </Button>
        }
      />
      <Query q={q} empty={<EmptyState title="No API keys" />}>
        {(rows) => (
          <Table label="API keys">
            <THead>
              <tr>
                <Th>Name</Th>
                <Th>Prefix</Th>
                <Th>Role</Th>
                <Th>Last used</Th>
                <Th>Expires</Th>
                <Th>Status</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((k) => {
                const expired = k.expires_at && Date.parse(k.expires_at) < Date.now();
                return (
                  <Tr key={k.id}>
                    <Td className="font-medium">{k.name}</Td>
                    <Td className="font-mono text-xs">{k.prefix}…</Td>
                    <Td>{ROLES.find((r) => r.value === k.role)?.label ?? k.role}</Td>
                    <Td>{timeAgo(k.last_used_at)}</Td>
                    <Td className="whitespace-nowrap">{k.expires_at ? fmtDate(k.expires_at) : "never"}</Td>
                    <Td>{k.revoked_at ? <StatusBadge status="revoked" /> : expired ? <StatusBadge status="expired" /> : <StatusBadge status="active" />}</Td>
                    <Td className="text-right">
                      {!k.revoked_at && (
                        <ConfirmButton
                          title={`Revoke ${k.name}?`}
                          description="Requests using this key fail immediately."
                          danger
                          confirmLabel="Revoke"
                          onConfirm={() => revoke.mutateAsync(k.id)}
                          trigger={(open) => (
                            <Button size="sm" variant="secondary" onClick={open}>
                              Revoke
                            </Button>
                          )}
                        />
                      )}
                    </Td>
                  </Tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Query>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Create API key"
        footer={
          <Button type="submit" form="key-form" loading={create.isPending}>
            Create
          </Button>
        }
      >
        <form
          id="key-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <Field label="Name">{(p) => <Input {...p} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <Field label="Role">
            {(p) => (
              <Select {...p} value={role} onChange={(e) => setRole(e.target.value as RoleValue)}>
                {ROLES.filter((r) => r.value !== "owner").map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Expires after (days)" hint="Leave blank for no expiry (not recommended)">
            {(p) => <Input {...p} type="number" min={1} max={3650} value={days} onChange={(e) => setDays(e.target.value)} />}
          </Field>
        </form>
      </Dialog>
      <Dialog open={!!created} onOpenChange={(o) => !o && setCreated(null)} title="API key created" description="Copy the key now. It cannot be shown again.">
        <div className="flex gap-2">
          <Input readOnly aria-label="API key" value={created?.key ?? ""} className="font-mono text-xs" />
          <Button variant="secondary" aria-label="Copy key" onClick={() => navigator.clipboard.writeText(created?.key ?? "").then(() => toast.success("Copied"))}>
            <Copy className="h-4 w-4" />
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}

export default function IntegrationsPage() {
  const url = useUrlState();
  return (
    <>
      <PageHeader title="Integrations & API keys" description="Telemetry backends, AI provider, inbound webhooks, sandbox controller and programmatic access." />
      <Tabs
        value={url.get("tab") || "integrations"}
        onValueChange={(v) => url.set({ tab: v === "integrations" ? null : v })}
        tabs={[
          { value: "integrations", label: "Integrations", content: <IntegrationsTab /> },
          { value: "keys", label: "API keys", content: <ApiKeysTab /> },
        ]}
      />
    </>
  );
}

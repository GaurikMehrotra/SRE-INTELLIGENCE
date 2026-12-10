"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Flag, Pin, PinOff, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";
import { EmptyState, Query } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { useServices } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { cn, fmtDate } from "@/lib/utils";

type Flag = "irrelevant" | "misleading" | "key";
const KINDS = ["metric", "log", "trace", "deployment", "alert", "note", "dependency", "other"] as const;

export function useEvidence(incidentId: string) {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["evidence", orgId, incidentId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/evidence", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
  });
}

function EvidenceItem({ e, incidentId }: { e: S<"EvidenceOut">; incidentId: string }) {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const upd = useMutation({
    mutationFn: (body: S<"EvidenceUpdate">) =>
      unwrap(
        api.PATCH("/api/v1/orgs/{org_id}/incidents/{incident_id}/evidence/{evidence_id}", {
          params: { path: { org_id: orgId, incident_id: incidentId, evidence_id: e.id } },
          body,
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["evidence", orgId, incidentId] }),
  });
  const flags = e.flags as Flag[];
  const toggleFlag = (f: Flag) => upd.mutate({ flags: flags.includes(f) ? flags.filter((x) => x !== f) : [...flags, f] });
  return (
    <li className={cn("px-4 py-3", flags.includes("irrelevant") && "opacity-60", e.pinned && "bg-primary/5")} id={`evidence-${e.ref}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="primary" className="font-mono">
          {e.ref}
        </Badge>
        <Badge>{e.kind}</Badge>
        {e.is_anomalous && <Badge tone="danger">anomalous</Badge>}
        {flags.map((f) => (
          <Badge key={f} tone={f === "key" ? "success" : "warning"}>
            {f}
          </Badge>
        ))}
        <button className="min-w-0 flex-1 truncate text-left text-sm font-medium hover:underline" onClick={() => setOpen(true)}>
          {e.title}
        </button>
        <span className="text-xs text-fg-muted">score {e.score.toFixed(2)}</span>
        {can(P.INCIDENTS_WRITE) && (
          <span className="flex gap-1">
            <Button size="icon" variant="ghost" className="h-7 w-7" aria-label={e.pinned ? "Unpin evidence" : "Pin evidence"} onClick={() => upd.mutate({ pinned: !e.pinned })}>
              {e.pinned ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
            </Button>
            <Menu>
              <MenuTrigger asChild>
                <Button size="icon" variant="ghost" className="h-7 w-7" aria-label="Flag evidence">
                  <Flag className="h-3.5 w-3.5" />
                </Button>
              </MenuTrigger>
              <MenuContent>
                {(["key", "misleading", "irrelevant"] as Flag[]).map((f) => (
                  <MenuItem key={f} onSelect={() => toggleFlag(f)}>
                    {flags.includes(f) ? "Remove" : "Mark"} {f}
                  </MenuItem>
                ))}
              </MenuContent>
            </Menu>
          </span>
        )}
      </div>
      <p className="mt-1 text-sm text-fg-muted">{e.summary}</p>
      <p className="mt-0.5 text-xs text-fg-muted">
        {e.service_name ?? "no service"} · {e.source} · {e.occurred_at ? fmtDate(e.occurred_at, true) : "time unknown"}
        {e.snapshot_purged && " · snapshot purged by retention"}
      </p>
      <Dialog open={open} onOpenChange={setOpen} wide title={`${e.ref} · ${e.title}`} description={e.summary}>
        <div className="space-y-3 text-sm">
          {Object.keys(e.query ?? {}).length > 0 && (
            <div>
              <h3 className="mb-1 font-medium">Query</h3>
              <pre className="max-h-48 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(e.query, null, 2)}</pre>
            </div>
          )}
          <div>
            <h3 className="mb-1 font-medium">Captured data</h3>
            {e.snapshot_purged ? (
              <p className="text-fg-muted">The raw snapshot was removed by the retention policy.</p>
            ) : (
              <pre className="max-h-96 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(e.data, null, 2)}</pre>
            )}
          </div>
          <p className="text-xs text-fg-muted">
            Window {fmtDate(e.window_start, true)} – {fmtDate(e.window_end, true)} · collected {fmtDate(e.collected_at, true)} by {e.added_by_type}
          </p>
        </div>
      </Dialog>
    </li>
  );
}

function AddEvidence({ incidentId }: { incidentId: string }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const services = useServices();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ kind: "other" as (typeof KINDS)[number], title: "", summary: "", service_id: "", pinned: true });
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/evidence", {
          params: { path: { org_id: orgId, incident_id: incidentId } },
          body: { kind: f.kind, title: f.title, summary: f.summary, service_id: f.service_id || null, pinned: f.pinned },
        }),
      ),
    onSuccess: (e) => {
      toast.success(`Evidence ${e.ref} added`);
      setOpen(false);
      setF({ ...f, title: "", summary: "" });
      qc.invalidateQueries({ queryKey: ["evidence", orgId, incidentId] });
    },
  });
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <Plus className="h-3.5 w-3.5" /> Add evidence
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Add evidence manually"
        description="For observations made outside SENTINEL (a customer report, a vendor status page…). Telemetry evidence is gathered by correlation and diagnostics."
        footer={
          <Button type="submit" form="evidence-form" loading={m.isPending}>
            Add
          </Button>
        }
      >
        <form
          id="evidence-form"
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            m.mutate();
          }}
        >
          <Field label="Kind">
            {(p) => (
              <Select {...p} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as typeof f.kind })}>
                {KINDS.map((k) => (
                  <option key={k}>{k}</option>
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
          <Field label="Title" className="sm:col-span-2">
            {(p) => <Input {...p} required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}
          </Field>
          <Field label="Summary" className="sm:col-span-2">
            {(p) => <Textarea {...p} rows={3} value={f.summary} onChange={(e) => setF({ ...f, summary: e.target.value })} />}
          </Field>
        </form>
      </Dialog>
    </>
  );
}

export function EvidencePanel({ incidentId }: { incidentId: string }) {
  const { can } = useOrg();
  const q = useEvidence(incidentId);
  const [kind, setKind] = useState("");
  const [onlyAnomalous, setOnlyAnomalous] = useState(false);
  return (
    <Card>
      <CardHeader
        title="Evidence"
        description="Every AI statement and correlation result cites these IDs."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label="Filter by kind" className="h-8 w-32 text-xs" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">All kinds</option>
              {KINDS.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </Select>
            <label className="flex items-center gap-1.5 text-xs">
              <input type="checkbox" checked={onlyAnomalous} onChange={(e) => setOnlyAnomalous(e.target.checked)} /> Anomalous only
            </label>
            {can(P.INCIDENTS_WRITE) && <AddEvidence incidentId={incidentId} />}
          </div>
        }
      />
      <Query q={q} empty={<EmptyState title="No evidence yet" description="Run correlation to collect metrics, logs, traces, deployments and dependency evidence." />}>
        {(items) => {
          const shown = items
            .filter((e) => (!kind || e.kind === kind) && (!onlyAnomalous || e.is_anomalous))
            .sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.score - a.score);
          return shown.length ? (
            <ul className="divide-y divide-border">
              {shown.map((e) => (
                <EvidenceItem key={e.id} e={e} incidentId={incidentId} />
              ))}
            </ul>
          ) : (
            <EmptyState title="No evidence matches the filters" />
          );
        }}
      </Query>
    </Card>
  );
}

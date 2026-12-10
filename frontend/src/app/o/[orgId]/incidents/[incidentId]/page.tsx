"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { toast } from "sonner";
import { AiPanel } from "@/components/ai/analysis";
import { CorrelationPanel } from "@/components/incidents/correlation";
import { EditIncidentButton, EscalateButton, HandoverButton, PersonSelect, SeverityControl, StatusControl, useIncidentInvalidate } from "@/components/incidents/controls";
import { EvidencePanel } from "@/components/incidents/evidence";
import { IncidentActionsPanel, RelatedPanel, RunbooksPanel } from "@/components/incidents/related";
import { NotesPanel, TimelinePanel } from "@/components/incidents/timeline";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Select } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { ErrorState, Spinner } from "@/components/ui/states";
import { Tabs } from "@/components/ui/tabs";
import { api, unwrap, type S } from "@/lib/api/client";
import { useServices, useUrlState } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

type Incident = S<"IncidentDetail">;

function secs(v: number | null | undefined) {
  if (v == null) return "—";
  if (v < 60) return `${Math.round(v)} s`;
  if (v < 3600) return `${Math.round(v / 60)} min`;
  return `${(v / 3600).toFixed(1)} h`;
}

function PostmortemButton({ inc }: { inc: Incident }) {
  const { orgId, base, can } = useOrg();
  const router = useRouter();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [useAi, setUseAi] = useState(true);
  const path = { org_id: orgId, incident_id: inc.id };
  const existing = useQuery({
    queryKey: ["incident-postmortem", orgId, inc.id],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/postmortem", { params: { path } })),
    enabled: !!inc.has_postmortem,
  });
  const create = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/postmortem", { params: { path }, body: { use_ai: useAi } })),
    onSuccess: (pm) => {
      toast.success("Postmortem draft created");
      qc.invalidateQueries({ queryKey: ["incident", orgId, inc.id] });
      router.push(`${base}/postmortems/${pm.id}`);
    },
  });
  if (inc.has_postmortem) {
    return existing.data ? (
      <Link href={`${base}/postmortems/${existing.data.id}`} className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border px-2.5 text-xs hover:bg-muted">
        <FileText className="h-3.5 w-3.5" /> Postmortem ({existing.data.status.replace("_", " ")})
      </Link>
    ) : null;
  }
  if (!can(P.POSTMORTEMS_WRITE) || !["resolved", "closed", "monitoring"].includes(inc.status)) return null;
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <FileText className="h-3.5 w-3.5" /> Start postmortem
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Start postmortem"
        description="Creates a draft pre-filled from the incident, its timeline and evidence."
        footer={
          <Button loading={create.isPending} onClick={() => create.mutate()}>
            Create draft
          </Button>
        }
      >
        <Checkbox
          label="Use the AI assistant to draft summary, hypotheses and lessons (every statement cites evidence; you edit before review)"
          checked={useAi}
          onChange={(e) => setUseAi(e.target.checked)}
        />
      </Dialog>
    </>
  );
}

function ServicesCard({ inc }: { inc: Incident }) {
  const { orgId, base, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const services = useServices();
  const [open, setOpen] = useState(false);
  const [sid, setSid] = useState("");
  const [role, setRole] = useState<"primary" | "impacted" | "suspected">("impacted");
  const path = { org_id: orgId, incident_id: inc.id };
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/services", { params: { path }, body: { service_id: sid, role } })),
    onSuccess: (d) => {
      setOpen(false);
      setSid("");
      done(d);
    },
  });
  const remove = useMutation({
    mutationFn: (service_id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/incidents/{incident_id}/services/{service_id}", { params: { path: { ...path, service_id } } })),
    onSuccess: (d) => done(d),
  });
  const canWrite = can(P.INCIDENTS_WRITE);
  return (
    <Card>
      <CardHeader
        title="Services"
        actions={
          canWrite && (
            <Button size="sm" variant="ghost" onClick={() => setOpen(true)} aria-label="Add service to incident">
              <Plus className="h-3.5 w-3.5" />
            </Button>
          )
        }
      />
      {inc.services?.length ? (
        <ul className="divide-y divide-border text-sm">
          {inc.services.map((s) => (
            <li key={s.service_id} className="flex items-center gap-2 px-4 py-2">
              <Link href={`${base}/services/${s.service_id}`} className="font-medium text-primary hover:underline">
                {s.display_name || s.name}
              </Link>
              <Badge>{s.role}</Badge>
              <StatusBadge status={s.status} />
              {canWrite && (
                <Button size="icon" variant="ghost" className="ml-auto h-7 w-7" aria-label={`Remove ${s.name}`} onClick={() => remove.mutate(s.service_id)}>
                  <X className="h-3.5 w-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-4 py-3 text-sm text-fg-muted">No services attached.</p>
      )}
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Attach service"
        footer={
          <Button disabled={!sid} loading={add.isPending} onClick={() => add.mutate()}>
            Attach
          </Button>
        }
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Service">
            {(p) => (
              <Select {...p} value={sid} onChange={(e) => setSid(e.target.value)}>
                <option value="">Select…</option>
                {services.data
                  ?.filter((s) => !inc.services?.some((x) => x.service_id === s.id))
                  .map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
              </Select>
            )}
          </Field>
          <Field label="Role">
            {(p) => (
              <Select {...p} value={role} onChange={(e) => setRole(e.target.value as typeof role)}>
                <option value="primary">primary</option>
                <option value="impacted">impacted</option>
                <option value="suspected">suspected</option>
              </Select>
            )}
          </Field>
        </div>
      </Dialog>
    </Card>
  );
}

function OverviewTab({ inc }: { inc: Incident }) {
  const { base } = useOrg();
  const m = inc.metrics ?? {};
  return (
    <div className="grid gap-5 xl:grid-cols-3">
      <div className="space-y-5 xl:col-span-2">
        <Card>
          <CardHeader title="Summary" />
          <CardBody className="space-y-3 text-sm">
            <p className="whitespace-pre-wrap">{inc.description || <span className="text-fg-muted">No description.</span>}</p>
            <Kv
              items={[
                ["Impact", inc.impact_summary || "—"],
                ["Root cause", inc.root_cause_summary || "—"],
                ["Resolution", inc.resolution_summary || "—"],
              ]}
            />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title={`Alerts (${inc.alert_count ?? 0})`} actions={<Link className="text-sm text-primary hover:underline" href={`${base}/alerts?incident=${inc.id}`}>Open in alert center</Link>} />
          {inc.alerts?.length ? (
            <ul className="divide-y divide-border text-sm">
              {inc.alerts.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-2 px-4 py-2">
                  <SeverityBadge severity={a.severity} />
                  <StatusBadge status={a.status} />
                  <span className="min-w-0 flex-1">{a.title}</span>
                  <span className="text-xs text-fg-muted">
                    {a.service_name ?? "—"} · ×{a.occurrence_count} · {timeAgo(a.last_seen_at)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-4 py-3 text-sm text-fg-muted">No alerts attached.</p>
          )}
        </Card>
      </div>
      <div className="space-y-5">
        <Card>
          <CardHeader title="Response metrics" />
          <CardBody>
            <Kv
              items={[
                ["Time to detect", secs(m.time_to_detect_seconds)],
                ["Time to acknowledge", secs(m.time_to_acknowledge_seconds)],
                ["Time to identify", secs(m.time_to_identify_seconds)],
                ["Time to mitigate", secs(m.time_to_mitigate_seconds)],
                ["Time to resolve", secs(m.time_to_resolve_seconds)],
              ]}
            />
          </CardBody>
        </Card>
        <ServicesCard inc={inc} />
      </div>
    </div>
  );
}

export default function IncidentPage({ params }: { params: Promise<{ incidentId: string }> }) {
  const { incidentId } = use(params);
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const q = useQuery({
    queryKey: ["incident", orgId, incidentId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
    refetchInterval: 15_000,
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const inc = q.data;
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link href={`${base}/incidents`} className="hover:underline">
            Incidents
          </Link>
        }
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-fg-muted">#{inc.number}</span> {inc.title}
          </span>
        }
        description={
          <span className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={inc.severity} />
            <StatusBadge status={inc.status} />
            {inc.customer_impact && <Badge tone="danger">customer impact</Badge>}
            {inc.escalation_level > 0 && <Badge tone="warning">escalation level {inc.escalation_level}</Badge>}
            <span>
              Started {fmtDate(inc.started_at)} · source {inc.source}
            </span>
          </span>
        }
        actions={
          <>
            <EditIncidentButton inc={inc} />
            <EscalateButton inc={inc} />
            <HandoverButton inc={inc} />
            <PostmortemButton inc={inc} />
          </>
        }
      />
      <Card className="mb-5">
        <CardBody className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <StatusControl inc={inc} />
          </div>
          <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3 lg:min-w-[560px]">
            <div>
              <p className="mb-1 text-xs text-fg-muted">Severity</p>
              <SeverityControl inc={inc} />
            </div>
            <div>
              <p className="mb-1 text-xs text-fg-muted">Owner</p>
              <PersonSelect inc={inc} role="owner" />
            </div>
            <div>
              <p className="mb-1 text-xs text-fg-muted">Commander</p>
              <PersonSelect inc={inc} role="commander" />
            </div>
          </div>
        </CardBody>
      </Card>
      <Tabs
        value={url.get("tab") || "overview"}
        onValueChange={(v) => url.set({ tab: v === "overview" ? null : v })}
        tabs={[
          { value: "overview", label: "Overview", content: <OverviewTab inc={inc} /> },
          {
            value: "timeline",
            label: "Timeline & notes",
            content: (
              <div className="grid gap-5 xl:grid-cols-2">
                <TimelinePanel incidentId={inc.id} />
                <NotesPanel incidentId={inc.id} />
              </div>
            ),
          },
          { value: "correlation", label: "Correlation", content: <CorrelationPanel incidentId={inc.id} /> },
          { value: "evidence", label: "Evidence", content: <EvidencePanel incidentId={inc.id} /> },
          { value: "ai", label: "AI assistant", content: <AiPanel incidentId={inc.id} /> },
          { value: "actions", label: "Actions", content: <IncidentActionsPanel incidentId={inc.id} /> },
          {
            value: "knowledge",
            label: "Runbooks & similar",
            content: (
              <div className="grid gap-5 xl:grid-cols-2">
                <RunbooksPanel incidentId={inc.id} />
                <RelatedPanel incidentId={inc.id} />
              </div>
            ),
          },
        ]}
      />
    </>
  );
}

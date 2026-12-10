"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { toast } from "sonner";
import { ActionResult, ActionReviewButtons, ActionSummary, ProposeActionButton } from "@/components/actions/actions";
import { Refs } from "@/components/incidents/correlation";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, Query } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

export function RunbooksPanel({ incidentId }: { incidentId: string }) {
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const [viewing, setViewing] = useState<S<"RunbookOut"> | null>(null);
  const key = ["incident-runbooks", orgId, incidentId];
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/runbooks", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
  });
  const link = useMutation({
    mutationFn: (r: S<"Recommendation">) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/runbooks", {
          params: { path: { org_id: orgId, incident_id: incidentId } },
          body: { runbook_id: r.runbook.id, reason: r.reasons.join("; ").slice(0, 500) },
        }),
      ),
    onSuccess: (d) => {
      toast.success("Runbook linked to incident");
      qc.setQueryData(key, d);
    },
  });
  return (
    <Card>
      <CardHeader title="Runbooks" description="Recommended by service, signals and text match. Linked runbooks are recorded on the incident." />
      <Query q={q} empty={<EmptyState title="No matching runbooks" action={<Link className="text-sm text-primary hover:underline" href={`${base}/runbooks`}>Browse runbooks</Link>} />}>
        {(rows) => (
          <ul className="divide-y divide-border">
            {rows.map((r) => (
              <li key={r.runbook.id} className="flex flex-wrap items-start gap-3 px-4 py-3 text-sm">
                <div className="min-w-0 flex-1">
                  <button className="font-medium text-primary hover:underline" onClick={() => setViewing(r.runbook)}>
                    {r.runbook.title}
                  </button>
                  {r.linked && <Badge tone="success" className="ml-2">linked</Badge>}
                  <p className="text-fg-muted">{r.reasons.join(" · ")}</p>
                  <Refs refs={r.evidence_refs} />
                </div>
                <span className="text-xs text-fg-muted">score {r.score.toFixed(2)}</span>
                {!r.linked && can(P.INCIDENTS_WRITE) && (
                  <Button size="sm" variant="secondary" loading={link.isPending && link.variables?.runbook.id === r.runbook.id} onClick={() => link.mutate(r)}>
                    Link
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Query>
      <Dialog open={!!viewing} onOpenChange={(o) => !o && setViewing(null)} wide title={viewing?.title ?? ""} description={viewing?.summary}>
        <div className="prose-runbook text-sm">
          <ReactMarkdown>{viewing?.content ?? ""}</ReactMarkdown>
        </div>
      </Dialog>
    </Card>
  );
}

export function RelatedPanel({ incidentId }: { incidentId: string }) {
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const key = ["related", orgId, incidentId];
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/related", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
  });
  const link = useMutation({
    mutationFn: (r: S<"RelatedIncident">) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/related", {
          params: { path: { org_id: orgId, incident_id: incidentId } },
          body: { related_incident_id: r.id, reason: r.reasons.join("; ").slice(0, 500) },
        }),
      ),
    onSuccess: (d) => {
      toast.success("Incidents linked");
      qc.setQueryData(key, d);
    },
  });
  return (
    <Card>
      <CardHeader title="Similar incidents" description="Past incidents sharing services, signals or wording" />
      <Query q={q} empty={<EmptyState title="No similar incidents found" />}>
        {(rows) => (
          <ul className="divide-y divide-border">
            {rows.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-2 px-4 py-3 text-sm">
                <SeverityBadge severity={r.severity} />
                <Link href={`${base}/incidents/${r.id}`} className="font-medium text-primary hover:underline">
                  #{r.number} {r.title}
                </Link>
                <StatusBadge status={r.status} />
                {r.linked && <Badge tone="success">linked</Badge>}
                <span className="text-xs text-fg-muted">{timeAgo(r.started_at)}</span>
                <span className="w-full text-xs text-fg-muted">
                  {r.reasons.join(" · ")} · score {r.score.toFixed(2)}
                </span>
                {!r.linked && can(P.INCIDENTS_WRITE) && (
                  <Button size="sm" variant="secondary" onClick={() => link.mutate(r)}>
                    Link as related
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Query>
    </Card>
  );
}

export function IncidentActionsPanel({ incidentId }: { incidentId: string }) {
  const { orgId } = useOrg();
  const [open, setOpen] = useState<S<"ActionOut"> | null>(null);
  const q = useQuery({
    queryKey: ["actions", orgId, { incidentId }],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/actions", { params: { path: { org_id: orgId }, query: { incident_id: incidentId, limit: 100 } } })),
    refetchInterval: (query) => (query.state.data?.items.some((a) => ["approved", "executing"].includes(a.status)) ? 3000 : 20_000),
  });
  return (
    <Card>
      <CardHeader title="Diagnostics & remediation" description="Every action is logged; remediations require four-eyes approval." actions={<ProposeActionButton incidentId={incidentId} />} />
      <Query q={q} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No actions yet" description="Run a diagnostic or propose a remediation from the catalogue." />}>
        {(page) => (
          <ul className="divide-y divide-border">
            {page.items.map((a) => (
              <li key={a.id} className="space-y-2 px-4 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <button className="font-mono font-medium text-primary hover:underline" onClick={() => setOpen(a)}>
                    {a.action_type}
                  </button>
                  <Badge tone={a.category === "remediation" ? "warning" : "info"}>{a.category}</Badge>
                  {a.mode !== "read_only" && <Badge tone={a.mode === "sandbox" ? "danger" : "primary"}>{a.mode}</Badge>}
                  <StatusBadge status={a.status} />
                  <span className="text-xs text-fg-muted">
                    {a.proposed_by_label} · {fmtDate(a.created_at)}
                  </span>
                </div>
                {a.outcome_summary && <p className="text-fg-muted">{a.outcome_summary}</p>}
                <ActionReviewButtons action={a} />
              </li>
            ))}
          </ul>
        )}
      </Query>
      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)} wide title={open?.action_type ?? ""}>
        {open && (
          <div className="space-y-4">
            <ActionSummary action={open} />
            <ActionResult action={open} />
          </div>
        )}
      </Dialog>
    </Card>
  );
}

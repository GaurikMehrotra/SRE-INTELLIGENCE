"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Network } from "lucide-react";
import { useEffect } from "react";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Kv } from "@/components/ui/page";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/states";
import { api, ApiError, unwrap } from "@/lib/api/client";
import { loose } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

type Candidate = { service: string; kind: string; score: number; rationale: string[] | string; supporting_refs: string[]; contradicting_refs: string[] };
type Detail = { detail: string; refs?: string[]; service?: string; kind?: string };
type Sufficiency = { sufficient: boolean; confidence: string; reasons: string[]; evidence_kinds: string[] };
type TL = { at: string; kind: string; ref: string; service: string | null; title: string };

export function Refs({ refs }: { refs: string[] | undefined }) {
  if (!refs?.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {refs.map((r) => (
        <a key={r} href={`#evidence-${r}`} className="rounded bg-primary/10 px-1.5 font-mono text-xs text-primary hover:underline">
          {r}
        </a>
      ))}
    </span>
  );
}

export function useLatestCorrelation(incidentId: string) {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["correlation", orgId, incidentId],
    queryFn: async () => {
      try {
        return await unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/correlation", { params: { path: { org_id: orgId, incident_id: incidentId } } }));
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
    refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 3000 : false),
  });
}

export function CorrelationPanel({ incidentId }: { incidentId: string }) {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const q = useLatestCorrelation(incidentId);
  const run = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/correlate", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
    onSuccess: (r) => {
      qc.setQueryData(["correlation", orgId, incidentId], r);
      qc.invalidateQueries({ queryKey: ["timeline", orgId, incidentId] });
    },
  });
  const r = q.data;
  const busy = r && ["queued", "running"].includes(r.status);
  // Correlation writes evidence; refresh it once a run finishes.
  const finished = r?.status === "succeeded" ? r.id : null;
  useEffect(() => {
    if (finished) qc.invalidateQueries({ queryKey: ["evidence", orgId, incidentId] });
  }, [finished, qc, orgId, incidentId]);
  const action = can(P.INCIDENTS_WRITE) && (
    <Button size="sm" onClick={() => run.mutate()} loading={run.isPending || !!busy}>
      <Network className="h-3.5 w-3.5" /> {r ? "Re-run correlation" : "Run correlation"}
    </Button>
  );
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!r)
    return (
      <Card>
        <CardHeader title="Correlation" actions={action} />
        <EmptyState
          title="Correlation has not run"
          description="Correlation gathers metrics, logs, traces, deployments and dependency changes around the incident window, then ranks candidate causes deterministically."
        />
      </Card>
    );
  const cands = loose<Candidate[]>(r.candidate_causes);
  const gaps = loose<Detail[]>(r.gaps);
  const contra = loose<Detail[]>(r.contradictions);
  const suff = loose<Sufficiency>(r.sufficiency);
  const tl = loose<TL[]>(r.timeline);
  const stats = loose<{ evidence?: number; anomalous?: number; by_kind?: Record<string, number> }>(r.stats);
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              Correlation <StatusBadge status={r.status} />
            </span>
          }
          description={`Trigger: ${r.trigger} · window ${fmtDate(r.window_start)} – ${fmtDate(r.window_end)}${r.duration_ms != null ? ` · ${r.duration_ms} ms` : ""}`}
          actions={action}
        />
        <CardBody>
          {busy ? (
            <Spinner label="Correlating" />
          ) : r.status !== "succeeded" ? (
            <p role="alert" className="text-sm text-danger">
              {r.error ?? "Correlation failed."}
            </p>
          ) : (
            <Kv
              items={[
                [
                  "Evidence sufficiency",
                  <span key="s" className="flex flex-wrap items-center gap-2">
                    <Badge tone={suff.sufficient ? "success" : "warning"}>{suff.sufficient ? "sufficient" : "insufficient"}</Badge>
                    <span className="text-fg-muted">confidence {suff.confidence}</span>
                  </span>,
                ],
                ["Why", suff.reasons?.length ? suff.reasons.join(" · ") : "—"],
                ["Anomaly onset", fmtDate(r.onset_at, true)],
                ["Services considered", r.services_considered.join(", ") || "—"],
                ["Evidence collected", `${stats.evidence ?? 0} items, ${stats.anomalous ?? 0} anomalous (${Object.entries(stats.by_kind ?? {}).map(([k, v]) => `${k} ${v}`).join(", ")})`],
              ]}
            />
          )}
        </CardBody>
      </Card>
      {r.status === "succeeded" && (
        <>
          <Card>
            <CardHeader title="Candidate causes" description="Ranked by deterministic scoring. These are leads to verify, not conclusions." />
            {cands.length === 0 ? (
              <EmptyState title="No candidate cause" description="The evidence does not point at a specific service or change." />
            ) : (
              <ol className="divide-y divide-border">
                {cands.map((c, i) => (
                  <li key={i} className="space-y-1 px-4 py-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold">#{i + 1}</span>
                      <span className="font-mono">{c.service}</span>
                      <Badge>{c.kind.replace(/_/g, " ")}</Badge>
                      <span className="text-fg-muted">score {c.score.toFixed(2)}</span>
                    </div>
                    {Array.isArray(c.rationale) ? (
                      <ul className="list-disc space-y-0.5 pl-5">
                        {c.rationale.map((r, j) => (
                          <li key={j}>{r}</li>
                        ))}
                      </ul>
                    ) : (
                      <p>{c.rationale}</p>
                    )}
                    <div className="flex flex-wrap gap-3 text-xs">
                      {c.supporting_refs.length > 0 && (
                        <span>
                          Supports: <Refs refs={c.supporting_refs} />
                        </span>
                      )}
                      {c.contradicting_refs.length > 0 && (
                        <span>
                          Contradicts: <Refs refs={c.contradicting_refs} />
                        </span>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>
          <div className="grid gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader title="Contradictions" />
              {contra.length === 0 ? (
                <p className="px-4 py-4 text-sm text-fg-muted">None found.</p>
              ) : (
                <ul className="divide-y divide-border text-sm">
                  {contra.map((c, i) => (
                    <li key={i} className="px-4 py-2.5">
                      {c.detail} <Refs refs={c.refs} />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card>
              <CardHeader title="Evidence gaps" description="Data that could not be collected or is missing" />
              {gaps.length === 0 ? (
                <p className="px-4 py-4 text-sm text-fg-muted">None.</p>
              ) : (
                <ul className="divide-y divide-border text-sm">
                  {gaps.map((g, i) => (
                    <li key={i} className="px-4 py-2.5">
                      {g.kind && <Badge className="mr-2">{g.kind}</Badge>}
                      {g.detail}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <Card>
            <CardHeader title="Correlated timeline" description="Anomalies, deployments and dependency changes in order" />
            {tl.length === 0 ? (
              <p className="px-4 py-4 text-sm text-fg-muted">No timed anomalies or changes.</p>
            ) : (
              <ol className="divide-y divide-border text-sm">
                {tl.map((t) => (
                  <li key={t.ref} className="flex flex-wrap items-center gap-2 px-4 py-2">
                    <time className="w-40 shrink-0 text-xs text-fg-muted">{fmtDate(t.at, true)}</time>
                    <Refs refs={[t.ref]} />
                    <Badge>{t.kind}</Badge>
                    {t.service && <span className="font-mono text-xs">{t.service}</span>}
                    <span className="min-w-0 flex-1">{t.title}</span>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

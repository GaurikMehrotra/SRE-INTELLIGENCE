"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader, Stat } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap, type S } from "@/lib/api/client";
import { loose, type RunSummary } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

export default function RunPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = use(params);
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const [detail, setDetail] = useState<S<"ResultOut"> | null>(null);
  const q = useQuery({
    queryKey: ["eval-run", orgId, runId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/runs/{run_id}", { params: { path: { org_id: orgId, run_id: runId } } })),
    refetchInterval: (query) => (query.state.data && ["queued", "running", "cancelling"].includes(query.state.data.status) ? 4000 : false),
  });
  const metrics = useQuery({
    queryKey: ["eval-metrics", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/metrics", { params: { path: { org_id: orgId } } })),
  });
  const cancel = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/evaluation/runs/{run_id}/cancel", { params: { path: { org_id: orgId, run_id: runId } } })),
    onSuccess: () => {
      toast.success("Cancellation requested");
      qc.invalidateQueries({ queryKey: ["eval-run", orgId, runId] });
      qc.invalidateQueries({ queryKey: ["eval-runs", orgId] });
    },
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const r = q.data;
  const s = loose<RunSummary>(r.summary);
  const cfg = loose<{ mode?: string; include_ai?: boolean }>(r.config);
  const active = ["queued", "running"].includes(r.status);
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link className="hover:underline" href={`${base}/evaluation`}>
            Evaluation
          </Link>
        }
        title={
          <span className="flex items-center gap-2">
            Run {r.id.slice(0, 8)} <StatusBadge status={r.status} />
          </span>
        }
        description={`${cfg.mode ?? "replay"}${cfg.include_ai ? " + AI" : ""} · dataset ${r.dataset_version} · created ${fmtDate(r.created_at)}`}
        actions={
          active &&
          can(P.EVALUATION_RUN) && (
            <ConfirmButton
              title="Cancel run?"
              description="Scenarios already finished keep their results."
              danger
              confirmLabel="Cancel run"
              loading={cancel.isPending}
              onConfirm={() => cancel.mutateAsync()}
              trigger={(open) => (
                <Button variant="danger" onClick={open}>
                  Cancel run
                </Button>
              )}
            />
          )
        }
      />
      {r.error && (
        <p role="alert" className="mb-4 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
          {r.error}
        </p>
      )}
      <div className="mb-5 grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Pass rate" value={s.pass_rate != null ? `${Math.round(s.pass_rate * 100)}%` : active ? "running…" : "—"} />
        <Stat label="Passed" value={s.passed ?? r.results.filter((x) => x.status === "passed").length} tone="success" />
        <Stat label="Failed" value={s.failed ?? r.results.filter((x) => x.status === "failed").length} tone={(s.failed ?? 0) > 0 ? "danger" : undefined} />
        <Stat label="Errors" value={s.errors ?? r.results.filter((x) => x.status === "error").length} tone={(s.errors ?? 0) > 0 ? "warning" : undefined} />
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Scenario results" description={active ? `${r.results.length} of ${r.scenario_ids.length || "all"} scenarios finished` : undefined} />
          {r.results.length === 0 ? (
            <EmptyState title={active ? "Waiting for the first scenario" : "No results"} />
          ) : (
            <Table label="Scenario results">
              <THead>
                <tr>
                  <Th>Scenario</Th>
                  <Th>Category</Th>
                  <Th>Status</Th>
                  <Th>Key metrics</Th>
                  <Th>Incident</Th>
                </tr>
              </THead>
              <tbody>
                {r.results.map((x) => (
                  <Tr key={x.id}>
                    <Td>
                      <button className="font-mono text-xs text-primary hover:underline" onClick={() => setDetail(x)}>
                        {x.scenario_id}
                      </button>
                    </Td>
                    <Td>
                      <Badge>{x.category}</Badge>
                    </Td>
                    <Td>
                      <StatusBadge status={x.status} />
                    </Td>
                    <Td className="text-xs">
                      {Object.entries(x.metrics ?? {})
                        .slice(0, 4)
                        .map(([k, v]) => `${k}=${typeof v === "number" ? Number(v.toFixed(3)) : String(v)}`)
                        .join(" · ")}
                    </Td>
                    <Td>
                      {x.incident_id ? (
                        <Link className="text-primary hover:underline" href={`${base}/incidents/${x.incident_id}`}>
                          Open
                        </Link>
                      ) : (
                        "—"
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Aggregate metrics" />
            <CardBody>
              <Kv
                items={(metrics.data ?? []).map((m) => [
                  <span key={m.key} title={`${m.aggregation}; ${m.higher_is_better ? "higher" : "lower"} is better`}>
                    {m.label}
                  </span>,
                  s.metrics?.[m.key] != null ? Number(s.metrics[m.key]).toFixed(3) : "—",
                ])}
              />
            </CardBody>
          </Card>
          {s.by_category && Object.keys(s.by_category).length > 0 && (
            <Card>
              <CardHeader title="By category" />
              <CardBody>
                <Kv items={Object.entries(s.by_category).map(([c, v]) => [c, `${v.passed}/${v.scenarios} passed`])} />
              </CardBody>
            </Card>
          )}
          {r.notes && (
            <Card>
              <CardHeader title="Notes" />
              <CardBody className="whitespace-pre-wrap text-sm">{r.notes}</CardBody>
            </Card>
          )}
        </div>
      </div>
      <Dialog open={!!detail} onOpenChange={(o) => !o && setDetail(null)} wide title={detail?.scenario_id ?? ""}>
        {detail && (
          <div className="space-y-3 text-sm">
            <Kv
              items={[
                ["Status", <StatusBadge key="s" status={detail.status} />],
                ["Started / finished", `${fmtDate(detail.started_at, true)} / ${fmtDate(detail.finished_at, true)}`],
              ]}
            />
            <h3 className="font-medium">Metrics</h3>
            <pre className="max-h-48 overflow-auto rounded bg-muted p-2 text-xs">{JSON.stringify(detail.metrics, null, 2)}</pre>
            <h3 className="font-medium">Details</h3>
            <pre className="max-h-96 overflow-auto rounded bg-muted p-2 text-xs">{JSON.stringify(detail.details, null, 2)}</pre>
          </div>
        )}
      </Dialog>
    </>
  );
}

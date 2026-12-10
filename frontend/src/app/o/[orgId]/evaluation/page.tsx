"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCompare, Play } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { SimpleBarChart } from "@/components/charts/bars";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { loose, type RunSummary } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";


function NewRun({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { orgId, base } = useOrg();
  const router = useRouter();
  const qc = useQueryClient();
  const datasets = useQuery({
    queryKey: ["eval-datasets", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/datasets", { params: { path: { org_id: orgId } } })),
  });
  const [version, setVersion] = useState("");
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [mode, setMode] = useState<"replay" | "live">("replay");
  const [includeAi, setIncludeAi] = useState(false);
  const [notes, setNotes] = useState("");
  const ds = datasets.data?.find((d) => d.version === version) ?? datasets.data?.[0];
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/evaluation/runs", {
          params: { path: { org_id: orgId } },
          body: { dataset_version: ds?.version, scenario_ids: scenarios, mode, include_ai: includeAi, notes },
        }),
      ),
    onSuccess: (r) => {
      toast.success("Evaluation run queued");
      qc.invalidateQueries({ queryKey: ["eval-runs", orgId] });
      onOpenChange(false);
      router.push(`${base}/evaluation/${r.id}`);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      wide
      title="New evaluation run"
      description="Replay mode runs correlation against recorded scenario fixtures. Live mode injects each scenario's fault into the sandbox demo stack and measures detection end to end; it takes minutes per scenario."
      footer={
        <Button loading={m.isPending} disabled={!ds} onClick={() => m.mutate()}>
          <Play className="h-4 w-4" /> Start run
        </Button>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Dataset">
            {(p) => (
              <Select {...p} value={ds?.version ?? ""} onChange={(e) => (setVersion(e.target.value), setScenarios([]))}>
                {datasets.data?.map((d) => (
                  <option key={d.version} value={d.version}>
                    {d.title} ({d.version})
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Mode">
            {(p) => (
              <Select {...p} value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
                <option value="replay">Replay (recorded fixtures)</option>
                <option value="live">Live (sandbox fault injection)</option>
              </Select>
            )}
          </Field>
        </div>
        <Checkbox label="Include AI analysis (consumes AI budget)" checked={includeAi} onChange={(e) => setIncludeAi(e.target.checked)} />
        {ds && (
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Scenarios (none selected = all {ds.scenarios.length})</legend>
            <div className="max-h-64 space-y-1 overflow-y-auto rounded-md border border-border p-2">
              {ds.scenarios.map((s) => (
                <label key={s.id} className="flex items-start gap-2 rounded px-1 py-1 text-sm hover:bg-muted">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={scenarios.includes(s.id)}
                    onChange={(e) => setScenarios(e.target.checked ? [...scenarios, s.id] : scenarios.filter((x) => x !== s.id))}
                  />
                  <span>
                    <span className="font-medium">{s.title}</span> <Badge>{s.category}</Badge> {s.should_abstain && <Badge tone="warning">expects abstention</Badge>}
                    <span className="block text-xs text-fg-muted">{s.description}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <Field label="Notes">{(p) => <Textarea {...p} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}</Field>
      </div>
    </Dialog>
  );
}

export default function EvaluationPage() {
  const { orgId, base, can } = useOrg();
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [cmp, setCmp] = useState<string[]>([]);
  const runs = useQuery({
    queryKey: ["eval-runs", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/runs", { params: { path: { org_id: orgId }, query: { limit: 100 } } })),
    refetchInterval: (q) => (q.state.data?.some((r) => ["queued", "running", "cancelling"].includes(r.status)) ? 5000 : false),
  });
  const metrics = useQuery({
    queryKey: ["eval-metrics", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/metrics", { params: { path: { org_id: orgId } } })),
  });
  const completed = runs.data?.filter((r) => r.status === "completed") ?? [];
  const trend = [...completed]
    .reverse()
    .slice(-15)
    .map((r) => ({ run: fmtDate(r.created_at).split(",")[0] + " " + r.id.slice(0, 4), pass_rate: Math.round((loose<RunSummary>(r.summary).pass_rate ?? 0) * 100) }));
  return (
    <>
      <PageHeader
        title="Evaluation"
        description="Measures detection, correlation and AI quality against labelled incident scenarios."
        actions={
          <>
            <Button variant="secondary" disabled={cmp.length !== 2} onClick={() => router.push(`${base}/evaluation/compare?base=${cmp[0]}&target=${cmp[1]}`)}>
              <GitCompare className="h-4 w-4" /> Compare selected ({cmp.length}/2)
            </Button>
            {can(P.EVALUATION_RUN) && (
              <Button onClick={() => setCreating(true)}>
                <Play className="h-4 w-4" /> New run
              </Button>
            )}
          </>
        }
      />
      {trend.length > 1 && (
        <Card className="mb-5">
          <CardHeader title="Pass rate over recent completed runs" />
          <CardBody>
            <SimpleBarChart data={trend} xKey="run" yKey="pass_rate" label="Pass rate per run (%)" format={(v) => `${v}%`} height={200} />
          </CardBody>
        </Card>
      )}
      <Card>
        <Query q={runs} loading={<TableSkeleton />} empty={<EmptyState title="No evaluation runs yet" description="Start a replay run to get baseline quality metrics." />}>
          {(rows) => (
            <Table label="Evaluation runs">
              <THead>
                <tr>
                  <Th>
                    <span className="sr-only">Select for comparison</span>
                  </Th>
                  <Th>Run</Th>
                  <Th>Status</Th>
                  <Th>Mode</Th>
                  <Th>Dataset</Th>
                  <Th>Scenarios</Th>
                  <Th>Pass rate</Th>
                  {metrics.data?.slice(0, 3).map((m) => (
                    <Th key={m.key}>{m.label}</Th>
                  ))}
                </tr>
              </THead>
              <tbody>
                {rows.map((r) => {
                  const s = loose<RunSummary>(r.summary);
                  const cfg = loose<{ mode?: string; include_ai?: boolean }>(r.config);
                  return (
                    <Tr key={r.id}>
                      <Td>
                        <input
                          type="checkbox"
                          aria-label={`Compare run ${r.id.slice(0, 8)}`}
                          disabled={r.status !== "completed" || (cmp.length >= 2 && !cmp.includes(r.id))}
                          checked={cmp.includes(r.id)}
                          onChange={(e) => setCmp(e.target.checked ? [...cmp, r.id] : cmp.filter((x) => x !== r.id))}
                        />
                      </Td>
                      <Td>
                        <Link className="text-primary hover:underline" href={`${base}/evaluation/${r.id}`}>
                          {fmtDate(r.created_at)}
                        </Link>
                        {r.notes && <p className="max-w-xs truncate text-xs text-fg-muted">{r.notes}</p>}
                      </Td>
                      <Td>
                        <StatusBadge status={r.status} />
                      </Td>
                      <Td>
                        {cfg.mode ?? "replay"}
                        {cfg.include_ai ? " + AI" : ""}
                      </Td>
                      <Td>{r.dataset_version}</Td>
                      <Td>{s.scenarios ?? r.scenario_ids.length ?? "—"}</Td>
                      <Td>{s.pass_rate != null ? `${Math.round(s.pass_rate * 100)}% (${s.passed}/${s.scenarios})` : "—"}</Td>
                      {metrics.data?.slice(0, 3).map((m) => (
                        <Td key={m.key}>{s.metrics?.[m.key] != null ? Number(s.metrics[m.key]).toFixed(3) : "—"}</Td>
                      ))}
                    </Tr>
                  );
                })}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
      {creating && <NewRun open onOpenChange={setCreating} />}
    </>
  );
}

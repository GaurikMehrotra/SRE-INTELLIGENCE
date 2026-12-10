"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

const fmt = (v: number | null | undefined) => (v == null ? "—" : Number(v.toFixed(4)).toString());

function Compare() {
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const b = url.get("base");
  const t = url.get("target");
  const q = useQuery({
    queryKey: ["eval-compare", orgId, b, t],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/evaluation/runs/compare", { params: { path: { org_id: orgId }, query: { base: b, target: t } } })),
    enabled: !!b && !!t,
  });
  if (!b || !t) return <EmptyState title="Pick two completed runs to compare" action={<Link className="text-primary underline" href={`${base}/evaluation`}>Back to runs</Link>} />;
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link className="hover:underline" href={`${base}/evaluation`}>
            Evaluation
          </Link>
        }
        title="Compare runs"
        description={q.data ? `Base ${fmtDate(q.data.base.created_at)} → target ${fmtDate(q.data.target.created_at)}` : undefined}
      />
      <Query q={q}>
        {(c) => (
          <div className="grid gap-5 xl:grid-cols-2">
            <Card>
              <CardHeader title="Metrics" />
              <Table label="Metric comparison">
                <THead>
                  <tr>
                    <Th>Metric</Th>
                    <Th>Base</Th>
                    <Th>Target</Th>
                    <Th>Δ</Th>
                    <Th>Verdict</Th>
                  </tr>
                </THead>
                <tbody>
                  {c.metrics.map((m) => (
                    <Tr key={m.metric}>
                      <Td>{m.label}</Td>
                      <Td>{fmt(m.base)}</Td>
                      <Td>{fmt(m.target)}</Td>
                      <Td>{m.delta == null ? "—" : `${m.delta > 0 ? "+" : ""}${fmt(m.delta)}`}</Td>
                      <Td>
                        <Badge tone={m.verdict === "better" ? "success" : m.verdict === "worse" ? "danger" : "neutral"}>{m.verdict}</Badge>
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            </Card>
            <Card>
              <CardHeader title="Scenario outcome changes" />
              {c.scenarios.length === 0 ? (
                <p className="px-4 py-4 text-sm text-fg-muted">No scenario changed outcome.</p>
              ) : (
                <Table label="Scenario changes">
                  <THead>
                    <tr>
                      <Th>Scenario</Th>
                      <Th>Base</Th>
                      <Th>Target</Th>
                    </tr>
                  </THead>
                  <tbody>
                    {c.scenarios.map((s) => (
                      <Tr key={s.scenario_id}>
                        <Td className="font-mono text-xs">{s.scenario_id}</Td>
                        <Td>{s.base ?? "—"}</Td>
                        <Td>{s.target ?? "—"}</Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Card>
          </div>
        )}
      </Query>
    </>
  );
}

export default function ComparePage() {
  return (
    <Suspense>
      <Compare />
    </Suspense>
  );
}

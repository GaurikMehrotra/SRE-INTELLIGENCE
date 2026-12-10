"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Meter, SimpleBarChart } from "@/components/charts/bars";
import { Card, CardBody, CardHeader, Stat } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { loose } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, fmtNumber, fmtUsd } from "@/lib/utils";

type Day = { day: string; requests: number; tokens: number; cost_usd: number };

export default function UsagePage() {
  const { orgId, base, can } = useOrg();
  const q = useQuery({ queryKey: ["usage", orgId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/usage", { params: { path: { org_id: orgId } } })) });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const u = q.data;
  const daily = loose<Day[]>(u.ai_daily).map((d) => ({ ...d, label: d.day.slice(5) }));
  const total = Object.values(u.ai_requests_by_status).reduce((a, b) => a + b, 0);
  return (
    <>
      <PageHeader
        title="Usage & quotas"
        description={`Current billing period since ${fmtDate(u.period_start)}`}
        actions={
          can(P.ORG_UPDATE) && (
            <Link className="text-sm text-primary hover:underline" href={`${base}/settings?tab=quotas`}>
              Edit quotas
            </Link>
          )
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="AI requests" value={fmtNumber(total)} hint={Object.entries(u.ai_requests_by_status).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"} />
        <Stat label="AI tokens" value={fmtNumber(u.ai_tokens)} hint={`of ${fmtNumber(u.ai_token_budget)} budget`} />
        <Stat label="AI cost" value={fmtUsd(u.ai_cost_usd)} hint={`of ${fmtUsd(u.ai_cost_budget_usd)} budget`} />
        <Stat
          label="Abstentions"
          value={fmtNumber(u.ai_requests_by_status.abstained ?? 0)}
          hint="Requests where the assistant declined for lack of evidence"
        />
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="AI usage per day" />
          <CardBody>
            {daily.length === 0 ? (
              <EmptyState title="No AI usage this period" />
            ) : (
              <div className="grid gap-6 lg:grid-cols-2">
                <div>
                  <h3 className="mb-1 text-sm font-medium">Tokens</h3>
                  <SimpleBarChart data={daily} xKey="label" yKey="tokens" label="AI tokens per day" format={(v) => fmtNumber(v)} />
                </div>
                <div>
                  <h3 className="mb-1 text-sm font-medium">Cost (USD)</h3>
                  <SimpleBarChart data={daily} xKey="label" yKey="cost_usd" label="AI cost per day" format={(v) => `$${v.toFixed(2)}`} color="var(--chart-2)" />
                </div>
              </div>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Budgets & limits" />
          <CardBody className="space-y-4">
            <Meter label="AI tokens" used={u.ai_tokens} limit={u.ai_token_budget} format={(n) => fmtNumber(n)} />
            <Meter label="AI cost" used={u.ai_cost_usd} limit={u.ai_cost_budget_usd} format={fmtUsd} />
            {Object.entries(u.counts).map(([k, v]) => (
              <Meter key={k} label={k.replace(/_/g, " ")} used={v} limit={u.limits[k] ?? 0} />
            ))}
          </CardBody>
        </Card>
        <Card className="xl:col-span-3">
          <CardHeader title="AI requests by purpose" />
          <CardBody>
            {Object.keys(u.ai_requests_by_purpose).length === 0 ? (
              <p className="text-sm text-fg-muted">No requests yet.</p>
            ) : (
              <SimpleBarChart
                data={Object.entries(u.ai_requests_by_purpose).map(([purpose, n]) => ({ purpose, requests: n }))}
                xKey="purpose"
                yKey="requests"
                label="AI requests by purpose"
                height={200}
              />
            )}
          </CardBody>
        </Card>
      </div>
    </>
  );
}

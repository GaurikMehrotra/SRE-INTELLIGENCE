"use client";

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { SimpleBarChart } from "@/components/charts/bars";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader, Stat } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { loose } from "@/lib/hooks";
import { SEVERITIES } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDuration, fmtNumber, fmtUsd, timeAgo } from "@/lib/utils";

type OpenIncident = { id: string; number: number; title: string; severity: string; status: string; started_at: string };
type Deploy = { id: string; service: string; version: string; previous_version: string | null; status: string; started_at: string };
type AI = { enabled: boolean; provider: string; model: string; month_tokens_used: number; month_tokens_budget: number; month_cost_usd: number; month_cost_budget_usd: number };

export default function OverviewPage() {
  const { orgId, base } = useOrg();
  const q = useQuery({
    queryKey: ["overview", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/overview", { params: { path: { org_id: orgId } } })),
    refetchInterval: 30_000,
  });
  const header = (
    <PageHeader
      title="Overview"
      description={q.data ? `Live state of your estate · updated ${timeAgo(q.data.generated_at)}` : "Live state of your estate"}
      actions={
        <Button variant="secondary" size="sm" onClick={() => q.refetch()} loading={q.isFetching}>
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </Button>
      }
    />
  );
  if (q.isPending)
    return (
      <>
        {header}
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      </>
    );
  if (q.error)
    return (
      <>
        {header}
        <ErrorState error={q.error} retry={() => q.refetch()} />
      </>
    );
  const d = q.data;
  const open = loose<OpenIncident[]>(d.open_incidents);
  const deploys = loose<Deploy[]>(d.recent_deployments);
  const ai = loose<AI>(d.ai);
  const svc = d.services;
  const sevData = SEVERITIES.map((s) => ({ severity: s, incidents: d.incidents_by_severity[s] ?? 0, alerts: d.alerts_by_severity[s] ?? 0 }));
  return (
    <>
      {header}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Link href={`${base}/incidents?open_only=1`}>
          <Stat label="Open incidents" value={open.length} tone={open.some((i) => i.severity === "SEV-1") ? "danger" : undefined} hint={`${d.incidents_30d} in the last 30 days`} />
        </Link>
        <Link href={`${base}/alerts?status=firing`}>
          <Stat label="Alerts firing" value={d.alerts_firing} tone={d.alerts_firing ? "warning" : undefined} />
        </Link>
        <Link href={`${base}/services`}>
          <Stat
            label="Services degraded / down"
            value={`${svc.degraded ?? 0} / ${svc.down ?? 0}`}
            tone={svc.down ? "danger" : svc.degraded ? "warning" : undefined}
            hint={`${svc.total ?? 0} services · ${svc.healthy ?? 0} healthy · ${svc.unknown ?? 0} unknown`}
          />
        </Link>
        <Link href={`${base}/actions?status=pending_approval`}>
          <Stat label="Actions awaiting approval" value={d.pending_actions} tone={d.pending_actions ? "warning" : undefined} />
        </Link>
        <Stat label="MTTA (30d)" value={fmtDuration(d.mtta_minutes_30d)} hint="Detection → acknowledgement" />
        <Stat label="MTTR (30d)" value={fmtDuration(d.mttr_minutes_30d)} hint="Start → resolution" />
        <Link href={`${base}/follow-ups?overdue=1`}>
          <Stat label="Overdue follow-ups" value={d.overdue_follow_ups} tone={d.overdue_follow_ups ? "danger" : undefined} />
        </Link>
        <Stat
          label="AI this month"
          value={ai.enabled ? fmtUsd(ai.month_cost_usd) : "Disabled"}
          hint={ai.enabled ? `${fmtNumber(ai.month_tokens_used)} / ${fmtNumber(ai.month_tokens_budget)} tokens · ${ai.provider}/${ai.model}` : "No AI provider configured"}
        />
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Open incidents" actions={<Link className="text-sm text-primary hover:underline" href={`${base}/incidents`}>View all</Link>} />
          {open.length === 0 ? (
            <EmptyState title="No open incidents" description="Incidents created from alerts or by responders appear here." />
          ) : (
            <ul className="divide-y divide-border">
              {open.map((i) => (
                <li key={i.id}>
                  <Link href={`${base}/incidents/${i.id}`} className="flex flex-wrap items-center gap-3 px-4 py-3 hover:bg-muted/50">
                    <SeverityBadge severity={i.severity} />
                    <span className="text-sm text-fg-muted">#{i.number}</span>
                    <span className="min-w-0 flex-1 truncate font-medium">{i.title}</span>
                    <StatusBadge status={i.status} />
                    <span className="text-xs text-fg-muted">{timeAgo(i.started_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <CardHeader title="Open incidents & firing alerts by severity" />
          <CardBody>
            <SimpleBarChart data={sevData} xKey="severity" yKey="incidents" label="Open incidents by severity" height={150} />
            <SimpleBarChart data={sevData} xKey="severity" yKey="alerts" label="Firing alerts by severity" height={150} color="var(--chart-2)" />
          </CardBody>
        </Card>
        <Card className="xl:col-span-2">
          <CardHeader title="Recent deployments" />
          {deploys.length === 0 ? (
            <EmptyState title="No deployments recorded" description="Send deployment events via a deployment webhook integration or the API." />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {deploys.map((dp) => (
                <li key={dp.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                  <span className="font-medium">{dp.service}</span>
                  <span className="font-mono text-xs text-fg-muted">
                    {dp.previous_version ? `${dp.previous_version} → ` : ""}
                    {dp.version}
                  </span>
                  <StatusBadge status={dp.status} />
                  <span className="ml-auto text-xs text-fg-muted">{timeAgo(dp.started_at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <CardHeader title="Telemetry & integrations" actions={<Link className="text-sm text-primary hover:underline" href={`${base}/integrations`}>Manage</Link>} />
          <ul className="divide-y divide-border text-sm">
            {d.integrations.map((s) => (
              <li key={s.kind} className="flex items-start justify-between gap-3 px-4 py-2.5">
                <div className="min-w-0">
                  <p className="font-medium">{s.kind}</p>
                  <p className="truncate text-xs text-fg-muted" title={s.detail}>
                    {s.detail}
                  </p>
                </div>
                <Badge tone={s.source === "not_configured" ? "warning" : s.source === "integration" ? "success" : "info"}>{s.source.replace(/_/g, " ")}</Badge>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}

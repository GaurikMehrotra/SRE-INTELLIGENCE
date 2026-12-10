"use client";

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { Suspense } from "react";
import { TimeSeriesChart } from "@/components/charts/timeseries";
import { RangeSelect, ServicePicker } from "@/components/telemetry/filters";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Checkbox, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { RANGES, rangeToWindow, useTelemetryCatalog, useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";

function Metrics() {
  const { orgId } = useOrg();
  const url = useUrlState();
  const catalog = useTelemetryCatalog();
  const signal = url.get("signal") || "error_rate";
  const range = url.get("range") || "1h";
  const services = url.getAll("service");
  const live = url.get("live") === "1";
  const minutes = RANGES.find((r) => r.value === range)?.minutes ?? 60;
  const step = Math.min(3600, Math.max(15, Math.round((minutes * 60) / 120)));
  const q = useQuery({
    queryKey: ["metrics", orgId, signal, range, services],
    queryFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/telemetry/metrics/query", {
          params: { path: { org_id: orgId } },
          body: { ...rangeToWindow(range), services, signal, step_seconds: step, window_seconds: Math.max(60, Math.min(3600, step * 2)) },
        }),
      ),
    refetchInterval: live ? 30_000 : false,
  });
  const def = catalog.data?.find((s) => s.key === signal);
  return (
    <>
      <PageHeader title="Metrics explorer" description="Golden signals from Prometheus, scoped to this organisation's telemetry tenant." />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <Select aria-label="Signal" className="w-64" value={signal} onChange={(e) => url.set({ signal: e.target.value })}>
            {catalog.data?.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </Select>
          <ServicePicker value={services} onChange={(v) => url.set({ service: v })} />
          <RangeSelect value={range} onChange={(v) => url.set({ range: v })} />
          <Checkbox label="Auto-refresh" checked={live} onChange={(e) => url.set({ live: e.target.checked ? "1" : null })} />
          <Button size="sm" variant="secondary" className="ml-auto" loading={q.isFetching} onClick={() => q.refetch()}>
            <RefreshCw className="h-3.5 w-3.5" /> Run
          </Button>
        </div>
        <CardHeader title={def?.label ?? signal} description={def ? `${def.description} · unit ${def.unit} · ${def.higher_is_worse ? "higher is worse" : "lower is worse"}` : undefined} />
        <CardBody>
          {q.isPending ? (
            <Spinner label="Querying Prometheus" />
          ) : q.error ? (
            <ErrorState error={q.error} retry={() => q.refetch()} />
          ) : q.data.series.length === 0 ? (
            <EmptyState title="No data for this query" description="Check that services export metrics with the expected labels and that the Prometheus integration is healthy." />
          ) : (
            <>
              <TimeSeriesChart
                label={`${q.data.label} over ${range}`}
                unit={q.data.unit}
                height={360}
                series={q.data.series.map((s) => ({ name: s.labels.service ?? Object.values(s.labels).join(" ") ?? "series", points: s.points }))}
              />
              <details className="mt-3 text-xs">
                <summary className="cursor-pointer text-fg-muted">PromQL</summary>
                <pre className="mt-1 overflow-x-auto rounded bg-muted p-2">{q.data.query}</pre>
              </details>
            </>
          )}
        </CardBody>
      </Card>
    </>
  );
}

export default function MetricsPage() {
  return (
    <Suspense>
      <Metrics />
    </Suspense>
  );
}

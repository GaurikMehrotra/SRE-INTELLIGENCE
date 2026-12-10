"use client";

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { RangeSelect, ServicePicker } from "@/components/telemetry/filters";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { rangeToWindow, useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { cn } from "@/lib/utils";

type Sev = NonNullable<S<"LogQuery">["severities"]>[number];
const SEVS: Sev[] = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"];
const SEV_TONE: Record<string, string> = { ERROR: "text-danger", FATAL: "text-danger font-semibold", WARN: "text-warning", INFO: "text-info" };

function Logs() {
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const [expanded, setExpanded] = useState<number | null>(null);
  const params = {
    range: url.get("range") || "1h",
    services: url.getAll("service"),
    severities: url.getAll("severity") as Sev[],
    text: url.get("text"),
    trace_id: url.get("trace_id"),
    limit: Number(url.get("limit") || 200),
    direction: (url.get("direction") || "backward") as "backward" | "forward",
  };
  const [text, setText] = useState(params.text);
  const [traceId, setTraceId] = useState(params.trace_id);
  const q = useQuery({
    queryKey: ["logs", orgId, params],
    queryFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/telemetry/logs/query", {
          params: { path: { org_id: orgId } },
          body: {
            ...rangeToWindow(params.range),
            services: params.services,
            severities: params.severities.length ? params.severities : undefined,
            text: params.text || null,
            trace_id: params.trace_id || null,
            limit: params.limit,
            direction: params.direction,
          },
        }),
      ),
  });
  return (
    <>
      <PageHeader title="Log explorer" description="Search structured logs in Loki. Lines mentioning failures are highlighted; trace IDs link to the waterfall." />
      <Card>
        <form
          className="flex flex-wrap items-center gap-2 border-b border-border p-3"
          onSubmit={(e) => {
            e.preventDefault();
            url.set({ text, trace_id: traceId });
            if (text === params.text && traceId === params.trace_id) q.refetch();
          }}
        >
          <Input aria-label="Search text" placeholder="Contains text…" className="w-64" value={text} onChange={(e) => setText(e.target.value)} />
          <Input aria-label="Trace ID" placeholder="Trace ID" className="w-56 font-mono" value={traceId} onChange={(e) => setTraceId(e.target.value)} />
          <ServicePicker value={params.services} onChange={(v) => url.set({ service: v })} />
          <RangeSelect value={params.range} onChange={(v) => url.set({ range: v })} />
          <Select aria-label="Order" className="w-36" value={params.direction} onChange={(e) => url.set({ direction: e.target.value })}>
            <option value="backward">Newest first</option>
            <option value="forward">Oldest first</option>
          </Select>
          <Select aria-label="Limit" className="w-28" value={params.limit} onChange={(e) => url.set({ limit: e.target.value })}>
            {[100, 200, 500].map((n) => (
              <option key={n} value={n}>
                {n} lines
              </option>
            ))}
          </Select>
          <Button type="submit" size="sm" loading={q.isFetching}>
            <Search className="h-3.5 w-3.5" /> Search
          </Button>
          <div className="flex w-full flex-wrap gap-3 text-xs" role="group" aria-label="Severities">
            {SEVS.map((s) => (
              <label key={s} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={params.severities.includes(s)}
                  onChange={(e) => url.set({ severity: e.target.checked ? [...params.severities, s] : params.severities.filter((x) => x !== s) })}
                />
                {s}
              </label>
            ))}
            <span className="text-fg-muted">(none selected = all)</span>
          </div>
        </form>
        {q.isPending ? (
          <Spinner label="Querying Loki" />
        ) : q.error ? (
          <ErrorState error={q.error} retry={() => q.refetch()} />
        ) : q.data.entries.length === 0 ? (
          <EmptyState title="No log lines match" />
        ) : (
          <>
            <ol className="divide-y divide-border font-mono text-xs" aria-label="Log lines">
              {q.data.entries.map((l, i) => (
                <li key={i} className={cn("px-3 py-1.5", l.suspicious && "bg-danger/5")}>
                  <button className="flex w-full flex-wrap gap-x-3 text-left" aria-expanded={expanded === i} onClick={() => setExpanded(expanded === i ? null : i)}>
                    <time className="shrink-0 text-fg-muted">{new Date(l.timestamp).toLocaleString()}</time>
                    <span className={cn("w-12 shrink-0", SEV_TONE[l.severity])}>{l.severity}</span>
                    <span className="w-36 shrink-0 truncate text-primary">{l.service}</span>
                    <span className="min-w-0 flex-1 whitespace-pre-wrap break-all">{l.message}</span>
                  </button>
                  {expanded === i && (
                    <div className="mt-2 space-y-1 pl-2">
                      {l.trace_id && (
                        <p>
                          trace_id:{" "}
                          <Link className="text-primary hover:underline" href={`${base}/traces/${l.trace_id}`}>
                            {l.trace_id}
                          </Link>
                        </p>
                      )}
                      {l.request_id && <p>request_id: {l.request_id}</p>}
                      <div className="flex flex-wrap gap-1">
                        {Object.entries(l.attributes ?? {}).map(([k, v]) => (
                          <Badge key={k}>
                            {k}={v}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ol>
            <p className="border-t border-border px-3 py-2 text-xs text-fg-muted">
              {q.data.entries.length} lines{q.data.truncated ? " (truncated — narrow the query)" : ""}. Query: <code>{q.data.query}</code>
            </p>
          </>
        )}
      </Card>
    </>
  );
}

export default function LogsPage() {
  return (
    <Suspense>
      <Logs />
    </Suspense>
  );
}

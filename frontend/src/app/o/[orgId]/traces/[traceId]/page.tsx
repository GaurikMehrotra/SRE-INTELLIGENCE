"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use, useMemo, useState } from "react";
import { CHART_COLORS } from "@/components/charts/timeseries";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader, Stat } from "@/components/ui/card";
import { Kv, PageHeader } from "@/components/ui/page";
import { ErrorState, Spinner } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { useOrg } from "@/lib/session";
import { cn, fmtDate, fmtMs } from "@/lib/utils";

type Span = S<"Span">;

/** Orders spans depth-first under their parents so the waterfall reads top-down. */
function ordered(spans: Span[]): Span[] {
  const ids = new Set(spans.map((s) => s.span_id));
  const children = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of spans) {
    if (s.parent_span_id && ids.has(s.parent_span_id)) {
      const list = children.get(s.parent_span_id) ?? [];
      list.push(s);
      children.set(s.parent_span_id, list);
    } else roots.push(s);
  }
  const byStart = (a: Span, b: Span) => Date.parse(a.start) - Date.parse(b.start);
  const out: Span[] = [];
  const walk = (s: Span, depth: number) => {
    out.push({ ...s, depth });
    (children.get(s.span_id) ?? []).sort(byStart).forEach((c) => walk(c, depth + 1));
  };
  roots.sort(byStart).forEach((r) => walk(r, 0));
  return out;
}

export default function TracePage({ params }: { params: Promise<{ traceId: string }> }) {
  const { traceId } = use(params);
  const { orgId, base } = useOrg();
  const [sel, setSel] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["trace", orgId, traceId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/telemetry/traces/{trace_id}", { params: { path: { org_id: orgId, trace_id: traceId } } })),
  });
  const rows = useMemo(() => (q.data ? ordered(q.data.spans) : []), [q.data]);
  const colors = useMemo(() => new Map((q.data?.services ?? []).map((s, i) => [s, CHART_COLORS[i % CHART_COLORS.length]])), [q.data]);
  if (q.isPending) return <Spinner label="Loading trace" />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const t = q.data;
  const t0 = Date.parse(t.start);
  const total = Math.max(t.duration_ms, 0.001);
  const selected = rows.find((s) => s.span_id === sel);
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link href={`${base}/traces`} className="hover:underline">
            Traces
          </Link>
        }
        title={<span className="font-mono text-base">{t.trace_id}</span>}
        actions={
          <Link className="text-sm text-primary hover:underline" href={`${base}/logs?trace_id=${t.trace_id}&range=24h`}>
            Logs for this trace
          </Link>
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Duration" value={fmtMs(t.duration_ms)} />
        <Stat label="Spans" value={t.spans.length} />
        <Stat label="Services" value={t.services.length} />
        <Stat label="Error spans" value={t.error_spans} tone={t.error_spans ? "danger" : undefined} />
      </div>
      <div className="grid gap-5 xl:grid-cols-[1fr_360px]">
        <Card>
          <CardHeader
            title="Waterfall"
            description={`Started ${fmtDate(t.start, true)}`}
            actions={
              <div className="flex flex-wrap gap-2 text-xs">
                {t.services.map((s) => (
                  <span key={s} className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ background: colors.get(s) }} aria-hidden />
                    {s}
                  </span>
                ))}
              </div>
            }
          />
          <div className="overflow-x-auto">
            <div className="min-w-[640px]" role="tree" aria-label="Span waterfall">
              <div className="grid grid-cols-[minmax(220px,40%)_1fr] border-b border-border px-3 py-1 text-xs text-fg-muted">
                <span>Span</span>
                <span className="flex justify-between">
                  <span>0</span>
                  <span>{fmtMs(total / 2)}</span>
                  <span>{fmtMs(total)}</span>
                </span>
              </div>
              {rows.map((s) => {
                const left = ((Date.parse(s.start) - t0) / total) * 100;
                const width = Math.max((s.duration_ms / total) * 100, 0.4);
                const isCulprit = s.span_id === t.culprit_span_id;
                return (
                  <button
                    key={s.span_id}
                    role="treeitem"
                    aria-level={(s.depth ?? 0) + 1}
                    aria-selected={sel === s.span_id}
                    onClick={() => setSel(s.span_id)}
                    className={cn(
                      "grid w-full grid-cols-[minmax(220px,40%)_1fr] items-center px-3 py-1 text-left text-xs hover:bg-muted/60",
                      sel === s.span_id && "bg-muted",
                      isCulprit && "ring-1 ring-inset ring-danger",
                    )}
                  >
                    <span className="truncate" style={{ paddingLeft: `${(s.depth ?? 0) * 12}px` }} title={`${s.service} ${s.name}`}>
                      <span className="font-medium">{s.service}</span> <span className="text-fg-muted">{s.name}</span>
                      {s.status === "error" && <span className="ml-1 text-danger">●</span>}
                    </span>
                    <span className="relative h-4">
                      <span
                        className="absolute top-0.5 h-3 rounded-sm"
                        style={{ left: `${Math.min(left, 99.6)}%`, width: `${Math.min(width, 100 - Math.min(left, 99.6))}%`, background: s.status === "error" ? "var(--danger)" : colors.get(s.service) }}
                      />
                      <span className="absolute top-0 text-[10px] text-fg-muted" style={{ left: `calc(${Math.min(left + width, 92)}% + 4px)` }}>
                        {fmtMs(s.duration_ms)}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </Card>
        <Card className="h-fit xl:sticky xl:top-20">
          <CardHeader title={selected ? selected.name : "Span details"} />
          <CardBody>
            {selected ? (
              <div className="space-y-3 text-sm">
                <Kv
                  items={[
                    ["Service", selected.service],
                    ["Kind", selected.kind],
                    ["Status", selected.status === "error" ? <Badge key="e" tone="danger">error</Badge> : selected.status],
                    ["Status message", selected.status_message ?? "—"],
                    ["Duration", fmtMs(selected.duration_ms)],
                    ["Start", fmtDate(selected.start, true)],
                    ["Peer service", selected.peer_service ?? "—"],
                    ["Span ID", <code key="i" className="text-xs">{selected.span_id}</code>],
                  ]}
                />
                {selected.span_id === t.culprit_span_id && <p className="text-xs text-danger">Deepest error span: the most likely point of failure in this trace.</p>}
                <div>
                  <h3 className="mb-1 font-medium">Attributes</h3>
                  <pre className="max-h-64 overflow-auto rounded bg-muted p-2 text-xs">{JSON.stringify(selected.attributes ?? {}, null, 2)}</pre>
                </div>
                {selected.events && selected.events.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-medium">Events</h3>
                    <pre className="max-h-48 overflow-auto rounded bg-muted p-2 text-xs">{JSON.stringify(selected.events, null, 2)}</pre>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-sm text-fg-muted">Select a span in the waterfall.</p>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  );
}

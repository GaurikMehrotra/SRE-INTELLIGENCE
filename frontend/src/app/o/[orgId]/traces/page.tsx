"use client";

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { RangeSelect, ServicePicker } from "@/components/telemetry/filters";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { rangeToWindow, useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtDate, fmtMs } from "@/lib/utils";

function Traces() {
  const { orgId, base } = useOrg();
  const router = useRouter();
  const url = useUrlState();
  const p = {
    range: url.get("range") || "1h",
    services: url.getAll("service"),
    status: (url.get("status") || "any") as "any" | "error" | "ok",
    min: url.get("min"),
    route: url.get("route"),
  };
  const [lookup, setLookup] = useState("");
  const [min, setMin] = useState(p.min);
  const [route, setRoute] = useState(p.route);
  const q = useQuery({
    queryKey: ["traces", orgId, p],
    queryFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/telemetry/traces/search", {
          params: { path: { org_id: orgId } },
          body: { ...rangeToWindow(p.range), services: p.services, status: p.status, min_duration_ms: p.min ? Number(p.min) : null, route: p.route || null, limit: 50 },
        }),
      ),
  });
  return (
    <>
      <PageHeader
        title="Traces"
        description="Distributed traces from Tempo. Open one to see the span waterfall."
        actions={
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (lookup.trim()) router.push(`${base}/traces/${lookup.trim()}`);
            }}
          >
            <Input aria-label="Open trace by ID" placeholder="Trace ID" className="w-64 font-mono" value={lookup} onChange={(e) => setLookup(e.target.value)} />
            <Button type="submit" variant="secondary">
              Open
            </Button>
          </form>
        }
      />
      <Card>
        <form
          className="flex flex-wrap items-center gap-2 border-b border-border p-3"
          onSubmit={(e) => {
            e.preventDefault();
            url.set({ min, route });
          }}
        >
          <ServicePicker value={p.services} onChange={(v) => url.set({ service: v })} />
          <Select aria-label="Status" className="w-32" value={p.status} onChange={(e) => url.set({ status: e.target.value })}>
            <option value="any">Any status</option>
            <option value="error">Errors</option>
            <option value="ok">OK</option>
          </Select>
          <Input aria-label="Minimum duration in milliseconds" type="number" min={0} placeholder="Min ms" className="w-28" value={min} onChange={(e) => setMin(e.target.value)} />
          <Input aria-label="HTTP route" placeholder="/route" pattern="/[A-Za-z0-9_{}/.\-]*" className="w-48" value={route} onChange={(e) => setRoute(e.target.value)} />
          <RangeSelect value={p.range} onChange={(v) => url.set({ range: v })} />
          <Button type="submit" size="sm" loading={q.isFetching}>
            <Search className="h-3.5 w-3.5" /> Search
          </Button>
        </form>
        <Query q={q} loading={<TableSkeleton />} isEmpty={(d) => d.traces.length === 0} empty={<EmptyState title="No traces match" />}>
          {(d) => (
            <Table label="Traces">
              <THead>
                <tr>
                  <Th>Trace</Th>
                  <Th>Root</Th>
                  <Th>Started</Th>
                  <Th>Duration</Th>
                  <Th>Status</Th>
                  <Th>Matched spans</Th>
                </tr>
              </THead>
              <tbody>
                {d.traces.map((t) => (
                  <Tr key={t.trace_id}>
                    <Td>
                      <Link className="font-mono text-xs text-primary hover:underline" href={`${base}/traces/${t.trace_id}`}>
                        {t.trace_id.slice(0, 16)}…
                      </Link>
                    </Td>
                    <Td>
                      <span className="font-medium">{t.root_service}</span> <span className="text-fg-muted">{t.root_name}</span>
                    </Td>
                    <Td className="whitespace-nowrap">{fmtDate(t.start, true)}</Td>
                    <Td>{fmtMs(t.duration_ms)}</Td>
                    <Td>{t.error ? <Badge tone="danger">error</Badge> : t.error === false ? <Badge tone="success">ok</Badge> : "—"}</Td>
                    <Td>{t.matched_spans ?? "—"}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
    </>
  );
}

export default function TracesPage() {
  return (
    <Suspense>
      <Traces />
    </Suspense>
  );
}

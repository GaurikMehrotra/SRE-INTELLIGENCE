"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { Suspense, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap, type S } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

function Audit() {
  const { orgId } = useOrg();
  const url = useUrlState();
  const [sel, setSel] = useState<S<"AuditEventOut"> | null>(null);
  const f = { q: url.get("q"), action: url.get("action"), resource_type: url.get("resource_type"), since: url.get("since"), until: url.get("until") };
  const q = useInfiniteQuery({
    queryKey: ["audit", orgId, f],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/audit-events", {
          params: {
            path: { org_id: orgId },
            query: {
              q: f.q || null,
              action: f.action || null,
              resource_type: f.resource_type || null,
              since: f.since ? new Date(f.since).toISOString() : null,
              until: f.until ? new Date(f.until).toISOString() : null,
              cursor: pageParam,
              limit: 50,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor,
  });
  const rows = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <>
      <PageHeader title="Audit log" description="Append-only record of security-relevant and administrative actions in this organisation." />
      <Card>
        <div className="flex flex-wrap items-end gap-2 border-b border-border p-3">
          <Input aria-label="Search" placeholder="Search summary…" defaultValue={f.q} className="w-56" onChange={(e) => url.set({ q: e.target.value })} />
          <Input aria-label="Action" placeholder="Action, e.g. incident.status_changed" defaultValue={f.action} className="w-64 font-mono text-xs" onChange={(e) => url.set({ action: e.target.value })} />
          <Input aria-label="Resource type" placeholder="Resource type" defaultValue={f.resource_type} className="w-40" onChange={(e) => url.set({ resource_type: e.target.value })} />
          <label className="text-xs text-fg-muted">
            From
            <Input type="datetime-local" className="w-52" value={f.since} onChange={(e) => url.set({ since: e.target.value })} />
          </label>
          <label className="text-xs text-fg-muted">
            To
            <Input type="datetime-local" className="w-52" value={f.until} onChange={(e) => url.set({ until: e.target.value })} />
          </label>
        </div>
        {q.isPending ? (
          <TableSkeleton />
        ) : q.error ? (
          <ErrorState error={q.error} retry={() => q.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No audit events match" />
        ) : (
          <>
            <Table label="Audit events">
              <THead>
                <tr>
                  <Th>When</Th>
                  <Th>Actor</Th>
                  <Th>Action</Th>
                  <Th>Resource</Th>
                  <Th>Summary</Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((e) => (
                  <Tr key={e.id} className="cursor-pointer" onClick={() => setSel(e)}>
                    <Td className="whitespace-nowrap">{fmtDate(e.created_at, true)}</Td>
                    <Td>
                      {e.actor_label} {e.actor_type !== "user" && <Badge>{e.actor_type}</Badge>}
                    </Td>
                    <Td>
                      <button className="font-mono text-xs text-primary hover:underline" onClick={() => setSel(e)}>
                        {e.action}
                      </button>
                    </Td>
                    <Td className="text-xs">{e.resource_type}</Td>
                    <Td className="max-w-md truncate">{e.summary}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
            <div className="flex justify-center border-t border-border p-3">
              {q.hasNextPage ? (
                <Button variant="secondary" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
                  Load more
                </Button>
              ) : (
                <span className="text-xs text-fg-muted">End of log</span>
              )}
            </div>
          </>
        )}
      </Card>
      <Dialog open={!!sel} onOpenChange={(o) => !o && setSel(null)} wide title={sel?.action ?? ""} description={sel?.summary}>
        {sel && (
          <div className="space-y-3 text-sm">
            <Kv
              items={[
                ["When", fmtDate(sel.created_at, true)],
                ["Actor", `${sel.actor_label} (${sel.actor_type})`],
                ["Resource", `${sel.resource_type}${sel.resource_id ? ` · ${sel.resource_id}` : ""}`],
                ["IP address", sel.ip_address ?? "—"],
                ["User agent", sel.user_agent ?? "—"],
                ["Request ID", sel.request_id ?? "—"],
              ]}
            />
            <pre className="max-h-80 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(sel.metadata, null, 2)}</pre>
          </div>
        )}
      </Dialog>
    </>
  );
}

export default function AuditPage() {
  return (
    <Suspense>
      <Audit />
    </Suspense>
  );
}

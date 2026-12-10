"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { RunbookFormDialog } from "@/components/runbooks/runbook-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { loose, useServices, useUrlState } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { timeAgo } from "@/lib/utils";

function Runbooks() {
  const { orgId, base, can } = useOrg();
  const url = useUrlState();
  const services = useServices();
  const [creating, setCreating] = useState(false);
  const f = { q: url.get("q"), service: url.get("service"), archived: url.get("archived") === "1" };
  const q = useQuery({
    queryKey: ["runbooks", orgId, f],
    queryFn: () =>
      unwrap(api.GET("/api/v1/orgs/{org_id}/runbooks", { params: { path: { org_id: orgId }, query: { q: f.q || null, service_id: f.service || null, include_archived: f.archived } } })),
    placeholderData: (prev) => prev,
  });
  return (
    <>
      <PageHeader
        title="Runbooks"
        description="Versioned operational procedures, recommended during incidents."
        actions={
          can(P.RUNBOOKS_WRITE) && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> New runbook
            </Button>
          )
        }
      />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <Input aria-label="Search runbooks" placeholder="Full-text search…" defaultValue={f.q} className="max-w-sm" onChange={(e) => url.set({ q: e.target.value })} />
          <Select aria-label="Service" className="w-48" value={f.service} onChange={(e) => url.set({ service: e.target.value })}>
            <option value="">All services</option>
            {services.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          <Checkbox label="Include archived" checked={f.archived} onChange={(e) => url.set({ archived: e.target.checked ? "1" : null })} />
        </div>
        <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title={f.q ? "No runbooks match your search" : "No runbooks yet"} />}>
          {(rows) => (
            <ul className="divide-y divide-border">
              {rows.map((r) => (
                <li key={r.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link href={`${base}/runbooks/${r.id}`} className="font-medium text-primary hover:underline">
                      {r.title}
                    </Link>
                    {r.archived && <Badge tone="warning">archived</Badge>}
                    <span className="text-xs text-fg-muted">
                      v{r.current_version} · updated {timeAgo(r.updated_at)}
                    </span>
                  </div>
                  {r.summary && <p className="text-sm text-fg-muted">{r.summary}</p>}
                  <div className="mt-1 flex flex-wrap gap-1">
                    {loose<{ id: string; name: string }[]>(r.services ?? []).map((s) => (
                      <Badge key={s.id} tone="info">
                        {s.name}
                      </Badge>
                    ))}
                    {r.tags.map((t) => (
                      <Badge key={t}>{t}</Badge>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Query>
      </Card>
      {creating && <RunbookFormDialog open onOpenChange={setCreating} />}
    </>
  );
}

export default function RunbooksPage() {
  return (
    <Suspense>
      <Runbooks />
    </Suspense>
  );
}

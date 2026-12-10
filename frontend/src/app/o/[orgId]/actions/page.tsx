"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense } from "react";
import { ActionReviewButtons, ProposeActionButton } from "@/components/actions/actions";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

const STATUSES = ["pending_approval", "approved", "executing", "succeeded", "failed", "rejected", "cancelled"];
const LIMIT = 50;

function Actions() {
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const f = { status: url.get("status"), category: url.get("category"), offset: Number(url.get("offset") || 0) };
  const q = useQuery({
    queryKey: ["actions", orgId, f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/actions", {
          params: { path: { org_id: orgId }, query: { status: f.status ? [f.status] : null, category: f.category || null, limit: LIMIT, offset: f.offset } },
        }),
      ),
    refetchInterval: 15_000,
    placeholderData: (prev) => prev,
  });
  return (
    <>
      <PageHeader
        title="Actions & approvals"
        description="Every diagnostic and remediation request with its approval trail. Remediations need a second person to approve."
        actions={<ProposeActionButton />}
      />
      <Card>
        <div className="flex flex-wrap gap-2 border-b border-border p-3">
          <Select aria-label="Status" className="w-48" value={f.status} onChange={(e) => url.set({ status: e.target.value, offset: null })}>
            <option value="">All statuses</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s.replace("_", " ")}
              </option>
            ))}
          </Select>
          <Select aria-label="Category" className="w-40" value={f.category} onChange={(e) => url.set({ category: e.target.value, offset: null })}>
            <option value="">All categories</option>
            <option value="diagnostic">diagnostic</option>
            <option value="remediation">remediation</option>
          </Select>
        </div>
        <Query q={q} loading={<TableSkeleton />} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No actions match" />}>
          {(page) => (
            <>
              <Table label="Actions">
                <THead>
                  <tr>
                    <Th>Action</Th>
                    <Th>Status</Th>
                    <Th>Mode</Th>
                    <Th>Risk</Th>
                    <Th>Proposed by</Th>
                    <Th>Incident</Th>
                    <Th>Created</Th>
                    <Th>Review</Th>
                  </tr>
                </THead>
                <tbody>
                  {page.items.map((a) => (
                    <Tr key={a.id}>
                      <Td>
                        <Link href={`${base}/actions/${a.id}`} className="font-mono text-primary hover:underline">
                          {a.action_type}
                        </Link>
                        <Badge className="ml-2" tone={a.category === "remediation" ? "warning" : "info"}>
                          {a.category}
                        </Badge>
                        {a.outcome_summary && <p className="mt-0.5 max-w-md truncate text-xs text-fg-muted">{a.outcome_summary}</p>}
                      </Td>
                      <Td>
                        <StatusBadge status={a.status} />
                      </Td>
                      <Td>{a.mode.replace("_", " ")}</Td>
                      <Td>{a.risk_level}</Td>
                      <Td>{a.proposed_by_label}</Td>
                      <Td>
                        {a.incident_id ? (
                          <Link className="text-primary hover:underline" href={`${base}/incidents/${a.incident_id}`}>
                            Open
                          </Link>
                        ) : (
                          "—"
                        )}
                      </Td>
                      <Td className="whitespace-nowrap">{fmtDate(a.created_at)}</Td>
                      <Td>
                        <ActionReviewButtons action={a} />
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination total={page.total} limit={page.limit} offset={page.offset} onChange={(o) => url.set({ offset: o || null })} />
            </>
          )}
        </Query>
      </Card>
    </>
  );
}

export default function ActionsPage() {
  return (
    <Suspense>
      <Actions />
    </Suspense>
  );
}

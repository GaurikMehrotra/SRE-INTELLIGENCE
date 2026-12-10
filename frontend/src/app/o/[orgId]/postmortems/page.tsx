"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense } from "react";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

function Postmortems() {
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const status = url.get("status");
  const q = useQuery({
    queryKey: ["postmortems", orgId, status],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/postmortems", { params: { path: { org_id: orgId }, query: { status: status || null } } })),
  });
  return (
    <>
      <PageHeader title="Postmortems" description="Blameless reviews: draft → in review → approved → published. Start one from a resolved incident." />
      <Card>
        <div className="border-b border-border p-3">
          <Select aria-label="Status" className="w-48" value={status} onChange={(e) => url.set({ status: e.target.value })}>
            <option value="">All statuses</option>
            {["draft", "in_review", "changes_requested", "approved", "published"].map((s) => (
              <option key={s} value={s}>
                {s.replace("_", " ")}
              </option>
            ))}
          </Select>
        </div>
        <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title="No postmortems" description="Open a resolved incident and choose “Start postmortem”." />}>
          {(rows) => (
            <Table label="Postmortems">
              <THead>
                <tr>
                  <Th>Title</Th>
                  <Th>Incident</Th>
                  <Th>Status</Th>
                  <Th>Version</Th>
                  <Th>Follow-ups</Th>
                  <Th>Updated</Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((p) => (
                  <Tr key={p.id}>
                    <Td className="min-w-64">
                      <Link className="font-medium text-primary hover:underline" href={`${base}/postmortems/${p.id}`}>
                        {p.title}
                      </Link>
                      {p.ai_generated && <Badge tone="primary" className="ml-2">AI-assisted</Badge>}
                    </Td>
                    <Td>
                      <span className="flex items-center gap-2">
                        {p.incident_severity && <SeverityBadge severity={p.incident_severity} />}
                        <Link className="text-primary hover:underline" href={`${base}/incidents/${p.incident_id}`}>
                          #{p.incident_number}
                        </Link>
                      </span>
                    </Td>
                    <Td>
                      <StatusBadge status={p.status} />
                    </Td>
                    <Td>v{p.version}</Td>
                    <Td>{p.follow_ups?.length ?? 0}</Td>
                    <Td className="whitespace-nowrap">{fmtDate(p.updated_at)}</Td>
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

export default function PostmortemsPage() {
  return (
    <Suspense>
      <Postmortems />
    </Suspense>
  );
}

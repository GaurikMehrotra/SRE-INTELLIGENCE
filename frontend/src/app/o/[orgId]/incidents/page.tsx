"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { CreateIncidentDialog } from "@/components/incidents/create-incident";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useServices, useUrlState } from "@/lib/hooks";
import { P, SEVERITIES } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

const STATUSES = ["triggered", "acknowledged", "investigating", "identified", "monitoring", "resolved", "closed"];
const LIMIT = 25;

function Incidents() {
  const { orgId, base, can } = useOrg();
  const url = useUrlState();
  const services = useServices();
  const [creating, setCreating] = useState(false);
  const filters = {
    q: url.get("q"),
    status: url.get("status"),
    severity: url.get("severity"),
    service: url.get("service"),
    open_only: url.get("open_only") === "1",
    offset: Number(url.get("offset") || 0),
  };
  const q = useQuery({
    queryKey: ["incidents", orgId, filters],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/incidents", {
          params: {
            path: { org_id: orgId },
            query: {
              q: filters.q || null,
              status: filters.status ? [filters.status] : null,
              severity: filters.severity ? [filters.severity] : null,
              service_id: filters.service || null,
              open_only: filters.open_only,
              limit: LIMIT,
              offset: filters.offset,
            },
          },
        }),
      ),
    refetchInterval: 20_000,
    placeholderData: (prev) => prev,
  });
  const reset = { offset: null };
  return (
    <>
      <PageHeader
        title="Incidents"
        description="Every incident in this organisation, newest first."
        actions={
          can(P.INCIDENTS_WRITE) && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> Declare incident
            </Button>
          )
        }
      />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <Input aria-label="Search incidents" placeholder="Search title or number…" defaultValue={filters.q} className="max-w-xs" onChange={(e) => url.set({ q: e.target.value, ...reset })} />
          <Select aria-label="Status" value={filters.status} onChange={(e) => url.set({ status: e.target.value, ...reset })} className="w-40">
            <option value="">All statuses</option>
            {STATUSES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Severity" value={filters.severity} onChange={(e) => url.set({ severity: e.target.value, ...reset })} className="w-32">
            <option value="">All severities</option>
            {SEVERITIES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Service" value={filters.service} onChange={(e) => url.set({ service: e.target.value, ...reset })} className="w-44">
            <option value="">All services</option>
            {services.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          <Checkbox label="Open only" checked={filters.open_only} onChange={(e) => url.set({ open_only: e.target.checked ? "1" : null, ...reset })} />
        </div>
        <Query
          q={q}
          loading={<TableSkeleton />}
          isEmpty={(d) => d.items.length === 0}
          empty={<EmptyState title="No incidents match" description="Incidents are opened from alerts automatically or declared by responders." />}
        >
          {(page) => (
            <>
              <Table label="Incidents">
                <THead>
                  <tr>
                    <Th>#</Th>
                    <Th>Severity</Th>
                    <Th>Title</Th>
                    <Th>Status</Th>
                    <Th>Services</Th>
                    <Th>Commander</Th>
                    <Th>Alerts</Th>
                    <Th>Started</Th>
                    <Th>Last activity</Th>
                  </tr>
                </THead>
                <tbody>
                  {page.items.map((i) => (
                    <Tr key={i.id}>
                      <Td className="text-fg-muted">{i.number}</Td>
                      <Td>
                        <SeverityBadge severity={i.severity} />
                      </Td>
                      <Td className="min-w-64">
                        <Link href={`${base}/incidents/${i.id}`} className="font-medium text-primary hover:underline">
                          {i.title}
                        </Link>
                        {i.customer_impact && <Badge tone="danger" className="ml-2">customer impact</Badge>}
                        {i.escalation_level > 0 && <Badge tone="warning" className="ml-2">escalated ×{i.escalation_level}</Badge>}
                      </Td>
                      <Td>
                        <StatusBadge status={i.status} />
                      </Td>
                      <Td className="max-w-48 truncate">{i.services?.map((s) => s.name).join(", ") || "—"}</Td>
                      <Td>{i.commander_label ?? "—"}</Td>
                      <Td>{i.alert_count ?? 0}</Td>
                      <Td className="whitespace-nowrap">{fmtDate(i.started_at)}</Td>
                      <Td className="whitespace-nowrap text-fg-muted">{timeAgo(i.last_activity_at)}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination total={page.total} limit={page.limit} offset={page.offset} onChange={(o) => url.set({ offset: o || null })} />
            </>
          )}
        </Query>
      </Card>
      {creating && <CreateIncidentDialog open={creating} onOpenChange={setCreating} />}
    </>
  );
}

export default function IncidentsPage() {
  return (
    <Suspense>
      <Incidents />
    </Suspense>
  );
}

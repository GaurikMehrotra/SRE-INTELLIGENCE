"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { ServiceFormDialog } from "@/components/services/service-form";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useTeams, useUrlState } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { timeAgo } from "@/lib/utils";

function Services() {
  const { orgId, base, can } = useOrg();
  const url = useUrlState();
  const [creating, setCreating] = useState(false);
  const qText = url.get("q");
  const status = url.get("status");
  const team = url.get("team");
  const teams = useTeams();
  const q = useQuery({
    queryKey: ["services", orgId, { qText, status, team }],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/services", {
          params: { path: { org_id: orgId }, query: { q: qText || null, status: status || null, team_id: team || null } },
        }),
      ),
    refetchInterval: 30_000,
  });
  return (
    <>
      <PageHeader
        title="Services"
        description="Registered and discovered services with their current health."
        actions={
          can(P.SERVICES_WRITE) && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> Register service
            </Button>
          )
        }
      />
      <Card>
        <div className="flex flex-wrap gap-2 border-b border-border p-3">
          <Input
            aria-label="Search services"
            placeholder="Search by name…"
            defaultValue={qText}
            className="max-w-xs"
            onChange={(e) => url.set({ q: e.target.value })}
          />
          <Select aria-label="Filter by status" value={status} onChange={(e) => url.set({ status: e.target.value })} className="w-40">
            <option value="">All statuses</option>
            {["healthy", "degraded", "down", "unknown"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="Filter by team" value={team} onChange={(e) => url.set({ team: e.target.value })} className="w-48">
            <option value="">All teams</option>
            {teams.data?.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </Select>
        </div>
        <Query
          q={q}
          loading={<TableSkeleton />}
          empty={
            <EmptyState
              title={qText || status || team ? "No services match these filters" : "No services yet"}
              description="Register services manually, or run discovery from the dependency graph to find them in traces."
            />
          }
        >
          {(rows) => (
            <Table label="Services">
              <THead>
                <tr>
                  <Th>Service</Th>
                  <Th>Status</Th>
                  <Th>Kind</Th>
                  <Th>Tier</Th>
                  <Th>Team</Th>
                  <Th>Version</Th>
                  <Th>Incidents</Th>
                  <Th>Alerts</Th>
                  <Th>Deps ↑/↓</Th>
                  <Th>Last seen</Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((s) => (
                  <Tr key={s.id}>
                    <Td>
                      <Link href={`${base}/services/${s.id}`} className="font-medium text-primary hover:underline">
                        {s.display_name || s.name}
                      </Link>
                      <div className="flex gap-1 text-xs text-fg-muted">
                        <span className="font-mono">{s.name}</span>
                        {s.discovered && <Badge>discovered</Badge>}
                        {s.is_sandbox && <Badge tone="primary">sandbox</Badge>}
                      </div>
                    </Td>
                    <Td>
                      <StatusBadge status={s.status} />
                      {s.status_reason && <p className="mt-0.5 max-w-56 truncate text-xs text-fg-muted" title={s.status_reason}>{s.status_reason}</p>}
                    </Td>
                    <Td>{s.kind.replace("_", " ")}</Td>
                    <Td>{s.tier}</Td>
                    <Td>{s.team_name ?? "—"}</Td>
                    <Td className="font-mono text-xs">{s.current_version ?? "—"}</Td>
                    <Td>{s.open_incidents ? <Badge tone="danger">{s.open_incidents}</Badge> : "0"}</Td>
                    <Td>{s.firing_alerts ? <Badge tone="warning">{s.firing_alerts}</Badge> : "0"}</Td>
                    <Td>
                      {s.upstream_count ?? 0} / {s.downstream_count ?? 0}
                    </Td>
                    <Td className="whitespace-nowrap text-fg-muted">{timeAgo(s.last_seen_at)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
      {creating && <ServiceFormDialog open={creating} onOpenChange={setCreating} />}
    </>
  );
}

export default function ServicesPage() {
  return (
    <Suspense>
      <Services />
    </Suspense>
  );
}

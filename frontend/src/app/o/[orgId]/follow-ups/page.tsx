"use client";

import { useQuery } from "@tanstack/react-query";
import { Suspense } from "react";
import { FollowUpTable, NewFollowUpButton } from "@/components/postmortems/follow-ups";
import { Card } from "@/components/ui/card";
import { Checkbox, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { useMembers, useUrlState } from "@/lib/hooks";
import { useMe, useOrg } from "@/lib/session";

function FollowUps() {
  const { orgId } = useOrg();
  const me = useMe();
  const url = useUrlState();
  const members = useMembers();
  const f = { status: url.get("status") || "open", owner: url.get("owner"), overdue: url.get("overdue") === "1" };
  const q = useQuery({
    queryKey: ["follow-ups", orgId, f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/follow-ups", {
          params: {
            path: { org_id: orgId },
            query: { status: f.status === "all" ? null : f.status === "open" ? ["open", "in_progress"] : [f.status], owner_id: f.owner || null, overdue: f.overdue },
          },
        }),
      ),
  });
  return (
    <>
      <PageHeader title="Follow-ups" description="Corrective actions from incidents and postmortems." actions={<NewFollowUpButton />} />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <Select aria-label="Status" className="w-40" value={f.status} onChange={(e) => url.set({ status: e.target.value })}>
            <option value="open">Open & in progress</option>
            <option value="done">Done</option>
            <option value="cancelled">Cancelled</option>
            <option value="all">All</option>
          </Select>
          <Select aria-label="Owner" className="w-48" value={f.owner} onChange={(e) => url.set({ owner: e.target.value })}>
            <option value="">Any owner</option>
            {me.data && <option value={me.data.user.id}>Me</option>}
            {members.data?.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.full_name}
              </option>
            ))}
          </Select>
          <Checkbox label="Overdue only" checked={f.overdue} onChange={(e) => url.set({ overdue: e.target.checked ? "1" : null })} />
        </div>
        <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title="No follow-ups match" />}>
          {(items) => <FollowUpTable items={items} showIncident />}
        </Query>
      </Card>
    </>
  );
}

export default function FollowUpsPage() {
  return (
    <Suspense>
      <FollowUps />
    </Suspense>
  );
}

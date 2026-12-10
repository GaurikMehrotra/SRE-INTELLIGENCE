"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { ActionResult, ActionReviewButtons, ActionSummary } from "@/components/actions/actions";
import { StatusBadge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page";
import { ErrorState, Spinner } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { useOrg } from "@/lib/session";

export default function ActionPage({ params }: { params: Promise<{ actionId: string }> }) {
  const { actionId } = use(params);
  const { orgId, base } = useOrg();
  const q = useQuery({
    queryKey: ["action", orgId, actionId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/actions/{action_id}", { params: { path: { org_id: orgId, action_id: actionId } } })),
    refetchInterval: (query) => (query.state.data && ["approved", "executing"].includes(query.state.data.status) ? 2500 : false),
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const a = q.data;
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link className="hover:underline" href={`${base}/actions`}>
            Actions
          </Link>
        }
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-mono">{a.action_type}</span> <StatusBadge status={a.status} />
          </span>
        }
        actions={<ActionReviewButtons action={a} />}
      />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Request" />
          <CardBody>
            <ActionSummary action={a} />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Outcome" />
          <CardBody>
            <ActionResult action={a} />
          </CardBody>
        </Card>
      </div>
    </>
  );
}

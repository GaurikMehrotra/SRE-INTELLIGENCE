"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense } from "react";
import { AiPanel, useAiStatus } from "@/components/ai/analysis";
import { Meter } from "@/components/charts/bars";
import { SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, Spinner } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { useUrlState } from "@/lib/hooks";
import { useOrg } from "@/lib/session";
import { fmtNumber, fmtUsd } from "@/lib/utils";

function Assistant() {
  const { orgId, base } = useOrg();
  const url = useUrlState();
  const status = useAiStatus();
  const incidents = useQuery({
    queryKey: ["incidents", orgId, "assistant-picker"],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents", { params: { path: { org_id: orgId }, query: { limit: 100, offset: 0 } } })),
  });
  const selected = url.get("incident") || incidents.data?.items.find((i) => !["resolved", "closed"].includes(i.status))?.id || "";
  const inc = incidents.data?.items.find((i) => i.id === selected);
  const ai = status.data;
  return (
    <>
      <PageHeader title="AI assistant" description="Evidence-grounded analysis for an incident. The assistant cites evidence IDs, abstains when evidence is insufficient, and cannot run actions." />
      <div className="grid gap-5 xl:grid-cols-[1fr_320px]">
        <div className="space-y-5">
          <Card>
            <CardBody className="flex flex-wrap items-center gap-3">
              <label htmlFor="incident-pick" className="text-sm font-medium">
                Incident
              </label>
              <Select id="incident-pick" className="max-w-xl flex-1" value={selected} onChange={(e) => url.set({ incident: e.target.value })}>
                <option value="">Select an incident…</option>
                {incidents.data?.items.map((i) => (
                  <option key={i.id} value={i.id}>
                    #{i.number} [{i.severity}] {i.title} ({i.status})
                  </option>
                ))}
              </Select>
              {inc && (
                <span className="flex items-center gap-2">
                  <SeverityBadge severity={inc.severity} />
                  <StatusBadge status={inc.status} />
                  <Link className="text-sm text-primary hover:underline" href={`${base}/incidents/${inc.id}`}>
                    Open workspace
                  </Link>
                </span>
              )}
            </CardBody>
          </Card>
          {incidents.isPending ? <Spinner /> : selected ? <AiPanel key={selected} incidentId={selected} /> : <EmptyState title="No incident selected" description="Pick an incident to ask the assistant about it." />}
        </div>
        <Card className="h-fit">
          <CardHeader title="Provider & budget" />
          <CardBody className="space-y-4">
            {!ai ? (
              <Spinner />
            ) : (
              <>
                <Kv
                  items={[
                    ["Status", <StatusBadge key="s" status={ai.enabled ? "ok" : "disabled"} label={ai.enabled ? "enabled" : "disabled"} />],
                    ["Provider", ai.provider || "—"],
                    ["Model", ai.model || "—"],
                    ["Configured by", ai.source.replace(/_/g, " ")],
                  ]}
                />
                <Meter label="Tokens this month" used={ai.month_tokens_used} limit={ai.month_tokens_budget} format={(n) => fmtNumber(n)} />
                <Meter label="Cost this month" used={ai.month_cost_usd} limit={ai.month_cost_budget_usd} format={fmtUsd} />
                <p className="text-xs text-fg-muted">Requests are refused once a monthly budget is reached. Administrators change budgets under Usage & quotas.</p>
              </>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  );
}

export default function AssistantPage() {
  return (
    <Suspense>
      <Assistant />
    </Suspense>
  );
}

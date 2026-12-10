"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Play, X } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Select, Textarea } from "@/components/ui/input";
import { Kv } from "@/components/ui/page";
import { api, unwrap, type S } from "@/lib/api/client";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";
import { defaultsFor, ParamsForm, type ParamsSchema } from "./params-form";

export type CatalogEntry = {
  type: string;
  category: "diagnostic" | "remediation";
  label: string;
  description: string;
  risk_level: string;
  requires_approval: boolean;
  params_schema: ParamsSchema;
};

export function useActionCatalog() {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["action-catalog", orgId],
    queryFn: async () => (await unwrap(api.GET("/api/v1/orgs/{org_id}/action-catalog", { params: { path: { org_id: orgId } } }))) as unknown as CatalogEntry[],
    staleTime: 10 * 60_000,
  });
}

function invalidateActions(qc: ReturnType<typeof useQueryClient>, orgId: string) {
  qc.invalidateQueries({ queryKey: ["actions", orgId] });
  qc.invalidateQueries({ queryKey: ["action", orgId] });
  qc.invalidateQueries({ queryKey: ["incident", orgId] });
  qc.invalidateQueries({ queryKey: ["evidence", orgId] });
  qc.invalidateQueries({ queryKey: ["timeline", orgId] });
}

export function ProposeActionDialog({
  open,
  onOpenChange,
  incidentId,
  initial,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  incidentId?: string | null;
  initial?: { action_type?: string; params?: Record<string, unknown>; justification?: string; ai_analysis_id?: string | null };
}) {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const catalog = useActionCatalog();
  const [type, setType] = useState(initial?.action_type ?? "");
  const [params, setParams] = useState<Record<string, unknown>>(initial?.params ?? {});
  const [justification, setJustification] = useState(initial?.justification ?? "");
  const spec = useMemo(() => catalog.data?.find((c) => c.type === type), [catalog.data, type]);
  const allowed = (c: CatalogEntry) => (c.category === "diagnostic" ? can(P.ACTIONS_RUN_DIAGNOSTIC) || can(P.ACTIONS_PROPOSE) : can(P.ACTIONS_PROPOSE));
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/actions", {
          params: { path: { org_id: orgId } },
          body: { action_type: type, params, incident_id: incidentId ?? null, justification, ai_analysis_id: initial?.ai_analysis_id ?? null },
        }),
      ),
    onSuccess: (a) => {
      toast.success(a.status === "pending_approval" ? "Action submitted for approval" : `Action ${a.status.replace("_", " ")}`);
      invalidateActions(qc, orgId);
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      wide
      title="Run or propose an action"
      description="Only actions from the fixed catalogue can run. Diagnostics are read-only. Remediations need a second person's approval and only execute against sandbox services; elsewhere they are simulated."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="action-form" disabled={!spec} loading={m.isPending}>
            {spec?.requires_approval ? "Submit for approval" : "Run diagnostic"}
          </Button>
        </>
      }
    >
      <form
        id="action-form"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Action">
          {(p) => (
            <Select
              {...p}
              required
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                const s = catalog.data?.find((c) => c.type === e.target.value);
                setParams({ ...(s ? defaultsFor(s.params_schema) : {}), ...(typeof params.service === "string" ? { service: params.service } : {}) });
              }}
            >
              <option value="">Select an action…</option>
              {(["diagnostic", "remediation"] as const).map((cat) => (
                <optgroup key={cat} label={cat === "diagnostic" ? "Diagnostics (read-only)" : "Remediations (approval required)"}>
                  {catalog.data
                    ?.filter((c) => c.category === cat && allowed(c))
                    .map((c) => (
                      <option key={c.type} value={c.type}>
                        {c.label}
                      </option>
                    ))}
                </optgroup>
              ))}
            </Select>
          )}
        </Field>
        {spec && (
          <>
            <p className="text-sm text-fg-muted">
              {spec.description} <Badge tone={spec.risk_level === "high" ? "danger" : spec.risk_level === "medium" ? "warning" : "neutral"}>risk: {spec.risk_level}</Badge>
            </p>
            <ParamsForm schema={spec.params_schema} value={params} onChange={setParams} />
            <Field label={spec.requires_approval ? "Justification (required for approval)" : "Justification"}>
              {(p) => <Textarea {...p} rows={2} required={spec.requires_approval} value={justification} onChange={(e) => setJustification(e.target.value)} />}
            </Field>
          </>
        )}
      </form>
    </Dialog>
  );
}

export function ActionReviewButtons({ action }: { action: S<"ActionOut"> }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const [mode, setMode] = useState<"approve" | "reject" | null>(null);
  const [comment, setComment] = useState("");
  const path = { org_id: orgId, action_id: action.id };
  const review = useMutation({
    mutationFn: () =>
      mode === "approve"
        ? unwrap(api.POST("/api/v1/orgs/{org_id}/actions/{action_id}/approve", { params: { path }, body: { comment } }))
        : unwrap(api.POST("/api/v1/orgs/{org_id}/actions/{action_id}/reject", { params: { path }, body: { comment } })),
    onSuccess: (a) => {
      toast.success(`Action ${a.status.replace("_", " ")}`);
      setMode(null);
      invalidateActions(qc, orgId);
    },
  });
  const cancel = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/actions/{action_id}/cancel", { params: { path } })),
    onSuccess: () => {
      toast.success("Action cancelled");
      invalidateActions(qc, orgId);
    },
  });
  if (action.status !== "pending_approval") return null;
  return (
    <div className="flex flex-wrap gap-2">
      {action.can_approve && (
        <>
          <Button size="sm" onClick={() => setMode("approve")}>
            <Check className="h-3.5 w-3.5" /> Approve
          </Button>
          <Button size="sm" variant="danger" onClick={() => setMode("reject")}>
            <X className="h-3.5 w-3.5" /> Reject
          </Button>
        </>
      )}
      <Button size="sm" variant="secondary" loading={cancel.isPending} onClick={() => cancel.mutate()}>
        Withdraw
      </Button>
      <Dialog
        open={mode !== null}
        onOpenChange={(o) => !o && setMode(null)}
        title={mode === "approve" ? "Approve action" : "Reject action"}
        description={
          mode === "approve"
            ? "Approving queues the action for execution immediately. Remediations against non-sandbox services run in simulate mode."
            : "The proposer is notified with your comment."
        }
        footer={
          <Button variant={mode === "approve" ? "primary" : "danger"} loading={review.isPending} onClick={() => review.mutate()}>
            {mode === "approve" ? "Approve and execute" : "Reject"}
          </Button>
        }
      >
        <ActionSummary action={action} />
        <Field label="Comment" className="mt-4">
          {(p) => <Textarea {...p} rows={2} required={mode === "reject"} value={comment} onChange={(e) => setComment(e.target.value)} />}
        </Field>
      </Dialog>
    </div>
  );
}

export function ActionSummary({ action }: { action: S<"ActionOut"> }) {
  return (
    <Kv
      items={[
        ["Action", <span key="a" className="font-mono">{action.action_type}</span>],
        ["Category / mode", `${action.category} · ${action.mode}`],
        ["Risk", action.risk_level],
        ["Parameters", <code key="p" className="break-all text-xs">{JSON.stringify(action.params)}</code>],
        ["Justification", action.justification || "—"],
        ["Proposed by", `${action.proposed_by_label} (${action.proposed_by_type}) · ${timeAgo(action.created_at)}`],
      ]}
    />
  );
}

export function ActionResult({ action }: { action: S<"ActionOut"> }) {
  const { base } = useOrg();
  return (
    <div className="space-y-3 text-sm">
      <Kv
        items={[
          ["Status", <StatusBadge key="s" status={action.status} />],
          ["Outcome", action.outcome_summary || "—"],
          ["Error", action.error ?? "—"],
          ["Reviewed", action.reviewed_at ? `${fmtDate(action.reviewed_at)}${action.review_comment ? ` — “${action.review_comment}”` : ""}` : "—"],
          ["Started / completed", `${fmtDate(action.started_at)} / ${fmtDate(action.completed_at)}`],
          [
            "Incident",
            action.incident_id ? (
              <Link key="i" className="text-primary hover:underline" href={`${base}/incidents/${action.incident_id}`}>
                Open incident
              </Link>
            ) : (
              "—"
            ),
          ],
        ]}
      />
      {Object.keys(action.result ?? {}).length > 0 && (
        <details>
          <summary className="cursor-pointer text-primary">Raw result</summary>
          <pre className="mt-2 max-h-96 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(action.result, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

export function ProposeActionButton({ incidentId, label = "Run / propose action" }: { incidentId?: string | null; label?: string }) {
  const { can } = useOrg();
  const [open, setOpen] = useState(false);
  if (!can(P.ACTIONS_PROPOSE) && !can(P.ACTIONS_RUN_DIAGNOSTIC)) return null;
  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Play className="h-4 w-4" /> {label}
      </Button>
      {open && <ProposeActionDialog open={open} onOpenChange={setOpen} incidentId={incidentId} />}
    </>
  );
}

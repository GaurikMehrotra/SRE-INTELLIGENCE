"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, ThumbsDown, ThumbsUp, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ProposeActionDialog } from "@/components/actions/actions";
import { Refs } from "@/components/incidents/correlation";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Select, Textarea } from "@/components/ui/input";
import { EmptyState, Query } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { loose } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

type Purpose = S<"AnalysisRequest">["purpose"];
const PURPOSES: { value: Purpose; label: string; hint: string }[] = [
  { value: "summary", label: "Summarise the incident", hint: "What is happening, citing evidence" },
  { value: "hypotheses", label: "Rank root-cause hypotheses", hint: "With supporting and contradicting evidence" },
  { value: "diagnostics", label: "Suggest diagnostic checks", hint: "Read-only checks from the action catalogue" },
  { value: "gaps", label: "Find evidence gaps", hint: "What's missing or contradictory" },
  { value: "timeline", label: "Draft a timeline", hint: "From evidence timestamps" },
  { value: "handover", label: "Draft a handover", hint: "For the next responder" },
  { value: "chat", label: "Ask a question", hint: "Answered only from the evidence" },
];
const PENDING = ["pending", "running"];

type Obs = { statement: string; evidence_refs: string[] };
type Hyp = { statement: string; confidence: string; supporting_evidence: string[]; contradicting_evidence: string[]; reasoning: string; category: string };
type Check = { title: string; rationale: string; action_type: string; params: Record<string, unknown>; evidence_refs: string[]; requires_approval: boolean };
type Investigation = {
  summary?: string;
  observations?: Obs[];
  hypotheses?: Hyp[];
  recommended_checks?: Check[];
  suggested_queries?: { kind: string; spec: Record<string, unknown>; purpose: string }[];
  missing_information?: string[];
  uncertainty?: string;
  abstained?: boolean;
  abstention_reason?: string | null;
};
type Handover = { situation: string; observations: Obs[]; actions_taken: string[]; open_questions: string[]; next_steps: string[]; abstention_reason?: string | null };
type Timeline = { entries: { at: string; description: string; evidence_refs: string[] }[]; narrative: string; abstention_reason?: string | null };

function List({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <section>
      <h4 className="mb-1 text-sm font-semibold">{title}</h4>
      <ul className="list-disc space-y-0.5 pl-5 text-sm">
        {items.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
    </section>
  );
}

function Observations({ items, title = "Observations" }: { items?: Obs[]; title?: string }) {
  if (!items?.length) return null;
  return (
    <section>
      <h4 className="mb-1 text-sm font-semibold">{title}</h4>
      <ul className="space-y-1 text-sm">
        {items.map((o, i) => (
          <li key={i}>
            {o.statement} <Refs refs={o.evidence_refs} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function AnalysisBody({ a, incidentId }: { a: S<"AnalysisOut">; incidentId: string }) {
  const { can } = useOrg();
  const [proposal, setProposal] = useState<Check | null>(null);
  if (PENDING.includes(a.status)) return <p className="text-sm text-fg-muted">Analysing evidence…</p>;
  if (["failed", "refused", "disabled", "budget_exceeded"].includes(a.status))
    return (
      <p role="alert" className="text-sm text-danger">
        {a.error ?? `The analysis ${a.status.replace("_", " ")}.`}
      </p>
    );
  if (a.abstained) {
    const o = loose<Investigation>(a.output);
    return (
      <div className="space-y-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm">
        <p className="flex items-center gap-2 font-medium text-warning">
          <TriangleAlert className="h-4 w-4" aria-hidden /> The assistant abstained
        </p>
        <p>{o.abstention_reason ?? "There is not enough evidence to answer reliably."}</p>
        <List title="What would help" items={o.missing_information} />
      </div>
    );
  }
  if (a.purpose === "handover") {
    const o = loose<Handover>(a.output);
    return (
      <div className="space-y-3">
        <p className="whitespace-pre-wrap text-sm">{o.situation}</p>
        <Observations items={o.observations} />
        <List title="Actions taken" items={o.actions_taken} />
        <List title="Open questions" items={o.open_questions} />
        <List title="Next steps" items={o.next_steps} />
      </div>
    );
  }
  if (a.purpose === "timeline") {
    const o = loose<Timeline>(a.output);
    return (
      <div className="space-y-3">
        {o.narrative && <p className="whitespace-pre-wrap text-sm">{o.narrative}</p>}
        <ol className="space-y-1 text-sm">
          {o.entries?.map((e, i) => (
            <li key={i} className="flex flex-wrap gap-2">
              <time className="w-40 shrink-0 text-xs text-fg-muted">{fmtDate(e.at, true)}</time>
              <span className="min-w-0 flex-1">
                {e.description} <Refs refs={e.evidence_refs} />
              </span>
            </li>
          ))}
        </ol>
      </div>
    );
  }
  const o = loose<Investigation>(a.output);
  return (
    <div className="space-y-4">
      {o.summary && <p className="whitespace-pre-wrap text-sm">{o.summary}</p>}
      <Observations items={o.observations} />
      {o.hypotheses && o.hypotheses.length > 0 && (
        <section>
          <h4 className="mb-1 text-sm font-semibold">Hypotheses</h4>
          <ol className="space-y-2 text-sm">
            {o.hypotheses.map((h, i) => (
              <li key={i} className="rounded-md border border-border p-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{h.statement}</span>
                  <Badge tone={h.confidence === "high" ? "success" : h.confidence === "medium" ? "info" : "neutral"}>{h.confidence} confidence</Badge>
                  {h.category && h.category !== "unknown" && <Badge>{h.category}</Badge>}
                </div>
                {h.reasoning && <p className="mt-1 text-fg-muted">{h.reasoning}</p>}
                <div className="mt-1 flex flex-wrap gap-3 text-xs">
                  {h.supporting_evidence.length > 0 && (
                    <span>
                      Supports: <Refs refs={h.supporting_evidence} />
                    </span>
                  )}
                  {h.contradicting_evidence.length > 0 && (
                    <span>
                      Contradicts: <Refs refs={h.contradicting_evidence} />
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
      {o.recommended_checks && o.recommended_checks.length > 0 && (
        <section>
          <h4 className="mb-1 text-sm font-semibold">Recommended checks</h4>
          <ul className="space-y-2 text-sm">
            {o.recommended_checks.map((c, i) => (
              <li key={i} className="flex flex-wrap items-start gap-2 rounded-md border border-border p-2.5">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">
                    {c.title} <Badge className="font-mono">{c.action_type}</Badge>
                    {c.requires_approval && <Badge tone="warning" className="ml-1">needs approval</Badge>}
                  </p>
                  {c.rationale && <p className="text-fg-muted">{c.rationale}</p>}
                  <Refs refs={c.evidence_refs} />
                </div>
                {(can(P.ACTIONS_PROPOSE) || can(P.ACTIONS_RUN_DIAGNOSTIC)) && (
                  <Button size="sm" variant="secondary" onClick={() => setProposal(c)}>
                    Review & run
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-fg-muted">Nothing runs automatically. You review parameters before any check is executed or submitted for approval.</p>
        </section>
      )}
      {o.suggested_queries && o.suggested_queries.length > 0 && (
        <section>
          <h4 className="mb-1 text-sm font-semibold">Suggested queries</h4>
          <ul className="space-y-1 text-sm">
            {o.suggested_queries.map((q, i) => (
              <li key={i}>
                <Badge>{q.kind}</Badge> {q.purpose} <code className="text-xs text-fg-muted">{JSON.stringify(q.spec)}</code>
              </li>
            ))}
          </ul>
        </section>
      )}
      <List title="Missing information" items={o.missing_information} />
      {o.uncertainty && (
        <section>
          <h4 className="mb-1 text-sm font-semibold">Uncertainty</h4>
          <p className="text-sm text-fg-muted">{o.uncertainty}</p>
        </section>
      )}
      {proposal && (
        <ProposeActionDialog
          open
          onOpenChange={(o) => !o && setProposal(null)}
          incidentId={incidentId}
          initial={{ action_type: proposal.action_type, params: proposal.params, justification: `${proposal.title}. ${proposal.rationale}`.trim(), ai_analysis_id: a.id }}
        />
      )}
    </div>
  );
}

function Feedback({ a, incidentId }: { a: S<"AnalysisOut">; incidentId: string }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [rating, setRating] = useState<"helpful" | "not_helpful" | null>(null);
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/ai/analyses/{analysis_id}/feedback", {
          params: { path: { org_id: orgId, incident_id: incidentId, analysis_id: a.id } },
          body: { rating: rating!, comment },
        }),
      ),
    onSuccess: () => {
      toast.success("Thanks — feedback recorded");
      setRating(null);
      qc.invalidateQueries({ queryKey: ["analyses", orgId, incidentId] });
    },
  });
  if (PENDING.includes(a.status)) return null;
  if (a.feedback) return <p className="text-xs text-fg-muted">Your feedback: {a.feedback.replace("_", " ")}{a.feedback_comment ? ` — “${a.feedback_comment}”` : ""}</p>;
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs text-fg-muted">
        Was this useful?
        <Button size="sm" variant={rating === "helpful" ? "primary" : "ghost"} aria-pressed={rating === "helpful"} onClick={() => setRating("helpful")}>
          <ThumbsUp className="h-3.5 w-3.5" /> Yes
        </Button>
        <Button size="sm" variant={rating === "not_helpful" ? "primary" : "ghost"} aria-pressed={rating === "not_helpful"} onClick={() => setRating("not_helpful")}>
          <ThumbsDown className="h-3.5 w-3.5" /> No
        </Button>
      </div>
      {rating && (
        <div className="flex gap-2">
          <label htmlFor={`fb-${a.id}`} className="sr-only">
            Feedback comment
          </label>
          <input
            id={`fb-${a.id}`}
            className="h-8 flex-1 rounded-md border border-border bg-surface px-2 text-sm"
            placeholder="Optional comment"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <Button size="sm" loading={m.isPending} onClick={() => m.mutate()}>
            Send
          </Button>
        </div>
      )}
    </div>
  );
}

export function AnalysisCard({ a, incidentId }: { a: S<"AnalysisOut">; incidentId: string }) {
  const purpose = a.purpose === "postmortem" ? "Postmortem draft" : (PURPOSES.find((p) => p.value === a.purpose)?.label ?? a.purpose);
  const issues = loose<{ code: string; detail: string }[]>(a.validation_issues ?? []);
  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <Bot className="h-4 w-4 text-primary" aria-hidden /> {purpose} <StatusBadge status={a.status} />
          </span>
        }
        description={`${a.question ? `“${a.question}” · ` : ""}${a.provider}/${a.model} · ${timeAgo(a.created_at)}`}
      />
      <CardBody className="space-y-4">
        <AnalysisBody a={a} incidentId={incidentId} />
        {issues.length > 0 && (
          <details className="text-xs text-fg-muted">
            <summary className="cursor-pointer">{issues.length} statement(s) removed by citation validation</summary>
            <ul className="mt-1 list-disc pl-5">
              {issues.map((i, k) => (
                <li key={k}>
                  {i.code}: {i.detail}
                </li>
              ))}
            </ul>
          </details>
        )}
        <Feedback a={a} incidentId={incidentId} />
      </CardBody>
    </Card>
  );
}

export function useAiStatus() {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["ai-status", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/ai/status", { params: { path: { org_id: orgId } } })),
    staleTime: 60_000,
  });
}

export function AiPanel({ incidentId }: { incidentId: string }) {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const status = useAiStatus();
  const [purpose, setPurpose] = useState<Purpose>("summary");
  const [question, setQuestion] = useState("");
  const key = ["analyses", orgId, incidentId];
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/ai/analyses", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
    refetchInterval: (query) => (query.state.data?.some((a) => PENDING.includes(a.status)) ? 2500 : false),
  });
  const ask = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/ai/analyses", {
          params: { path: { org_id: orgId, incident_id: incidentId } },
          body: { purpose, question: purpose === "chat" ? question : "" },
        }),
      ),
    onSuccess: () => {
      setQuestion("");
      qc.invalidateQueries({ queryKey: key });
    },
  });
  const ai = status.data;
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader
          title="AI investigation assistant"
          description="Answers only from collected evidence and cites it. It abstains when the evidence is insufficient and never executes actions."
        />
        <CardBody>
          {ai && !ai.enabled ? (
            <p className="text-sm text-fg-muted">AI assistance is disabled: no LLM provider is configured for this organisation. An administrator can add one under Integrations.</p>
          ) : !can(P.AI_INVOKE) ? (
            <p className="text-sm text-fg-muted">Your role can read analyses but not request new ones.</p>
          ) : (
            <form
              className="grid gap-3 md:grid-cols-[260px_1fr_auto] md:items-end"
              onSubmit={(e) => {
                e.preventDefault();
                ask.mutate();
              }}
            >
              <Field label="Request" hint={PURPOSES.find((p) => p.value === purpose)?.hint}>
                {(p) => (
                  <Select {...p} value={purpose} onChange={(e) => setPurpose(e.target.value as Purpose)}>
                    {PURPOSES.map((x) => (
                      <option key={x.value} value={x.value}>
                        {x.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {purpose === "chat" ? (
                <Field label="Question">{(p) => <Textarea {...p} rows={1} required maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)} />}</Field>
              ) : (
                <p className="pb-2 text-xs text-fg-muted">Run correlation first so the assistant has evidence to work with.</p>
              )}
              <Button type="submit" loading={ask.isPending}>
                <Bot className="h-4 w-4" /> Ask
              </Button>
            </form>
          )}
          {ai?.enabled && (
            <p className="mt-3 text-xs text-fg-muted">
              {ai.provider}/{ai.model} · {ai.month_tokens_used.toLocaleString()} of {ai.month_tokens_budget.toLocaleString()} tokens used this month
            </p>
          )}
        </CardBody>
      </Card>
      <Query q={q} empty={<EmptyState title="No analyses yet" icon={<Bot className="h-8 w-8" />} />}>
        {(rows) => (
          <div className="space-y-4">
            {rows.map((a) => (
              <AnalysisCard key={a.id} a={a} incidentId={incidentId} />
            ))}
          </div>
        )}
      </Query>
    </div>
  );
}

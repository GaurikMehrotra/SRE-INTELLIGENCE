"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Plus, Send, Trash2 } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import { Refs } from "@/components/incidents/correlation";
import { FollowUpTable, NewFollowUpButton } from "@/components/postmortems/follow-ups";
import { Badge, SeverityBadge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";
import { PageHeader } from "@/components/ui/page";
import { ErrorState, Spinner } from "@/components/ui/states";
import { api, errorMessage, unwrap, type S } from "@/lib/api/client";
import { downloadFile } from "@/lib/download";
import { loose } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, toLocalInput } from "@/lib/utils";

type PM = S<"PostmortemOut">;
type TL = S<"TimelineItem">;
type Hyp = S<"HypothesisItem">;
type Draft = {
  title: string;
  summary: string;
  impact: string;
  confirmed_cause: string;
  resolution: string;
  contributing_factors: string[];
  lessons_learned: string[];
  detection_gaps: string[];
  timeline: TL[];
  root_cause_hypotheses: Hyp[];
};

function toDraft(pm: PM): Draft {
  return {
    title: pm.title,
    summary: pm.summary,
    impact: pm.impact,
    confirmed_cause: pm.confirmed_cause,
    resolution: pm.resolution,
    contributing_factors: pm.contributing_factors,
    lessons_learned: pm.lessons_learned,
    detection_gaps: pm.detection_gaps,
    timeline: loose<TL[]>(pm.timeline),
    root_cause_hypotheses: loose<Hyp[]>(pm.root_cause_hypotheses),
  };
}

function StringList({ label, items, onChange, readOnly }: { label: string; items: string[]; onChange: (v: string[]) => void; readOnly: boolean }) {
  return (
    <section>
      <h3 className="mb-2 text-sm font-semibold">{label}</h3>
      {readOnly ? (
        items.length ? (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {items.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-muted">None recorded.</p>
        )
      ) : (
        <div className="space-y-2">
          {items.map((x, i) => (
            <div key={i} className="flex gap-2">
              <Input aria-label={`${label} ${i + 1}`} value={x} onChange={(e) => onChange(items.map((y, j) => (j === i ? e.target.value : y)))} />
              <Button size="icon" variant="ghost" aria-label={`Remove ${label} ${i + 1}`} onClick={() => onChange(items.filter((_, j) => j !== i))}>
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
          <Button size="sm" variant="secondary" onClick={() => onChange([...items, ""])}>
            <Plus className="h-3.5 w-3.5" /> Add
          </Button>
        </div>
      )}
    </section>
  );
}

function Text({ label, value, onChange, readOnly, rows = 4 }: { label: string; value: string; onChange: (v: string) => void; readOnly: boolean; rows?: number }) {
  return readOnly ? (
    <section>
      <h3 className="mb-1 text-sm font-semibold">{label}</h3>
      <p className="whitespace-pre-wrap text-sm">{value || <span className="text-fg-muted">—</span>}</p>
    </section>
  ) : (
    <Field label={label}>{(p) => <Textarea {...p} rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />}</Field>
  );
}

export default function PostmortemPage({ params }: { params: Promise<{ pmId: string }> }) {
  const { pmId } = use(params);
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const key = ["postmortem", orgId, pmId];
  const path = { org_id: orgId, pm_id: pmId };
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/postmortems/{pm_id}", { params: { path } })),
    // While an AI draft is being merged the version is still 1; poll briefly so the enrichment appears.
    refetchInterval: (query) => (query.state.data?.ai_analysis_id && query.state.data.version === 1 && !query.state.data.ai_generated ? 4000 : false),
  });
  const [d, setD] = useState<Draft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [review, setReview] = useState<"approved" | "changes_requested" | null>(null);
  const [comment, setComment] = useState("");
  useEffect(() => {
    if (q.data && !dirty) setD(toDraft(q.data));
  }, [q.data, dirty]);
  const set = (patch: Partial<Draft>) => {
    setD((x) => (x ? { ...x, ...patch } : x));
    setDirty(true);
  };
  const after = (msg: string) => (pm: PM) => {
    toast.success(msg);
    setDirty(false);
    qc.setQueryData(key, pm);
    qc.invalidateQueries({ queryKey: ["postmortems", orgId] });
  };
  const save = useMutation({
    mutationFn: () => {
      const body: S<"PostmortemUpdate"> = {
        ...d!,
        contributing_factors: d!.contributing_factors.filter((x) => x.trim()),
        lessons_learned: d!.lessons_learned.filter((x) => x.trim()),
        detection_gaps: d!.detection_gaps.filter((x) => x.trim()),
        timeline: d!.timeline.filter((t) => t.description.trim()).map((t) => ({ ...t, at: new Date(t.at).toISOString() })),
        root_cause_hypotheses: d!.root_cause_hypotheses.filter((h) => h.statement.trim()),
      };
      return unwrap(api.PATCH("/api/v1/orgs/{org_id}/postmortems/{pm_id}", { params: { path }, body }));
    },
    onSuccess: after("Postmortem saved"),
  });
  const submit = useMutation({
    mutationFn: async () => {
      if (dirty) await save.mutateAsync();
      return unwrap(api.POST("/api/v1/orgs/{org_id}/postmortems/{pm_id}/submit", { params: { path } }));
    },
    onSuccess: after("Submitted for review"),
  });
  const doReview = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/postmortems/{pm_id}/review", { params: { path }, body: { decision: review!, comment } })),
    onSuccess: (pm) => {
      after(review === "approved" ? "Postmortem approved" : "Changes requested")(pm);
      setReview(null);
      setComment("");
    },
  });
  const publish = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/postmortems/{pm_id}/publish", { params: { path } })),
    onSuccess: after("Postmortem published"),
  });
  const exportAs = async (format: "markdown" | "json") => {
    try {
      await downloadFile(`/api/v1/orgs/${orgId}/postmortems/${pmId}/export?format=${format}`, `postmortem.${format === "markdown" ? "md" : "json"}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  if (q.isPending || !d) return q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : <Spinner />;
  const pm = q.data!;
  const editable = can(P.POSTMORTEMS_WRITE) && ["draft", "changes_requested"].includes(pm.status);
  const ro = !editable;
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link href={`${base}/postmortems`} className="hover:underline">
            Postmortems
          </Link>
        }
        title={pm.title}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={pm.status} />
            {pm.incident_severity && <SeverityBadge severity={pm.incident_severity} />}
            <Link className="text-primary hover:underline" href={`${base}/incidents/${pm.incident_id}`}>
              Incident #{pm.incident_number}
            </Link>
            <span>
              v{pm.version} · updated {fmtDate(pm.updated_at)}
            </span>
            {pm.ai_generated && <Badge tone="primary">AI-assisted draft — verify every statement</Badge>}
          </span>
        }
        actions={
          <>
            <Menu>
              <MenuTrigger asChild>
                <Button variant="secondary">
                  <Download className="h-4 w-4" /> Export
                </Button>
              </MenuTrigger>
              <MenuContent>
                <MenuItem onSelect={() => exportAs("markdown")}>Markdown</MenuItem>
                <MenuItem onSelect={() => exportAs("json")}>JSON</MenuItem>
              </MenuContent>
            </Menu>
            {editable && (
              <>
                <Button variant="secondary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
                  Save draft
                </Button>
                <Button loading={submit.isPending} onClick={() => submit.mutate()}>
                  <Send className="h-4 w-4" /> Submit for review
                </Button>
              </>
            )}
            {pm.status === "in_review" && can(P.POSTMORTEMS_APPROVE) && (
              <>
                <Button variant="secondary" onClick={() => setReview("changes_requested")}>
                  Request changes
                </Button>
                <Button onClick={() => setReview("approved")}>Approve</Button>
              </>
            )}
            {pm.status === "approved" && can(P.POSTMORTEMS_APPROVE) && (
              <Button loading={publish.isPending} onClick={() => publish.mutate()}>
                Publish
              </Button>
            )}
          </>
        }
      />
      {pm.ai_analysis_id && !pm.ai_generated && pm.version === 1 && (
        <p role="status" className="mb-4 rounded-md border border-info/40 bg-info/10 px-3 py-2 text-sm text-info">
          AI enrichment was requested; it merges into this draft when the analysis completes, as long as the draft hasn&apos;t been edited.
        </p>
      )}
      <div className="grid gap-5 xl:grid-cols-[1fr_340px]">
        <div className="space-y-5">
          <Card>
            <CardBody className="space-y-5">
              {editable && <Field label="Title">{(p) => <Input {...p} value={d.title} onChange={(e) => set({ title: e.target.value })} />}</Field>}
              <Text label="Summary" value={d.summary} onChange={(v) => set({ summary: v })} readOnly={ro} rows={6} />
              <Text label="Impact" value={d.impact} onChange={(v) => set({ impact: v })} readOnly={ro} />
              <Text label="Confirmed cause" value={d.confirmed_cause} onChange={(v) => set({ confirmed_cause: v })} readOnly={ro} rows={3} />
              <Text label="Resolution" value={d.resolution} onChange={(v) => set({ resolution: v })} readOnly={ro} rows={3} />
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Root-cause hypotheses" description="Keep unconfirmed ideas here with their evidence; only the confirmed cause states fact." />
            <CardBody className="space-y-3">
              {d.root_cause_hypotheses.length === 0 && <p className="text-sm text-fg-muted">None.</p>}
              {d.root_cause_hypotheses.map((h, i) => (
                <div key={i} className="space-y-2 rounded-md border border-border p-3">
                  {ro ? (
                    <>
                      <p className="text-sm font-medium">
                        {h.statement} <Badge>{h.confidence ?? "low"}</Badge> {h.source === "ai" && <Badge tone="primary">AI</Badge>}
                      </p>
                      {h.reasoning && <p className="text-sm text-fg-muted">{h.reasoning}</p>}
                    </>
                  ) : (
                    <div className="grid gap-2 sm:grid-cols-[1fr_120px_auto]">
                      <Input aria-label={`Hypothesis ${i + 1}`} value={h.statement} onChange={(e) => set({ root_cause_hypotheses: d.root_cause_hypotheses.map((x, j) => (j === i ? { ...x, statement: e.target.value } : x)) })} />
                      <Select
                        aria-label={`Confidence of hypothesis ${i + 1}`}
                        value={h.confidence ?? "low"}
                        onChange={(e) => set({ root_cause_hypotheses: d.root_cause_hypotheses.map((x, j) => (j === i ? { ...x, confidence: e.target.value as Hyp["confidence"] } : x)) })}
                      >
                        {["low", "medium", "high"].map((c) => (
                          <option key={c}>{c}</option>
                        ))}
                      </Select>
                      <Button size="icon" variant="ghost" aria-label={`Remove hypothesis ${i + 1}`} onClick={() => set({ root_cause_hypotheses: d.root_cause_hypotheses.filter((_, j) => j !== i) })}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-3 text-xs">
                    {(h.supporting_evidence?.length ?? 0) > 0 && (
                      <span>
                        Supports: <Refs refs={h.supporting_evidence} />
                      </span>
                    )}
                    {(h.contradicting_evidence?.length ?? 0) > 0 && (
                      <span>
                        Contradicts: <Refs refs={h.contradicting_evidence} />
                      </span>
                    )}
                  </div>
                </div>
              ))}
              {editable && (
                <Button size="sm" variant="secondary" onClick={() => set({ root_cause_hypotheses: [...d.root_cause_hypotheses, { statement: "", confidence: "low" }] })}>
                  <Plus className="h-3.5 w-3.5" /> Add hypothesis
                </Button>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Timeline" />
            <CardBody className="space-y-2">
              {d.timeline.length === 0 && <p className="text-sm text-fg-muted">No timeline entries.</p>}
              {d.timeline.map((t, i) =>
                ro ? (
                  <div key={i} className="flex flex-wrap gap-3 text-sm">
                    <time className="w-40 shrink-0 text-xs text-fg-muted">{fmtDate(t.at, true)}</time>
                    <span className="min-w-0 flex-1">
                      {t.description} <Refs refs={t.evidence_refs} />
                    </span>
                  </div>
                ) : (
                  <div key={i} className="grid gap-2 sm:grid-cols-[200px_1fr_auto]">
                    <Input
                      aria-label={`Time of entry ${i + 1}`}
                      type="datetime-local"
                      value={toLocalInput(new Date(t.at))}
                      onChange={(e) => set({ timeline: d.timeline.map((x, j) => (j === i ? { ...x, at: new Date(e.target.value).toISOString() } : x)) })}
                    />
                    <Input aria-label={`Description of entry ${i + 1}`} value={t.description} onChange={(e) => set({ timeline: d.timeline.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)) })} />
                    <Button size="icon" variant="ghost" aria-label={`Remove entry ${i + 1}`} onClick={() => set({ timeline: d.timeline.filter((_, j) => j !== i) })}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                ),
              )}
              {editable && (
                <Button size="sm" variant="secondary" onClick={() => set({ timeline: [...d.timeline, { at: new Date().toISOString(), description: "", evidence_refs: [] }] })}>
                  <Plus className="h-3.5 w-3.5" /> Add entry
                </Button>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardBody className="space-y-5">
              <StringList label="Contributing factors" items={d.contributing_factors} onChange={(v) => set({ contributing_factors: v })} readOnly={ro} />
              <StringList label="Lessons learned" items={d.lessons_learned} onChange={(v) => set({ lessons_learned: v })} readOnly={ro} />
              <StringList label="Detection gaps" items={d.detection_gaps} onChange={(v) => set({ detection_gaps: v })} readOnly={ro} />
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Follow-up tasks" actions={<NewFollowUpButton incidentId={pm.incident_id} postmortemId={pm.id} />} />
            {pm.follow_ups?.length ? <FollowUpTable items={pm.follow_ups} /> : <p className="px-4 py-4 text-sm text-fg-muted">No follow-ups yet.</p>}
          </Card>
        </div>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Review history" />
            {pm.reviews?.length ? (
              <ul className="divide-y divide-border text-sm">
                {pm.reviews.map((r) => (
                  <li key={r.id} className="px-4 py-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={r.decision} label={r.decision.replace("_", " ")} />
                      <span className="text-xs text-fg-muted">
                        {r.reviewer_label ?? "Reviewer"} · v{r.version} · {fmtDate(r.created_at)}
                      </span>
                    </div>
                    {r.comment && <p className="mt-1 whitespace-pre-wrap">{r.comment}</p>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-4 py-4 text-sm text-fg-muted">Not reviewed yet.</p>
            )}
          </Card>
          <Card>
            <CardHeader title="Evidence cited" />
            <CardBody>
              {pm.evidence_refs.length ? <Refs refs={pm.evidence_refs} /> : <p className="text-sm text-fg-muted">None.</p>}
              <p className="mt-2 text-xs text-fg-muted">Evidence lives on the incident; open the incident&apos;s Evidence tab to inspect it.</p>
            </CardBody>
          </Card>
        </div>
      </div>
      <Dialog
        open={review !== null}
        onOpenChange={(o) => !o && setReview(null)}
        title={review === "approved" ? "Approve postmortem" : "Request changes"}
        footer={
          <Button variant={review === "approved" ? "primary" : "danger"} loading={doReview.isPending} disabled={review === "changes_requested" && !comment.trim()} onClick={() => doReview.mutate()}>
            {review === "approved" ? "Approve" : "Request changes"}
          </Button>
        }
      >
        <Field label={review === "changes_requested" ? "What needs to change? (required)" : "Comment"}>
          {(p) => <Textarea {...p} rows={4} value={comment} onChange={(e) => setComment(e.target.value)} />}
        </Field>
      </Dialog>
    </>
  );
}

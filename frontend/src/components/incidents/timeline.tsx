"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pin, PinOff, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/dialog";
import { Checkbox, Select, Textarea } from "@/components/ui/input";
import { EmptyState, Query } from "@/components/ui/states";
import { api, unwrap } from "@/lib/api/client";
import { P } from "@/lib/permissions";
import { useMe, useOrg } from "@/lib/session";
import { cn, fmtDate } from "@/lib/utils";

const KIND_TONE: Record<string, "danger" | "warning" | "success" | "info" | "primary" | "neutral"> = {
  created: "danger",
  status_changed: "info",
  severity_changed: "warning",
  escalated: "warning",
  alert_attached: "danger",
  ai_analysis: "primary",
  action: "primary",
  correlation_completed: "info",
  handover: "info",
  note: "neutral",
};

export function TimelinePanel({ incidentId }: { incidentId: string }) {
  const { orgId } = useOrg();
  const q = useQuery({
    queryKey: ["timeline", orgId, incidentId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/timeline", { params: { path: { org_id: orgId, incident_id: incidentId } } })),
    refetchInterval: 15_000,
  });
  return (
    <Card>
      <CardHeader title="Timeline" description="System and responder events in order of occurrence" />
      <Query q={q} empty={<EmptyState title="No events yet" />}>
        {(events) => (
          <ol className="relative space-y-0 px-4 py-3">
            {events.map((e) => (
              <li key={e.id} className="relative border-l border-border pb-4 pl-5 last:pb-1">
                <span className="absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full bg-primary" aria-hidden />
                <div className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
                  <time dateTime={e.occurred_at}>{fmtDate(e.occurred_at, true)}</time>
                  <Badge tone={KIND_TONE[e.kind] ?? "neutral"}>{e.kind.replace(/_/g, " ")}</Badge>
                  <span>
                    {e.actor_label}
                    {e.actor_type !== "user" && ` (${e.actor_type})`}
                  </span>
                </div>
                <p className="mt-0.5 whitespace-pre-wrap text-sm">{e.summary}</p>
              </li>
            ))}
          </ol>
        )}
      </Query>
    </Card>
  );
}

export function NotesPanel({ incidentId }: { incidentId: string }) {
  const { orgId, can } = useOrg();
  const me = useMe();
  const qc = useQueryClient();
  const key = ["notes", orgId, incidentId];
  const path = { org_id: orgId, incident_id: incidentId };
  const [body, setBody] = useState("");
  const [kind, setKind] = useState<"note" | "finding">("note");
  const [pinned, setPinned] = useState(false);
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/incidents/{incident_id}/notes", { params: { path } })),
  });
  const refs = (s: string) => Array.from(new Set(s.match(/\bE\d+\b/g) ?? []));
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/notes", { params: { path }, body: { body, kind, pinned, evidence_refs: refs(body) } })),
    onSuccess: () => {
      setBody("");
      setPinned(false);
      qc.invalidateQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: ["timeline", orgId, incidentId] });
    },
  });
  const pin = useMutation({
    mutationFn: (v: { id: string; pinned: boolean }) =>
      unwrap(api.PATCH("/api/v1/orgs/{org_id}/incidents/{incident_id}/notes/{note_id}", { params: { path: { ...path, note_id: v.id } }, body: { pinned: v.pinned } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/incidents/{incident_id}/notes/{note_id}", { params: { path: { ...path, note_id: id } } })),
    onSuccess: () => {
      toast.success("Note deleted");
      qc.invalidateQueries({ queryKey: key });
    },
  });
  const canWrite = can(P.INCIDENTS_WRITE);
  return (
    <Card>
      <CardHeader title="Notes & findings" description="Reference evidence by its ID (E1, E2…) to link it." />
      {canWrite && (
        <CardBody className="border-b border-border">
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (body.trim()) add.mutate();
            }}
          >
            <label htmlFor="note-body" className="sr-only">
              New note
            </label>
            <Textarea
              id="note-body"
              rows={3}
              placeholder="What did you observe or try?"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && body.trim()) add.mutate();
              }}
            />
            <div className="flex flex-wrap items-center gap-3">
              <Select aria-label="Note kind" className="h-8 w-32 text-xs" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
                <option value="note">Note</option>
                <option value="finding">Finding</option>
              </Select>
              <Checkbox label="Pin" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />
              {refs(body).length > 0 && <span className="text-xs text-fg-muted">Links {refs(body).join(", ")}</span>}
              <Button type="submit" size="sm" className="ml-auto" loading={add.isPending} disabled={!body.trim()}>
                Add note
              </Button>
            </div>
          </form>
        </CardBody>
      )}
      <Query q={q} empty={<EmptyState title="No notes yet" />}>
        {(notes) => (
          <ul className="divide-y divide-border">
            {[...notes]
              .sort((a, b) => Number(b.pinned) - Number(a.pinned))
              .map((n) => (
                <li key={n.id} className={cn("px-4 py-3", n.pinned && "bg-primary/5")}>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
                    <span className="font-medium text-fg">{n.author_label ?? "Unknown"}</span>
                    <span>{fmtDate(n.created_at)}</span>
                    {n.kind !== "note" && <Badge tone={n.kind === "finding" ? "primary" : "info"}>{n.kind}</Badge>}
                    {n.pinned && <Badge tone="primary">pinned</Badge>}
                    {n.evidence_refs.map((r) => (
                      <Badge key={r}>{r}</Badge>
                    ))}
                    {canWrite && (
                      <span className="ml-auto flex gap-1">
                        <Button size="icon" variant="ghost" className="h-7 w-7" aria-label={n.pinned ? "Unpin note" : "Pin note"} onClick={() => pin.mutate({ id: n.id, pinned: !n.pinned })}>
                          {n.pinned ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
                        </Button>
                        {n.author_id === me.data?.user.id && (
                          <ConfirmButton
                            title="Delete note?"
                            danger
                            confirmLabel="Delete"
                            onConfirm={() => del.mutateAsync(n.id)}
                            trigger={(open) => (
                              <Button size="icon" variant="ghost" className="h-7 w-7" aria-label="Delete note" onClick={open}>
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            )}
                          />
                        )}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 whitespace-pre-wrap text-sm">{n.body}</p>
                </li>
              ))}
          </ul>
        )}
      </Query>
    </Card>
  );
}

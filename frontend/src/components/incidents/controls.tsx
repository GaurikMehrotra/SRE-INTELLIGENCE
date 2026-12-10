"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpCircle, Handshake, Pencil } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, unwrap, type S } from "@/lib/api/client";
import { useMembers } from "@/lib/hooks";
import { P, SEVERITIES, type Severity } from "@/lib/permissions";
import { useOrg } from "@/lib/session";

type Incident = S<"IncidentDetail">;
type Status = S<"StatusChange">["status"];

export function useIncidentInvalidate(incidentId: string) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  return (data?: Incident) => {
    if (data) qc.setQueryData(["incident", orgId, incidentId], data);
    qc.invalidateQueries({ queryKey: ["incident", orgId, incidentId] });
    qc.invalidateQueries({ queryKey: ["timeline", orgId, incidentId] });
    qc.invalidateQueries({ queryKey: ["incidents", orgId] });
  };
}

export function StatusControl({ inc }: { inc: Incident }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const [target, setTarget] = useState<Status | null>(null);
  const [reason, setReason] = useState("");
  const [resolution, setResolution] = useState(inc.resolution_summary);
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/status", {
          params: { path: { org_id: orgId, incident_id: inc.id } },
          body: { status: target!, reason, resolution_summary: target === "resolved" ? resolution : null },
        }),
      ),
    onSuccess: (d) => {
      toast.success(`Incident moved to ${d.status}`);
      setTarget(null);
      setReason("");
      done(d);
    },
  });
  const transitions = (inc.allowed_transitions ?? []) as Status[];
  if (!can(P.INCIDENTS_WRITE) || transitions.length === 0) return null;
  const needsCommand = (s: Status) => s === "resolved" || (inc.status === "resolved" && (s === "investigating" || s === "closed"));
  return (
    <>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Change status">
        {transitions.map((s) => (
          <Button
            key={s}
            size="sm"
            variant={s === "resolved" ? "primary" : "secondary"}
            disabled={needsCommand(s) && !can(P.INCIDENTS_COMMAND)}
            title={needsCommand(s) && !can(P.INCIDENTS_COMMAND) ? "Requires incident command permission" : undefined}
            onClick={() => setTarget(s)}
          >
            {inc.status === "resolved" && s === "investigating" ? "Reopen" : `Mark ${s}`}
          </Button>
        ))}
      </div>
      <Dialog
        open={target !== null}
        onOpenChange={(o) => !o && setTarget(null)}
        title={`Move incident to ${target}`}
        footer={
          <Button loading={m.isPending} onClick={() => m.mutate()} disabled={target === "resolved" && !resolution.trim()}>
            Confirm
          </Button>
        }
      >
        <div className="space-y-4">
          {target === "resolved" && (
            <Field label="Resolution summary" hint="Required. What stopped the impact?">
              {(p) => <Textarea {...p} rows={4} required value={resolution} onChange={(e) => setResolution(e.target.value)} />}
            </Field>
          )}
          <Field label={inc.status === "resolved" && target === "investigating" ? "Reason for reopening (required)" : "Note (optional)"}>
            {(p) => <Textarea {...p} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />}
          </Field>
        </div>
      </Dialog>
    </>
  );
}

export function SeverityControl({ inc }: { inc: Incident }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const [sev, setSev] = useState<Severity | null>(null);
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/severity", {
          params: { path: { org_id: orgId, incident_id: inc.id } },
          body: { severity: sev!, reason },
        }),
      ),
    onSuccess: (d) => {
      toast.success(`Severity set to ${d.severity}`);
      setSev(null);
      setReason("");
      done(d);
    },
  });
  if (!can(P.INCIDENTS_WRITE)) return null;
  return (
    <>
      <Select aria-label="Change severity" className="w-28" value={inc.severity} onChange={(e) => setSev(e.target.value as Severity)}>
        {SEVERITIES.map((s) => (
          <option key={s}>{s}</option>
        ))}
      </Select>
      <Dialog
        open={sev !== null}
        onOpenChange={(o) => !o && setSev(null)}
        title={`Change severity ${inc.severity} → ${sev}`}
        footer={
          <Button loading={m.isPending} disabled={reason.trim().length < 3} onClick={() => m.mutate()}>
            Change severity
          </Button>
        }
      >
        <Field label="Reason" hint="Recorded on the timeline.">
          {(p) => <Textarea {...p} rows={2} required value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
      </Dialog>
    </>
  );
}

export function PersonSelect({ inc, role }: { inc: Incident; role: "owner" | "commander" }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const members = useMembers();
  const current = role === "owner" ? inc.owner_id : inc.commander_id;
  const m = useMutation({
    mutationFn: (userId: string | null) =>
      role === "owner"
        ? unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/assign", { params: { path: { org_id: orgId, incident_id: inc.id } }, body: { user_id: userId } }))
        : unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/commander", { params: { path: { org_id: orgId, incident_id: inc.id } }, body: { user_id: userId } })),
    onSuccess: (d) => {
      toast.success(role === "owner" ? "Owner updated" : "Commander updated");
      done(d);
    },
  });
  const allowed = role === "owner" ? can(P.INCIDENTS_WRITE) : can(P.INCIDENTS_COMMAND);
  const label = role === "owner" ? inc.owner_label : inc.commander_label;
  if (!allowed || !members.data) return <span>{label ?? "Unassigned"}</span>;
  return (
    <Select
      aria-label={role === "owner" ? "Owner" : "Incident commander"}
      className="h-8 w-full max-w-56 text-xs"
      value={current ?? ""}
      disabled={m.isPending}
      onChange={(e) => m.mutate(e.target.value || null)}
    >
      <option value="">Unassigned</option>
      {members.data.map((mb) => (
        <option key={mb.user_id} value={mb.user_id}>
          {mb.full_name}
        </option>
      ))}
    </Select>
  );
}

export function EscalateButton({ inc }: { inc: Incident }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/escalate", { params: { path: { org_id: orgId, incident_id: inc.id } }, body: { reason } })),
    onSuccess: (d) => {
      toast.success(`Escalated to level ${d.escalation_level}`);
      setOpen(false);
      setReason("");
      done(d);
    },
  });
  if (!can(P.INCIDENTS_WRITE) || ["resolved", "closed"].includes(inc.status)) return null;
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <ArrowUpCircle className="h-3.5 w-3.5" /> Escalate
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Escalate incident"
        description="Notifies incident commanders and administrators and raises the escalation level."
        footer={
          <Button loading={m.isPending} disabled={reason.trim().length < 3} onClick={() => m.mutate()}>
            Escalate
          </Button>
        }
      >
        <Field label="Reason">{(p) => <Textarea {...p} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </Dialog>
    </>
  );
}

export function HandoverButton({ inc }: { inc: Incident }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const members = useMembers();
  const [open, setOpen] = useState(false);
  const [to, setTo] = useState("");
  const [summary, setSummary] = useState("");
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents/{incident_id}/handover", {
          params: { path: { org_id: orgId, incident_id: inc.id } },
          body: { to_user_id: to, summary },
        }),
      ),
    onSuccess: (d) => {
      toast.success("Handover recorded");
      setOpen(false);
      done(d);
    },
  });
  if (!can(P.INCIDENTS_WRITE) || ["closed"].includes(inc.status)) return null;
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        <Handshake className="h-3.5 w-3.5" /> Hand over
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        wide
        title="Hand over ownership"
        description="Transfers ownership and records a handover note. Generate an AI handover draft from the AI tab to start from a summary of the evidence."
        footer={
          <Button loading={m.isPending} disabled={!to || summary.trim().length < 10} onClick={() => m.mutate()}>
            Hand over
          </Button>
        }
      >
        <div className="space-y-4">
          <Field label="New owner">
            {(p) => (
              <Select {...p} value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">Select…</option>
                {members.data
                  ?.filter((mb) => mb.user_id !== inc.owner_id)
                  .map((mb) => (
                    <option key={mb.user_id} value={mb.user_id}>
                      {mb.full_name} ({mb.role_label})
                    </option>
                  ))}
              </Select>
            )}
          </Field>
          <Field label="Handover summary" hint="Current state, what's been tried, open questions, next steps. At least 10 characters.">
            {(p) => <Textarea {...p} rows={8} value={summary} onChange={(e) => setSummary(e.target.value)} />}
          </Field>
        </div>
      </Dialog>
    </>
  );
}

export function EditIncidentButton({ inc }: { inc: Incident }) {
  const { orgId, can } = useOrg();
  const done = useIncidentInvalidate(inc.id);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({
    title: inc.title,
    description: inc.description,
    customer_impact: inc.customer_impact,
    impact_summary: inc.impact_summary,
    root_cause_summary: inc.root_cause_summary,
  });
  const m = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/v1/orgs/{org_id}/incidents/{incident_id}", { params: { path: { org_id: orgId, incident_id: inc.id } }, body: f })),
    onSuccess: (d) => {
      toast.success("Incident updated");
      setOpen(false);
      done(d);
    },
  });
  if (!can(P.INCIDENTS_WRITE)) return null;
  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        onClick={() => {
          setF({ title: inc.title, description: inc.description, customer_impact: inc.customer_impact, impact_summary: inc.impact_summary, root_cause_summary: inc.root_cause_summary });
          setOpen(true);
        }}
      >
        <Pencil className="h-3.5 w-3.5" /> Edit
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        wide
        title={`Edit incident #${inc.number}`}
        footer={
          <Button type="submit" form="edit-incident" loading={m.isPending}>
            Save
          </Button>
        }
      >
        <form
          id="edit-incident"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            m.mutate();
          }}
        >
          <Field label="Title">{(p) => <Input {...p} required minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
          <Field label="Description">{(p) => <Textarea {...p} rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
          <Checkbox label="Customer impact" checked={f.customer_impact} onChange={(e) => setF({ ...f, customer_impact: e.target.checked })} />
          <Field label="Impact summary">{(p) => <Textarea {...p} rows={2} value={f.impact_summary} onChange={(e) => setF({ ...f, impact_summary: e.target.value })} />}</Field>
          <Field label="Root cause summary" hint="Record only what the evidence supports; hypotheses belong in notes or the postmortem.">
            {(p) => <Textarea {...p} rows={2} value={f.root_cause_summary} onChange={(e) => setF({ ...f, root_cause_summary: e.target.value })} />}
          </Field>
        </form>
      </Dialog>
    </>
  );
}

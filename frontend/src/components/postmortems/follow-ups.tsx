"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap, type S } from "@/lib/api/client";
import { useMembers } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";

type FU = S<"FollowUpOut">;
type Status = NonNullable<S<"FollowUpUpdate">["status"]>;
type Priority = NonNullable<S<"FollowUpIn">["priority"]>;

export function useFollowUpInvalidate() {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["follow-ups", orgId] });
    qc.invalidateQueries({ queryKey: ["postmortem", orgId] });
    qc.invalidateQueries({ queryKey: ["overview", orgId] });
  };
}

export function FollowUpForm({ open, onOpenChange, incidentId, postmortemId, item }: { open: boolean; onOpenChange: (o: boolean) => void; incidentId?: string | null; postmortemId?: string | null; item?: FU }) {
  const { orgId } = useOrg();
  const done = useFollowUpInvalidate();
  const members = useMembers(open);
  const [f, setF] = useState({
    title: item?.title ?? "",
    description: item?.description ?? "",
    owner_id: item?.owner_id ?? "",
    due_date: item?.due_date ?? "",
    priority: (item?.priority ?? "P3") as Priority,
    external_url: item?.external_url ?? "",
  });
  const m = useMutation({
    mutationFn: () => {
      const body = { ...f, owner_id: f.owner_id || null, due_date: f.due_date || null, external_url: f.external_url || null };
      return item
        ? unwrap(api.PATCH("/api/v1/orgs/{org_id}/follow-ups/{follow_up_id}", { params: { path: { org_id: orgId, follow_up_id: item.id } }, body }))
        : unwrap(
            api.POST("/api/v1/orgs/{org_id}/follow-ups", {
              params: { path: { org_id: orgId } },
              body: { ...body, incident_id: incidentId ?? null, postmortem_id: postmortemId ?? null },
            }),
          );
    },
    onSuccess: () => {
      toast.success(item ? "Follow-up updated" : "Follow-up created");
      onOpenChange(false);
      done();
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={item ? "Edit follow-up" : "New follow-up"}
      footer={
        <Button type="submit" form="fu-form" loading={m.isPending}>
          Save
        </Button>
      }
    >
      <form
        id="fu-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Title" className="sm:col-span-2">
          {(p) => <Input {...p} required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}
        </Field>
        <Field label="Owner">
          {(p) => (
            <Select {...p} value={f.owner_id} onChange={(e) => setF({ ...f, owner_id: e.target.value })}>
              <option value="">Unassigned</option>
              {members.data?.map((mb) => (
                <option key={mb.user_id} value={mb.user_id}>
                  {mb.full_name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Priority">
          {(p) => (
            <Select {...p} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value as Priority })}>
              {["P1", "P2", "P3", "P4"].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Due date">{(p) => <Input {...p} type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} />}</Field>
        <Field label="Tracker link">{(p) => <Input {...p} type="url" placeholder="https://…" value={f.external_url} onChange={(e) => setF({ ...f, external_url: e.target.value })} />}</Field>
        <Field label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}
        </Field>
      </form>
    </Dialog>
  );
}

export function FollowUpTable({ items, showIncident }: { items: FU[]; showIncident?: boolean }) {
  const { orgId, base, can } = useOrg();
  const done = useFollowUpInvalidate();
  const [editing, setEditing] = useState<FU | null>(null);
  const setStatus = useMutation({
    mutationFn: (v: { id: string; status: Status }) =>
      unwrap(api.PATCH("/api/v1/orgs/{org_id}/follow-ups/{follow_up_id}", { params: { path: { org_id: orgId, follow_up_id: v.id } }, body: { status: v.status } })),
    onSuccess: done,
  });
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/follow-ups/{follow_up_id}", { params: { path: { org_id: orgId, follow_up_id: id } } })),
    onSuccess: () => {
      toast.success("Follow-up deleted");
      done();
    },
  });
  const canWrite = can(P.POSTMORTEMS_WRITE);
  return (
    <>
      <Table label="Follow-up tasks">
        <THead>
          <tr>
            <Th>Task</Th>
            <Th>Priority</Th>
            <Th>Owner</Th>
            <Th>Due</Th>
            <Th>Status</Th>
            {showIncident && <Th>Incident</Th>}
            <Th>
              <span className="sr-only">Actions</span>
            </Th>
          </tr>
        </THead>
        <tbody>
          {items.map((t) => (
            <Tr key={t.id}>
              <Td className="min-w-56">
                {canWrite ? (
                  <button className="text-left font-medium text-primary hover:underline" onClick={() => setEditing(t)}>
                    {t.title}
                  </button>
                ) : (
                  <span className="font-medium">{t.title}</span>
                )}
                {t.external_url && (
                  <a href={t.external_url} target="_blank" rel="noreferrer noopener" className="ml-2 inline-flex text-fg-muted hover:text-fg" aria-label="Open in tracker">
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
                {t.description && <p className="text-xs text-fg-muted">{t.description}</p>}
              </Td>
              <Td>
                <Badge tone={t.priority === "P1" ? "danger" : t.priority === "P2" ? "warning" : "neutral"}>{t.priority}</Badge>
              </Td>
              <Td>{t.owner_label ?? "—"}</Td>
              <Td className="whitespace-nowrap">
                {t.due_date ?? "—"} {t.overdue && <Badge tone="danger">overdue</Badge>}
              </Td>
              <Td>
                {canWrite ? (
                  <select
                    aria-label={`Status of ${t.title}`}
                    className="h-8 rounded-md border border-border bg-surface px-2 text-xs"
                    value={t.status}
                    onChange={(e) => setStatus.mutate({ id: t.id, status: e.target.value as Status })}
                  >
                    {["open", "in_progress", "done", "cancelled"].map((s) => (
                      <option key={s} value={s}>
                        {s.replace("_", " ")}
                      </option>
                    ))}
                  </select>
                ) : (
                  <StatusBadge status={t.status} />
                )}
              </Td>
              {showIncident && (
                <Td>
                  {t.incident_id ? (
                    <Link className="text-primary hover:underline" href={`${base}/incidents/${t.incident_id}`}>
                      #{t.incident_number}
                    </Link>
                  ) : (
                    "—"
                  )}
                </Td>
              )}
              <Td className="text-right">
                {canWrite && (
                  <ConfirmButton
                    title="Delete follow-up?"
                    danger
                    confirmLabel="Delete"
                    onConfirm={() => del.mutateAsync(t.id)}
                    trigger={(open) => (
                      <Button size="icon" variant="ghost" aria-label={`Delete ${t.title}`} onClick={open}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  />
                )}
              </Td>
            </Tr>
          ))}
        </tbody>
      </Table>
      {editing && <FollowUpForm open onOpenChange={(o) => !o && setEditing(null)} item={editing} />}
    </>
  );
}

export function NewFollowUpButton({ incidentId, postmortemId }: { incidentId?: string | null; postmortemId?: string | null }) {
  const { can } = useOrg();
  const [open, setOpen] = useState(false);
  if (!can(P.POSTMORTEMS_WRITE)) return null;
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        <Plus className="h-3.5 w-3.5" /> Add follow-up
      </Button>
      {open && <FollowUpForm open onOpenChange={setOpen} incidentId={incidentId} postmortemId={postmortemId} />}
    </>
  );
}

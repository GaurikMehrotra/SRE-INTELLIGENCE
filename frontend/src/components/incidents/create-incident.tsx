"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, unwrap } from "@/lib/api/client";
import { useMembers, useServices } from "@/lib/hooks";
import { SEVERITIES, type Severity } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { toLocalInput } from "@/lib/utils";

export function CreateIncidentDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { orgId, base } = useOrg();
  const router = useRouter();
  const qc = useQueryClient();
  const services = useServices();
  const members = useMembers(open);
  const [f, setF] = useState({
    title: "",
    description: "",
    severity: "SEV-3" as Severity,
    service_ids: [] as string[],
    commander_id: "",
    started_at: toLocalInput(new Date()),
    customer_impact: false,
  });
  const m = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/incidents", {
          params: { path: { org_id: orgId } },
          body: {
            title: f.title,
            description: f.description,
            severity: f.severity,
            service_ids: f.service_ids,
            commander_id: f.commander_id || null,
            started_at: f.started_at ? new Date(f.started_at).toISOString() : null,
            customer_impact: f.customer_impact,
          },
        }),
      ),
    onSuccess: (inc) => {
      toast.success(`Incident #${inc.number} declared`);
      qc.invalidateQueries({ queryKey: ["incidents", orgId] });
      onOpenChange(false);
      router.push(`${base}/incidents/${inc.id}`);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      wide
      title="Declare incident"
      description="Use this when a responder recognises an incident before (or without) an alert."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="incident-form" loading={m.isPending}>
            Declare
          </Button>
        </>
      }
    >
      <form
        id="incident-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Title" className="sm:col-span-2">
          {(p) => <Input {...p} required minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}
        </Field>
        <Field label="Severity">
          {(p) => (
            <Select {...p} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value as Severity })}>
              {SEVERITIES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Started at">{(p) => <Input {...p} type="datetime-local" value={f.started_at} onChange={(e) => setF({ ...f, started_at: e.target.value })} />}</Field>
        <Field label="Affected services" hint="Ctrl/Cmd-click to select several" className="sm:col-span-2">
          {(p) => (
            <Select
              {...p}
              multiple
              className="h-28"
              value={f.service_ids}
              onChange={(e) => setF({ ...f, service_ids: Array.from(e.target.selectedOptions, (o) => o.value) })}
            >
              {services.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Incident commander">
          {(p) => (
            <Select {...p} value={f.commander_id} onChange={(e) => setF({ ...f, commander_id: e.target.value })}>
              <option value="">Unassigned</option>
              {members.data?.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name} ({m.role_label})
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="flex items-end">
          <Checkbox label="Customer impact" checked={f.customer_impact} onChange={(e) => setF({ ...f, customer_impact: e.target.checked })} />
        </div>
        <Field label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}
        </Field>
      </form>
    </Dialog>
  );
}

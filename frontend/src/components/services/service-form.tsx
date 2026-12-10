"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, unwrap, type S } from "@/lib/api/client";
import { useTeams } from "@/lib/hooks";
import { useOrg } from "@/lib/session";

const KINDS = ["application", "database", "external_api", "queue", "cache", "gateway"] as const;
type Kind = (typeof KINDS)[number];

export function ServiceFormDialog({ open, onOpenChange, service }: { open: boolean; onOpenChange: (o: boolean) => void; service?: S<"ServiceOut"> }) {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const teams = useTeams(open);
  const [f, setF] = useState(() => ({
    name: service?.name ?? "",
    display_name: service?.display_name ?? "",
    description: service?.description ?? "",
    kind: (service?.kind ?? "application") as Kind,
    tier: service?.tier ?? 3,
    environment: service?.environment ?? "production",
    team_id: service?.team_id ?? "",
    repository_url: service?.repository_url ?? "",
    dashboard_url: service?.dashboard_url ?? "",
    health_url: service?.health_url ?? "",
    is_sandbox: service?.is_sandbox ?? false,
    tags: (service?.tags ?? []).join(", "),
  }));
  const set = (patch: Partial<typeof f>) => setF((x) => ({ ...x, ...patch }));
  const body = () => ({
    display_name: f.display_name || undefined,
    description: f.description,
    kind: f.kind,
    tier: Number(f.tier),
    environment: f.environment,
    team_id: f.team_id || null,
    repository_url: f.repository_url || null,
    dashboard_url: f.dashboard_url || null,
    health_url: f.health_url || null,
    is_sandbox: f.is_sandbox,
    tags: f.tags
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean),
  });
  const save = useMutation({
    mutationFn: () =>
      service
        ? unwrap(
            api.PATCH("/api/v1/orgs/{org_id}/services/{service_id}", {
              params: { path: { org_id: orgId, service_id: service.id } },
              body: { ...body(), clear_team: !f.team_id && !!service.team_id },
            }),
          )
        : unwrap(api.POST("/api/v1/orgs/{org_id}/services", { params: { path: { org_id: orgId } }, body: { name: f.name, ...body() } })),
    onSuccess: () => {
      toast.success(service ? "Service updated" : "Service registered");
      qc.invalidateQueries({ queryKey: ["services", orgId] });
      qc.invalidateQueries({ queryKey: ["service", orgId] });
      qc.invalidateQueries({ queryKey: ["topology", orgId] });
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      wide
      title={service ? `Edit ${service.display_name || service.name}` : "Register service"}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="service-form" loading={save.isPending}>
            {service ? "Save" : "Register"}
          </Button>
        </>
      }
    >
      <form
        id="service-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="Name" hint={service ? "Names are immutable: they match telemetry labels." : "Must match the service label in your metrics, logs and traces."}>
          {(p) => <Input {...p} required disabled={!!service} pattern="[a-z0-9][a-z0-9._-]*" value={f.name} onChange={(e) => set({ name: e.target.value })} />}
        </Field>
        <Field label="Display name">{(p) => <Input {...p} value={f.display_name} onChange={(e) => set({ display_name: e.target.value })} />}</Field>
        <Field label="Kind">
          {(p) => (
            <Select {...p} value={f.kind} onChange={(e) => set({ kind: e.target.value as Kind })}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {k.replace("_", " ")}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Tier" hint="1 = most critical">
          {(p) => (
            <Select {...p} value={f.tier} onChange={(e) => set({ tier: Number(e.target.value) })}>
              {[1, 2, 3, 4].map((t) => (
                <option key={t} value={t}>
                  Tier {t}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Environment">{(p) => <Input {...p} value={f.environment} onChange={(e) => set({ environment: e.target.value })} />}</Field>
        <Field label="Owning team">
          {(p) => (
            <Select {...p} value={f.team_id} onChange={(e) => set({ team_id: e.target.value })}>
              <option value="">No team</option>
              {teams.data?.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={2} value={f.description} onChange={(e) => set({ description: e.target.value })} />}
        </Field>
        <Field label="Repository URL">{(p) => <Input {...p} type="url" value={f.repository_url} onChange={(e) => set({ repository_url: e.target.value })} />}</Field>
        <Field label="Dashboard URL">{(p) => <Input {...p} type="url" value={f.dashboard_url} onChange={(e) => set({ dashboard_url: e.target.value })} />}</Field>
        <Field label="Health check URL">{(p) => <Input {...p} type="url" value={f.health_url} onChange={(e) => set({ health_url: e.target.value })} />}</Field>
        <Field label="Tags" hint="Comma separated">
          {(p) => <Input {...p} value={f.tags} onChange={(e) => set({ tags: e.target.value })} />}
        </Field>
        <Checkbox
          className="sm:col-span-2"
          label="Sandbox service (eligible for approved fault-injection and remediation simulations)"
          checked={f.is_sandbox}
          onChange={(e) => set({ is_sandbox: e.target.checked })}
        />
      </form>
    </Dialog>
  );
}

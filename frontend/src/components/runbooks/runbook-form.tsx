"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Tabs } from "@/components/ui/tabs";
import { api, unwrap, type S } from "@/lib/api/client";
import { loose, useServices, useTeams } from "@/lib/hooks";
import { useOrg } from "@/lib/session";

export function RunbookFormDialog({ open, onOpenChange, runbook }: { open: boolean; onOpenChange: (o: boolean) => void; runbook?: S<"RunbookOut"> }) {
  const { orgId, base } = useOrg();
  const router = useRouter();
  const qc = useQueryClient();
  const services = useServices();
  const teams = useTeams(open);
  const [f, setF] = useState({
    title: runbook?.title ?? "",
    summary: runbook?.summary ?? "",
    content: runbook?.content ?? "## When to use\n\n## Checks\n\n1. \n\n## Mitigation\n\n## Escalation\n",
    tags: (runbook?.tags ?? []).join(", "),
    service_ids: loose<{ id: string }[]>(runbook?.services ?? []).map((s) => s.id),
    visibility_team_ids: runbook?.visibility_team_ids ?? [],
    change_note: "",
  });
  const m = useMutation({
    mutationFn: () => {
      const body = {
        title: f.title,
        summary: f.summary,
        content: f.content,
        tags: f.tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        service_ids: f.service_ids,
        visibility_team_ids: f.visibility_team_ids,
      };
      return runbook
        ? unwrap(api.PATCH("/api/v1/orgs/{org_id}/runbooks/{runbook_id}", { params: { path: { org_id: orgId, runbook_id: runbook.id } }, body: { ...body, change_note: f.change_note } }))
        : unwrap(api.POST("/api/v1/orgs/{org_id}/runbooks", { params: { path: { org_id: orgId } }, body }));
    },
    onSuccess: (rb) => {
      toast.success(runbook ? `Saved as version ${rb.current_version}` : "Runbook created");
      qc.invalidateQueries({ queryKey: ["runbooks", orgId] });
      qc.invalidateQueries({ queryKey: ["runbook", orgId, rb.id] });
      onOpenChange(false);
      if (!runbook) router.push(`${base}/runbooks/${rb.id}`);
    },
  });
  const multi = (e: React.ChangeEvent<HTMLSelectElement>) => Array.from(e.target.selectedOptions, (o) => o.value);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      wide
      title={runbook ? `Edit ${runbook.title}` : "New runbook"}
      footer={
        <Button type="submit" form="runbook-form" loading={m.isPending}>
          {runbook ? "Save new version" : "Create"}
        </Button>
      }
    >
      <form
        id="runbook-form"
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          m.mutate();
        }}
      >
        <Field label="Title" className="sm:col-span-2">
          {(p) => <Input {...p} required minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}
        </Field>
        <Field label="Summary" className="sm:col-span-2">
          {(p) => <Input {...p} value={f.summary} onChange={(e) => setF({ ...f, summary: e.target.value })} />}
        </Field>
        <div className="sm:col-span-2">
          <Tabs
            tabs={[
              {
                value: "edit",
                label: "Markdown",
                content: (
                  <Field label="Content">
                    {(p) => <Textarea {...p} rows={14} required className="font-mono text-xs" value={f.content} onChange={(e) => setF({ ...f, content: e.target.value })} />}
                  </Field>
                ),
              },
              {
                value: "preview",
                label: "Preview",
                content: (
                  <div className="prose-runbook max-h-96 overflow-y-auto rounded-md border border-border p-3 text-sm">
                    <ReactMarkdown>{f.content}</ReactMarkdown>
                  </div>
                ),
              },
            ]}
          />
        </div>
        <Field label="Services" hint="Ctrl/Cmd-click for several. Used for recommendations.">
          {(p) => (
            <Select {...p} multiple className="h-28" value={f.service_ids} onChange={(e) => setF({ ...f, service_ids: multi(e) })}>
              {services.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Visible to teams" hint="None selected = whole organisation">
          {(p) => (
            <Select {...p} multiple className="h-28" value={f.visibility_team_ids} onChange={(e) => setF({ ...f, visibility_team_ids: multi(e) })}>
              {teams.data?.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Tags" hint="Comma separated">
          {(p) => <Input {...p} value={f.tags} onChange={(e) => setF({ ...f, tags: e.target.value })} />}
        </Field>
        {runbook && (
          <Field label="Change note">
            {(p) => <Input {...p} placeholder="What changed?" value={f.change_note} onChange={(e) => setF({ ...f, change_note: e.target.value })} />}
          </Field>
        )}
      </form>
    </Dialog>
  );
}

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArchiveRestore, History, Pencil } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import ReactMarkdown from "react-markdown";
import { toast } from "sonner";
import { RunbookFormDialog } from "@/components/runbooks/runbook-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { PageHeader } from "@/components/ui/page";
import { ErrorState, Query, Spinner } from "@/components/ui/states";
import { api, unwrap, type S } from "@/lib/api/client";
import { loose } from "@/lib/hooks";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate } from "@/lib/utils";

export default function RunbookPage({ params }: { params: Promise<{ runbookId: string }> }) {
  const { runbookId } = use(params);
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [version, setVersion] = useState<S<"VersionOut"> | null>(null);
  const path = { org_id: orgId, runbook_id: runbookId };
  const q = useQuery({ queryKey: ["runbook", orgId, runbookId], queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/runbooks/{runbook_id}", { params: { path } })) });
  const versions = useQuery({
    queryKey: ["runbook-versions", orgId, runbookId, q.data?.current_version],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/runbooks/{runbook_id}/versions", { params: { path } })),
  });
  const refresh = (rb?: S<"RunbookOut">) => {
    if (rb) qc.setQueryData(["runbook", orgId, runbookId], rb);
    qc.invalidateQueries({ queryKey: ["runbook", orgId, runbookId] });
    qc.invalidateQueries({ queryKey: ["runbooks", orgId] });
  };
  const archive = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/orgs/{org_id}/runbooks/{runbook_id}", { params: { path } })),
    onSuccess: () => {
      toast.success("Runbook archived");
      refresh();
    },
  });
  const restore = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/v1/orgs/{org_id}/runbooks/{runbook_id}", { params: { path }, body: { archived: false, change_note: "Restored" } })),
    onSuccess: (rb) => {
      toast.success("Runbook restored");
      refresh(rb);
    },
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const rb = q.data;
  const canWrite = can(P.RUNBOOKS_WRITE);
  return (
    <>
      <PageHeader
        breadcrumb={
          <Link href={`${base}/runbooks`} className="hover:underline">
            Runbooks
          </Link>
        }
        title={
          <span className="flex flex-wrap items-center gap-2">
            {rb.title} {rb.archived && <Badge tone="warning">archived</Badge>}
          </span>
        }
        description={rb.summary || undefined}
        actions={
          canWrite && (
            <>
              {!rb.archived && (
                <Button variant="secondary" onClick={() => setEditing(true)}>
                  <Pencil className="h-4 w-4" /> Edit
                </Button>
              )}
              {rb.archived ? (
                <Button variant="secondary" loading={restore.isPending} onClick={() => restore.mutate()}>
                  <ArchiveRestore className="h-4 w-4" /> Restore
                </Button>
              ) : (
                <ConfirmButton
                  title="Archive runbook?"
                  description="Archived runbooks are no longer recommended. Versions are kept and it can be restored."
                  confirmLabel="Archive"
                  danger
                  loading={archive.isPending}
                  onConfirm={() => archive.mutateAsync()}
                  trigger={(open) => (
                    <Button variant="secondary" onClick={open}>
                      <Archive className="h-4 w-4" /> Archive
                    </Button>
                  )}
                />
              )}
            </>
          )
        }
      />
      <div className="grid gap-5 xl:grid-cols-[1fr_300px]">
        <Card>
          <CardBody>
            <article className="prose-runbook text-sm">
              <ReactMarkdown>{rb.content}</ReactMarkdown>
            </article>
          </CardBody>
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Details" />
            <CardBody className="space-y-2 text-sm">
              <p>
                Version {rb.current_version} · updated {fmtDate(rb.updated_at)}
              </p>
              <div className="flex flex-wrap gap-1">
                {loose<{ id: string; name: string }[]>(rb.services ?? []).map((s) => (
                  <Link key={s.id} href={`${base}/services/${s.id}`}>
                    <Badge tone="info">{s.name}</Badge>
                  </Link>
                ))}
                {rb.tags.map((t) => (
                  <Badge key={t}>{t}</Badge>
                ))}
              </div>
              <p className="text-xs text-fg-muted">{rb.visibility_team_ids.length ? `Visible to ${rb.visibility_team_ids.length} team(s)` : "Visible to the whole organisation"}</p>
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Version history" />
            <Query q={versions}>
              {(vs) => (
                <ul className="divide-y divide-border text-sm">
                  {vs.map((v) => (
                    <li key={v.version} className="flex items-start gap-2 px-4 py-2">
                      <History className="mt-0.5 h-3.5 w-3.5 text-fg-muted" aria-hidden />
                      <div className="min-w-0 flex-1">
                        <button className="font-medium text-primary hover:underline" onClick={() => setVersion(v)}>
                          v{v.version}
                        </button>
                        <span className="ml-2 text-xs text-fg-muted">
                          {v.author_label ?? "—"} · {fmtDate(v.created_at)}
                        </span>
                        {v.change_note && <p className="text-xs text-fg-muted">{v.change_note}</p>}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Query>
          </Card>
        </div>
      </div>
      {editing && <RunbookFormDialog open onOpenChange={setEditing} runbook={rb} />}
      <Dialog open={!!version} onOpenChange={(o) => !o && setVersion(null)} wide title={`${version?.title ?? ""} — v${version?.version ?? ""}`} description={version?.change_note || undefined}>
        <article className="prose-runbook text-sm">
          <ReactMarkdown>{version?.content ?? ""}</ReactMarkdown>
        </article>
      </Dialog>
    </>
  );
}

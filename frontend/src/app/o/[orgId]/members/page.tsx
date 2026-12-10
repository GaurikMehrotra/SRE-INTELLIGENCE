"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, Trash2, UserMinus, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page";
import { EmptyState, Query, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { api, unwrap, type S } from "@/lib/api/client";
import { useMembers, useTeams, useUrlState } from "@/lib/hooks";
import { P, ROLES, type RoleValue } from "@/lib/permissions";
import { useMe, useOrg } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

const ROLE_HELP: Record<RoleValue, string> = {
  owner: "Everything, including deleting the organisation.",
  admin: "Manage members, integrations, quotas and settings.",
  incident_commander: "Command incidents, approve remediations and postmortems.",
  sre_engineer: "Respond, run diagnostics, propose remediations, manage rules and runbooks.",
  engineer: "Respond to incidents, add notes and evidence, run diagnostics.",
  observer: "Read-only access.",
};

function MembersTab() {
  const { orgId, can } = useOrg();
  const me = useMe();
  const qc = useQueryClient();
  const q = useMembers();
  const canManage = can(P.MEMBERS_MANAGE);
  const myRole = me.data?.memberships.find((m) => m.org_id === orgId)?.role;
  const change = useMutation({
    mutationFn: (v: { id: string; role: RoleValue }) => unwrap(api.PATCH("/api/v1/orgs/{org_id}/members/{membership_id}", { params: { path: { org_id: orgId, membership_id: v.id } }, body: { role: v.role } })),
    onSuccess: (d) => {
      toast.success("Role updated");
      qc.setQueryData(["members", orgId], d);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/members/{membership_id}", { params: { path: { org_id: orgId, membership_id: id } } })),
    onSuccess: () => {
      toast.success("Member removed");
      qc.invalidateQueries({ queryKey: ["members", orgId] });
    },
  });
  return (
    <Card>
      <Query q={q} loading={<TableSkeleton />} empty={<EmptyState title="No members" />}>
        {(rows) => (
          <Table label="Members">
            <THead>
              <tr>
                <Th>Member</Th>
                <Th>Role</Th>
                <Th>Teams</Th>
                <Th>Joined</Th>
                <Th>Last sign-in</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((m) => {
                const self = m.user_id === me.data?.user.id;
                const editable = canManage && !self && (m.role !== "owner" || myRole === "owner");
                return (
                  <Tr key={m.id}>
                    <Td>
                      <p className="font-medium">
                        {m.full_name} {self && <Badge>you</Badge>}
                      </p>
                      <p className="text-xs text-fg-muted">{m.email}</p>
                    </Td>
                    <Td>
                      {editable ? (
                        <Select aria-label={`Role of ${m.full_name}`} className="h-8 w-48 text-xs" value={m.role} onChange={(e) => change.mutate({ id: m.id, role: e.target.value as RoleValue })}>
                          {ROLES.filter((r) => r.value !== "owner" || myRole === "owner").map((r) => (
                            <option key={r.value} value={r.value}>
                              {r.label}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <Badge tone={m.role === "owner" ? "primary" : "neutral"}>{m.role_label}</Badge>
                      )}
                    </Td>
                    <Td>{m.teams.join(", ") || "—"}</Td>
                    <Td className="whitespace-nowrap">{fmtDate(m.joined_at)}</Td>
                    <Td className="whitespace-nowrap">{timeAgo(m.last_login_at)}</Td>
                    <Td className="text-right">
                      {editable && (
                        <ConfirmButton
                          title={`Remove ${m.full_name}?`}
                          description="They lose access immediately; their history is kept."
                          danger
                          confirmLabel="Remove"
                          onConfirm={() => remove.mutateAsync(m.id)}
                          trigger={(open) => (
                            <Button size="icon" variant="ghost" aria-label={`Remove ${m.full_name}`} onClick={open}>
                              <UserMinus className="h-4 w-4" />
                            </Button>
                          )}
                        />
                      )}
                    </Td>
                  </Tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Query>
      <CardBody className="border-t border-border">
        <h3 className="mb-2 text-sm font-semibold">Roles</h3>
        <dl className="grid gap-1 text-sm sm:grid-cols-2">
          {ROLES.map((r) => (
            <div key={r.value}>
              <dt className="inline font-medium">{r.label}: </dt>
              <dd className="inline text-fg-muted">{ROLE_HELP[r.value]}</dd>
            </div>
          ))}
        </dl>
      </CardBody>
    </Card>
  );
}

function InvitationsTab() {
  const { orgId, can } = useOrg();
  const me = useMe();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<RoleValue>("engineer");
  const [created, setCreated] = useState<S<"InvitationCreated"> | null>(null);
  const myRole = me.data?.memberships.find((m) => m.org_id === orgId)?.role;
  const q = useQuery({
    queryKey: ["invitations", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/invitations", { params: { path: { org_id: orgId } } })),
    enabled: can(P.MEMBERS_MANAGE),
  });
  const invite = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/invitations", { params: { path: { org_id: orgId } }, body: { email, role } })),
    onSuccess: (inv) => {
      setOpen(false);
      setEmail("");
      setCreated(inv);
      qc.invalidateQueries({ queryKey: ["invitations", orgId] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/invitations/{invitation_id}", { params: { path: { org_id: orgId, invitation_id: id } } })),
    onSuccess: () => {
      toast.success("Invitation revoked");
      qc.invalidateQueries({ queryKey: ["invitations", orgId] });
    },
  });
  if (!can(P.MEMBERS_MANAGE)) return <EmptyState title="Only administrators can manage invitations" />;
  return (
    <Card>
      <CardHeader
        title="Invitations"
        description="Invitees receive an email link. You can also copy the link right after creating it."
        actions={
          <Button onClick={() => setOpen(true)}>
            <Plus className="h-4 w-4" /> Invite
          </Button>
        }
      />
      <Query q={q} empty={<EmptyState title="No invitations" />}>
        {(rows) => (
          <Table label="Invitations">
            <THead>
              <tr>
                <Th>Email</Th>
                <Th>Role</Th>
                <Th>Status</Th>
                <Th>Invited by</Th>
                <Th>Expires</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((i) => (
                <Tr key={i.id}>
                  <Td>{i.email}</Td>
                  <Td>{ROLES.find((r) => r.value === i.role)?.label ?? i.role}</Td>
                  <Td>
                    <StatusBadge status={i.status} />
                  </Td>
                  <Td>{i.invited_by_name ?? "—"}</Td>
                  <Td className="whitespace-nowrap">{fmtDate(i.expires_at)}</Td>
                  <Td className="text-right">
                    {i.status === "pending" && (
                      <Button size="icon" variant="ghost" aria-label={`Revoke invitation for ${i.email}`} onClick={() => revoke.mutate(i.id)}>
                        <X className="h-4 w-4" />
                      </Button>
                    )}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Query>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title="Invite a member"
        footer={
          <Button type="submit" form="invite-form" loading={invite.isPending}>
            Send invitation
          </Button>
        }
      >
        <form
          id="invite-form"
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            invite.mutate();
          }}
        >
          <Field label="Email">{(p) => <Input {...p} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <Field label="Role" hint={ROLE_HELP[role]}>
            {(p) => (
              <Select {...p} value={role} onChange={(e) => setRole(e.target.value as RoleValue)}>
                {ROLES.filter((r) => r.value !== "owner" || myRole === "owner").map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </form>
      </Dialog>
      <Dialog open={!!created} onOpenChange={(o) => !o && setCreated(null)} title="Invitation created" description={`An email was queued for ${created?.email}. The link below is shown once.`}>
        <div className="flex gap-2">
          <Input readOnly aria-label="Invitation link" value={created?.accept_url ?? ""} className="font-mono text-xs" />
          <Button
            variant="secondary"
            aria-label="Copy link"
            onClick={() => navigator.clipboard.writeText(created?.accept_url ?? "").then(() => toast.success("Link copied"))}
          >
            <Copy className="h-4 w-4" />
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}

function TeamsTab() {
  const { orgId, can } = useOrg();
  const qc = useQueryClient();
  const teams = useTeams();
  const members = useMembers();
  const [form, setForm] = useState<{ id?: string; name: string; description: string } | null>(null);
  const [adding, setAdding] = useState<Record<string, string>>({});
  const canManage = can(P.TEAMS_MANAGE);
  const set = (d: S<"TeamOut">[]) => {
    qc.setQueryData(["teams", orgId], d);
    qc.invalidateQueries({ queryKey: ["members", orgId] });
  };
  const save = useMutation({
    mutationFn: () =>
      form!.id
        ? unwrap(api.PATCH("/api/v1/orgs/{org_id}/teams/{team_id}", { params: { path: { org_id: orgId, team_id: form!.id } }, body: { name: form!.name, description: form!.description } }))
        : unwrap(api.POST("/api/v1/orgs/{org_id}/teams", { params: { path: { org_id: orgId } }, body: { name: form!.name, description: form!.description } })),
    onSuccess: (d) => {
      toast.success("Team saved");
      setForm(null);
      set(d);
    },
  });
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/teams/{team_id}", { params: { path: { org_id: orgId, team_id: id } } })),
    onSuccess: () => {
      toast.success("Team deleted");
      qc.invalidateQueries({ queryKey: ["teams", orgId] });
    },
  });
  const addMember = useMutation({
    mutationFn: (v: { team: string; user: string }) =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/teams/{team_id}/members", { params: { path: { org_id: orgId, team_id: v.team } }, body: { user_id: v.user } })),
    onSuccess: (d, v) => {
      setAdding({ ...adding, [v.team]: "" });
      set(d);
    },
  });
  const removeMember = useMutation({
    mutationFn: (v: { team: string; user: string }) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/teams/{team_id}/members/{user_id}", { params: { path: { org_id: orgId, team_id: v.team, user_id: v.user } } })),
    onSuccess: set,
  });
  return (
    <div className="space-y-4">
      {canManage && (
        <Button onClick={() => setForm({ name: "", description: "" })}>
          <Plus className="h-4 w-4" /> New team
        </Button>
      )}
      <Query q={teams} empty={<EmptyState title="No teams" description="Teams own services and scope runbook visibility." />}>
        {(rows) => (
          <div className="grid gap-4 lg:grid-cols-2">
            {rows.map((t) => (
              <Card key={t.id}>
                <CardHeader
                  title={t.name}
                  description={`${t.description || "No description"} · ${t.service_count} service(s)`}
                  actions={
                    canManage && (
                      <div className="flex gap-1">
                        <Button size="sm" variant="ghost" onClick={() => setForm({ id: t.id, name: t.name, description: t.description })}>
                          Edit
                        </Button>
                        <ConfirmButton
                          title={`Delete team ${t.name}?`}
                          description="Services owned by the team become unowned."
                          danger
                          confirmLabel="Delete"
                          onConfirm={() => del.mutateAsync(t.id)}
                          trigger={(open) => (
                            <Button size="icon" variant="ghost" aria-label={`Delete team ${t.name}`} onClick={open}>
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          )}
                        />
                      </div>
                    )
                  }
                />
                <ul className="divide-y divide-border text-sm">
                  {t.members.map((m) => (
                    <li key={m.user_id} className="flex items-center gap-2 px-4 py-2">
                      <span className="flex-1">
                        {m.full_name} <span className="text-xs text-fg-muted">{m.email}</span>
                      </span>
                      {canManage && (
                        <Button size="icon" variant="ghost" className="h-7 w-7" aria-label={`Remove ${m.full_name} from ${t.name}`} onClick={() => removeMember.mutate({ team: t.id, user: m.user_id })}>
                          <X className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </li>
                  ))}
                  {t.members.length === 0 && <li className="px-4 py-2 text-fg-muted">No members.</li>}
                </ul>
                {canManage && (
                  <CardBody className="flex gap-2 border-t border-border">
                    <Select aria-label={`Add member to ${t.name}`} className="h-8 flex-1 text-xs" value={adding[t.id] ?? ""} onChange={(e) => setAdding({ ...adding, [t.id]: e.target.value })}>
                      <option value="">Add a member…</option>
                      {members.data
                        ?.filter((m) => !t.members.some((x) => x.user_id === m.user_id))
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.full_name}
                          </option>
                        ))}
                    </Select>
                    <Button size="sm" disabled={!adding[t.id]} onClick={() => addMember.mutate({ team: t.id, user: adding[t.id] })}>
                      Add
                    </Button>
                  </CardBody>
                )}
              </Card>
            ))}
          </div>
        )}
      </Query>
      <Dialog
        open={!!form}
        onOpenChange={(o) => !o && setForm(null)}
        title={form?.id ? "Edit team" : "New team"}
        footer={
          <Button type="submit" form="team-form" loading={save.isPending}>
            Save
          </Button>
        }
      >
        {form && (
          <form
            id="team-form"
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <Field label="Name">{(p) => <Input {...p} required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
            <Field label="Description">{(p) => <Textarea {...p} rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />}</Field>
          </form>
        )}
      </Dialog>
    </div>
  );
}

export default function MembersPage() {
  const url = useUrlState();
  return (
    <>
      <PageHeader title="Members & teams" description="Access is role-based and scoped to this organisation." />
      <Tabs
        value={url.get("tab") || "members"}
        onValueChange={(v) => url.set({ tab: v === "members" ? null : v })}
        tabs={[
          { value: "members", label: "Members", content: <MembersTab /> },
          { value: "invitations", label: "Invitations", content: <InvitationsTab /> },
          { value: "teams", label: "Teams", content: <TeamsTab /> },
        ]}
      />
    </>
  );
}

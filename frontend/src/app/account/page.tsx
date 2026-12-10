"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { Query, Spinner } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { RequireAuth, useMe } from "@/lib/session";
import { fmtDate, timeAgo } from "@/lib/utils";

const ZONES: string[] = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : ["UTC"];

function Profile() {
  const me = useMe();
  const qc = useQueryClient();
  const user = me.data!.user;
  const [name, setName] = useState(user.full_name);
  const [tz, setTz] = useState(user.timezone);
  useEffect(() => {
    setName(user.full_name);
    setTz(user.timezone);
  }, [user.full_name, user.timezone]);
  const save = useMutation({
    mutationFn: () => unwrap(api.PATCH("/api/v1/auth/me", { body: { full_name: name, timezone: tz } })),
    onSuccess: (d) => {
      qc.setQueryData(["me"], d);
      toast.success("Profile saved");
    },
  });
  const resend = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/resend-verification")),
    onSuccess: () => toast.success("Verification email sent"),
  });
  return (
    <Card>
      <CardHeader title="Profile" />
      <CardBody className="space-y-4">
        <Kv
          items={[
            [
              "Email",
              <span key="e" className="flex flex-wrap items-center gap-2">
                {user.email}
                {user.email_verified ? (
                  <Badge tone="success">verified</Badge>
                ) : (
                  <>
                    <Badge tone="warning">unverified</Badge>
                    <Button size="sm" variant="link" loading={resend.isPending} onClick={() => resend.mutate()}>
                      Resend verification
                    </Button>
                  </>
                )}
              </span>,
            ],
            ["Member since", fmtDate(user.created_at)],
            ["Last sign-in", fmtDate(user.last_login_at)],
          ]}
        />
        <form
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Full name">{(p) => <Input {...p} required value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <Field label="Timezone">
            {(p) => (
              <Select {...p} value={tz} onChange={(e) => setTz(e.target.value)}>
                {(ZONES.includes(tz) ? ZONES : [tz, ...ZONES]).map((z) => (
                  <option key={z}>{z}</option>
                ))}
              </Select>
            )}
          </Field>
          <div className="sm:col-span-2">
            <Button type="submit" loading={save.isPending}>
              Save profile
            </Button>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}

function Password() {
  const router = useRouter();
  const qc = useQueryClient();
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/me/password", { body: { current_password: cur, new_password: pw } })),
    onSuccess: () => {
      toast.success("Password changed. Please sign in again.");
      qc.clear();
      router.replace("/login");
    },
  });
  return (
    <Card>
      <CardHeader title="Change password" description="Changing your password signs out every session, including this one." />
      <CardBody>
        <form
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            m.mutate();
          }}
        >
          <Field label="Current password">
            {(p) => <Input {...p} type="password" autoComplete="current-password" required value={cur} onChange={(e) => setCur(e.target.value)} />}
          </Field>
          <Field label="New password" hint="At least 12 characters.">
            {(p) => <Input {...p} type="password" autoComplete="new-password" minLength={12} required value={pw} onChange={(e) => setPw(e.target.value)} />}
          </Field>
          <div className="sm:col-span-2">
            <Button type="submit" loading={m.isPending}>
              Change password
            </Button>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}

function Sessions() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["sessions"], queryFn: () => unwrap(api.GET("/api/v1/auth/sessions")) });
  const revoke = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/auth/sessions/{session_id}", { params: { path: { session_id: id } } })),
    onSuccess: () => {
      toast.success("Session revoked");
      qc.invalidateQueries({ queryKey: ["sessions"] });
    },
  });
  return (
    <Card>
      <CardHeader title="Active sessions" description="Sign out devices you don't recognise." />
      <Query q={q}>
        {(rows) => (
          <Table label="Active sessions">
            <THead>
              <tr>
                <Th>Device</Th>
                <Th>IP address</Th>
                <Th>Last used</Th>
                <Th>Expires</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </tr>
            </THead>
            <tbody>
              {rows.map((s) => (
                <Tr key={s.id}>
                  <Td className="max-w-xs truncate" title={s.user_agent ?? ""}>
                    {s.user_agent ?? "Unknown"} {s.current && <Badge tone="primary">this device</Badge>}
                  </Td>
                  <Td>{s.ip_address ?? "—"}</Td>
                  <Td>{timeAgo(s.last_used_at)}</Td>
                  <Td>{fmtDate(s.expires_at)}</Td>
                  <Td className="text-right">
                    {!s.current && (
                      <ConfirmButton
                        title="Revoke session?"
                        description="That device will be signed out immediately."
                        confirmLabel="Revoke"
                        danger
                        loading={revoke.isPending}
                        onConfirm={() => revoke.mutateAsync(s.id)}
                        trigger={(open) => (
                          <Button size="sm" variant="secondary" onClick={open}>
                            Revoke
                          </Button>
                        )}
                      />
                    )}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Query>
    </Card>
  );
}

export default function AccountPage() {
  return (
    <RequireAuth fallback={<Spinner className="min-h-screen" />}>
      <header className="flex h-14 items-center gap-3 border-b border-border bg-surface px-4">
        <Link href="/" className="inline-flex items-center gap-1 text-sm text-fg-muted hover:text-fg">
          <ArrowLeft className="h-4 w-4" aria-hidden /> Back
        </Link>
        <ShieldAlert className="ml-2 h-5 w-5 text-primary" aria-hidden />
        <span className="font-semibold">SENTINEL</span>
        <div className="ml-auto">
          <ThemeToggle />
        </div>
      </header>
      <main id="main" className="mx-auto max-w-4xl space-y-5 px-4 py-6">
        <PageHeader title="Profile & security" />
        <Profile />
        <Password />
        <Sessions />
      </main>
    </RequireAuth>
  );
}

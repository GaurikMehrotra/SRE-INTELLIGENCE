"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/states";
import { api, errorMessage, unwrap } from "@/lib/api/client";
import { ROLES } from "@/lib/permissions";
import { fmtDate } from "@/lib/utils";

function Accept() {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const qc = useQueryClient();
  const preview = useQuery({
    queryKey: ["invitation", token],
    queryFn: () => unwrap(api.GET("/api/v1/auth/invitations/{token}", { params: { path: { token } } })),
    enabled: !!token,
  });
  // Probe the session without triggering the global redirect-to-login handler.
  const session = useQuery({
    queryKey: ["invite-session"],
    queryFn: async () => (await fetch("/api/v1/auth/me", { credentials: "same-origin" })).ok,
  });
  const accept = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/invitations/accept", { body: { token } })),
    meta: { silent: true },
    onSuccess: async (org) => {
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.replace(`/o/${org.id}/overview`);
    },
  });
  if (!token) return <AuthCard title="Invalid invitation" description="This link is missing its invitation token." />;
  if (preview.isPending || session.isPending)
    return (
      <AuthCard title="Invitation">
        <Spinner />
      </AuthCard>
    );
  if (preview.error)
    return (
      <AuthCard title="Invitation unavailable">
        <FormError message={errorMessage(preview.error)} />
      </AuthCard>
    );
  const inv = preview.data!;
  const role = ROLES.find((r) => r.value === inv.role)?.label ?? inv.role;
  const next = encodeURIComponent(`/accept-invite?token=${token}`);
  return (
    <AuthCard title={`Join ${inv.org_name}`} description={`You've been invited as ${role}. The invitation is for ${inv.email} and expires ${fmtDate(inv.expires_at)}.`}>
      {inv.status !== "pending" ? (
        <FormError message={`This invitation is ${inv.status}.`} />
      ) : session.data ? (
        <div className="space-y-3">
          <FormError message={accept.error ? errorMessage(accept.error) : null} />
          <Button className="w-full" loading={accept.isPending} onClick={() => accept.mutate()}>
            Accept invitation
          </Button>
        </div>
      ) : (
        <div className="space-y-2 text-sm">
          <p className="text-fg-muted">Sign in or create an account with {inv.email} to accept.</p>
          <div className="flex gap-2">
            <Link href={`/login?next=${next}`} className="inline-flex h-9 flex-1 items-center justify-center rounded-md bg-primary px-3 text-primary-fg">
              Sign in
            </Link>
            <Link href="/register" className="inline-flex h-9 flex-1 items-center justify-center rounded-md border border-border px-3">
              Create account
            </Link>
          </div>
        </div>
      )}
    </AuthCard>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense>
      <Accept />
    </Suspense>
  );
}

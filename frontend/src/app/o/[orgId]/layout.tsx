"use client";

import Link from "next/link";
import { use, type ReactNode } from "react";
import { AppShell } from "@/components/layout/app-shell";
import { EmptyState, Spinner } from "@/components/ui/states";
import { OrgProvider, RequireAuth, useMe } from "@/lib/session";

function OrgGate({ orgId, children }: { orgId: string; children: ReactNode }) {
  const me = useMe();
  const membership = me.data?.memberships.find((m) => m.org_id === orgId);
  if (!membership) {
    return (
      <EmptyState
        title="Organisation not available"
        description="You are not a member of this organisation, or it no longer exists."
        action={
          <Link className="text-primary underline" href="/">
            Go to my organisations
          </Link>
        }
      />
    );
  }
  return (
    <OrgProvider orgId={orgId} membership={membership}>
      <AppShell>{children}</AppShell>
    </OrgProvider>
  );
}

export default function OrgLayout({ children, params }: { children: ReactNode; params: Promise<{ orgId: string }> }) {
  const { orgId } = use(params);
  return (
    <RequireAuth fallback={<Spinner label="Loading session" className="min-h-screen" />}>
      <OrgGate orgId={orgId}>{children}</OrgGate>
    </RequireAuth>
  );
}

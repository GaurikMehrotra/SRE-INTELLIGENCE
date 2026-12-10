"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, type ReactNode } from "react";
import { api, ApiError, setUnauthenticatedHandler, unwrap, type S } from "./api/client";
import type { Permission } from "./permissions";
import { ErrorState } from "@/components/ui/states";
import { isAuthPage } from "@/components/auth/auth-card";

export type Me = S<"MeOut">;
export type Membership = S<"MembershipOut">;

export function useMe(enabled = true) {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => unwrap(api.GET("/api/v1/auth/me")),
    enabled,
    retry: (count, err) => !(err instanceof ApiError && (err.status === 401 || err.status === 403)) && count < 2,
    staleTime: 60_000,
  });
}

/** Wraps authenticated areas: redirects to /login when the session cannot be established or refreshed. */
export function RequireAuth({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const qc = useQueryClient();
  const me = useMe();

  useEffect(() => {
    setUnauthenticatedHandler(() => {
      qc.clear();
      // A request still in flight after sign-out must not bounce the login page to itself.
      if (isAuthPage(window.location.pathname)) return;
      router.replace(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
    });
  }, [qc, router]);

  useEffect(() => {
    if (me.error instanceof ApiError && me.error.status === 401 && !isAuthPage(pathname)) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [me.error, pathname, router]);

  if (me.error && !(me.error instanceof ApiError && me.error.status === 401)) {
    return <ErrorState error={me.error} retry={() => me.refetch()} className="min-h-screen" />;
  }
  if (!me.data) return <>{fallback}</>;
  return <>{children}</>;
}

type OrgCtx = {
  orgId: string;
  membership: Membership;
  can: (p: Permission) => boolean;
  base: string;
};

const OrgContext = createContext<OrgCtx | null>(null);

export function OrgProvider({ orgId, membership, children }: { orgId: string; membership: Membership; children: ReactNode }) {
  const value = useMemo<OrgCtx>(() => {
    const perms = new Set(membership.permissions);
    return { orgId, membership, can: (p) => perms.has(p), base: `/o/${orgId}` };
  }, [orgId, membership]);
  return <OrgContext.Provider value={value}>{children}</OrgContext.Provider>;
}

export function useOrg(): OrgCtx {
  const ctx = useContext(OrgContext);
  if (!ctx) throw new Error("useOrg must be used inside an organisation route");
  return ctx;
}

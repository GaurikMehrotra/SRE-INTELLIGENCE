"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { api, unwrap } from "./api/client";
import { useOrg } from "./session";

/** Shared lookups used by many forms. Cached per organisation. */
export function useServices() {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["services", orgId, "all"],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/services", { params: { path: { org_id: orgId } } })),
    staleTime: 30_000,
  });
}

export function useMembers(enabled = true) {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["members", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: orgId } } })),
    staleTime: 60_000,
    enabled,
  });
}

export function useTeams(enabled = true) {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["teams", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/teams", { params: { path: { org_id: orgId } } })),
    staleTime: 60_000,
    enabled,
  });
}

export function useTelemetryCatalog() {
  const { orgId } = useOrg();
  return useQuery({
    queryKey: ["telemetry-catalog", orgId],
    queryFn: async () =>
      (await unwrap(api.GET("/api/v1/orgs/{org_id}/telemetry/catalog", { params: { path: { org_id: orgId } } }))) as unknown as SignalDef[],
    staleTime: 5 * 60_000,
  });
}

export type SignalDef = { key: string; label: string; unit: string; description: string; group_by: string; higher_is_worse: boolean };

/** Read/write filter state in the URL query string, so filtered views are linkable and survive reloads. */
export function useUrlState() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const get = useCallback((k: string) => params.get(k) ?? "", [params]);
  const getAll = useCallback((k: string) => params.getAll(k), [params]);
  const set = useCallback(
    (patch: Record<string, string | string[] | number | null | undefined>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) {
        next.delete(k);
        if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
        else if (v !== null && v !== undefined && v !== "") next.set(k, String(v));
      }
      const qs = next.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, pathname, router],
  );
  return useMemo(() => ({ get, getAll, set }), [get, getAll, set]);
}

/** The OpenAPI schema types free-form objects as Record<string, never>; this re-types them at the boundary. */
export function loose<T = Record<string, unknown>>(v: unknown): T {
  return v as T;
}

/** Relative time ranges used by telemetry explorers. */
export const RANGES = [
  { value: "15m", label: "Last 15 minutes", minutes: 15 },
  { value: "1h", label: "Last hour", minutes: 60 },
  { value: "3h", label: "Last 3 hours", minutes: 180 },
  { value: "6h", label: "Last 6 hours", minutes: 360 },
  { value: "24h", label: "Last 24 hours", minutes: 1440 },
] as const;

export function rangeToWindow(range: string): { start: string; end: string } {
  const m = RANGES.find((r) => r.value === range)?.minutes ?? 60;
  const end = new Date();
  return { start: new Date(end.getTime() - m * 60_000).toISOString(), end: end.toISOString() };
}

export type RunSummary = {
  scenarios?: number;
  passed?: number;
  failed?: number;
  errors?: number;
  pass_rate?: number | null;
  metrics?: Record<string, number | null>;
  by_category?: Record<string, { scenarios: number; passed: number }>;
};

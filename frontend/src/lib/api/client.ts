"use client";

import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type S<K extends keyof Schemas> = Schemas[K];

const CSRF_COOKIE = "sentinel_csrf";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const NO_REFRESH = ["/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/register", "/api/v1/auth/logout"];

/** Backend error envelope: {"error": {"code","message","details","request_id"}}. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
    public requestId: string | null = null,
  ) {
    super(message);
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const m = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return m ? decodeURIComponent(m.slice(name.length + 1)) : null;
}

function withCsrf(req: Request): Request {
  if (!UNSAFE.has(req.method)) return req;
  const token = readCookie(CSRF_COOKIE);
  if (!token) return req;
  const headers = new Headers(req.headers);
  headers.set("X-CSRF-Token", token);
  return new Request(req, { headers });
}

let refreshing: Promise<boolean> | null = null;
let onUnauthenticated: (() => void) | null = null;

export function setUnauthenticatedHandler(fn: () => void) {
  onUnauthenticated = fn;
}

async function refreshSession(): Promise<boolean> {
  refreshing ??= fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin" })
    .then((r) => r.ok)
    .catch(() => false)
    .finally(() => {
      setTimeout(() => (refreshing = null), 0);
    });
  return refreshing;
}

/** fetch wrapper: same-origin cookies, CSRF header, and one transparent refresh on 401. */
export async function apiFetch(input: Request): Promise<Response> {
  const retry = input.clone();
  let res = await fetch(withCsrf(input), { credentials: "same-origin" });
  const path = new URL(input.url, "http://x").pathname;
  if (res.status === 401 && !NO_REFRESH.some((p) => path.startsWith(p))) {
    if (await refreshSession()) {
      res = await fetch(withCsrf(retry), { credentials: "same-origin" });
    }
    if (res.status === 401) onUnauthenticated?.();
  }
  return res;
}

export const api = createClient<paths>({ baseUrl: "", fetch: apiFetch });

type FetchResult<T> = { data?: T; error?: unknown; response: Response };

export async function toApiError(response: Response, error: unknown): Promise<ApiError> {
  const env = (error ?? {}) as { error?: { code?: string; message?: string; details?: Record<string, unknown>; request_id?: string } };
  const e = env.error;
  if (e?.message) return new ApiError(response.status, e.code ?? "error", e.message, e.details ?? {}, e.request_id ?? null);
  if (response.status === 429) return new ApiError(429, "rate_limited", "Too many requests — please slow down.");
  if (response.status >= 500) return new ApiError(response.status, "server_error", "The server could not complete the request.");
  return new ApiError(response.status, "error", `Request failed (HTTP ${response.status})`);
}

/** Resolve an openapi-fetch call to its data or throw ApiError. */
export async function unwrap<T>(p: Promise<FetchResult<T>>): Promise<T> {
  const { data, error, response } = await p;
  if (!response.ok) throw await toApiError(response, error);
  return data as T;
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const fields = (err.details?.errors as { loc?: unknown[]; msg?: string }[] | undefined)
      ?.slice(0, 3)
      .map((f) => `${(f.loc ?? []).filter((x) => x !== "body").join(".")}: ${f.msg}`);
    return fields?.length ? `${err.message} — ${fields.join("; ")}` : err.message;
  }
  if (err instanceof Error) return err.message;
  return "Something went wrong";
}

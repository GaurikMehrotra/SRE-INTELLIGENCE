import type { NextRequest } from "next/server";

/**
 * Same-origin proxy to the SENTINEL API. The browser never talks to the backend directly, so auth cookies stay
 * first-party and CSP can stay at connect-src 'self'. BACKEND_URL is read at request time so one image works in
 * every environment.
 */
export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
]);

function backendBase(): string {
  const url = process.env.BACKEND_URL;
  if (!url) throw new Error("BACKEND_URL is not configured");
  return url.replace(/\/+$/, "");
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const { path } = await ctx.params;
  let base: string;
  try {
    base = backendBase();
  } catch {
    return Response.json(
      { error: { code: "proxy_misconfigured", message: "The frontend is not configured with BACKEND_URL.", details: {}, request_id: null } },
      { status: 502 },
    );
  }
  const target = `${base}/api/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  req.headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key.toLowerCase())) headers.set(key, value);
  });
  const fwd = req.headers.get("x-forwarded-for");
  const clientIp = fwd?.split(",")[0]?.trim() || req.headers.get("x-real-ip") || "";
  if (clientIp) headers.set("x-forwarded-for", clientIp);
  // Keep what the TLS-terminating reverse proxy (e.g. Caddy) reported, if anything.
  headers.set("x-forwarded-proto", req.headers.get("x-forwarded-proto") ?? req.nextUrl.protocol.replace(":", ""));
  headers.set("x-forwarded-host", req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? "");

  const hasBody = !["GET", "HEAD"].includes(req.method);
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json(
      { error: { code: "backend_unavailable", message: "The SENTINEL API is not reachable.", details: {}, request_id: null } },
      { status: 502 },
    );
  }

  const out = new Headers();
  upstream.headers.forEach((value, key) => {
    const k = key.toLowerCase();
    if (k === "set-cookie" || HOP_BY_HOP.has(k) || k === "content-encoding") return;
    out.set(key, value);
  });
  for (const cookie of upstream.headers.getSetCookie()) out.append("set-cookie", cookie);

  return new Response(upstream.status === 204 || upstream.status === 304 ? null : upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: out,
  });
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };

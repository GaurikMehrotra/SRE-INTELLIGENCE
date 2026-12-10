// Liveness probe for the frontend container. Deliberately does not call the backend.
export const dynamic = "force-dynamic";

export function GET() {
  return Response.json({ status: "ok" });
}

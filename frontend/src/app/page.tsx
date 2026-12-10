"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Spinner } from "@/components/ui/states";
import { RequireAuth, useMe } from "@/lib/session";

function Redirector() {
  const me = useMe();
  const router = useRouter();
  useEffect(() => {
    if (!me.data) return;
    const first = me.data.memberships.find((m) => m.org_status !== "deleted") ?? me.data.memberships[0];
    router.replace(first ? `/o/${first.org_id}/overview` : "/onboarding");
  }, [me.data, router]);
  return <Spinner label="Opening SENTINEL" className="min-h-screen" />;
}

export default function Home() {
  return (
    <RequireAuth fallback={<Spinner label="Loading session" className="min-h-screen" />}>
      <Redirector />
    </RequireAuth>
  );
}

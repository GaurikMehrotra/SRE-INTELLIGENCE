"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/states";
import { api, errorMessage, unwrap } from "@/lib/api/client";
import { RequireAuth } from "@/lib/session";

function CreateOrg() {
  const router = useRouter();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [error, setError] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs", { body: { name, slug: slug || null } })),
    meta: { silent: true },
    onSuccess: async (org) => {
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.replace(`/o/${org.id}/overview`);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  return (
    <AuthCard title="Create an organisation" description="Organisations isolate services, incidents, telemetry and members. You'll be its owner.">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          m.mutate();
        }}
      >
        <FormError message={error} />
        <Field label="Name">{(p) => <Input {...p} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Slug (optional)" hint="Lowercase letters, numbers and dashes. Generated from the name if left blank.">
          {(p) => <Input {...p} pattern="[a-z0-9][a-z0-9-]*" value={slug} onChange={(e) => setSlug(e.target.value)} />}
        </Field>
        <Button type="submit" className="w-full" loading={m.isPending}>
          Create organisation
        </Button>
      </form>
    </AuthCard>
  );
}

export default function OnboardingPage() {
  return (
    <RequireAuth fallback={<Spinner className="min-h-screen" />}>
      <CreateOrg />
    </RequireAuth>
  );
}

"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AuthCard, FormError, safeNext } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, ApiError, errorMessage, unwrap } from "@/lib/api/client";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState(false);
  const login = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/login", { body: { email, password } })),
    meta: { silent: true },
    onSuccess: (me) => {
      qc.setQueryData(["me"], me);
      const next = safeNext(params.get("next"));
      if (next) router.replace(next);
      else if (me.memberships[0]) router.replace(`/o/${me.memberships[0].org_id}/overview`);
      else router.replace("/onboarding");
    },
    onError: (e) => {
      setUnverified(e instanceof ApiError && e.code === "email_not_verified");
      setError(errorMessage(e));
    },
  });
  return (
    <AuthCard
      title="Sign in"
      description="Use your SENTINEL account."
      footer={
        <>
          No account?{" "}
          <Link href="/register" className="text-primary hover:underline">
            Create one
          </Link>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          login.mutate();
        }}
      >
        <FormError message={error} />
        {unverified && <p className="text-sm text-fg-muted">Check your inbox for the verification link we sent when you registered.</p>}
        <Field label="Email">{(p) => <Input {...p} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        <Field label="Password">
          {(p) => <Input {...p} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <div className="flex items-center justify-between">
          <Link href="/forgot-password" className="text-sm text-primary hover:underline">
            Forgot password?
          </Link>
          <Button type="submit" loading={login.isPending}>
            Sign in
          </Button>
        </div>
      </form>
    </AuthCard>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}

"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Spinner } from "@/components/ui/states";
import { api, errorMessage, unwrap } from "@/lib/api/client";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const started = useRef(false);
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/verify-email", { body: { token } })),
    meta: { silent: true },
  });
  useEffect(() => {
    if (token && !started.current) {
      started.current = true;
      m.mutate();
    }
  }, [token, m]);
  if (!token) return <AuthCard title="Invalid link" description="This verification link is missing its token." />;
  if (m.isSuccess)
    return (
      <AuthCard title="Email verified" description="Your address is confirmed.">
        <Link href="/login" className="text-sm text-primary hover:underline">
          Continue to sign in
        </Link>
      </AuthCard>
    );
  if (m.isError)
    return (
      <AuthCard title="Verification failed">
        <FormError message={errorMessage(m.error)} />
        <p className="mt-3 text-sm text-fg-muted">Sign in to request a new verification email.</p>
      </AuthCard>
    );
  return (
    <AuthCard title="Verifying your email">
      <Spinner label="Verifying" />
    </AuthCard>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}

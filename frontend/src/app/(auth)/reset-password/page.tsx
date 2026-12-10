"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, errorMessage, unwrap } from "@/lib/api/client";

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/reset-password", { body: { token, new_password: pw } })),
    meta: { silent: true },
    onError: (e) => setError(errorMessage(e)),
  });
  if (!token) {
    return (
      <AuthCard title="Invalid link" description="This password reset link is missing its token. Request a new one.">
        <Link href="/forgot-password" className="text-sm text-primary hover:underline">
          Request a new link
        </Link>
      </AuthCard>
    );
  }
  if (m.isSuccess) {
    return (
      <AuthCard title="Password updated" description="All existing sessions were signed out. Sign in with your new password.">
        <Link href="/login" className="text-sm text-primary hover:underline">
          Sign in
        </Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Choose a new password">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (pw !== confirm) return setError("Passwords do not match.");
          setError(null);
          m.mutate();
        }}
      >
        <FormError message={error} />
        <Field label="New password" hint="At least 12 characters.">
          {(p) => <Input {...p} type="password" autoComplete="new-password" minLength={12} required value={pw} onChange={(e) => setPw(e.target.value)} />}
        </Field>
        <Field label="Confirm password">
          {(p) => <Input {...p} type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />}
        </Field>
        <Button type="submit" className="w-full" loading={m.isPending}>
          Update password
        </Button>
      </form>
    </AuthCard>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetForm />
    </Suspense>
  );
}

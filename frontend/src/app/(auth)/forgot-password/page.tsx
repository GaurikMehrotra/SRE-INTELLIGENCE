"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, errorMessage, unwrap } from "@/lib/api/client";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/forgot-password", { body: { email } })),
    meta: { silent: true },
    onError: (e) => setError(errorMessage(e)),
  });
  if (m.isSuccess) {
    return (
      <AuthCard title="Check your email" description="If an account exists for that address, a reset link is on its way. The link expires after a short time.">
        <Link href="/login" className="text-sm text-primary hover:underline">
          Back to sign in
        </Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Reset your password" description="We'll email you a link to choose a new password." footer={<Link href="/login" className="text-primary hover:underline">Back to sign in</Link>}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          m.mutate();
        }}
      >
        <FormError message={error} />
        <Field label="Email">{(p) => <Input {...p} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        <Button type="submit" className="w-full" loading={m.isPending}>
          Send reset link
        </Button>
      </form>
    </AuthCard>
  );
}

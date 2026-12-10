"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthCard, FormError } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, errorMessage, unwrap } from "@/lib/api/client";

export default function RegisterPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [needsVerification, setNeedsVerification] = useState(false);
  const register = useMutation({
    mutationFn: async () => {
      await unwrap(api.POST("/api/v1/auth/register", { body: form }));
      // Registration only signs the user in when email verification is not required.
      const me = await api.GET("/api/v1/auth/me");
      return me.data ?? null;
    },
    meta: { silent: true },
    onSuccess: (me) => {
      if (me) {
        qc.setQueryData(["me"], me);
        router.replace("/onboarding");
      } else setNeedsVerification(true);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  if (needsVerification) {
    return (
      <AuthCard title="Check your email" description={`We sent a verification link to ${form.email}. Open it to activate your account, then sign in.`}>
        <Link href="/login" className="text-sm text-primary hover:underline">
          Back to sign in
        </Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard
      title="Create your account"
      footer={
        <>
          Already have an account?{" "}
          <Link href="/login" className="text-primary hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          register.mutate();
        }}
      >
        <FormError message={error} />
        <Field label="Full name">
          {(p) => <Input {...p} autoComplete="name" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />}
        </Field>
        <Field label="Email">
          {(p) => <Input {...p} type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />}
        </Field>
        <Field label="Password" hint="At least 12 characters. Long passphrases are encouraged.">
          {(p) => (
            <Input {...p} type="password" autoComplete="new-password" minLength={12} required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          )}
        </Field>
        <Button type="submit" className="w-full" loading={register.isPending}>
          Create account
        </Button>
      </form>
    </AuthCard>
  );
}

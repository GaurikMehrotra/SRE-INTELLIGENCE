import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";

export function AuthCard({ title, description, children, footer }: { title: string; description?: ReactNode; children?: ReactNode; footer?: ReactNode }) {
  return (
    <main id="main" className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-2">
          <ShieldAlert className="h-6 w-6 text-primary" aria-hidden />
          <span className="text-lg font-semibold tracking-wide">SENTINEL</span>
        </div>
        <div className="rounded-lg border border-border bg-surface p-6 shadow-sm">
          <h1 className="text-lg font-semibold">{title}</h1>
          {description && <p className="mt-1 text-sm text-fg-muted">{description}</p>}
          {children && <div className="mt-5">{children}</div>}
        </div>
        {footer && <div className="mt-4 text-center text-sm text-fg-muted">{footer}</div>}
      </div>
    </main>
  );
}

export function FormError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger">
      {message}
    </p>
  );
}

/** Only allow same-site relative redirects after login, never absolute or protocol-relative URLs. */
const AUTH_PAGES = ["/login", "/register", "/forgot-password", "/reset-password", "/verify-email"];

/** True for the public sign-in/sign-up pages, which must never be a post-login destination. */
export function isAuthPage(path: string): boolean {
  const p = path.split(/[?#]/)[0];
  return AUTH_PAGES.some((a) => p === a || p.startsWith(`${a}/`));
}

export function safeNext(next: string | null): string | null {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return null;
  if (isAuthPage(next)) return null;
  return next;
}

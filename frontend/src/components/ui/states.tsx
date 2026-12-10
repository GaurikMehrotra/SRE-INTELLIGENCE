import { AlertTriangle, Inbox, Loader2, Lock } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError, errorMessage } from "@/lib/api/client";
import { cn } from "@/lib/utils";
import { Button } from "./button";

export function Spinner({ label = "Loading", className }: { label?: string; className?: string }) {
  return (
    <div role="status" className={cn("flex items-center justify-center gap-2 py-10 text-sm text-fg-muted", className)}>
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
      <span>{label}…</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded bg-muted", className)} />;
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2 p-4">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-8 w-full" />
      ))}
    </div>
  );
}

export function EmptyState({ title, description, action, icon }: { title: string; description?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      <div className="text-fg-muted">{icon ?? <Inbox className="h-8 w-8" aria-hidden />}</div>
      <p className="font-medium">{title}</p>
      {description && <p className="max-w-md text-sm text-fg-muted">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, retry, className }: { error: unknown; retry?: () => void; className?: string }) {
  const forbidden = error instanceof ApiError && error.status === 403;
  const notFound = error instanceof ApiError && error.status === 404;
  return (
    <div role="alert" className={cn("flex flex-col items-center justify-center gap-2 px-6 py-12 text-center", className)}>
      {forbidden ? <Lock className="h-8 w-8 text-fg-muted" aria-hidden /> : <AlertTriangle className="h-8 w-8 text-danger" aria-hidden />}
      <p className="font-medium">{forbidden ? "You don't have access to this" : notFound ? "Not found" : "Could not load this"}</p>
      <p className="max-w-md text-sm text-fg-muted">{errorMessage(error)}</p>
      {error instanceof ApiError && error.requestId && <p className="text-xs text-fg-muted">Request ID: {error.requestId}</p>}
      {retry && !forbidden && !notFound && (
        <Button variant="secondary" size="sm" onClick={retry} className="mt-2">
          Try again
        </Button>
      )}
    </div>
  );
}

/** Renders loading / error / empty / data for a react-query result. */
export function Query<T>({
  q,
  children,
  empty,
  isEmpty,
  loading,
}: {
  q: { data: T | undefined; error: unknown; isPending: boolean; refetch: () => unknown };
  children: (data: T) => ReactNode;
  empty?: ReactNode;
  isEmpty?: (d: T) => boolean;
  loading?: ReactNode;
}) {
  if (q.isPending) return <>{loading ?? <Spinner />}</>;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const data = q.data as T;
  if (empty && (isEmpty ? isEmpty(data) : Array.isArray(data) && data.length === 0)) return <>{empty}</>;
  return <>{children(data)}</>;
}

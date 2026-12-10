import type { ReactNode } from "react";
import { cn, titleCase } from "@/lib/utils";

const tones = {
  neutral: "bg-muted text-fg-muted border-border",
  info: "bg-info/10 text-info border-info/30",
  success: "bg-success/10 text-success border-success/30",
  warning: "bg-warning/10 text-warning border-warning/30",
  danger: "bg-danger/10 text-danger border-danger/30",
  primary: "bg-primary/10 text-primary border-primary/30",
} as const;
export type Tone = keyof typeof tones;

export function Badge({ tone = "neutral", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-xs font-medium", tones[tone], className)}>
      {children}
    </span>
  );
}

const SEV: Record<string, Tone> = { "SEV-1": "danger", "SEV-2": "warning", "SEV-3": "info", "SEV-4": "neutral" };
export function SeverityBadge({ severity }: { severity: string }) {
  return <Badge tone={SEV[severity] ?? "neutral"}>{severity}</Badge>;
}

const STATUS: Record<string, Tone> = {
  // incidents
  triggered: "danger",
  acknowledged: "warning",
  investigating: "warning",
  identified: "info",
  monitoring: "info",
  resolved: "success",
  closed: "neutral",
  // alerts / rules
  firing: "danger",
  pending: "warning",
  suppressed: "neutral",
  ok: "success",
  // services
  healthy: "success",
  degraded: "warning",
  down: "danger",
  unknown: "neutral",
  // generic run states
  queued: "neutral",
  running: "info",
  cancelling: "warning",
  completed: "success",
  succeeded: "success",
  failed: "danger",
  error: "danger",
  cancelled: "neutral",
  passed: "success",
  skipped: "neutral",
  // actions
  pending_approval: "warning",
  approved: "info",
  executing: "info",
  rejected: "danger",
  simulated: "primary",
  // postmortems
  draft: "neutral",
  in_review: "warning",
  changes_requested: "danger",
  published: "success",
  // ai
  abstained: "warning",
  disabled: "neutral",
  refused: "danger",
  budget_exceeded: "danger",
  // misc
  open: "warning",
  in_progress: "info",
  done: "success",
  expired: "neutral",
  revoked: "neutral",
  accepted: "success",
  not_configured: "neutral",
  started: "info",
  pending_deletion: "danger",
  active: "success",
  rolled_back: "warning",
  no_data: "neutral",
  inactive: "neutral",
};
export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return <Badge tone={STATUS[status] ?? "neutral"}>{label ?? titleCase(status)}</Badge>;
}

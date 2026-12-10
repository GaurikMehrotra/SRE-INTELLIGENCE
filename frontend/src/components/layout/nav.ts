import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  Boxes,
  ClipboardCheck,
  FileText,
  FlaskConical,
  Gauge,
  GitBranch,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  ScrollText,
  Settings,
  ShieldCheck,
  Siren,
  SlidersHorizontal,
  Users,
  Waypoints,
  type LucideIcon,
} from "lucide-react";
import { P, type Permission } from "@/lib/permissions";

export type NavItem = { href: string; label: string; icon: LucideIcon; perm?: Permission };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: "Operate",
    items: [
      { href: "/overview", label: "Overview", icon: LayoutDashboard },
      { href: "/incidents", label: "Incidents", icon: Siren, perm: P.INCIDENTS_READ },
      { href: "/alerts", label: "Alerts", icon: Bell, perm: P.ALERTS_READ },
      { href: "/actions", label: "Actions & approvals", icon: ClipboardCheck, perm: P.INCIDENTS_READ },
      { href: "/assistant", label: "AI assistant", icon: Bot, perm: P.INCIDENTS_READ },
    ],
  },
  {
    label: "Observe",
    items: [
      { href: "/services", label: "Services", icon: Boxes, perm: P.SERVICES_READ },
      { href: "/topology", label: "Dependency graph", icon: Waypoints, perm: P.SERVICES_READ },
      { href: "/metrics", label: "Metrics", icon: Activity, perm: P.TELEMETRY_READ },
      { href: "/logs", label: "Logs", icon: ScrollText, perm: P.TELEMETRY_READ },
      { href: "/traces", label: "Traces", icon: GitBranch, perm: P.TELEMETRY_READ },
    ],
  },
  {
    label: "Learn",
    items: [
      { href: "/postmortems", label: "Postmortems", icon: FileText, perm: P.INCIDENTS_READ },
      { href: "/follow-ups", label: "Follow-ups", icon: ListChecks, perm: P.INCIDENTS_READ },
      { href: "/runbooks", label: "Runbooks", icon: BookOpen, perm: P.RUNBOOKS_READ },
      { href: "/alert-rules", label: "Alert rules", icon: SlidersHorizontal, perm: P.ALERTS_READ },
      { href: "/evaluation", label: "Evaluation", icon: FlaskConical, perm: P.EVALUATION_READ },
    ],
  },
  {
    label: "Administer",
    items: [
      { href: "/settings", label: "Organisation", icon: Settings, perm: P.ORG_READ },
      { href: "/members", label: "Members & teams", icon: Users, perm: P.MEMBERS_READ },
      { href: "/integrations", label: "Integrations", icon: KeyRound, perm: P.INTEGRATIONS_MANAGE },
      { href: "/usage", label: "Usage & quotas", icon: Gauge, perm: P.USAGE_READ },
      { href: "/audit", label: "Audit log", icon: ShieldCheck, perm: P.AUDIT_READ },
    ],
  },
];

export const NAV_ICONS = { BarChart3 };

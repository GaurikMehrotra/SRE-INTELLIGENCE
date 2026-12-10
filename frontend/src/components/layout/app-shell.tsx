"use client";

import * as D from "@radix-ui/react-dialog";
import { ChevronsUpDown, Menu as MenuIcon, Plus, ShieldAlert, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Menu, MenuContent, MenuItem, MenuLabel, MenuSeparator, MenuTrigger } from "@/components/ui/menu";
import { useMe, useOrg } from "@/lib/session";
import { cn } from "@/lib/utils";
import { NAV } from "./nav";
import { Notifications } from "./notifications";
import { ThemeToggle } from "./theme-toggle";
import { UserMenu } from "./user-menu";

function SideNav({ onNavigate }: { onNavigate?: () => void }) {
  const { base, can } = useOrg();
  const pathname = usePathname();
  return (
    <nav aria-label="Primary" className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
      {NAV.map((g) => {
        const items = g.items.filter((i) => !i.perm || can(i.perm));
        if (!items.length) return null;
        return (
          <div key={g.label}>
            <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">{g.label}</p>
            <ul className="space-y-0.5">
              {items.map((i) => {
                const href = base + i.href;
                const active = pathname === href || pathname.startsWith(href + "/");
                return (
                  <li key={i.href}>
                    <Link
                      href={href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-fg-muted hover:bg-muted hover:text-fg",
                        active && "bg-muted font-medium text-fg",
                      )}
                    >
                      <i.icon className="h-4 w-4 shrink-0" aria-hidden />
                      {i.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function OrgSwitcher() {
  const { membership, orgId } = useOrg();
  const me = useMe();
  const router = useRouter();
  return (
    <Menu>
      <MenuTrigger asChild>
        <button className="flex w-full items-center justify-between gap-2 rounded-md border border-border px-2.5 py-2 text-left text-sm hover:bg-muted">
          <span className="min-w-0">
            <span className="block truncate font-medium">{membership.org_name}</span>
            <span className="block truncate text-xs text-fg-muted">{membership.role_label}</span>
          </span>
          <ChevronsUpDown className="h-4 w-4 shrink-0 text-fg-muted" aria-hidden />
        </button>
      </MenuTrigger>
      <MenuContent align="start">
        <MenuLabel>Organisations</MenuLabel>
        {me.data?.memberships.map((m) => (
          <MenuItem key={m.org_id} onSelect={() => router.push(`/o/${m.org_id}/overview`)}>
            <span className={cn("truncate", m.org_id === orgId && "font-semibold")}>{m.org_name}</span>
            <span className="ml-auto text-xs text-fg-muted">{m.role_label}</span>
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem onSelect={() => router.push("/onboarding")}>
          <Plus className="h-4 w-4" /> New organisation
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2 px-4 py-4">
      <ShieldAlert className="h-5 w-5 text-primary" aria-hidden />
      <span className="font-semibold tracking-wide">SENTINEL</span>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  const { orgId, membership } = useOrg();
  useEffect(() => setOpen(false), [pathname]);
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-surface lg:flex">
        <Brand />
        <div className="px-3">
          <OrgSwitcher />
        </div>
        <SideNav />
      </aside>

      <D.Root open={open} onOpenChange={setOpen}>
        <D.Portal>
          <D.Overlay className="fixed inset-0 z-40 bg-black/50 lg:hidden" />
          <D.Content className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col bg-surface shadow-xl lg:hidden">
            <D.Title className="sr-only">Navigation</D.Title>
            <D.Description className="sr-only">Primary navigation</D.Description>
            <div className="flex items-center justify-between pr-2">
              <Brand />
              <D.Close asChild>
                <Button variant="ghost" size="icon" aria-label="Close navigation">
                  <X className="h-4 w-4" />
                </Button>
              </D.Close>
            </div>
            <div className="px-3">
              <OrgSwitcher />
            </div>
            <SideNav onNavigate={() => setOpen(false)} />
          </D.Content>
        </D.Portal>
      </D.Root>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border bg-surface/95 px-3 backdrop-blur sm:px-5">
          <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open navigation" onClick={() => setOpen(true)}>
            <MenuIcon className="h-5 w-5" />
          </Button>
          <span className="truncate text-sm font-medium lg:hidden">{membership.org_name}</span>
          {membership.org_status !== "active" && (
            <span className="rounded bg-warning/15 px-2 py-0.5 text-xs text-warning">Organisation {membership.org_status.replace(/_/g, " ")}</span>
          )}
          <div className="ml-auto flex items-center gap-1">
            <Notifications orgId={orgId} />
            <ThemeToggle />
            <UserMenu />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1600px] flex-1 px-3 py-5 focus:outline-none sm:px-5 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}

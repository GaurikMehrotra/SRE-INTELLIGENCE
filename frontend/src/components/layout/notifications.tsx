"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Menu, MenuContent, MenuItem, MenuLabel, MenuSeparator, MenuTrigger } from "@/components/ui/menu";
import { api, unwrap } from "@/lib/api/client";
import { cn, timeAgo } from "@/lib/utils";

export function Notifications({ orgId }: { orgId: string }) {
  const qc = useQueryClient();
  const key = ["notifications", orgId];
  const q = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/notifications", { params: { path: { org_id: orgId }, query: { limit: 20 } } })),
    refetchInterval: 30_000,
  });
  const markRead = useMutation({
    mutationFn: (ids?: string[]) =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/notifications/read", { params: { path: { org_id: orgId } }, body: { ids: ids ?? null } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const unread = q.data?.unread ?? 0;
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"} className="relative">
          <Bell className="h-4 w-4" />
          {unread > 0 && (
            <span className="absolute right-1 top-1 min-w-4 rounded-full bg-danger px-1 text-[10px] font-semibold leading-4 text-white">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </Button>
      </MenuTrigger>
      <MenuContent>
        <div className="flex w-80 items-center justify-between">
          <MenuLabel>Notifications</MenuLabel>
          {unread > 0 && (
            <button className="px-2 text-xs text-primary hover:underline" onClick={() => markRead.mutate(undefined)}>
              Mark all read
            </button>
          )}
        </div>
        <MenuSeparator />
        <div className="max-h-96 overflow-y-auto">
          {q.isPending && <p className="px-2 py-3 text-fg-muted">Loading…</p>}
          {q.error && <p className="px-2 py-3 text-danger">Could not load notifications.</p>}
          {q.data?.items.length === 0 && <p className="px-2 py-3 text-fg-muted">You&apos;re all caught up.</p>}
          {q.data?.items.map((n) => (
            <MenuItem key={n.id} onSelect={() => !n.read_at && markRead.mutate([n.id])}>
              <div className={cn("w-full", n.read_at && "opacity-60")}>
                {n.link ? (
                  <Link href={n.link.startsWith("/o/") ? n.link : `/o/${orgId}${n.link.startsWith("/") ? n.link : `/${n.link}`}`} className="block">
                    <span className="block font-medium">{n.title}</span>
                  </Link>
                ) : (
                  <span className="block font-medium">{n.title}</span>
                )}
                {n.body && <span className="block text-xs text-fg-muted">{n.body}</span>}
                <span className="block text-xs text-fg-muted">{timeAgo(n.created_at)}</span>
              </div>
            </MenuItem>
          ))}
        </div>
      </MenuContent>
    </Menu>
  );
}

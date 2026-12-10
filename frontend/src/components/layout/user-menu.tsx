"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LogOut, UserCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Menu, MenuContent, MenuItem, MenuLabel, MenuSeparator, MenuTrigger } from "@/components/ui/menu";
import { api, unwrap } from "@/lib/api/client";
import { useMe } from "@/lib/session";

export function UserMenu() {
  const me = useMe();
  const router = useRouter();
  const qc = useQueryClient();
  const logout = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/logout")),
    onSettled: () => {
      qc.clear();
      router.replace("/login");
    },
    meta: { silent: true },
  });
  const user = me.data?.user;
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account menu">
          <UserCircle className="h-5 w-5" />
        </Button>
      </MenuTrigger>
      <MenuContent>
        {user && (
          <MenuLabel>
            <span className="block font-medium text-fg">{user.full_name}</span>
            <span className="block">{user.email}</span>
          </MenuLabel>
        )}
        <MenuSeparator />
        <MenuItem onSelect={() => router.push("/account")}>
          <UserCircle className="h-4 w-4" /> Profile & security
        </MenuItem>
        <MenuItem onSelect={() => logout.mutate()} danger>
          <LogOut className="h-4 w-4" /> Sign out
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

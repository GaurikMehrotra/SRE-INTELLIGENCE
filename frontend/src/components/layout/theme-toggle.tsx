"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";

export function ThemeToggle() {
  const { theme, setTheme, resolvedTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const Icon = !mounted ? Monitor : resolvedTheme === "dark" ? Moon : Sun;
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={`Theme: ${mounted ? theme : "system"}`}>
          <Icon className="h-4 w-4" />
        </Button>
      </MenuTrigger>
      <MenuContent>
        <MenuItem onSelect={() => setTheme("light")}>
          <Sun className="h-4 w-4" /> Light
        </MenuItem>
        <MenuItem onSelect={() => setTheme("dark")}>
          <Moon className="h-4 w-4" /> Dark
        </MenuItem>
        <MenuItem onSelect={() => setTheme("system")}>
          <Monitor className="h-4 w-4" /> System
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

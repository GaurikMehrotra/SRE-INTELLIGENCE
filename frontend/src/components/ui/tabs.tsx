"use client";

import * as T from "@radix-ui/react-tabs";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Tabs({
  value,
  onValueChange,
  defaultValue,
  tabs,
  className,
}: {
  value?: string;
  onValueChange?: (v: string) => void;
  defaultValue?: string;
  tabs: { value: string; label: ReactNode; content: ReactNode; hidden?: boolean }[];
  className?: string;
}) {
  const visible = tabs.filter((t) => !t.hidden);
  return (
    <T.Root value={value} onValueChange={onValueChange} defaultValue={defaultValue ?? visible[0]?.value} className={className}>
      <T.List className="flex gap-1 overflow-x-auto border-b border-border" aria-label="Sections">
        {visible.map((t) => (
          <T.Trigger
            key={t.value}
            value={t.value}
            className="-mb-px whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-fg-muted hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-fg"
          >
            {t.label}
          </T.Trigger>
        ))}
      </T.List>
      {visible.map((t) => (
        <T.Content key={t.value} value={t.value} className={cn("pt-4 focus-visible:outline-none")}>
          {t.content}
        </T.Content>
      ))}
    </T.Root>
  );
}

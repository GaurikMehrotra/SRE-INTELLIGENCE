"use client";

import { Select } from "@/components/ui/input";
import { RANGES, useServices } from "@/lib/hooks";

export function RangeSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <Select aria-label="Time range" className="w-44" value={value} onChange={(e) => onChange(e.target.value)}>
      {RANGES.map((r) => (
        <option key={r.value} value={r.value}>
          {r.label}
        </option>
      ))}
    </Select>
  );
}

/** Service filter by telemetry name. Uses a native multi-select so it stays keyboard and screen-reader friendly. */
export function ServicePicker({ value, onChange, multiple = true }: { value: string[]; onChange: (v: string[]) => void; multiple?: boolean }) {
  const services = useServices();
  if (!multiple)
    return (
      <Select aria-label="Service" className="w-48" value={value[0] ?? ""} onChange={(e) => onChange(e.target.value ? [e.target.value] : [])}>
        <option value="">All services</option>
        {services.data?.map((s) => (
          <option key={s.id} value={s.name}>
            {s.name}
          </option>
        ))}
      </Select>
    );
  return (
    <details className="relative">
      <summary className="flex h-9 cursor-pointer list-none items-center rounded-md border border-border bg-surface px-3 text-sm">
        {value.length ? `${value.length} service${value.length > 1 ? "s" : ""}` : "All services"}
      </summary>
      <div className="absolute z-20 mt-1 max-h-72 w-60 overflow-y-auto rounded-md border border-border bg-surface p-2 shadow-lg">
        {value.length > 0 && (
          <button type="button" className="mb-1 text-xs text-primary hover:underline" onClick={() => onChange([])}>
            Clear selection
          </button>
        )}
        {services.data?.map((s) => (
          <label key={s.id} className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted">
            <input
              type="checkbox"
              checked={value.includes(s.name)}
              onChange={(e) => onChange(e.target.checked ? [...value, s.name] : value.filter((x) => x !== s.name))}
            />
            {s.name}
          </label>
        ))}
      </div>
    </details>
  );
}

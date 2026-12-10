"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

/** Simple categorical bar chart. Callers pass an accessible label and pre-formatted data. */
export function SimpleBarChart({
  data,
  xKey,
  yKey,
  label,
  height = 220,
  format = (v: number) => String(v),
  color = "var(--chart-1)",
}: {
  data: Record<string, string | number>[];
  xKey: string;
  yKey: string;
  label: string;
  height?: number;
  format?: (v: number) => string;
  color?: string;
}) {
  return (
    <figure aria-label={label}>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey={xKey} stroke="var(--fg-muted)" fontSize={11} />
          <YAxis stroke="var(--fg-muted)" fontSize={11} width={56} tickFormatter={format} />
          <Tooltip
            cursor={{ fill: "var(--muted)" }}
            contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
            formatter={(v) => format(Number(v))}
          />
          <Bar dataKey={yKey} fill={color} radius={[3, 3, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}

/** Horizontal usage meter with an accessible progressbar role. */
export function Meter({ label, used, limit, format = String }: { label: string; used: number; limit: number; format?: (n: number) => string }) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  const tone = pct >= 90 ? "bg-danger" : pct >= 75 ? "bg-warning" : "bg-primary";
  return (
    <div>
      <div className="mb-1 flex justify-between text-sm">
        <span>{label}</span>
        <span className="text-fg-muted">
          {format(used)} / {limit > 0 ? format(limit) : "∞"}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuenow={Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-2 w-full overflow-hidden rounded-full bg-muted"
      >
        <div className={`h-full ${tone}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

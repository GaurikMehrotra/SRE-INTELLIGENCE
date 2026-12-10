"use client";

import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtValue } from "@/lib/utils";

export const CHART_COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)", "var(--chart-6)"];

export type SeriesInput = { name: string; points: { t: number; v: number | null }[] };

/** Multi-series line chart over unix-second timestamps; values formatted with the signal's unit. */
export function TimeSeriesChart({ series, unit, height = 260, label }: { series: SeriesInput[]; unit: string; height?: number; label: string }) {
  const byT = new Map<number, Record<string, number | null>>();
  series.forEach((s, i) => {
    for (const p of s.points) {
      const row = byT.get(p.t) ?? { t: p.t };
      row[`s${i}`] = p.v;
      byT.set(p.t, row);
    }
  });
  const data = [...byT.values()].sort((a, b) => (a.t as number) - (b.t as number));
  const tick = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return (
    <figure aria-label={label} className="w-full">
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={tick} stroke="var(--fg-muted)" fontSize={11} />
          <YAxis stroke="var(--fg-muted)" fontSize={11} width={64} tickFormatter={(v: number) => fmtValue(v, unit)} />
          <Tooltip
            contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
            labelFormatter={(t) => new Date(Number(t) * 1000).toLocaleString()}
            formatter={(v, name) => [fmtValue(v as number, unit), series[Number(String(name).slice(1))]?.name ?? name]}
          />
          {series.length > 1 && series.length <= 12 && (
            <Legend formatter={(name: string) => series[Number(name.slice(1))]?.name ?? name} wrapperStyle={{ fontSize: 12 }} />
          )}
          {series.map((s, i) => (
            <Line
              key={i}
              dataKey={`s${i}`}
              stroke={CHART_COLORS[i % CHART_COLORS.length]}
              dot={false}
              strokeWidth={1.75}
              isAnimationActive={false}
              connectNulls={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <figcaption className="sr-only">
        {label}: {series.length} series
      </figcaption>
    </figure>
  );
}

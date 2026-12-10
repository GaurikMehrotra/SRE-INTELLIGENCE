"use client";

import { Checkbox, Field, Input, Select } from "@/components/ui/input";
import { useServices } from "@/lib/hooks";

/** Minimal JSON-Schema property model (the subset pydantic emits for the action catalogue). */
type Prop = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: string[];
  items?: { enum?: string[]; type?: string };
  anyOf?: Prop[];
  minimum?: number;
  maximum?: number;
  maxLength?: number;
  pattern?: string;
};
export type ParamsSchema = { properties?: Record<string, Prop>; required?: string[] };

function unwrapNullable(p: Prop): { p: Prop; nullable: boolean } {
  if (p.anyOf) {
    const nonNull = p.anyOf.filter((x) => x.type !== "null");
    if (nonNull.length === 1) return { p: { ...nonNull[0], title: p.title, description: p.description, default: p.default }, nullable: true };
  }
  return { p, nullable: false };
}

export function defaultsFor(schema: ParamsSchema): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, raw] of Object.entries(schema.properties ?? {})) {
    if (raw.default !== undefined && raw.default !== null) out[k] = raw.default;
  }
  return out;
}

/** Renders a form for the action's params from its JSON schema. Values are kept typed (numbers, booleans, arrays). */
export function ParamsForm({ schema, value, onChange }: { schema: ParamsSchema; value: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void }) {
  const services = useServices();
  const required = new Set(schema.required ?? []);
  const set = (k: string, v: unknown) => {
    const next = { ...value };
    if (v === "" || v === undefined || (Array.isArray(v) && v.length === 0 && !required.has(k))) delete next[k];
    else next[k] = v;
    onChange(next);
  };
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {Object.entries(schema.properties ?? {}).map(([key, raw]) => {
        const { p, nullable } = unwrapNullable(raw);
        const label = (p.title ?? key).replace(/_/g, " ");
        const isReq = required.has(key) && !nullable;
        const hint = [p.description, p.minimum != null && p.maximum != null ? `${p.minimum}–${p.maximum}` : null].filter(Boolean).join(" · ") || undefined;
        if (key === "service") {
          return (
            <Field key={key} label={`${label}${isReq ? "" : " (optional)"}`}>
              {(fp) => (
                <Select {...fp} required={isReq} value={String(value[key] ?? "")} onChange={(e) => set(key, e.target.value)}>
                  <option value="">Select…</option>
                  {services.data?.map((s) => (
                    <option key={s.id} value={s.name}>
                      {s.name}
                      {s.is_sandbox ? " (sandbox)" : ""}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          );
        }
        if (p.type === "boolean") {
          return (
            <div key={key} className="flex items-end">
              <Checkbox label={label} checked={Boolean(value[key])} onChange={(e) => set(key, e.target.checked)} />
            </div>
          );
        }
        if (p.enum) {
          return (
            <Field key={key} label={label} hint={hint}>
              {(fp) => (
                <Select {...fp} required={isReq} value={String(value[key] ?? "")} onChange={(e) => set(key, e.target.value)}>
                  {!isReq && <option value="">—</option>}
                  {p.enum!.map((o) => (
                    <option key={o}>{o}</option>
                  ))}
                </Select>
              )}
            </Field>
          );
        }
        if (p.type === "array" && p.items?.enum) {
          const cur = (value[key] as string[] | undefined) ?? [];
          return (
            <fieldset key={key} className="space-y-1.5">
              <legend className="text-sm font-medium">{label}</legend>
              <div className="flex flex-wrap gap-3">
                {p.items.enum.map((o) => (
                  <Checkbox
                    key={o}
                    label={o}
                    checked={cur.includes(o)}
                    onChange={(e) => set(key, e.target.checked ? [...cur, o] : cur.filter((x) => x !== o))}
                  />
                ))}
              </div>
            </fieldset>
          );
        }
        const numeric = p.type === "integer" || p.type === "number";
        return (
          <Field key={key} label={`${label}${isReq ? "" : " (optional)"}`} hint={hint}>
            {(fp) => (
              <Input
                {...fp}
                type={numeric ? "number" : "text"}
                required={isReq}
                min={p.minimum}
                max={p.maximum}
                maxLength={p.maxLength}
                step={p.type === "integer" ? 1 : "any"}
                value={value[key] == null ? "" : String(value[key])}
                onChange={(e) => set(key, numeric ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value)}
              />
            )}
          </Field>
        );
      })}
    </div>
  );
}

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const TONE = { wait: "text-wait", risk: "text-risk", ok: "text-ok" } as const;

/** One figure with its label. */
export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: keyof typeof TONE }) {
  return (
    <div className="min-w-0 rounded-xl bg-surface-2 px-4 py-3">
      <p className="text-[13px] text-muted">{label}</p>
      <p className={cn("tabular mt-0.5 text-xl font-semibold [overflow-wrap:anywhere] sm:text-2xl", tone && TONE[tone])}>{value}</p>
    </div>
  );
}

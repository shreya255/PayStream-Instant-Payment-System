import { motion } from "framer-motion";
import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { compactCents, formatCents } from "@/lib/money";
import { useBalanceHistory } from "@/lib/queries";
import type { HistoryRange } from "@/lib/types";
import { cn } from "@/lib/utils";
import { TooltipBox, axis } from "../Charts";
import { AnimatedNumber } from "../fx/AnimatedNumber";
import { ErrorState } from "../States";
import { Skeleton } from "../ui/misc";

const RANGES: [HistoryRange, string, string][] = [
  ["1d", "1D", "last 24 hours"],
  ["1w", "1W", "last 7 days"],
  ["1m", "1M", "last 30 days"],
  ["3m", "3M", "last 3 months"],
  ["1y", "1Y", "last 12 months"],
];

export function RangeTabs<T extends string>({ value, options, onChange, label, id }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string; id: string }) {
  return (
    <div className="flex rounded-[12px] border border-line bg-void p-1" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)} className={cn("relative rounded-[9px] px-3 py-1 text-sm transition-colors", v === value ? "font-semibold text-flow-ink" : "text-muted hover:text-ink")}>
          {v === value && <motion.span layoutId={`tab-${id}`} className="absolute inset-0 rounded-[9px] bg-[linear-gradient(180deg,#ff8433,#ff5f05)]" transition={{ type: "spring", stiffness: 420, damping: 34 }} aria-hidden />}
          <span className="relative">{text}</span>
        </button>
      ))}
    </div>
  );
}

const tick = (iso: string, range: HistoryRange) =>
  new Date(iso).toLocaleString(undefined, range === "1d" ? { hour: "numeric" } : range === "1y" ? { month: "short" } : { day: "numeric", month: "short" });

/** The balance over time, from the wallet's own payments. */
export function BalanceChart() {
  const [range, setRange] = useState<HistoryRange>("1m");
  const query = useBalanceHistory(range);
  const data = query.data;
  const words = RANGES.find(([r]) => r === range)![2];
  const values = data?.points.map((p) => p.balance_cents) ?? [0];
  const low = Math.min(...values);
  const high = Math.max(...values);
  const pad = Math.max((high - low) * 0.12, 300);
  // Small changes on a large balance would all round to the same "$37.8K".
  const fine = high - low < 400_000;
  const axisLabel = (cents: number) => (fine ? `$${Math.round(cents / 100).toLocaleString("en-US")}` : compactCents(cents));
  const last = data?.points.at(-1);
  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Balance history</h2>
          {data && (
            <p className="text-sm text-muted">
              <AnimatedNumber value={data.change_cents} format={(n) => formatCents(n, { sign: true })} className="font-semibold text-ink" /> over the {words}
            </p>
          )}
        </div>
        <RangeTabs id="history" label="Time range" value={range} options={RANGES.map(([v, t]) => [v, t] as const)} onChange={setRange} />
      </div>
      <div className={cn("mt-4 min-h-[250px] flex-1 transition-opacity duration-300", query.isPlaceholderData && "opacity-40")}>
        {query.isPending ? (
          <Skeleton className="size-full min-h-[250px]" />
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : (
          <div className="h-[250px] xl:h-[290px]" role="img" aria-label={`Balance over the ${words}: from ${formatCents(values[0])} to ${formatCents(values.at(-1)!)}, lowest ${formatCents(low)}, highest ${formatCents(high)}.`}>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data!.points} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="balance-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="#ff6a13" stopOpacity={0.42} />
                    <stop offset=".55" stopColor="#ff5500" stopOpacity={0.1} />
                    <stop offset="1" stopColor="#ff5500" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="balance-line" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0" stopColor="#ff5500" />
                    <stop offset="1" stopColor="#ffb347" />
                  </linearGradient>
                  <filter id="balance-glow" x="-10%" y="-40%" width="120%" height="180%">
                    <feGaussianBlur stdDeviation="5" result="b" />
                    <feMerge>
                      <feMergeNode in="b" />
                      <feMergeNode in="SourceGraphic" />
                    </feMerge>
                  </filter>
                </defs>
                <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                <XAxis dataKey="at" {...axis} minTickGap={46} tickFormatter={(v: string) => tick(v, range)} />
                <YAxis {...axis} axisLine={false} width={fine ? 64 : 54} domain={[Math.max(0, low - pad), high + pad]} tickCount={4} tickFormatter={axisLabel} />
                <Tooltip
                  cursor={{ stroke: "#ffb347", strokeDasharray: "3 4", strokeOpacity: 0.7 }}
                  content={({ active, payload }) => {
                    const p = payload?.[0]?.payload as { at: string; balance_cents: number } | undefined;
                    if (!active || !p) return null;
                    const when = new Date(p.at).toLocaleString(undefined, { day: "numeric", month: "short", ...(range === "1d" || range === "1w" ? { hour: "numeric", minute: "2-digit" } : { year: "numeric" }) });
                    return <TooltipBox title={when} rows={[{ label: "balance", value: p.balance_cents, color: "#ff6a13" }]} />;
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="balance_cents"
                  stroke="url(#balance-line)"
                  strokeWidth={2.5}
                  fill="url(#balance-fill)"
                  style={{ filter: high > low ? "url(#balance-glow)" : undefined }}
                  activeDot={{ r: 5, fill: "#ffb347", stroke: "#0a0a0a", strokeWidth: 2 }}
                  animationDuration={700}
                />
                {last && <ReferenceDot x={last.at} y={last.balance_cents} r={4.5} fill="#ffb347" stroke="#0a0a0a" strokeWidth={2} />}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}

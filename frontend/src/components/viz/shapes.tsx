import { motion } from "framer-motion";
import { type ReactNode, useState } from "react";
import { formatCents } from "@/lib/money";
import type { ActivityDay, Goal, Insights } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AnimatedNumber } from "../fx/AnimatedNumber";
import { Tip } from "../ui/misc";

const ease = [0.16, 1, 0.3, 1] as const;

/** A dial from 0 to 100. The value is written in the middle, so the arc never stands alone. */
export function RadialGauge({ value, size = 168, color = "var(--flow)", label, children }: { value: number; size?: number; color?: string; label: string; children?: ReactNode }) {
  const sweep = 0.75; // three quarters of a circle, open at the bottom
  const r = 44;
  const length = 2 * Math.PI * r;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} role="meter" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <svg viewBox="0 0 100 100" className="size-full rotate-[135deg]" aria-hidden>
        <circle cx="50" cy="50" r={r} fill="none" stroke="var(--surface-3)" strokeWidth="7" strokeLinecap="round" strokeDasharray={`${length * sweep} ${length}`} />
        <motion.circle
          cx="50"
          cy="50"
          r={r}
          fill="none"
          stroke={color}
          strokeWidth="7"
          strokeLinecap="round"
          strokeDasharray={length}
          initial={{ strokeDashoffset: length }}
          animate={{ strokeDashoffset: length * (1 - (sweep * Math.max(value, 0.5)) / 100) }}
          transition={{ duration: 1.1, ease }}
          style={{ filter: `drop-shadow(0 0 5px color-mix(in srgb, ${color} 60%, transparent))` }}
        />
      </svg>
      <div className="absolute inset-0 grid place-content-center text-center">
        <AnimatedNumber value={value} format={String} className="display text-[2.6rem] leading-none font-semibold" />
        {children}
      </div>
    </div>
  );
}

const SLICES = ["#ff5500", "#ffb347", "#a83c08", "#ffe0b8"];
const OTHER = "#8f7a68";

/** Where the month's spending went. Categories past the fourth fold into "Other". */
export function SpendingDonut({ data }: { data: Insights }) {
  const [focus, setFocus] = useState<string | null>(null);
  const top = data.categories.slice(0, 4).map((c, i) => ({ name: c.category, cents: c.cents, color: SLICES[i] }));
  const rest = data.categories.slice(4).reduce((sum, c) => sum + c.cents, 0);
  const rows = rest ? [...top, { name: "Other", cents: rest, color: OTHER }] : top;
  const total = rows.reduce((sum, r) => sum + r.cents, 0);
  const shown = rows.find((r) => r.name === focus);
  const r = 40;
  const length = 2 * Math.PI * r;
  let start = 0;
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-7 gap-y-5">
      <div className="relative size-[190px] shrink-0">
        <svg viewBox="0 0 100 100" className="size-full -rotate-90" aria-hidden>
          {rows.map((row) => {
            const share = row.cents / total;
            const offset = start;
            start += share;
            return (
              <motion.circle
                key={row.name}
                cx="50"
                cy="50"
                r={r}
                fill="none"
                stroke={row.color}
                onPointerEnter={() => setFocus(row.name)}
                onPointerLeave={() => setFocus(null)}
                initial={{ strokeDasharray: `0 ${length}` }}
                animate={{ strokeDasharray: `${Math.max(share * length - 1.1, 0.6)} ${length}`, strokeWidth: focus === row.name ? 14 : 11, opacity: focus && focus !== row.name ? 0.35 : 1 }}
                transition={{ duration: 0.8, ease }}
                strokeDashoffset={-offset * length}
              />
            );
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 grid place-content-center px-8 text-center">
          <span className="display tabular text-xl leading-tight font-semibold">{formatCents(shown?.cents ?? total)}</span>
          <span className="truncate text-[13px] text-muted">{shown ? `${shown.name}, ${Math.round((100 * shown.cents) / total)}%` : data.label}</span>
        </div>
      </div>
      <ul className="grid min-w-44 flex-1 gap-0.5 text-sm">
        {rows.map((row) => (
          <li key={row.name} onPointerEnter={() => setFocus(row.name)} onPointerLeave={() => setFocus(null)} className={cn("flex items-center gap-2.5 rounded-lg px-2 py-1.5 transition-colors", focus === row.name && "bg-surface-3")}>
            <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: row.color }} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{row.name}</span>
            <span className="tabular font-medium">{formatCents(row.cents)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export const GOAL_COLORS = ["#ff5500", "#ffe0b8", "#a83c08", "#ffb347"];

/** One ring per goal, soonest outermost. The list beside them carries names and figures. */
export function GoalRings({ goals }: { goals: Goal[] }) {
  return (
    <svg viewBox="0 0 120 120" className="size-[150px] shrink-0 -rotate-90" aria-hidden>
      {goals.slice(0, 4).map((g, i) => {
        const r = 53 - i * 12.5;
        const length = 2 * Math.PI * r;
        return (
          <g key={g.id} fill="none" strokeWidth="8.5" strokeLinecap="round">
            <circle cx="60" cy="60" r={r} stroke="var(--surface-3)" />
            {g.percent > 0 && (
              <motion.circle
                cx="60"
                cy="60"
                r={r}
                stroke={GOAL_COLORS[i]}
                strokeDasharray={length}
                initial={{ strokeDashoffset: length }}
                animate={{ strokeDashoffset: length * (1 - Math.min(g.percent, 100) / 100) }}
                transition={{ duration: 1, delay: i * 0.1, ease }}
              />
            )}
          </g>
        );
      })}
    </svg>
  );
}

const HEAT = ["#1a1918", "#4a1e08", "#8f3407", "#e04a00", "#ffb347"];

/** Payments per day, a column a week. Darker means fewer; every square says its day and count. */
export function ActivityHeatmap({ days }: { days: ActivityDay[] }) {
  const max = Math.max(1, ...days.map((d) => d.count));
  const level = (n: number) => (n === 0 ? 0 : Math.max(1, Math.ceil((n / max) * 4)));
  const weeks = Array.from({ length: Math.ceil(days.length / 7) }, (_, i) => days.slice(i * 7, i * 7 + 7));
  const total = days.reduce((sum, d) => sum + d.count, 0);
  return (
    <div>
      <div className="flex gap-2">
        <div className="grid grid-rows-7 gap-[4px] pt-[22px] text-[13px] leading-none text-muted" aria-hidden>
          {["Mon", "", "Wed", "", "Fri", "", "Sun"].map((d, i) => (
            <span key={i} className="flex items-center">
              {d}
            </span>
          ))}
        </div>
        <div className="grid min-w-0 flex-1 gap-[4px]" style={{ gridTemplateColumns: `repeat(${weeks.length}, minmax(0, 1fr))` }} role="img" aria-label={`${total} payments over ${weeks.length} weeks. Busiest day: ${max} payments.`}>
          {weeks.map((week, w) => {
            const first = new Date(`${week[0].date}T00:00:00`);
            const label = first.getDate() <= 7 ? first.toLocaleDateString(undefined, { month: "short" }) : "";
            return (
              <div key={week[0].date} className="grid min-w-0 content-start gap-[4px]">
                <span className="h-[18px] text-[13px] whitespace-nowrap text-muted">{label}</span>
                {week.map((d) => (
                  <Tip key={d.date} side="top" label={`${new Date(`${d.date}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" })}: ${d.count} payment${d.count === 1 ? "" : "s"}${d.cents ? `, ${formatCents(d.cents)}` : ""}`}>
                    <motion.span
                      className="block aspect-square w-full rounded-[4px] ring-flow hover:ring-1"
                      style={{ background: HEAT[level(d.count)] }}
                      initial={{ opacity: 0, scale: 0.5 }}
                      animate={{ opacity: 1, scale: 1 }}
                      transition={{ delay: w * 0.018, duration: 0.3 }}
                    />
                  </Tip>
                ))}
              </div>
            );
          })}
        </div>
      </div>
      <p className="mt-3 flex items-center justify-end gap-1.5 text-[13px] text-muted">
        Fewer
        {HEAT.map((c) => (
          <span key={c} className="size-3 rounded-[3px]" style={{ background: c }} aria-hidden />
        ))}
        More
      </p>
    </div>
  );
}

interface FlowNode {
  name: string;
  cents: number;
}

/** The month as one picture: what came in, through the wallet, to where it went. */
export function MoneyFlow({ data }: { data: Insights }) {
  const income: FlowNode[] = [
    { name: "From people", cents: data.income_cents },
    { name: "Demo funds", cents: data.demo_funds_cents },
  ].filter((n) => n.cents > 0);
  const top = data.categories.slice(0, 5).map((c) => ({ name: c.category, cents: c.cents }));
  const rest = data.categories.slice(5).reduce((s, c) => s + c.cents, 0);
  const spent: FlowNode[] = rest ? [...top, { name: "Other", cents: rest }] : top;
  const inTotal = income.reduce((s, n) => s + n.cents, 0);
  const outTotal = spent.reduce((s, n) => s + n.cents, 0);
  // Both sides must add up: the difference was kept, or came out of the balance.
  if (outTotal > inTotal) income.push({ name: "From your balance", cents: outTotal - inTotal });
  if (inTotal > outTotal) spent.push({ name: "Stayed in the wallet", cents: inTotal - outTotal });
  const total = Math.max(inTotal, outTotal);
  if (total === 0) return <p className="py-10 text-center text-sm text-muted">Nothing has moved this month yet.</p>;

  const H = 300;
  const gap = 16;
  const place = (nodes: FlowNode[]) => {
    const room = H - gap * (nodes.length - 1);
    const sized = nodes.map((n) => ({ ...n, h: Math.max(4, (n.cents / total) * room) }));
    const scale = room / Math.max(room, sized.reduce((s, n) => s + n.h, 0));
    let y = 0;
    return sized.map((n) => {
      const h = n.h * scale;
      const at = { ...n, h, y };
      y += h + gap;
      return at;
    });
  };
  const left = place(income);
  const right = place(spent);
  const mid = (nodes: { h: number }[]) => {
    const all = nodes.reduce((s, n) => s + n.h, 0);
    let y = (H - all) / 2;
    return nodes.map((n) => {
      const at = y;
      y += n.h;
      return at;
    });
  };
  const leftMid = mid(left);
  const rightMid = mid(right);
  const ribbon = (x1: number, y1: number, x2: number, y2: number, h: number) => {
    const c = (x1 + x2) / 2;
    return `M${x1} ${y1}C${c} ${y1} ${c} ${y2} ${x2} ${y2}V${y2 + h}C${c} ${y2 + h} ${c} ${y1 + h} ${x1} ${y1 + h}Z`;
  };
  const sentence = `In: ${income.map((n) => `${n.name} ${formatCents(n.cents)}`).join(", ")}. Out: ${spent.map((n) => `${n.name} ${formatCents(n.cents)}`).join(", ")}.`;
  return (
    <>
      <svg viewBox="-190 -8 1290 316" className="hidden w-full md:block" role="img" aria-label={sentence}>
        <defs>
          <linearGradient id="flow-in" x1="0" x2="1">
            <stop stopColor="#ffb347" stopOpacity=".55" />
            <stop offset="1" stopColor="#ff7a00" stopOpacity=".5" />
          </linearGradient>
          <linearGradient id="flow-out" x1="0" x2="1">
            <stop stopColor="#ff7a00" stopOpacity=".5" />
            <stop offset="1" stopColor="#ff5500" stopOpacity=".28" />
          </linearGradient>
        </defs>
        {left.map((n, i) => (
          <g key={n.name}>
            <motion.path d={ribbon(8, n.y, 388, leftMid[i], n.h)} fill="url(#flow-in)" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.1 * i, duration: 0.7 }} />
            <rect x="0" y={n.y} width="8" height={n.h} rx="3" fill="#ffb347" />
            <text x="-12" y={n.y + n.h / 2 - 3} textAnchor="end" fill="var(--ink)" fontSize="17" fontWeight="600">{n.name}</text>
            <text x="-12" y={n.y + n.h / 2 + 17} textAnchor="end" fill="var(--muted)" fontSize="16">{formatCents(n.cents)}</text>
          </g>
        ))}
        {right.map((n, i) => (
          <g key={n.name}>
            <motion.path d={ribbon(412, rightMid[i], 792, n.y, n.h)} fill="url(#flow-out)" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.3 + 0.08 * i, duration: 0.7 }} />
            <rect x="792" y={n.y} width="8" height={n.h} rx="3" fill={n.name === "Stayed in the wallet" ? "#ffb347" : "#ff5500"} />
            <text x="812" y={n.y + n.h / 2 + 6} fill="var(--ink)" fontSize="17" fontWeight="600">
              {n.name}
              <tspan dx="8" fill="var(--muted)" fontWeight="400">{formatCents(n.cents)}</tspan>
            </text>
          </g>
        ))}
        <rect x="388" y={Math.min(leftMid[0], rightMid[0])} width="24" height={H - 2 * Math.min(leftMid[0], rightMid[0])} rx="8" fill="#ff7a00" />
      </svg>
      <div className="grid gap-4 md:hidden">
        {(
          [
            ["Came in", income],
            ["Went out", spent],
          ] as const
        ).map(([title, nodes]) => (
          <div key={title}>
            <h3 className="mb-1 text-sm text-muted">{title}</h3>
            <ul className="grid gap-1.5">
              {nodes.map((n) => (
                <li key={n.name} className="relative flex justify-between overflow-hidden rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm">
                  <span className="absolute inset-y-0 left-0 bg-flow/20" style={{ width: `${(100 * n.cents) / total}%` }} aria-hidden />
                  <span className="relative">{n.name}</span>
                  <span className="tabular relative font-medium">{formatCents(n.cents)}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </>
  );
}

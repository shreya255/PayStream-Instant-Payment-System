import { Table2, TrendingUp } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { compactCents, formatCents } from "@/lib/money";
import type { Summary } from "@/lib/types";
import { Button } from "./ui/button";

/*
  Two series at most, coloured from a pair validated for colour-blind separation and 3:1
  contrast in both themes (see index.css). Text never takes the series colour.
*/

const monthLabel = (ym: string) =>
  new Date(`${ym}-01T00:00:00`).toLocaleDateString(undefined, { month: "short" });
const monthLong = (ym: string) =>
  new Date(`${ym}-01T00:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
const dayLabel = (d: string) =>
  new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

export const axis = { stroke: "var(--chart-axis)", tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false };

/** Round axis ticks in whole dollars (0, 5K, 10K, 15K), at most five of them. */
export function niceTicks(maxCents: number): number[] {
  const max = Math.max(maxCents, 100);
  const raw = max / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw && s % 100 === 0) ?? Math.ceil(raw / 100) * 100;
  const ticks = [];
  for (let t = 0; t < max + step; t += step) ticks.push(t);
  return ticks;
}

export function ChartCard({
  title,
  description,
  legend,
  table,
  empty,
  children,
}: {
  title: string;
  description: string;
  legend?: ReactNode;
  table: ReactNode;
  /** Shown in place of the chart when there is nothing to plot. */
  empty?: ReactNode;
  children: ReactNode;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="flex flex-col rounded-card border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">{title}</h2>
          <p className="text-[13px] text-muted">{description}</p>
        </div>
        {!empty && (
          <Button variant="quiet" size="sm" onClick={() => setAsTable((t) => !t)} aria-pressed={asTable}>
            {asTable ? <TrendingUp /> : <Table2 />}
            {asTable ? "Chart" : "Table"}
          </Button>
        )}
      </div>
      {legend && !asTable && !empty && <div className="mt-3 flex flex-wrap gap-4 text-[13px] text-muted">{legend}</div>}
      <div className="mt-3 h-[240px]">
        {empty ? (
          <div className="grid h-full place-items-center rounded-xl border border-dashed border-line-strong px-6 text-center text-sm text-muted">
            {empty}
          </div>
        ) : asTable ? (
          <div className="h-full max-h-[240px] overflow-auto">{table}</div>
        ) : (
          children
        )}
      </div>
    </section>
  );
}

export function Swatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="size-2.5 rounded-[3px]" style={{ background: color }} aria-hidden />
      {label}
    </span>
  );
}

interface TipRow {
  label: string;
  value: number;
  color: string;
}

export function TooltipBox({ title, rows, format = formatCents }: { title: string; rows: TipRow[]; format?: (value: number) => string }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2 text-[13px] shadow-[0_10px_30px_-12px_rgba(20,14,40,0.4)]">
      <p className="mb-1 text-muted">{title}</p>
      {rows.map((row) => (
        <p key={row.label} className="flex items-center gap-2">
          <span className="h-0.5 w-3 rounded-full" style={{ background: row.color }} aria-hidden />
          <span className="tabular font-semibold">{format(row.value)}</span>
          <span className="text-muted">{row.label}</span>
        </p>
      ))}
    </div>
  );
}

export const tableClass = "w-full text-sm [&_td]:py-1.5 [&_th]:py-1.5 [&_th]:text-left [&_th]:font-medium [&_th]:text-muted";

export function CashFlowChart({ months }: { months: Summary["months"] }) {
  const data = months.map((m) => ({ ...m, label: monthLabel(m.month) }));
  const ticks = niceTicks(Math.max(...months.flatMap((m) => [m.money_in_cents, m.money_out_cents])));
  return (
    <ChartCard
      title="Money in and out"
      description="Completed payments, last six months"
      empty={
        months.every((m) => m.money_in_cents === 0 && m.money_out_cents === 0)
          ? "Payments you send and receive will show here, month by month."
          : undefined
      }
      legend={
        <>
          <Swatch color="var(--chart-in)" label="Money in" />
          <Swatch color="var(--chart-out)" label="Money out" />
        </>
      }
      table={
        <table className={tableClass}>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col" className="!text-right">Money in</th>
              <th scope="col" className="!text-right">Money out</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {months.map((m) => (
              <tr key={m.month} className="border-t border-line">
                <td>{monthLong(m.month)}</td>
                <td className="text-right">{formatCents(m.money_in_cents)}</td>
                <td className="text-right">{formatCents(m.money_out_cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} barGap={2} barCategoryGap="28%" margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="label" {...axis} />
          <YAxis {...axis} axisLine={false} width={52} ticks={ticks} domain={[0, ticks.at(-1)!]} tickFormatter={compactCents} />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as (typeof data)[number] | undefined;
              if (!active || !point) return null;
              return (
                <TooltipBox
                  title={monthLong(point.month)}
                  rows={[
                    { label: "in", value: point.money_in_cents, color: "var(--chart-in)" },
                    { label: "out", value: point.money_out_cents, color: "var(--chart-out)" },
                  ]}
                />
              );
            }}
          />
          <Bar dataKey="money_in_cents" name="Money in" fill="var(--chart-in)" radius={[4, 4, 0, 0]} maxBarSize={24} />
          <Bar dataKey="money_out_cents" name="Money out" fill="var(--chart-out)" radius={[4, 4, 0, 0]} maxBarSize={24} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

export function SpendingTrendChart({ days }: { days: Summary["days"] }) {
  const data = days.map((d) => ({ ...d, label: dayLabel(d.date) }));
  const total = days.reduce((sum, d) => sum + d.spent_cents, 0);
  const ticks = niceTicks(Math.max(...days.map((d) => d.spent_cents)));
  return (
    <ChartCard
      title="Daily spending"
      description={`Last 30 days, ${formatCents(total)} in total`}
      empty={total === 0 ? "Nothing spent in the last 30 days. Payments you send will show here, day by day." : undefined}
      table={
        <table className={tableClass}>
          <thead>
            <tr>
              <th scope="col">Day</th>
              <th scope="col" className="!text-right">Spent</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {[...days].reverse().map((d) => (
              <tr key={d.date} className="border-t border-line">
                <td>{dayLabel(d.date)}</td>
                <td className="text-right">{formatCents(d.spent_cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} barCategoryGap={2} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="label" {...axis} interval={6} />
          <YAxis {...axis} axisLine={false} width={52} ticks={ticks} domain={[0, ticks.at(-1)!]} tickFormatter={compactCents} />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as (typeof data)[number] | undefined;
              if (!active || !point) return null;
              return <TooltipBox title={point.label} rows={[{ label: "spent", value: point.spent_cents, color: "var(--chart-in)" }]} />;
            }}
          />
          <Bar dataKey="spent_cents" name="Spent" fill="var(--chart-in)" radius={[3, 3, 0, 0]} maxBarSize={12} minPointSize={0} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { compactCents, formatCents } from "@/lib/money";
import type { MerchantFigures } from "@/lib/types";
import { axis, ChartCard, niceTicks, tableClass, TooltipBox } from "./Charts";

const day = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

export function SalesChart({ figures }: { figures: MerchantFigures }) {
  const data = figures.daily.map((d) => ({ ...d, label: day(d.date) }));
  const ticks = niceTicks(Math.max(...data.map((d) => d.cents)));
  return (
    <ChartCard
      title="Daily sales"
      description={`Last ${figures.days} days, ${formatCents(figures.net_cents)} after refunds`}
      empty={figures.net_cents === 0 ? "No sales in this period. Share a payment link to take your first one." : undefined}
      table={
        <table className={tableClass}>
          <thead>
            <tr>
              <th scope="col">Day</th>
              <th scope="col" className="!text-right">Sales</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {[...data].reverse().map((d) => (
              <tr key={d.date} className="border-t border-line">
                <td>{d.label}</td>
                <td className="text-right">{formatCents(d.cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} barCategoryGap={2} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="label" {...axis} interval="preserveStartEnd" minTickGap={28} />
          <YAxis {...axis} axisLine={false} width={52} ticks={ticks} domain={[0, ticks.at(-1)!]} tickFormatter={compactCents} />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            content={({ active, payload }) => {
              const p = payload?.[0]?.payload as (typeof data)[number] | undefined;
              return active && p ? <TooltipBox title={p.label} rows={[{ label: "in sales", value: p.cents, color: "var(--chart-in)" }]} /> : null;
            }}
          />
          <Bar dataKey="cents" name="Sales" fill="var(--chart-in)" radius={[4, 4, 0, 0]} maxBarSize={14} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

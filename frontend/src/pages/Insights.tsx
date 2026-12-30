import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Pencil, PieChart, Plus, Repeat, Trash2, TrendingUp } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import { ChartCard, Swatch, TooltipBox, axis, niceTicks, tableClass } from "@/components/Charts";
import { AnimatedNumber } from "@/components/fx/AnimatedNumber";
import { MoneyFlow } from "@/components/viz/shapes";
import { BudgetMeter } from "@/components/BudgetMeter";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/format";
import { compactCents, formatCents, parseAmount } from "@/lib/money";
import { useCategories, useInsights } from "@/lib/queries";
import type { Budget, Insights as InsightsData } from "@/lib/types";

const ALL = "*";

function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

const thisMonth = () => {
  const now = new Date();
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`;
};

function Headline({ label, cents, note }: { label: string; cents: number; note?: string }) {
  return (
    <div>
      <p className="text-sm text-muted">{label}</p>
      <p className="display text-[clamp(1.9rem,3.4vw,2.8rem)] leading-tight font-semibold">
        <AnimatedNumber value={cents} />
      </p>
      {note && <p className="text-[13px] text-muted">{note}</p>}
    </div>
  );
}

function CategoryChart({ data }: { data: InsightsData }) {
  const rows = data.categories;
  const ticks = niceTicks(Math.max(0, ...rows.map((r) => r.cents)));
  return (
    <ChartCard
      title="Spending by category"
      description={`${data.label}, completed payments`}
      empty={rows.length === 0 ? "Nothing spent this month yet." : undefined}
      table={
        <table className={tableClass}>
          <thead>
            <tr>
              <th scope="col">Category</th>
              <th scope="col" className="!text-right">Payments</th>
              <th scope="col" className="!text-right">Spent</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {rows.map((r) => (
              <tr key={r.category} className="border-t border-line">
                <td>{r.category}</td>
                <td className="text-right">{r.count}</td>
                <td className="text-right">{formatCents(r.cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 16, left: 0, bottom: 0 }} barCategoryGap={6}>
          <CartesianGrid horizontal={false} stroke="var(--chart-grid)" />
          <XAxis type="number" {...axis} ticks={ticks} domain={[0, ticks.at(-1)!]} tickFormatter={compactCents} />
          <YAxis type="category" dataKey="category" {...axis} axisLine={false} width={118} />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            content={({ active, payload }) => {
              const row = payload?.[0]?.payload as (typeof rows)[number] | undefined;
              if (!active || !row) return null;
              return <TooltipBox title={`${row.category}, ${row.count} payment${row.count === 1 ? "" : "s"}`} rows={[{ label: "spent", value: row.cents, color: "var(--chart-out)" }]} />;
            }}
          />
          <Bar dataKey="cents" fill="var(--chart-out)" radius={[0, 4, 4, 0]} maxBarSize={18} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

function TrendChart({ data }: { data: InsightsData }) {
  const series = data.series;
  const ticks = niceTicks(Math.max(0, ...series.flatMap((m) => [m.spent_cents, m.income_cents])));
  return (
    <ChartCard
      title="Income and spending"
      description="Last six months. Income is money from other people, not demo funds."
      empty={series.every((m) => m.spent_cents === 0 && m.income_cents === 0) ? "Your monthly income and spending will show here." : undefined}
      legend={
        <>
          <Swatch color="var(--chart-in)" label="Income" />
          <Swatch color="var(--chart-out)" label="Spending" />
        </>
      }
      table={
        <table className={tableClass}>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col" className="!text-right">Income</th>
              <th scope="col" className="!text-right">Spending</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {series.map((m) => (
              <tr key={m.month} className="border-t border-line">
                <td>{m.label}</td>
                <td className="text-right">{formatCents(m.income_cents)}</td>
                <td className="text-right">{formatCents(m.spent_cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={series} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="label" {...axis} tickFormatter={(l: string) => l.split(" ")[0]} />
          <YAxis {...axis} axisLine={false} width={52} ticks={ticks} domain={[0, ticks.at(-1)!]} tickFormatter={compactCents} />
          <Tooltip
            cursor={{ stroke: "var(--chart-axis)" }}
            content={({ active, payload }) => {
              const m = payload?.[0]?.payload as (typeof series)[number] | undefined;
              if (!active || !m) return null;
              return (
                <TooltipBox
                  title={m.label}
                  rows={[
                    { label: "income", value: m.income_cents, color: "var(--chart-in)" },
                    { label: "spending", value: m.spent_cents, color: "var(--chart-out)" },
                  ]}
                />
              );
            }}
          />
          <Line dataKey="income_cents" name="Income" stroke="var(--chart-in)" strokeWidth={2} dot={{ r: 4, strokeWidth: 2, fill: "var(--surface)" }} activeDot={{ r: 5 }} />
          <Line dataKey="spent_cents" name="Spending" stroke="var(--chart-out)" strokeWidth={2} dot={{ r: 4, strokeWidth: 2, fill: "var(--surface)" }} activeDot={{ r: 5 }} />
        </LineChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

function Budgets({ data, categories }: { data: InsightsData; categories: string[] }) {
  const client = useQueryClient();
  const [category, setCategory] = useState(ALL);
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: ["insights"] });
  const save = useMutation({
    mutationFn: (body: { category: string; amount_cents: number }) => api<Budget[]>("/api/v1/budgets", { method: "PUT", body }),
    onSuccess: () => {
      toast.success(`Budget saved for ${category === ALL ? "all spending" : category}`);
      setAmount("");
      void refresh();
    },
    onError: (err) => setError(err.message),
  });
  const remove = useMutation({
    mutationFn: (b: Budget) => api(`/api/v1/budgets/${b.id}`, { method: "DELETE" }),
    onSuccess: (_, b) => {
      toast.success(`Removed the ${b.label.toLowerCase()} budget`);
      void refresh();
    },
    onError: (err) => toast.error(err.message),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseAmount(amount);
    if (cents === null) return setError("Enter an amount, like 250 or 250.00.");
    setError(null);
    save.mutate({ category, amount_cents: cents });
  };
  const budgetable = categories.filter((c) => c !== "Income" && c !== "Demo funds");
  return (
    <Panel className="p-5" aria-labelledby="budgets-heading">
      <h2 id="budgets-heading" className="font-semibold">
        Monthly budgets
      </h2>
      <p className="text-[13px] text-muted">You get a notification at 80% and at 100% of each budget.</p>
      {data.budgets.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-line-strong px-4 py-6 text-center text-sm text-muted">No budgets yet. Set one below.</p>
      ) : (
        <ul className="mt-4 grid gap-5">
          {data.budgets.map((b) => (
            <li key={b.id} className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <BudgetMeter budget={b} />
              </div>
              <Button
                variant="quiet"
                size="icon-sm"
                aria-label={`Edit the ${b.label} budget`}
                onClick={() => {
                  setCategory(b.category);
                  setAmount((b.budget_cents / 100).toFixed(2));
                }}
              >
                <Pencil />
              </Button>
              <Button variant="quiet" size="icon-sm" aria-label={`Remove the ${b.label} budget`} onClick={() => remove.mutate(b)}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={submit} className="mt-5 grid gap-3 border-t border-line pt-4 sm:grid-cols-[1fr_9rem_auto] sm:items-end">
        <Field label="Category">
          {(a) => (
            <Select {...a} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value={ALL}>All spending</option>
              {budgetable.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Per month" error={error ?? undefined}>
          {(a) => <Input {...a} inputMode="decimal" placeholder="250.00" value={amount} onChange={(e) => setAmount(e.target.value)} />}
        </Field>
        <Button type="submit" loading={save.isPending}>
          <Plus /> Save budget
        </Button>
      </form>
    </Panel>
  );
}

function CustomCategories({ custom }: { custom: string[] }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [removing, setRemoving] = useState<string | null>(null);
  const refresh = () => Promise.all([client.invalidateQueries({ queryKey: ["categories"] }), client.invalidateQueries({ queryKey: ["insights"] })]);
  const add = useMutation({
    mutationFn: (n: string) => api<{ name: string }>("/api/v1/categories", { method: "POST", body: { name: n } }),
    onSuccess: ({ name: added }) => {
      toast.success(`Added ${added}`);
      setName("");
      void refresh();
    },
    onError: (err) => toast.error(err.message),
  });
  const remove = useMutation({
    mutationFn: (n: string) => api(`/api/v1/categories/${encodeURIComponent(n)}`, { method: "DELETE" }),
    onSuccess: (_, n) => {
      toast.success(`Removed ${n}`);
      setRemoving(null);
      void refresh();
    },
    onError: (err) => toast.error(err.message),
  });
  return (
    <Panel className="p-5" aria-labelledby="categories-heading">
      <h2 id="categories-heading" className="font-semibold">
        Your categories
      </h2>
      <p className="text-[13px] text-muted">Payments are filed automatically. Change one from its details page, or add your own categories here.</p>
      {custom.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2">
          {custom.map((c) => (
            <li key={c} className="inline-flex items-center gap-1 rounded-full border border-line-strong py-0.5 pr-1 pl-3 text-sm">
              {c}
              <Button variant="quiet" size="icon-sm" className="size-6" aria-label={`Remove ${c}`} onClick={() => setRemoving(c)}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) add.mutate(name.trim());
        }}
      >
        <label htmlFor="new-category" className="sr-only">
          New category
        </label>
        <Input id="new-category" maxLength={32} placeholder="New category, like Climbing" value={name} onChange={(e) => setName(e.target.value)} />
        <Button type="submit" variant="secondary" loading={add.isPending} disabled={!name.trim()}>
          Add
        </Button>
      </form>
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Remove ${removing}?`}
        description="Payments filed under it go back to their automatic category, and its budget is removed."
        confirmLabel="Remove category"
        danger
        loading={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Panel>
  );
}

export default function Insights() {
  const [month, setMonth] = useState("");
  const query = useInsights(month);
  const categories = useCategories();
  const current = query.data?.month ?? month ?? thisMonth();
  const isCurrent = current === thisMonth();

  const picker = (
    <div className="flex items-center gap-1" role="group" aria-label="Month">
      <Button variant="secondary" size="icon-sm" aria-label="Previous month" onClick={() => setMonth(shiftMonth(current, -1))}>
        <ChevronLeft />
      </Button>
      <span className="min-w-36 text-center font-medium" aria-live="polite">
        {query.data?.label ?? "…"}
      </span>
      <Button variant="secondary" size="icon-sm" aria-label="Next month" disabled={isCurrent} onClick={() => setMonth(shiftMonth(current, 1))}>
        <ChevronRight />
      </Button>
    </div>
  );

  if (query.isPending) {
    return (
      <div role="status" aria-label="Loading insights">
        <PageHeader title="Insights" description="Where your money went, month by month." actions={picker} />
        <div className="grid gap-4 sm:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-28 rounded-card" />
          ))}
        </div>
        <Skeleton className="mt-4 h-80 rounded-card" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <>
        <PageHeader title="Insights" />
        <Panel>
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        </Panel>
      </>
    );
  }

  const data = query.data;
  return (
    <>
      <PageHeader title="Insights" description="Where your money went, month by month." actions={picker} />
      <Panel className="p-5 sm:p-7">
        <div className="mb-8 flex flex-wrap gap-x-14 gap-y-5">
          <Headline label={isCurrent ? "Spent so far" : "Spent"} cents={data.spent_cents} note={`${data.payments_out} completed payment${data.payments_out === 1 ? "" : "s"}, ${data.failed_out} that didn't go through`} />
          <Headline label="Received from people" cents={data.income_cents} note={data.demo_funds_cents ? `Plus ${formatCents(data.demo_funds_cents)} of demo funds` : undefined} />
        </div>
        <MoneyFlow key={data.label} data={data} />
      </Panel>

      {data.unusual.length > 0 && (
        <Panel className="mt-4 border-wait-mark/40 bg-wait-soft p-5" aria-labelledby="unusual-heading">
          <h2 id="unusual-heading" className="flex items-center gap-2 font-semibold text-wait">
            <TrendingUp className="size-4" aria-hidden /> Unusual this month
          </h2>
          <ul className="mt-2 grid gap-1.5 text-[15px]">
            {data.unusual.map((u) => (
              <li key={u.text}>
                {u.transaction_id ? (
                  <Link className="underline-offset-4 hover:underline" to={`/transactions/${u.transaction_id}`}>
                    {u.text}
                  </Link>
                ) : (
                  u.text
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <CategoryChart data={data} />
        <TrendChart data={data} />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[3fr_2fr]">
        <Budgets data={data} categories={categories.data?.categories ?? []} />
        <div className="grid content-start gap-4">
          <Panel className="p-5" aria-labelledby="recurring-heading">
            <h2 id="recurring-heading" className="flex items-center gap-2 font-semibold">
              <Repeat className="size-4 text-flow" aria-hidden /> Regular payments
            </h2>
            {data.recurring.length === 0 ? (
              <p className="mt-2 text-sm text-muted">None found. Three or more similar payments to the same payee, weekly or monthly, show here.</p>
            ) : (
              <ul className="mt-3 divide-y divide-line">
                {data.recurring.map((r) => (
                  <li key={`${r.payee}-${r.cadence}`} className="flex items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate font-medium">{r.payee}</p>
                      <p className="text-[13px] text-muted">
                        {r.cadence[0].toUpperCase() + r.cadence.slice(1)}, {r.count} payments. Next around {formatWhen(r.next_expected_at)}.
                      </p>
                    </div>
                    <p className="tabular font-semibold">{formatCents(r.typical_cents)}</p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel className="p-5" aria-labelledby="largest-heading">
            <h2 id="largest-heading" className="font-semibold">
              Largest payments
            </h2>
            {data.largest.length === 0 ? (
              <EmptyState icon={PieChart} title="No payments this month" className="py-6" />
            ) : (
              <ul className="mt-3 divide-y divide-line">
                {data.largest.map((r) => (
                  <li key={r.id}>
                    <Link to={`/transactions/${r.id}`} className="flex items-center justify-between gap-3 py-2.5 hover:text-flow">
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{r.counterparty}</span>
                        <span className="text-[13px] text-muted">
                          {r.category}, {r.reference}
                        </span>
                      </span>
                      <span className="tabular font-semibold">{formatCents(r.amount_cents)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <CustomCategories custom={categories.data?.custom ?? []} />
        </div>
      </div>
    </>
  );
}

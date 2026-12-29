import { Link } from "react-router";
import { formatCents } from "@/lib/money";
import type { AssistantCard } from "@/lib/types";
import { BudgetMeter } from "./BudgetMeter";
import { StatusBadge } from "./Status";

/*
  Figures the assistant's tools returned, drawn as they came from PayStream's records.
  The written answer sits above them; these are the numbers it was written from.
*/

function Figures({ items }: { items: { label: string; cents: number }[] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {items.map((i) => (
        <div key={i.label}>
          <dt className="text-[13px] text-muted">{i.label}</dt>
          <dd className="tabular text-lg font-semibold">{formatCents(i.cents)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Bars in one hue: categories differ by length, not colour. */
function Bars({ items }: { items: { label: string; cents: number }[] }) {
  const max = Math.max(1, ...items.map((i) => i.cents));
  return (
    <ul className="grid gap-2">
      {items.map((i) => (
        <li key={i.label} className="grid grid-cols-[minmax(6rem,9rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate">{i.label}</span>
          <span className="h-2 rounded-full bg-surface-2" aria-hidden>
            <span className="block h-full rounded-full bg-[var(--chart-in)]" style={{ width: `${(100 * i.cents) / max}%` }} />
          </span>
          <span className="tabular font-medium">{formatCents(i.cents)}</span>
        </li>
      ))}
    </ul>
  );
}

function Card({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      {title && <h3 className="mb-3 text-sm font-semibold">{title}</h3>}
      {children}
    </section>
  );
}

export function AssistantCardView({ card }: { card: AssistantCard }) {
  switch (card.type) {
    case "balance":
      return (
        <Card title="Your wallet">
          <Figures
            items={[
              { label: "Available", cents: card.available_cents },
              ...(card.held_cents ? [{ label: "Held for payments", cents: card.held_cents }] : []),
            ]}
          />
        </Card>
      );
    case "stat":
      return (
        <Card title={card.title}>
          <Figures items={card.items} />
        </Card>
      );
    case "compare":
      return (
        <Card title={card.title}>
          <Bars items={card.items} />
        </Card>
      );
    case "summary":
      return (
        <Card title={card.title}>
          <Figures items={card.items} />
          {card.categories.length > 0 && (
            <div className="mt-4 border-t border-line pt-3">
              <Bars items={card.categories.map((c) => ({ label: c.category, cents: c.cents }))} />
            </div>
          )}
        </Card>
      );
    case "categories":
      return (
        <Card title={card.title}>
          {card.items.length ? <Bars items={card.items.map((c) => ({ label: c.category, cents: c.cents }))} /> : <p className="text-sm text-muted">Nothing spent.</p>}
        </Card>
      );
    case "budgets":
      return (
        <Card title="Budgets">
          <div className="grid gap-4">
            {card.items.map((b) => (
              <BudgetMeter key={b.id} budget={b} />
            ))}
          </div>
        </Card>
      );
    case "transactions":
      if (card.rows.length === 0) return null;
      return (
        <Card title={card.title}>
          <ul className="divide-y divide-line">
            {card.rows.map((r) => (
              <li key={r.id}>
                <Link to={`/transactions/${r.id}`} className="flex items-center justify-between gap-3 py-2 hover:text-flow">
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">
                      {r.direction === "out" ? "To" : "From"} {r.counterparty}
                    </span>
                    <span className="text-[12px] text-muted">
                      {r.date}, {r.reference}
                    </span>
                  </span>
                  <span className="flex shrink-0 items-center gap-2">
                    <StatusBadge status={r.status} className="hidden sm:inline-flex" />
                    <span className="tabular text-sm font-semibold">
                      {r.direction === "out" ? "−" : "+"}
                      {formatCents(r.amount_cents)}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      );
  }
}

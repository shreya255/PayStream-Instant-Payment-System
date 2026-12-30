import { motion } from "framer-motion";
import { Link } from "react-router";
import { formatCents } from "@/lib/money";
import type { AssistantCard } from "@/lib/types";
import { BudgetMeter } from "./BudgetMeter";
import { AnimatedNumber } from "./fx/AnimatedNumber";
import { StatusBadge } from "./Status";

/*
  Figures the assistant's tools returned, drawn as they came from PayStream's records.
  The written answer sits above them; these are the numbers it was written from.
*/

function Figures({ items }: { items: { label: string; cents: number }[] }) {
  return (
    <dl className="grid grid-cols-[repeat(auto-fit,minmax(8.5rem,1fr))] gap-x-5 gap-y-3">
      {items.map((i) => (
        <div key={i.label}>
          <dt className="text-[13px] text-muted">{i.label}</dt>
          <dd className="display tabular text-2xl font-semibold">
            <AnimatedNumber value={i.cents} from={0} />
          </dd>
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
      {items.map((i, n) => (
        <li key={i.label} className="grid grid-cols-[minmax(6rem,9rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate">{i.label}</span>
          <span className="h-2.5 overflow-hidden rounded-full bg-surface-3" aria-hidden>
            <motion.span
              className="block h-full rounded-full bg-[linear-gradient(90deg,#ff5500,#ff8433)]"
              initial={{ width: 0 }}
              animate={{ width: `${(100 * i.cents) / max}%` }}
              transition={{ duration: 0.8, delay: 0.06 * n, ease: [0.16, 1, 0.3, 1] }}
            />
          </span>
          <span className="tabular font-medium">{formatCents(i.cents)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Periods side by side, as columns: the shape of a comparison. */
function Columns({ items }: { items: { label: string; cents: number }[] }) {
  const max = Math.max(1, ...items.map((i) => i.cents));
  return (
    <ul className="flex items-end justify-around gap-4">
      {items.map((i, n) => (
        <li key={i.label} className="flex min-w-0 flex-1 flex-col items-center gap-1.5 text-center text-sm">
          <span className="tabular font-semibold">{formatCents(i.cents)}</span>
          <span className="flex h-28 w-full max-w-16 items-end" aria-hidden>
            <motion.span
              className="block w-full rounded-t-lg bg-[linear-gradient(180deg,#ff8433,#ff5500_60%,#7a2a04)]"
              initial={{ height: 0 }}
              animate={{ height: `${Math.max(2, (100 * i.cents) / max)}%` }}
              transition={{ duration: 0.8, delay: 0.1 * n, ease: [0.16, 1, 0.3, 1] }}
            />
          </span>
          <span className="w-full truncate text-muted">{i.label}</span>
        </li>
      ))}
    </ul>
  );
}

function Card({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <section className="lit relative h-full rounded-2xl border border-line-strong bg-surface-2 p-4">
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
          <Columns items={card.items} />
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
                    <span className="text-[13px] text-muted">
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

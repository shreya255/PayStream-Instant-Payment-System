import { AlertTriangle, CheckCircle2, CircleAlert } from "lucide-react";
import { formatCents } from "@/lib/money";
import type { Budget } from "@/lib/types";
import { cn } from "@/lib/utils";

const BUDGET_STATE = {
  ok: { label: "Within budget", icon: CheckCircle2, tone: "text-ok", bar: "bg-flow" },
  warning: { label: "Close to the limit", icon: CircleAlert, tone: "text-wait", bar: "bg-wait-mark" },
  over: { label: "Over budget", icon: AlertTriangle, tone: "text-risk", bar: "bg-risk" },
} as const;

export function BudgetMeter({ budget }: { budget: Budget }) {
  const state = BUDGET_STATE[budget.state];
  const Icon = state.icon;
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <p className="font-medium">{budget.label}</p>
        <p className="tabular text-sm">
          <span className="font-semibold">{formatCents(budget.spent_cents)}</span>
          <span className="text-muted"> of {formatCents(budget.budget_cents)}</span>
        </p>
      </div>
      <div
        className="mt-2 h-2 overflow-hidden rounded-full bg-surface-2"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.min(budget.used_percent, 100)}
        aria-label={`${budget.label}: ${budget.used_percent}% used`}
      >
        <div className={cn("h-full rounded-full", state.bar)} style={{ width: `${Math.min(budget.used_percent, 100)}%` }} />
      </div>
      <p className="mt-1.5 text-[13px]">
        <span className={state.tone}>
          <Icon className="mr-1 inline size-3.5 align-[-2px]" aria-hidden />
          {state.label}, {budget.used_percent}% used.
        </span>{" "}
        <span className="text-muted">
          {budget.remaining_cents >= 0 ? `${formatCents(budget.remaining_cents)} left.` : `${formatCents(-budget.remaining_cents)} over.`}
          {budget.projected_cents > budget.spent_cents && ` About ${formatCents(budget.projected_cents)} by month end at this pace.`}
        </span>
      </p>
    </div>
  );
}

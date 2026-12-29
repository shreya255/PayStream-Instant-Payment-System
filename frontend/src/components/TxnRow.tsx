import { ArrowDownLeft, ArrowUpRight, Sparkles } from "lucide-react";
import { Link } from "react-router";
import { formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import type { Txn } from "@/lib/types";
import { cn } from "@/lib/utils";
import { StatusBadge, UNSUCCESSFUL_STATUSES } from "./Status";

export function TxnIcon({ txn }: { txn: Txn }) {
  const Icon = txn.kind === "TOP_UP" ? Sparkles : txn.direction === "in" ? ArrowDownLeft : ArrowUpRight;
  return (
    <span
      className={cn(
        "grid size-10 shrink-0 place-items-center rounded-full",
        txn.direction === "in" ? "bg-ok-soft text-ok" : "bg-flow-soft text-flow",
      )}
      aria-hidden
    >
      <Icon className="size-[18px]" />
    </span>
  );
}

export function TxnAmount({ txn, className }: { txn: Txn; className?: string }) {
  const muted = UNSUCCESSFUL_STATUSES.has(txn.status) || txn.status === "REFUNDED";
  return (
    <span
      className={cn(
        "tabular font-semibold whitespace-nowrap",
        txn.direction === "in" && !muted && "text-ok",
        muted && "text-muted line-through decoration-1",
        className,
      )}
    >
      {formatCents(txn.direction === "in" ? txn.amount_cents : -txn.amount_cents, { sign: txn.direction === "in" })}
    </span>
  );
}

export function txnTitle(txn: Txn): string {
  if (txn.kind === "TOP_UP") return "Demo funds added";
  return txn.direction === "out" ? `To ${txn.counterparty.name}` : `From ${txn.counterparty.name}`;
}

/** A row in a list of transactions. The whole row links to the details. */
export function TxnRow({ txn }: { txn: Txn }) {
  return (
    <li>
      <Link
        to={`/transactions/${txn.id}`}
        className="flex items-center gap-3 rounded-xl px-3 py-2.5 transition-colors hover:bg-surface-2"
      >
        <TxnIcon txn={txn} />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{txnTitle(txn)}</span>
          <span className="flex gap-2 text-[13px] text-muted">
            <span className="shrink-0">{formatWhen(txn.created_at)}</span>
            {txn.description && <span className="truncate">{txn.description}</span>}
          </span>
        </span>
        <span className="flex flex-col items-end gap-1">
          <TxnAmount txn={txn} />
          {txn.status !== "COMPLETED" && <StatusBadge status={txn.status} />}
        </span>
      </Link>
    </li>
  );
}

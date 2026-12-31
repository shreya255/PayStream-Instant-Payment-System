import { AnimatePresence, motion } from "framer-motion";
import { ArrowDownLeft, ArrowUpRight, ChevronDown, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import type { Txn } from "@/lib/types";
import { cn } from "@/lib/utils";
import { SettlementTrack } from "./SettlementTrack";
import { StatusBadge, UNSUCCESSFUL_STATUSES } from "./Status";
import { Button } from "./ui/button";

export function TxnIcon({ txn }: { txn: Txn }) {
  const Icon = txn.kind === "TOP_UP" ? Sparkles : txn.direction === "in" ? ArrowDownLeft : ArrowUpRight;
  return (
    <span
      className={cn(
        "grid size-10 shrink-0 place-items-center rounded-[13px]",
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
  if (txn.kind === "PAYOUT") return txn.direction === "in" ? `Settled from ${txn.counterparty.name}` : `Settled to ${txn.counterparty.name}`;
  return txn.direction === "out" ? `To ${txn.counterparty.name}` : `From ${txn.counterparty.name}`;
}

/** A row in a list of payments. It opens in place to show where the money is. */
export function TxnRow({ txn }: { txn: Txn }) {
  const [open, setOpen] = useState(false);
  return (
    <motion.li layout="position" initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} className={cn("rounded-2xl border transition-colors", open ? "border-line-strong bg-surface-2" : "border-transparent")}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="group flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-left transition-colors hover:bg-surface-2">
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
        <ChevronDown className={cn("size-4 shrink-0 text-muted transition-transform duration-300", open && "rotate-180 text-flow")} aria-hidden />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }} className="overflow-hidden">
            <div className="grid gap-4 px-4 pt-3 pb-4">
              <SettlementTrack txn={txn} animate />
              <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
                <span className="tabular text-muted">{txn.reference}</span>
                <Button asChild size="sm" variant="secondary">
                  <Link to={`/transactions/${txn.id}`}>View details</Link>
                </Button>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.li>
  );
}

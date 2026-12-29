import { formatDateTime } from "@/lib/format";
import type { TimelineEntry, TxnStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const WORDS: Record<TxnStatus, string> = {
  INITIATED: "Payment requested",
  VALIDATING: "Checked payer, payee and balance",
  PENDING: "Money reserved",
  PROCESSING: "Sent to the bank",
  UNKNOWN: "Waiting for the bank to confirm",
  ON_HOLD: "Held for a security check",
  COMPLETED: "Completed",
  FAILED: "Failed",
  REVERSED: "Money returned to the sender",
  CANCELLED: "Cancelled",
  REFUND_PENDING: "Refund started",
  REFUNDED: "Refunded",
};

const DOT: Partial<Record<TxnStatus, string>> = {
  COMPLETED: "bg-ok",
  UNKNOWN: "bg-wait",
  FAILED: "bg-risk",
  REVERSED: "bg-back",
  CANCELLED: "bg-back",
  REFUNDED: "bg-back",
};

/** Every status a payment went through, oldest first, with the reason recorded. */
export function Timeline({ entries, className }: { entries: TimelineEntry[]; className?: string }) {
  return (
    <ol className={cn("grid gap-0", className)} aria-label="Status history">
      {entries.map((e, i) => (
        <li key={`${e.status}-${e.at}-${i}`} className="relative grid grid-cols-[1.25rem_1fr] gap-x-3 pb-4 last:pb-0">
          {i < entries.length - 1 && <span className="absolute top-3 left-[9px] h-full w-px bg-line-strong" aria-hidden />}
          <span className={cn("relative z-10 mt-1.5 size-[11px] justify-self-center rounded-full ring-4 ring-surface", DOT[e.status] ?? "bg-flow")} aria-hidden />
          <div className="min-w-0">
            <p className="text-[15px] font-medium">{WORDS[e.status] ?? e.status}</p>
            <p className="text-[13px] text-muted">
              {formatDateTime(e.at)}, by {e.actor}
              {e.reason && <span className="block text-muted">{e.reason}</span>}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

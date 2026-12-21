import { CheckCircle2, CircleDashed, Clock3, Undo2, XCircle } from "lucide-react";
import type { Txn, TxnStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS: Record<TxnStatus, { label: string; icon: typeof Clock3; tone: string }> = {
  COMPLETED: { label: "Completed", icon: CheckCircle2, tone: "bg-ok-soft text-ok" },
  PENDING: { label: "Processing", icon: CircleDashed, tone: "bg-wait-soft text-wait" },
  UNKNOWN: { label: "Awaiting bank", icon: Clock3, tone: "bg-wait-soft text-wait" },
  FAILED: { label: "Failed", icon: XCircle, tone: "bg-risk-soft text-risk" },
  REVERSED: { label: "Refunded", icon: Undo2, tone: "bg-back-soft text-back" },
};

export const statusLabel = (s: TxnStatus) => STATUS[s].label;

export function StatusBadge({ status, className }: { status: TxnStatus; className?: string }) {
  const { label, icon: Icon, tone } = STATUS[status];
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[13px] font-medium", tone, className)}>
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  );
}

/** One sentence on what a status means for the person's money. */
export function statusExplainer(txn: Txn): string | null {
  const out = txn.direction === "out";
  switch (txn.status) {
    case "UNKNOWN":
      return out
        ? "The bank didn't answer in time. The money is held, not lost: PayStream keeps asking the bank and finishes or refunds the payment once it knows."
        : "The bank hasn't confirmed this payment yet. It arrives once the bank does.";
    case "PENDING":
      return "PayStream is sending this payment to the bank.";
    case "REVERSED":
      return out
        ? "The bank confirmed it never received this payment, so the money went back to your balance."
        : "This payment didn't go through, and the sender got their money back.";
    case "FAILED":
      return "This payment failed.";
    default:
      return null;
  }
}

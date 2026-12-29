import { Ban, CheckCircle2, CircleDashed, Clock3, RotateCcw, ShieldAlert, Undo2, XCircle } from "lucide-react";
import type { Txn, TxnStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const processing = { label: "Processing", icon: CircleDashed, tone: "bg-wait-soft text-wait" };

const STATUS: Record<TxnStatus, { label: string; icon: typeof Clock3; tone: string }> = {
  COMPLETED: { label: "Completed", icon: CheckCircle2, tone: "bg-ok-soft text-ok" },
  INITIATED: processing,
  VALIDATING: processing,
  PENDING: processing,
  PROCESSING: processing,
  UNKNOWN: { label: "Awaiting bank", icon: Clock3, tone: "bg-wait-soft text-wait" },
  ON_HOLD: { label: "Security check", icon: ShieldAlert, tone: "bg-wait-soft text-wait" },
  FAILED: { label: "Failed", icon: XCircle, tone: "bg-risk-soft text-risk" },
  REVERSED: { label: "Returned", icon: Undo2, tone: "bg-back-soft text-back" },
  CANCELLED: { label: "Cancelled", icon: Ban, tone: "bg-back-soft text-back" },
  REFUND_PENDING: { label: "Refunding", icon: RotateCcw, tone: "bg-wait-soft text-wait" },
  REFUNDED: { label: "Refunded", icon: RotateCcw, tone: "bg-back-soft text-back" },
};

/** Statuses where the payer's money is held, waiting on an outcome. */
export const HELD_STATUSES: ReadonlySet<TxnStatus> = new Set(["INITIATED", "VALIDATING", "PENDING", "PROCESSING", "UNKNOWN", "ON_HOLD", "REFUND_PENDING"]);
/** Statuses that ended without the money arriving. */
export const UNSUCCESSFUL_STATUSES: ReadonlySet<TxnStatus> = new Set(["FAILED", "REVERSED", "CANCELLED"]);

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
        ? "The bank didn't confirm this payment yet. The money is held, not lost: PayStream keeps asking the bank and finishes or returns the payment once it knows."
        : "The bank hasn't confirmed this payment yet. It arrives once the bank does.";
    case "ON_HOLD":
      if (!out) return "This payment is on its way.";
      if (txn.risk_action === "verify")
        return "This payment looks unusual for your account, so PayStream is holding it until you confirm it was you. The money is reserved, not sent.";
      if (txn.risk_action === "review")
        return "This payment is waiting for a check by PayStream's fraud team. The money is reserved, not sent. If it wasn't you, cancel it.";
      return "This payment is on a short security hold. It goes through when the hold ends unless you cancel it. The money is reserved, not sent.";
    case "INITIATED":
    case "VALIDATING":
    case "PENDING":
    case "PROCESSING":
      return out ? "PayStream is sending this payment to the bank." : "This payment is on its way.";
    case "REVERSED":
      return out
        ? "The bank confirmed it never received this payment, so the money went back to your balance."
        : "This payment didn't go through, and the sender got their money back.";
    case "CANCELLED":
      return out
        ? "This payment never reached the bank, so it was cancelled and the money went back to your balance."
        : "The sender's payment was cancelled before it reached the bank.";
    case "FAILED":
      return "This payment failed. The money is being returned to the sender.";
    case "REFUND_PENDING":
      return "A refund is on its way back to the sender.";
    case "REFUNDED":
      return out
        ? `${txn.recipient.name} refunded this payment. The money is back in your balance.`
        : "You refunded this payment. The money went back to the sender.";
    default:
      return null;
  }
}

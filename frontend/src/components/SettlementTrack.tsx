import { motion, useReducedMotion } from "framer-motion";
import { Check, Clock3, Landmark, ShieldAlert, Store, Undo2, Wallet } from "lucide-react";
import type { Txn } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Where a payment's money is: taken from the sender, through the bank, delivered.
 * The signature element of PayStream: a timeout parks the money in the middle,
 * visibly held, instead of silently refunding it.
 */

type Tone = "done" | "active" | "wait" | "back" | "idle";

interface Stop {
  label: string;
  note: string;
  tone: Tone;
  icon: typeof Check;
}

function stops(txn: Txn): Stop[] {
  const attempts = `${txn.attempts} ${txn.attempts === 1 ? "attempt" : "attempts"}`;
  if (txn.kind === "TOP_UP") {
    return [
      { label: "Demo reserve", note: "Simulated funds", tone: "done", icon: Landmark },
      { label: "Your wallet", note: txn.status === "COMPLETED" ? "Added" : "Adding", tone: txn.status === "COMPLETED" ? "done" : "active", icon: Wallet },
    ];
  }
  if (txn.kind === "PAYOUT") {
    return [
      { label: "Business wallet", note: txn.sender.name, tone: "done", icon: Store },
      { label: "Owner's wallet", note: "Settled", tone: "done", icon: Wallet },
    ];
  }
  const reserved: Stop = { label: "Reserved", note: "Taken from sender", tone: "done", icon: Wallet };
  switch (txn.status) {
    case "COMPLETED":
      return [reserved, { label: "Bank", note: `Confirmed, ${attempts}`, tone: "done", icon: Landmark }, { label: "Delivered", note: `To ${txn.recipient.name}`, tone: "done", icon: Check }];
    case "ON_HOLD":
      return [reserved, { label: "Security check", note: "Held before the bank", tone: "wait", icon: ShieldAlert }, { label: "Delivered", note: "Waiting", tone: "idle", icon: Check }];
    case "UNKNOWN":
      return [reserved, { label: "Bank", note: `Not confirmed yet, ${attempts}`, tone: "wait", icon: Clock3 }, { label: "Held", note: "Until the bank confirms", tone: "idle", icon: Check }];
    case "REVERSED":
    case "FAILED":
      return [reserved, { label: "Bank", note: "Never received it", tone: "back", icon: Landmark }, { label: "Returned", note: "Back to the sender", tone: txn.status === "REVERSED" ? "back" : "idle", icon: Undo2 }];
    case "CANCELLED":
      return [reserved, { label: "Bank", note: "Never sent", tone: "back", icon: Landmark }, { label: "Returned", note: "Back to the sender", tone: "back", icon: Undo2 }];
    case "REFUND_PENDING":
    case "REFUNDED": {
      const done = txn.status === "REFUNDED";
      return [reserved, { label: "Delivered", note: `To ${txn.recipient.name}`, tone: "done", icon: Check }, { label: done ? "Refunded" : "Refunding", note: done ? "Back to the sender" : "On its way back", tone: done ? "back" : "active", icon: Undo2 }];
    }
    default:
      return [reserved, { label: "Bank", note: "Sending now", tone: "active", icon: Landmark }, { label: "Delivered", note: "Waiting", tone: "idle", icon: Check }];
  }
}

const dot: Record<Tone, string> = {
  done: "bg-flow text-flow-ink border-flow",
  active: "bg-surface text-flow border-flow",
  wait: "bg-wait-soft text-wait border-wait-mark",
  back: "bg-back-soft text-back border-back",
  idle: "bg-surface text-muted border-line-strong border-dashed",
};

const line: Record<Tone, string> = {
  done: "bg-flow",
  active: "bg-flow/40",
  wait: "bg-wait-mark",
  back: "bg-back",
  idle: "bg-line-strong",
};

export function SettlementTrack({ txn, animate = false, className }: { txn: Txn; animate?: boolean; className?: string }) {
  const reduce = useReducedMotion();
  const items = stops(txn);
  const run = animate && !reduce;
  return (
    <ol className={cn("grid", className)} style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }} aria-label="Where this payment is">
      {items.map((stop, i) => {
        const Icon = stop.icon;
        return (
          <li key={stop.label} className="relative flex flex-col items-center text-center">
            {i > 0 && (
              <span className="absolute top-[17px] right-1/2 h-0.5 w-full overflow-hidden rounded-full bg-line" aria-hidden>
                <motion.span
                  className={cn("block h-full origin-left", line[stop.tone === "idle" ? "idle" : stop.tone])}
                  initial={run ? { scaleX: 0 } : false}
                  animate={{ scaleX: 1 }}
                  transition={{ duration: 0.45, delay: run ? 0.25 + i * 0.5 : 0, ease: "easeOut" }}
                />
              </span>
            )}
            <motion.span
              className={cn("relative z-10 grid size-9 place-items-center rounded-full border-2 ring-4 ring-surface", dot[stop.tone])}
              initial={run ? { scale: 0.6, opacity: 0 } : false}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ duration: 0.3, delay: run ? i * 0.5 : 0 }}
            >
              <Icon className={cn("size-4", stop.tone === "active" && "animate-pulse")} aria-hidden />
            </motion.span>
            <span className="mt-2 text-sm font-medium">{stop.label}</span>
            <span className="px-1 text-[13px] leading-snug text-muted">{stop.note}</span>
          </li>
        );
      })}
    </ol>
  );
}

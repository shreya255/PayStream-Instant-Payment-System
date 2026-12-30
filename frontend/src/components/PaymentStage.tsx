import { motion, useReducedMotion } from "framer-motion";
import { Check, Clock3, Store, Undo2 } from "lucide-react";
import { initials } from "@/lib/format";
import type { Recipient, TxnStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { HELD_STATUSES, UNSUCCESSFUL_STATUSES } from "./Status";

const STEPS = ["Recipient", "Amount", "Review", "PIN", "Processing", "Result"];

export function StepRail({ at }: { at: number }) {
  return (
    <ol className="mb-7 grid grid-cols-6 gap-1.5" aria-label={`Step ${at + 1} of 6: ${STEPS[at]}`}>
      {STEPS.map((name, i) => (
        <li key={name} aria-current={i === at ? "step" : undefined}>
          <span className="block h-1 overflow-hidden rounded-full bg-surface-3">
            <motion.span className="block h-full origin-left rounded-full bg-[linear-gradient(90deg,#ff5500,#ffb347)]" initial={false} animate={{ scaleX: i <= at ? 1 : 0 }} transition={{ type: "spring", stiffness: 200, damping: 28 }} />
          </span>
          <span className={cn("mt-1.5 block truncate text-[13px] transition-colors max-sm:sr-only", i === at ? "font-medium text-ink" : "text-muted")}>{name}</span>
        </li>
      ))}
    </ol>
  );
}

function Person({ name, label, merchant, lit }: { name: string; label: string; merchant?: boolean; lit?: boolean }) {
  return (
    <div className="relative z-10 flex w-28 flex-col items-center gap-2 text-center">
      <span className={cn("grid size-[72px] place-items-center rounded-[22px] border text-xl font-semibold", lit ? "border-flow bg-[linear-gradient(160deg,#ff8433,#d94400)] text-flow-ink" : "border-line-strong bg-surface-3 text-ink")} aria-hidden>
        {merchant ? <Store className="size-7" /> : initials(name)}
      </span>
      <span className="w-full truncate text-sm">{label}</span>
    </div>
  );
}

/** Shown only while the server is working on the payment. It promises nothing about the result. */
export function Processing({ from, to, amount }: { from: string; to: Recipient; amount: string }) {
  const reduce = useReducedMotion();
  return (
    <div className="grid justify-items-center gap-8 py-6" role="status">
      <div className="relative flex w-full max-w-md items-start justify-between">
        <Person name={from} label="You" lit />
        <div className="absolute inset-x-24 top-9 h-px bg-line-strong" aria-hidden>
          {!reduce &&
            [0, 1, 2].map((i) => (
              <motion.span
                key={i}
                className="absolute -top-[3px] left-0 h-[7px] w-16 rounded-full bg-[linear-gradient(90deg,transparent,#ff5500_60%,#ffd9a0)]"
                initial={{ left: "-10%", opacity: 0 }}
                animate={{ left: "85%", opacity: [0, 1, 1, 0] }}
                transition={{ duration: 1.35, delay: i * 0.45, repeat: Infinity, ease: "easeInOut" }}
              />
            ))}
        </div>
        <Person name={to.display_name} label={to.display_name} merchant={to.kind === "MERCHANT"} />
      </div>
      <div className="text-center">
        <p className="display text-2xl font-semibold">Sending {amount}</p>
        <p className="mt-1 text-muted">Checking the payment, then asking the bank. Keep this page open.</p>
      </div>
    </div>
  );
}

const R = 46;
const ROUND = 2 * Math.PI * R;

/** The outcome the server reported, drawn three ways: arrived, still waiting, or came back. */
export function ResultMark({ status }: { status: TxnStatus }) {
  const reduce = useReducedMotion();
  const kind = UNSUCCESSFUL_STATUSES.has(status) ? "back" : HELD_STATUSES.has(status) && status !== "REFUND_PENDING" ? "wait" : "done";
  const look = {
    done: { color: "#4fd597", icon: Check, spin: 0 },
    wait: { color: "#ffb347", icon: Clock3, spin: 360 },
    back: { color: "#b9b4ae", icon: Undo2, spin: 0 },
  }[kind];
  const Icon = look.icon;
  const share = kind === "done" ? 1 : kind === "wait" ? 0.3 : 0.78;
  return (
    <div key={kind} className="relative mx-auto grid size-32 place-items-center" aria-hidden>
      {kind === "done" && !reduce && (
        <motion.span className="absolute inset-3 rounded-full border-2 border-ok" initial={{ scale: 0.8, opacity: 0 }} animate={{ scale: 1.7, opacity: [0, 0.6, 0] }} transition={{ duration: 1, delay: 0.55, ease: "easeOut" }} />
      )}
      <motion.svg
        viewBox="0 0 100 100"
        className="absolute inset-0"
        initial={{ rotate: -90 }}
        animate={{ rotate: kind === "back" ? -230 : -90 + look.spin }}
        transition={kind === "wait" ? { duration: 2.4, repeat: Infinity, ease: "linear" } : { duration: 1, ease: [0.16, 1, 0.3, 1] }}
      >
        <circle cx="50" cy="50" r={R} fill="none" stroke="var(--surface-3)" strokeWidth="4" />
        <motion.circle
          cx="50"
          cy="50"
          r={R}
          fill="none"
          stroke={look.color}
          strokeWidth="4"
          strokeLinecap="round"
          strokeDasharray={ROUND}
          initial={{ strokeDashoffset: ROUND }}
          animate={{ strokeDashoffset: ROUND * (1 - share) }}
          transition={{ duration: 0.75, ease: [0.16, 1, 0.3, 1] }}
        />
      </motion.svg>
      <motion.span
        initial={kind === "back" ? { x: 26, opacity: 0 } : { scale: 0.3, opacity: 0 }}
        animate={{ x: 0, scale: 1, opacity: 1 }}
        transition={{ type: "spring", stiffness: 260, damping: 15, delay: kind === "done" ? 0.45 : 0.2 }}
      >
        <Icon className="size-12" strokeWidth={2.4} style={{ color: look.color }} />
      </motion.span>
    </div>
  );
}

import { useMutation } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ApiError, api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { formatCents } from "@/lib/money";
import { useInvalidateMoney } from "@/lib/queries";
import type { Txn } from "@/lib/types";
import { PinDialog } from "./PinDialog";
import { Button } from "./ui/button";
import { ConfirmDialog } from "./ui/dialog";

/** "in 9 minutes", "in 3 hours"; "now" once it has passed. */
function timeLeft(iso: string, now: number): string {
  const minutes = Math.round((new Date(iso).getTime() - now) / 60_000);
  if (minutes <= 0) return "now";
  if (minutes < 90) return `in ${minutes} minute${minutes === 1 ? "" : "s"}`;
  const hours = Math.round(minutes / 60);
  return `in ${hours} hour${hours === 1 ? "" : "s"}`;
}

/**
 * What the payer can do with a payment the security check is holding: confirm it was
 * them (only when the check asks for that) or cancel it and get the money back.
 */
export function HeldPayment({ txn, onChange }: { txn: Txn; onChange?: (txn: Txn) => void }) {
  const [pinOpen, setPinOpen] = useState(false);
  const [pinError, setPinError] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const invalidate = useInvalidateMoney();
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const done = (next: Txn, message: string) => {
    toast.success(message);
    onChange?.(next);
    void invalidate();
  };
  const confirm = useMutation({
    mutationFn: (pin: string) => api<Txn>(`/api/v1/transactions/${txn.id}/confirm`, { method: "POST", body: { pin } }),
    onMutate: () => setPinError(null),
    onSuccess: (next) => {
      setPinOpen(false);
      done(next, next.status === "COMPLETED" ? `Confirmed. ${formatCents(txn.amount_cents)} sent.` : "Confirmed. Sending it now.");
    },
    onError: (err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 429)) setPinError(err.message);
      else {
        setPinOpen(false);
        toast.error(err.message);
        void invalidate();
      }
    },
  });
  const cancel = useMutation({
    mutationFn: () => api<Txn>(`/api/v1/transactions/${txn.id}/cancel`, { method: "POST" }),
    onSuccess: (next) => {
      setCancelOpen(false);
      done(next, `Cancelled. ${formatCents(txn.amount_cents)} is back in your wallet.`);
    },
    onError: (err) => {
      setCancelOpen(false);
      toast.error(err.message);
      void invalidate();
    },
  });

  if (txn.status !== "ON_HOLD" || txn.direction !== "out") return null;
  const deadline = txn.hold_until ? timeLeft(txn.hold_until, now) : null;
  const by = txn.hold_until ? ` by ${formatDateTime(txn.hold_until)}` : "";
  const what =
    txn.risk_action === "verify"
      ? `Confirm it was you${deadline && deadline !== "now" ? ` ${deadline}` : ""}, or it will be cancelled and the money returned.`
      : txn.risk_action === "review"
        ? `PayStream's fraud team will look at it. If there's no decision${by}, it is cancelled and the money returned.`
        : `It goes through ${deadline && deadline !== "now" ? deadline : "shortly"} unless you cancel it.`;

  return (
    <div className="rounded-xl border border-wait-mark/40 bg-wait-soft px-4 py-4" role="region" aria-label="Security check">
      <p className="flex items-center gap-2 font-semibold text-wait">
        <ShieldAlert className="size-4" aria-hidden />
        Held by the security check
      </p>
      <p className="mt-1 text-[15px]">{what}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {txn.risk_action === "verify" && (
          <Button size="sm" onClick={() => setPinOpen(true)}>
            It was me
          </Button>
        )}
        <Button size="sm" variant="secondary" onClick={() => setCancelOpen(true)}>
          Cancel payment
        </Button>
      </div>
      <PinDialog
        open={pinOpen}
        onOpenChange={setPinOpen}
        pending={confirm.isPending}
        error={pinError}
        description={`To confirm you sent ${formatCents(txn.amount_cents)} to ${txn.recipient.name}.`}
        confirmLabel="Confirm payment"
        onSubmit={(pin) => confirm.mutate(pin)}
      />
      <ConfirmDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        title="Cancel this payment?"
        description={`${formatCents(txn.amount_cents)} to ${txn.recipient.name} won't be sent, and the money goes back to your wallet. If you didn't make this payment, change your password too.`}
        confirmLabel="Cancel payment"
        danger
        loading={cancel.isPending}
        onConfirm={() => cancel.mutate()}
      />
    </div>
  );
}

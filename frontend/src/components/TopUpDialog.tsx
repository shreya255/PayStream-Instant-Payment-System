import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { formatCents, parseAmount } from "@/lib/money";
import { useInvalidateMoney } from "@/lib/queries";
import type { Txn } from "@/lib/types";
import { cn, newKey } from "@/lib/utils";
import { Button } from "./ui/button";
import { Dialog, DialogContent } from "./ui/dialog";
import { Field, Input } from "./ui/field";

const PRESETS = [5_000, 10_000, 25_000, 50_000, 100_000];
const MAX = 100_000;

export function TopUpDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [amount, setAmount] = useState<number | null>(10_000);
  const [custom, setCustom] = useState("");
  // One key per amount: a retry of the same top-up is recognised, a new amount is a new top-up.
  const [key, setKey] = useState(newKey);
  const invalidate = useInvalidateMoney();

  const choose = (cents: number | null) => {
    setAmount(cents);
    setKey(newKey());
  };

  const topUp = useMutation({
    mutationFn: (cents: number) =>
      api<Txn>("/api/v1/wallet/top-up", { method: "POST", body: { amount_cents: cents }, idempotencyKey: key }),
    onSuccess: async (txn) => {
      toast.success(`Added ${formatCents(txn.amount_cents)} of demo funds`);
      await invalidate();
      setKey(newKey());
      onOpenChange(false);
    },
  });

  const tooMuch = amount !== null && amount > MAX;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Add demo funds" description={`Simulated money for trying PayStream. Up to ${formatCents(MAX)} at a time.`}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (amount && !tooMuch) topUp.mutate(amount);
          }}
        >
          <fieldset className="grid grid-cols-3 gap-2 sm:grid-cols-5">
            <legend className="sr-only">Amount</legend>
            {PRESETS.map((cents) => (
              <button
                key={cents}
                type="button"
                aria-pressed={amount === cents && !custom}
                onClick={() => {
                  setCustom("");
                  choose(cents);
                }}
                className={cn(
                  "h-10 rounded-[10px] border text-sm font-medium transition-colors",
                  amount === cents && !custom ? "border-flow bg-flow-soft text-ink" : "border-line-strong hover:bg-surface-2",
                )}
              >
                {formatCents(cents).replace(".00", "")}
              </button>
            ))}
          </fieldset>
          <Field label="Or another amount" error={tooMuch ? `Add at most ${formatCents(MAX)} at a time.` : custom && amount === null ? "Enter an amount like 75 or 75.50." : undefined}>
            {(a) => (
              <div className="relative">
                <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">$</span>
                <Input
                  {...a}
                  inputMode="decimal"
                  className="pl-7"
                  placeholder="0.00"
                  value={custom}
                  onChange={(e) => {
                    setCustom(e.target.value);
                    choose(e.target.value ? parseAmount(e.target.value) : null);
                  }}
                />
              </div>
            )}
          </Field>
          {topUp.error && (
            <p role="alert" className="text-sm text-risk">
              {topUp.error.message}
            </p>
          )}
          <Button type="submit" size="lg" loading={topUp.isPending} disabled={!amount || tooMuch}>
            {amount && !tooMuch ? `Add ${formatCents(amount)}` : "Add funds"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

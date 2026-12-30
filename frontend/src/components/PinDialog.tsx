import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { Dialog, DialogContent } from "./ui/dialog";
import { Field } from "./ui/field";

/** The PIN entry: one real input, drawn as six cells. It clears itself after an error. */
export function PinForm({ pending, error, confirmLabel, onSubmit }: { pending: boolean; error: string | null; confirmLabel: string; onSubmit: (pin: string) => void }) {
  const [pin, setPin] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!error) return;
    setPin("");
    input.current?.focus();
  }, [error]);
  const valid = /^\d{4,6}$/.test(pin);
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid && !pending) onSubmit(pin);
      }}
    >
      <Field label="Transaction PIN" hint="4 to 6 digits" error={error ?? undefined}>
        {(a) => (
          <div className="group relative">
            <input
              {...a}
              ref={input}
              autoFocus
              type="password"
              inputMode="numeric"
              autoComplete="off"
              maxLength={6}
              className="absolute inset-0 z-10 size-full cursor-text opacity-0"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
            />
            <div className="grid grid-cols-6 gap-2" aria-hidden>
              {Array.from({ length: 6 }, (_, i) => (
                <span
                  key={i}
                  className={cn(
                    "grid h-14 place-items-center rounded-[13px] border bg-void transition-[border-color,box-shadow] duration-200",
                    error ? "border-risk/60" : i < pin.length ? "border-flow/70" : i >= 4 ? "border-dashed border-line-strong" : "border-line-strong",
                    i === Math.min(pin.length, 5) && "group-focus-within:border-amber group-focus-within:shadow-[0_0_0_3px_rgb(255_179_71/.18)]",
                  )}
                >
                  <span className={cn("size-3 rounded-full bg-flow transition-transform duration-200", i < pin.length ? "scale-100" : "scale-0")} />
                </span>
              ))}
            </div>
          </div>
        )}
      </Field>
      <Button type="submit" size="lg" loading={pending} disabled={!valid}>
        {confirmLabel}
      </Button>
    </form>
  );
}

/** Asks for the transaction PIN before money moves. */
export function PinDialog({
  open,
  onOpenChange,
  pending,
  error,
  description,
  confirmLabel,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  pending: boolean;
  error: string | null;
  description: string;
  confirmLabel: string;
  onSubmit: (pin: string) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !pending && onOpenChange(o)}>
      <DialogContent title="Enter your PIN" description={description}>
        <PinForm pending={pending} error={error} confirmLabel={confirmLabel} onSubmit={onSubmit} />
      </DialogContent>
    </Dialog>
  );
}

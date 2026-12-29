import { useEffect, useState } from "react";
import { Button } from "./ui/button";
import { Dialog, DialogContent } from "./ui/dialog";
import { Field, Input } from "./ui/field";

/** Asks for the transaction PIN before money moves. The PIN is cleared after an error. */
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
  const [pin, setPin] = useState("");
  useEffect(() => {
    if (!open) setPin("");
  }, [open]);
  useEffect(() => {
    if (error) setPin("");
  }, [error]);
  const valid = /^\d{4,6}$/.test(pin);
  return (
    <Dialog open={open} onOpenChange={(o) => !pending && onOpenChange(o)}>
      <DialogContent title="Enter your PIN" description={description}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && !pending) onSubmit(pin);
          }}
        >
          <Field label="Transaction PIN" error={error ?? undefined}>
            {(a) => (
              <Input
                {...a}
                autoFocus
                type="password"
                inputMode="numeric"
                autoComplete="off"
                maxLength={6}
                className="h-14 text-center text-2xl tracking-[0.5em]"
                value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
              />
            )}
          </Field>
          <Button type="submit" size="lg" loading={pending} disabled={!valid}>
            {confirmLabel}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, BookmarkPlus, Download, KeyRound, ScanLine, Search, Store } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { SettlementTrack } from "@/components/SettlementTrack";
import { PageHeader } from "@/components/States";
import { statusExplainer } from "@/components/Status";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { ApiError, api, download } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { initials } from "@/lib/format";
import { centsToInput, formatCents, parseAmount } from "@/lib/money";
import { HANDLE_RE, normaliseHandle, readPayParams } from "@/lib/paylink";
import { keys, useBeneficiaries, useInvalidateMoney, useRecentPayees, useTransaction, useWallet } from "@/lib/queries";
import type { Recipient, Txn } from "@/lib/types";
import { cn, newKey } from "@/lib/utils";

type Step = "recipient" | "amount" | "review" | "done";

function RecipientCard({ recipient, onChange }: { recipient: Recipient; onChange?: () => void }) {
  const merchant = recipient.kind === "MERCHANT";
  return (
    <div className="flex items-center gap-3 rounded-xl bg-surface-2 p-3">
      <span className="grid size-11 shrink-0 place-items-center rounded-full bg-ink font-semibold text-paper" aria-hidden>
        {merchant ? <Store className="size-5" /> : initials(recipient.display_name)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{recipient.display_name}</span>
        <span className="flex items-center gap-2 text-[13px] text-muted">
          @{recipient.handle}
          {merchant && <span className="rounded bg-flow-soft px-1.5 text-[12px] text-flow">Business</span>}
        </span>
      </span>
      {onChange && (
        <Button variant="quiet" size="sm" onClick={onChange}>
          Change
        </Button>
      )}
    </div>
  );
}

function lookupError(err: unknown, handle: string): string {
  if (err instanceof ApiError && err.status === 404) return `No PayStream wallet has the handle @${handle}.`;
  return err instanceof Error ? err.message : "Couldn't look up that handle.";
}

function RecipientStep({ initial, onPick }: { initial: string; onPick: (r: Recipient) => void }) {
  const [text, setText] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const beneficiaries = useBeneficiaries();
  const recent = useRecentPayees();

  const pick = async (raw: string) => {
    const handle = normaliseHandle(raw);
    if (!HANDLE_RE.test(handle)) {
      setError("Enter a handle like @alice: 3 to 32 letters, numbers, dots, dashes or underscores.");
      return;
    }
    setError(null);
    setBusy(handle);
    try {
      const recipient = await api<Recipient>(`/api/v1/recipients/${encodeURIComponent(handle)}`);
      if (recipient.is_self) setError("That's your own handle. Choose someone else to pay.");
      else onPick(recipient);
    } catch (err) {
      setError(lookupError(err, handle));
    } finally {
      setBusy(null);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void pick(text);
  };

  const saved = beneficiaries.data ?? [];
  const savedHandles = new Set(saved.map((b) => b.handle));
  const recentOnly = (recent.data ?? []).filter((p) => !savedHandles.has(p.handle));

  return (
    <div className="grid gap-6">
      <form onSubmit={onSubmit} className="flex items-start gap-2" noValidate>
        <Field label="Who are you paying?" className="flex-1" error={error ?? undefined}>
          {(a) => (
            <div className="relative">
              <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">@</span>
              <Input
                {...a}
                autoFocus
                className="h-12 pl-7 text-base"
                placeholder="handle"
                autoCapitalize="none"
                autoComplete="off"
                spellCheck={false}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
          )}
        </Field>
        <Button type="submit" size="lg" className="mt-[26px]" loading={busy === normaliseHandle(text)}>
          <Search /> Find
        </Button>
      </form>

      {(saved.length > 0 || recentOnly.length > 0) && (
        <div className="grid gap-5">
          {saved.length > 0 && (
            <PayeeList title="Beneficiaries" busy={busy} onPick={pick} items={saved.map((b) => ({ handle: b.handle, name: b.nickname, sub: `@${b.handle}` }))} />
          )}
          {recentOnly.length > 0 && (
            <PayeeList title="Recently paid" busy={busy} onPick={pick} items={recentOnly.map((p) => ({ handle: p.handle, name: p.display_name, sub: `@${p.handle}` }))} />
          )}
        </div>
      )}
      {beneficiaries.isPending && <Skeleton className="h-24 rounded-xl" />}
    </div>
  );
}

function PayeeList({ title, items, onPick, busy }: { title: string; items: { handle: string; name: string; sub: string }[]; onPick: (h: string) => void; busy: string | null }) {
  return (
    <section>
      <h2 className="mb-2 text-sm font-medium text-muted">{title}</h2>
      <ul className="grid gap-2 sm:grid-cols-2">
        {items.map((item) => (
          <li key={item.handle}>
            <button
              type="button"
              onClick={() => onPick(item.handle)}
              disabled={busy !== null}
              className="flex w-full items-center gap-3 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong hover:bg-surface-2 disabled:opacity-60"
            >
              <span className="grid size-9 shrink-0 place-items-center rounded-full bg-flow-soft text-sm font-semibold text-flow" aria-hidden>
                {initials(item.name)}
              </span>
              <span className="min-w-0">
                <span className="block truncate font-medium">{item.name}</span>
                <span className="block truncate text-[13px] text-muted">{item.sub}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PinDialog({
  open,
  onOpenChange,
  pending,
  error,
  amount,
  name,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  pending: boolean;
  error: string | null;
  amount: number;
  name: string;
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
      <DialogContent title="Enter your PIN" description={`To send ${formatCents(amount)} to ${name}.`}>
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
            Send {formatCents(amount)}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DoneStep({ initial, onAgain }: { initial: Txn; onAgain: () => void }) {
  const live = useTransaction(initial.id);
  const txn = live.data ?? initial;
  const beneficiaries = useBeneficiaries();
  const queryClient = useQueryClient();
  const handle = txn.recipient.handle;
  const alreadySaved = beneficiaries.data?.some((b) => b.handle === handle);

  const save = useMutation({
    mutationFn: () => api("/api/v1/beneficiaries", { method: "POST", body: { handle } }),
    onSuccess: () => {
      toast.success(`Saved ${txn.recipient.name} as a beneficiary`);
      void queryClient.invalidateQueries({ queryKey: keys.beneficiaries });
    },
    onError: (err) => toast.error(err.message),
  });

  const heading = {
    COMPLETED: "Payment sent",
    PENDING: "Sending payment",
    UNKNOWN: "Waiting for the bank",
    REVERSED: "Payment didn't go through",
    FAILED: "Payment failed",
  }[txn.status];
  const explainer = statusExplainer(txn);

  return (
    <div className="grid gap-6">
      <div className="text-center">
        <p className="text-muted">{heading}</p>
        <p className="mt-1 text-5xl font-semibold tracking-[-0.03em]">{formatCents(txn.amount_cents)}</p>
        <p className="mt-2 text-muted">
          to {txn.recipient.name}
          <span className="block text-sm">@{handle}</span>
        </p>
      </div>
      <SettlementTrack txn={txn} animate />
      {explainer && (
        <p className={cn("rounded-xl px-4 py-3 text-[15px]", txn.status === "UNKNOWN" ? "bg-wait-soft" : "bg-back-soft")} role="status">
          {explainer}
        </p>
      )}
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 border-t border-line pt-4 text-[15px]">
        <dt className="text-muted">Reference</dt>
        <dd className="tabular">{txn.reference}</dd>
        {txn.description && (
          <>
            <dt className="text-muted">Description</dt>
            <dd>{txn.description}</dd>
          </>
        )}
      </dl>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => download(`/api/v1/transactions/${txn.id}/receipt.pdf`, `paystream-${txn.reference}.pdf`).catch((e: Error) => toast.error(e.message))}>
          <Download /> Receipt
        </Button>
        <Button asChild variant="secondary">
          <Link to={`/transactions/${txn.id}`}>View details</Link>
        </Button>
        {beneficiaries.isSuccess && !alreadySaved && (
          <Button variant="secondary" loading={save.isPending} disabled={save.isSuccess} onClick={() => save.mutate()}>
            <BookmarkPlus /> {save.isSuccess ? "Saved" : "Save beneficiary"}
          </Button>
        )}
        <Button className="sm:ml-auto" onClick={onAgain}>
          Send another
        </Button>
      </div>
    </div>
  );
}

export default function SendMoney() {
  const me = useMe();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const prefill = useRef(readPayParams(params));
  const wallet = useWallet();
  const invalidate = useInvalidateMoney();

  const [step, setStep] = useState<Step>("recipient");
  const [recipient, setRecipient] = useState<Recipient | null>(null);
  const [amountText, setAmountText] = useState(prefill.current?.amountCents ? centsToInput(prefill.current.amountCents) : "");
  const [note, setNote] = useState(prefill.current?.note ?? "");
  const [amountError, setAmountError] = useState<string | null>(null);
  const [pinOpen, setPinOpen] = useState(false);
  const [pinError, setPinError] = useState<string | null>(null);
  const [result, setResult] = useState<Txn | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  // The key belongs to one set of payment details. Retrying them reuses it, so the server
  // recognises the retry; changing anything makes a new payment with a new key.
  const attempt = useRef<{ signature: string; key: string } | null>(null);

  const cents = parseAmount(amountText);
  const balance = wallet.data?.balance_cents ?? 0;

  // Opened from a QR code or payment link: look the handle up straight away.
  useEffect(() => {
    const req = prefill.current;
    if (!req) return;
    let cancelled = false;
    api<Recipient>(`/api/v1/recipients/${encodeURIComponent(req.to)}`)
      .then((r) => {
        if (cancelled) return;
        if (r.is_self) {
          toast.error("That payment code is your own.");
          return;
        }
        setRecipient(r);
        setStep(req.amountCents ? "review" : "amount");
      })
      .catch((err) => !cancelled && toast.error(lookupError(err, req.to)));
    setParams({}, { replace: true }); // don't reapply the prefill on refresh
    return () => {
      cancelled = true;
    };
  }, [setParams]);

  const pay = useMutation({
    mutationFn: ({ pin, key }: { pin: string; key: string }) =>
      api<Txn>("/api/v1/payments", {
        method: "POST",
        idempotencyKey: key,
        body: { to_handle: recipient!.handle, amount_cents: cents, description: note.trim() || null, pin },
      }),
    onSuccess: (txn) => {
      setResult(txn);
      setPinOpen(false);
      setStep("done");
      attempt.current = null;
      void invalidate();
    },
    onError: (err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 429)) {
        setPinError(err.message); // wrong PIN, or locked: nothing was charged
        return;
      }
      setPinOpen(false);
      setReviewError(
        err instanceof ApiError && err.status === 0
          ? "The connection dropped before PayStream answered. Try again: if the first attempt went through, you won't be charged twice."
          : err.message,
      );
    },
  });

  const toReview = (e: FormEvent) => {
    e.preventDefault();
    if (cents === null) return setAmountError("Enter an amount like 25 or 25.50.");
    if (wallet.data && cents > balance) return setAmountError(`That's more than your available balance of ${formatCents(balance)}.`);
    setAmountError(null);
    setReviewError(null);
    setStep("review");
  };

  const confirm = (pin: string) => {
    const signature = `${recipient!.handle}|${cents}|${note.trim()}`;
    if (attempt.current?.signature !== signature) attempt.current = { signature, key: newKey() };
    setPinError(null);
    pay.mutate({ pin, key: attempt.current.key });
  };

  const reset = () => {
    setStep("recipient");
    setRecipient(null);
    setAmountText("");
    setNote("");
    setResult(null);
    setReviewError(null);
  };

  const back = step === "amount" ? () => setStep("recipient") : step === "review" ? () => setStep("amount") : undefined;

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Send money" description={step === "done" ? undefined : "Pay anyone on PayStream by their handle."} />
      <Panel className="p-5 sm:p-7">
        {back && (
          <Button variant="quiet" size="sm" className="-ml-2 mb-4" onClick={back}>
            <ArrowLeft /> Back
          </Button>
        )}

        {step === "recipient" && (
          <RecipientStep
            initial={recipient?.handle ?? ""}
            onPick={(r) => {
              setRecipient(r);
              setStep("amount");
            }}
          />
        )}

        {step === "amount" && recipient && (
          <form onSubmit={toReview} className="grid gap-5" noValidate>
            <RecipientCard recipient={recipient} onChange={() => setStep("recipient")} />
            <Field
              label="Amount"
              hint={wallet.data ? `Available balance: ${formatCents(balance)}` : undefined}
              error={amountError ?? undefined}
            >
              {(a) => (
                <div className="relative">
                  <span className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-2xl text-muted">$</span>
                  <Input
                    {...a}
                    autoFocus
                    inputMode="decimal"
                    placeholder="0.00"
                    className="tabular h-16 pl-9 text-3xl font-semibold"
                    value={amountText}
                    onChange={(e) => setAmountText(e.target.value)}
                  />
                </div>
              )}
            </Field>
            <Field label="Description (optional)" hint={`${note.length}/140. ${recipient.display_name} sees this.`}>
              {(a) => <Textarea {...a} maxLength={140} rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What's it for?" />}
            </Field>
            <Button type="submit" size="lg">
              Review payment
            </Button>
          </form>
        )}

        {step === "review" && recipient && cents !== null && (
          <div className="grid gap-5">
            <div className="text-center">
              <p className="text-muted">You're sending</p>
              <p className="mt-1 text-5xl font-semibold tracking-[-0.03em]">{formatCents(cents)}</p>
            </div>
            <RecipientCard recipient={recipient} />
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-[15px]">
              <dt className="text-muted">Description</dt>
              <dd>{note.trim() || "None"}</dd>
              <dt className="text-muted">From</dt>
              <dd>Your wallet (@{me.handle})</dd>
              {wallet.data && balance >= cents && (
                <>
                  <dt className="text-muted">Balance after</dt>
                  <dd className="tabular">{formatCents(balance - cents)}</dd>
                </>
              )}
            </dl>
            {wallet.data && cents > balance && (
              <p role="alert" className="rounded-xl bg-risk-soft px-4 py-3 text-sm text-risk">
                Your balance of {formatCents(balance)} is too low for this payment.{" "}
                <button type="button" className="underline" onClick={() => setStep("amount")}>
                  Change the amount
                </button>
              </p>
            )}
            {reviewError && (
              <p role="alert" className="rounded-xl bg-risk-soft px-4 py-3 text-sm text-risk">
                {reviewError}
              </p>
            )}
            {me.has_pin ? (
              <Button size="lg" onClick={() => setPinOpen(true)} disabled={wallet.data ? cents > balance : false}>
                <KeyRound /> Confirm with PIN
              </Button>
            ) : (
              <div className="rounded-xl bg-wait-soft px-4 py-3 text-[15px]">
                <p className="font-medium">Set a transaction PIN first</p>
                <p className="mt-0.5 text-muted">Every payment is confirmed with your PIN.</p>
                <Button asChild size="sm" className="mt-3">
                  <Link to="/settings#pin">Set PIN</Link>
                </Button>
              </div>
            )}
            <PinDialog
              open={pinOpen}
              onOpenChange={setPinOpen}
              pending={pay.isPending}
              error={pinError}
              amount={cents}
              name={recipient.display_name}
              onSubmit={confirm}
            />
          </div>
        )}

        {step === "done" && result && <DoneStep initial={result} onAgain={reset} />}
      </Panel>
      {step === "recipient" && (
        <p className="mt-4 text-center text-sm text-muted">
          Have a QR code?{" "}
          <button type="button" className="font-medium text-flow hover:underline" onClick={() => navigate("/scan")}>
            <ScanLine className="mr-1 inline size-4 align-[-3px]" aria-hidden />
            Scan to pay
          </button>
        </p>
      )}
    </div>
  );
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowLeft, BookmarkPlus, Download, KeyRound, ScanLine, Search, Store } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { HeldPayment } from "@/components/HeldPayment";
import { AnimatedNumber } from "@/components/fx/AnimatedNumber";
import { Processing, ResultMark, StepRail } from "@/components/PaymentStage";
import { PinForm } from "@/components/PinDialog";
import { SettlementTrack } from "@/components/SettlementTrack";
import { PageHeader } from "@/components/States";
import { HELD_STATUSES, statusExplainer } from "@/components/Status";
import { Button } from "@/components/ui/button";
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

type Step = "recipient" | "amount" | "review" | "pin" | "done";
const STEP_AT: Record<Step, number> = { recipient: 0, amount: 1, review: 2, pin: 3, done: 5 };

function RecipientCard({ recipient, onChange }: { recipient: Recipient; onChange?: () => void }) {
  const merchant = recipient.kind === "MERCHANT";
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line-strong bg-surface-2 p-3">
      <span className="grid size-12 shrink-0 place-items-center rounded-[14px] border border-flow/40 bg-flow-soft font-semibold text-amber" aria-hidden>
        {merchant ? <Store className="size-5" /> : initials(recipient.display_name)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{recipient.display_name}</span>
        <span className="flex items-center gap-2 text-[13px] text-muted">
          @{recipient.handle}
          {merchant && <span className="rounded bg-flow-soft px-1.5 text-[13px] text-flow">Business</span>}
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
              className="flex w-full items-center gap-3 lit relative rounded-2xl border border-line-strong bg-surface-2 p-3 text-left transition-[border-color,transform] hover:border-flow/60 active:scale-[.985] disabled:opacity-60"
            >
              <span className="grid size-9 shrink-0 place-items-center rounded-[12px] bg-flow-soft text-sm font-semibold text-flow" aria-hidden>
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

function DoneStep({ initial, onAgain }: { initial: Txn; onAgain: () => void }) {
  const wallet = useWallet();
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

  const heading: Record<Txn["status"], string> = {
    INITIATED: "Sending payment",
    VALIDATING: "Sending payment",
    PENDING: "Sending payment",
    PROCESSING: "Sending payment",
    COMPLETED: "Payment sent",
    UNKNOWN: "Waiting for the bank",
    ON_HOLD: "Held for a security check",
    REVERSED: "Payment didn't go through",
    CANCELLED: "Payment cancelled",
    FAILED: "Payment failed",
    REFUND_PENDING: "Payment sent",
    REFUNDED: "Payment refunded",
  };
  const explainer = statusExplainer(txn);

  return (
    <div className="grid gap-6">
      <div className="text-center">
        <ResultMark status={txn.status} />
        <h2 className="mt-5 text-xl font-semibold" role="status">
          {heading[txn.status]}
        </h2>
        <p className="display mt-1 text-[clamp(2.8rem,9vw,4rem)] leading-none font-semibold">
          <AnimatedNumber value={txn.amount_cents} from={0} />
        </p>
        <p className="mt-3 text-muted">
          to {txn.recipient.name} <span className="whitespace-nowrap">(@{handle})</span>
        </p>
      </div>
      <SettlementTrack txn={txn} animate />
      {explainer && (
        <p className={cn("rounded-xl px-4 py-3 text-[15px]", HELD_STATUSES.has(txn.status) ? "bg-wait-soft" : "bg-back-soft")} role="status">
          {explainer}
        </p>
      )}
      {txn.status === "ON_HOLD" && <HeldPayment txn={txn} />}
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 border-t border-line pt-4 text-[15px]">
        <dt className="text-muted">Reference</dt>
        <dd className="tabular">{txn.reference}</dd>
        {wallet.data && (
          <>
            <dt className="text-muted">Your balance now</dt>
            <dd className="font-semibold">
              <AnimatedNumber value={wallet.data.balance_cents} />
            </dd>
          </>
        )}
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
      setStep("done");
      attempt.current = null;
      void invalidate();
    },
    onError: (err) => {
      if (err instanceof ApiError && (err.status === 403 || err.status === 429)) {
        setPinError(err.message); // wrong PIN, or locked: nothing was charged
        return;
      }
      setStep("review");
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

  const back = pay.isPending ? undefined : step === "pin" ? () => setStep("review") : step === "amount" ? () => setStep("recipient") : step === "review" ? () => setStep("amount") : undefined;

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="Send money" description={step === "done" ? undefined : "Pay anyone on PayStream by their handle."} />
      <StepRail at={pay.isPending ? 4 : STEP_AT[step]} />
      <Panel className="overflow-hidden p-5 sm:p-8">
        {back && (
          <Button variant="quiet" size="sm" className="-ml-2 mb-4" onClick={back}>
            <ArrowLeft /> Back
          </Button>
        )}

        <AnimatePresence mode="wait" initial={false}>
        <motion.div key={pay.isPending ? "process" : step} initial={{ opacity: 0, x: 36 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -28, transition: { duration: 0.14 } }} transition={{ type: "spring", stiffness: 260, damping: 28 }}>
        {pay.isPending && recipient && cents !== null && <Processing from={me.full_name} to={recipient} amount={formatCents(cents)} />}

        {!pay.isPending && step === "recipient" && (
          <RecipientStep
            initial={recipient?.handle ?? ""}
            onPick={(r) => {
              setRecipient(r);
              setStep("amount");
            }}
          />
        )}

        {!pay.isPending && step === "amount" && recipient && (
          <form onSubmit={toReview} className="grid gap-5" noValidate>
            <RecipientCard recipient={recipient} onChange={() => setStep("recipient")} />
            <Field
              label="Amount"
              hint={wallet.data ? `Available balance: ${formatCents(balance)}` : undefined}
              error={amountError ?? undefined}
            >
              {(a) => (
                <div className="relative">
                  <span className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-4xl text-muted">$</span>
                  <Input
                    {...a}
                    autoFocus
                    inputMode="decimal"
                    placeholder="0.00"
                    className="display tabular h-24 rounded-2xl pl-12 text-5xl font-semibold"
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

        {!pay.isPending && step === "review" && recipient && cents !== null && (
          <div className="grid gap-5">
            <div className="text-center">
              <p className="text-muted">You're sending</p>
              <p className="display mt-1 text-[clamp(2.8rem,9vw,4rem)] leading-none font-semibold">{formatCents(cents)}</p>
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
              <Button size="lg" onClick={() => {
                setPinError(null);
                setStep("pin");
              }} disabled={wallet.data ? cents > balance : false}>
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
          </div>
        )}

        {!pay.isPending && step === "pin" && recipient && cents !== null && (
          <div className="mx-auto grid max-w-md gap-6">
            <div>
              <h2 className="text-xl font-semibold">Enter your PIN</h2>
              <p className="mt-1 text-muted">
                To send {formatCents(cents)} to {recipient.display_name}.
              </p>
            </div>
            <PinForm pending={false} error={pinError} confirmLabel={`Send ${formatCents(cents)}`} onSubmit={confirm} />
          </div>
        )}

        {!pay.isPending && step === "done" && result && <DoneStep initial={result} onAgain={reset} />}
        </motion.div>
        </AnimatePresence>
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

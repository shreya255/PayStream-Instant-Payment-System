import { useMutation } from "@tanstack/react-query";
import { ArrowLeft, Copy, Download, Repeat, RotateCcw, SearchX, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { PinDialog } from "@/components/PinDialog";
import { SettlementTrack } from "@/components/SettlementTrack";
import { CategoryPicker } from "@/components/CategoryPicker";
import { HeldPayment } from "@/components/HeldPayment";
import { EmptyState, ErrorState } from "@/components/States";
import { HELD_STATUSES, StatusBadge, statusExplainer } from "@/components/Status";
import { Timeline } from "@/components/Timeline";
import { TxnAmount, txnTitle } from "@/components/TxnRow";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { ApiError, api, download } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { sendSearch } from "@/lib/paylink";
import { formatCents } from "@/lib/money";
import { useInvalidateMoney, useTimeline, useTransaction } from "@/lib/queries";
import type { Party, Txn } from "@/lib/types";
import { cn } from "@/lib/utils";

function Who({ party }: { party: Party }) {
  return (
    <>
      {party.name}
      {party.handle && <span className="block text-sm font-normal text-muted">@{party.handle}</span>}
    </>
  );
}

export default function TransactionDetail() {
  const id = Number(useParams().id);
  const validId = Number.isInteger(id) && id > 0 ? id : -1;
  const query = useTransaction(validId);
  const timeline = useTimeline(validId, query.data?.status);
  const [downloading, setDownloading] = useState(false);
  const [refundOpen, setRefundOpen] = useState(false);
  const [refundError, setRefundError] = useState<string | null>(null);
  const invalidate = useInvalidateMoney();
  const refund = useMutation({
    mutationFn: (pin: string) => api<Txn>(`/api/v1/transactions/${validId}/refund`, { method: "POST", body: { pin } }),
    onMutate: () => setRefundError(null),
    onSuccess: (txn) => {
      setRefundOpen(false);
      toast.success(`Refunded ${formatCents(txn.amount_cents)} to ${txn.sender.name}`);
      void invalidate();
    },
    onError: (err) => {
      // A wrong PIN stays in the dialog; anything else (already refunded, balance too
      // low) closes it and says why.
      if (err instanceof ApiError && (err.status === 403 || err.status === 429)) setRefundError(err.message);
      else {
        setRefundOpen(false);
        toast.error(err.message);
      }
    },
  });

  const back = (
    <Button asChild variant="quiet" size="sm" className="-ml-2 mb-4">
      <Link to="/transactions">
        <ArrowLeft /> Transactions
      </Link>
    </Button>
  );

  if (query.isPending) {
    return (
      <div className="mx-auto max-w-2xl" role="status" aria-label="Loading transaction">
        {back}
        <Skeleton className="h-96 rounded-card" />
      </div>
    );
  }
  if (query.isError) {
    const missing = query.error instanceof ApiError && (query.error.status === 404 || query.error.status === 422);
    return (
      <div className="mx-auto max-w-2xl">
        {back}
        <Panel>
          {missing ? (
            <EmptyState icon={SearchX} title="Transaction not found">
              It doesn't exist, or it isn't one of yours.
            </EmptyState>
          ) : (
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          )}
        </Panel>
      </div>
    );
  }

  const txn = query.data;
  const explainer = statusExplainer(txn);
  const receipt = async () => {
    setDownloading(true);
    try {
      await download(`/api/v1/transactions/${txn.id}/receipt.pdf`, `paystream-${txn.reference}.pdf`);
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setDownloading(false);
    }
  };
  const copyReference = () =>
    navigator.clipboard.writeText(txn.reference).then(
      () => toast.success("Reference copied"),
      () => toast.error("Couldn't copy the reference."),
    );
  const canRepeat = txn.kind === "TRANSFER" && txn.direction === "out" && txn.recipient.handle;

  return (
    <div className="mx-auto max-w-2xl">
      {back}
      <Panel className="p-6 sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-muted">{txnTitle(txn)}</p>
            <TxnAmount txn={txn} className="mt-1 block display text-[clamp(2.8rem,9vw,4rem)] leading-none" />
            <p className="mt-2 text-sm text-muted">{formatDateTime(txn.created_at)}</p>
          </div>
          <StatusBadge status={txn.status} className="text-sm" />
        </div>

        <SettlementTrack txn={txn} animate className="mt-8" />

        {txn.status === "ON_HOLD" && txn.direction === "out" ? (
          <div className="mt-6 grid gap-3">
            <p className="text-[15px]" role="status">{explainer}</p>
            <HeldPayment txn={txn} />
          </div>
        ) : explainer && (
          <p className={cn("mt-6 rounded-xl px-4 py-3 text-[15px]", HELD_STATUSES.has(txn.status) ? "bg-wait-soft" : "bg-back-soft")} role="status">
            {explainer}
            {txn.failure_reason && <span className="mt-1 block text-sm text-muted">Reason: {txn.failure_reason}</span>}
          </p>
        )}

        {txn.fraud_flagged && (
          <p className="mt-4 flex gap-2 rounded-xl bg-risk-soft px-4 py-3 text-[15px] text-risk">
            <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            Flagged for review: {txn.fraud_reasons?.replaceAll("_", " ").replaceAll(",", ", ")}
          </p>
        )}

        <dl className="mt-6 grid grid-cols-1 gap-x-8 gap-y-3 border-t border-line pt-6 text-[15px] sm:grid-cols-[10rem_1fr]">
          <dt className="text-muted">Reference</dt>
          <dd className="tabular">{txn.reference}</dd>
          <dt className="text-muted">From</dt>
          <dd>
            <Who party={txn.sender} />
          </dd>
          <dt className="text-muted">To</dt>
          <dd>
            <Who party={txn.recipient} />
          </dd>
          <dt className="text-muted">Type</dt>
          <dd>{txn.kind === "TOP_UP" ? "Demo funds (simulated)" : txn.kind === "PAYOUT" ? "Business settlement" : txn.direction === "out" ? "Payment sent" : "Payment received"}</dd>
          <dt className="text-muted">Description</dt>
          <dd>{txn.description ?? "None"}</dd>
          <dt className="text-muted">Category</dt>
          <dd>
            <CategoryPicker txn={txn} />
          </dd>
          {txn.kind === "TRANSFER" && (
            <>
              <dt className="text-muted">Bank attempts</dt>
              <dd>{txn.attempts}</dd>
            </>
          )}
        </dl>

        <div className="mt-8 flex flex-wrap gap-2">
          <Button onClick={receipt} loading={downloading}>
            <Download /> Download receipt
          </Button>
          <Button variant="secondary" onClick={copyReference}>
            <Copy /> Copy reference
          </Button>
          {txn.can_refund && (
            <Button variant="secondary" onClick={() => setRefundOpen(true)}>
              <RotateCcw /> Refund
            </Button>
          )}
          {canRepeat && (
            <Button asChild variant="secondary">
              <Link to={`/send${sendSearch({ to: txn.recipient.handle!, amountCents: txn.amount_cents, note: txn.description ?? undefined })}`}>
                <Repeat /> Pay again
              </Link>
            </Button>
          )}
        </div>

        <section className="mt-8 border-t border-line pt-6" aria-labelledby="history-heading">
          <h2 id="history-heading" className="mb-4 font-semibold">
            Status history
          </h2>
          {timeline.isPending ? (
            <Skeleton className="h-32" />
          ) : timeline.isError ? (
            <p className="text-sm text-muted">Couldn't load the history. {timeline.error.message}</p>
          ) : (
            <Timeline entries={timeline.data} />
          )}
        </section>
      </Panel>
      <PinDialog
        open={refundOpen}
        onOpenChange={setRefundOpen}
        pending={refund.isPending}
        error={refundError}
        description={`To give ${formatCents(txn.amount_cents)} back to ${txn.sender.name}. This can't be undone.`}
        confirmLabel={`Refund ${formatCents(txn.amount_cents)}`}
        onSubmit={(pin) => refund.mutate(pin)}
      />
    </div>
  );
}

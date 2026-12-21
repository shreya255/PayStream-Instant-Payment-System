import { ArrowLeft, Copy, Download, Repeat, SearchX, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { SettlementTrack } from "@/components/SettlementTrack";
import { EmptyState, ErrorState } from "@/components/States";
import { StatusBadge, statusExplainer } from "@/components/Status";
import { TxnAmount, txnTitle } from "@/components/TxnRow";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { ApiError, download } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { sendSearch } from "@/lib/paylink";
import { useTransaction } from "@/lib/queries";
import type { Party } from "@/lib/types";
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
  const query = useTransaction(Number.isInteger(id) && id > 0 ? id : -1);
  const [downloading, setDownloading] = useState(false);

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
            <TxnAmount txn={txn} className="mt-1 block text-[44px] leading-none tracking-[-0.03em]" />
            <p className="mt-2 text-sm text-muted">{formatDateTime(txn.created_at)}</p>
          </div>
          <StatusBadge status={txn.status} className="text-sm" />
        </div>

        <SettlementTrack txn={txn} className="mt-8" />

        {explainer && (
          <p className={cn("mt-6 rounded-xl px-4 py-3 text-[15px]", txn.status === "UNKNOWN" || txn.status === "PENDING" ? "bg-wait-soft" : "bg-back-soft")} role="status">
            {explainer}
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
          <dd>{txn.kind === "TOP_UP" ? "Demo funds (simulated)" : txn.direction === "out" ? "Payment sent" : "Payment received"}</dd>
          <dt className="text-muted">Description</dt>
          <dd>{txn.description ?? "None"}</dd>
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
          {canRepeat && (
            <Button asChild variant="secondary">
              <Link to={`/send${sendSearch({ to: txn.recipient.handle!, amountCents: txn.amount_cents, note: txn.description ?? undefined })}`}>
                <Repeat /> Pay again
              </Link>
            </Button>
          )}
        </div>
      </Panel>
    </div>
  );
}

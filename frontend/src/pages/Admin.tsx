import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Landmark, ShieldAlert, ShieldCheck } from "lucide-react";
import { Link } from "react-router";
import { toast } from "sonner";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { StatusBadge, statusLabel } from "@/components/Status";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatDateTime } from "@/lib/format";
import { formatCents } from "@/lib/money";
import { keys } from "@/lib/queries";
import type { Party, Txn } from "@/lib/types";

const who = (p: Party) => (p.handle ? `@${p.handle}` : p.name);

function Row({ txn, action }: { txn: Txn; action?: React.ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 last:border-0">
      <div className="min-w-0 flex-1">
        <Link to={`/transactions/${txn.id}`} className="font-medium hover:underline">
          {who(txn.sender)} to {who(txn.recipient)}
        </Link>
        <p className="text-[13px] text-muted">
          <span className="tabular">{txn.reference}</span>, {formatDateTime(txn.created_at)}
          {txn.fraud_reasons && <span className="text-risk">, {txn.fraud_reasons.replaceAll("_", " ").replaceAll(",", ", ")}</span>}
        </p>
      </div>
      <StatusBadge status={txn.status} />
      <span className="tabular w-28 text-right font-semibold">{formatCents(txn.amount_cents)}</span>
      {action}
    </li>
  );
}

export default function Admin() {
  const me = useMe();
  const queryClient = useQueryClient();
  const review = useQuery({
    queryKey: keys.review,
    queryFn: () => api<{ flagged: Txn[]; held: Txn[] }>("/api/v1/admin/review"),
    enabled: me.role === "admin",
  });
  const reconcile = useMutation({
    mutationFn: (id: number) => api<Txn>(`/api/v1/admin/transactions/${id}/reconcile`, { method: "POST" }),
    onSuccess: (txn) => {
      if (txn.status === "UNKNOWN") toast.warning(`${txn.reference}: the bank still isn't answering. It stays held.`);
      else toast.success(`${txn.reference}: ${statusLabel(txn.status).toLowerCase()}`);
      void queryClient.invalidateQueries({ queryKey: keys.review });
      void queryClient.invalidateQueries({ queryKey: ["transaction", txn.id] });
    },
    onError: (err) => toast.error(err.message),
  });

  if (me.role !== "admin") {
    return (
      <Panel>
        <EmptyState icon={ShieldCheck} title="Administrators only">
          This page is for PayStream administrators.
        </EmptyState>
      </Panel>
    );
  }

  return (
    <div>
      <PageHeader title="Admin review" description="Payments waiting on the bank, and payments the fraud rules flagged." />
      {review.isPending ? (
        <div className="grid gap-6" role="status" aria-label="Loading review queue">
          <Skeleton className="h-40 rounded-card" />
          <Skeleton className="h-64 rounded-card" />
        </div>
      ) : review.isError ? (
        <Panel>
          <ErrorState error={review.error} onRetry={() => review.refetch()} />
        </Panel>
      ) : (
        <div className="grid gap-8">
          <section>
            <h2 className="mb-1 font-semibold">Waiting on the bank</h2>
            <p className="mb-3 text-sm text-muted">
              The money is held. Checking asks the bank what happened: settled payments are delivered, payments the bank never got are refunded, and the rest stay held. PayStream also checks these on its own every 30 seconds.
            </p>
            <Panel>
              {review.data.held.length ? (
                <ul>
                  {review.data.held.map((txn) => (
                    <Row
                      key={txn.id}
                      txn={txn}
                      action={
                        <Button size="sm" variant="secondary" loading={reconcile.isPending && reconcile.variables === txn.id} disabled={reconcile.isPending} onClick={() => reconcile.mutate(txn.id)}>
                          <Landmark /> Check with bank
                        </Button>
                      }
                    />
                  ))}
                </ul>
              ) : (
                <EmptyState icon={CheckCircle2} title="Nothing waiting">
                  Every payment has a final answer from the bank.
                </EmptyState>
              )}
            </Panel>
          </section>
          <section>
            <h2 className="mb-1 font-semibold">Flagged by fraud rules</h2>
            <p className="mb-3 text-sm text-muted">Large amounts and bursts of payments from one wallet. Flags don't block a payment.</p>
            <Panel>
              {review.data.flagged.length ? (
                <ul>
                  {review.data.flagged.map((txn) => (
                    <Row key={txn.id} txn={txn} />
                  ))}
                </ul>
              ) : (
                <EmptyState icon={ShieldAlert} title="No flagged payments" />
              )}
            </Panel>
          </section>
        </div>
      )}
    </div>
  );
}

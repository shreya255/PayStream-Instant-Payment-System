import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSearch, Gavel, Landmark, RefreshCw, Scale, ShieldAlert, ShieldCheck } from "lucide-react";
import { Tabs } from "radix-ui";
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { StatusBadge, statusLabel } from "@/components/Status";
import { Timeline } from "@/components/Timeline";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatDateTime, formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import { keys } from "@/lib/queries";
import type { AdminTxnDetail, AuditPage, DeadLetter, LedgerReport, Party, Reconciliation, SystemStatus, Txn } from "@/lib/types";
import { cn } from "@/lib/utils";

const who = (p: Party) => (p.handle ? `@${p.handle}` : p.name);
const words = (s: string) => s.replaceAll("_", " ").toLowerCase();

function Loading({ label }: { label: string }) {
  return (
    <div className="grid grid-cols-1 gap-4" role="status" aria-label={label}>
      <Skeleton className="h-24 rounded-card" />
      <Skeleton className="h-64 rounded-card" />
    </div>
  );
}

const TONE = { wait: "text-wait", risk: "text-risk", ok: "text-ok" } as const;

function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: keyof typeof TONE }) {
  return (
    <div className="min-w-0 rounded-xl bg-surface-2 px-4 py-3">
      <p className="text-[13px] text-muted">{label}</p>
      <p className={cn("tabular mt-0.5 text-xl font-semibold [overflow-wrap:anywhere] sm:text-2xl", tone && TONE[tone])}>{value}</p>
    </div>
  );
}

function TxnLine({ txn, children }: { txn: Txn; children?: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 last:border-0">
      <div className="min-w-0 flex-1">
        <Link to={`/transactions/${txn.id}`} className="font-medium hover:underline">
          {who(txn.sender)} to {who(txn.recipient)}
        </Link>
        <p className="text-[13px] text-muted">
          <span className="tabular">{txn.reference}</span>, {formatDateTime(txn.created_at)}
          {txn.reconcile_attempts ? `, ${txn.reconcile_attempts} bank check${txn.reconcile_attempts === 1 ? "" : "s"}` : ""}
          {txn.next_check_at && !txn.needs_review && `, next ${formatWhen(txn.next_check_at)}`}
          {txn.fraud_reasons && <span className="text-risk">, {words(txn.fraud_reasons).replaceAll(",", ", ")}</span>}
        </p>
      </div>
      {txn.needs_review && <span className="rounded-full bg-risk-soft px-2 py-0.5 text-[13px] font-medium text-risk">Needs review</span>}
      <StatusBadge status={txn.status} />
      <span className="tabular w-24 text-right font-semibold">{formatCents(txn.amount_cents)}</span>
      {children && <div className="flex gap-2">{children}</div>}
    </li>
  );
}

// --- one payment, as support sees it ----------------------------------------------

function DetailDialog({ id, onClose }: { id: number | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: [...keys.admin, "txn", id],
    queryFn: () => api<AdminTxnDetail>(`/api/v1/admin/transactions/${id}`),
    enabled: id !== null,
  });
  const d = detail.data;
  return (
    <Dialog open={id !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={d ? `Payment ${d.transaction.reference}` : "Payment"} className="max-h-[85dvh] max-w-3xl overflow-y-auto">
        {detail.isPending ? (
          <Skeleton className="h-64" />
        ) : detail.isError ? (
          <ErrorState error={detail.error} onRetry={() => detail.refetch()} />
        ) : (
          d && (
            <div className="grid grid-cols-1 gap-6 text-[15px]">
              <div className="flex flex-wrap items-center gap-3">
                <StatusBadge status={d.transaction.status} />
                <span className="tabular font-semibold">{formatCents(d.transaction.amount_cents)}</span>
                <span className="text-muted">
                  {who(d.transaction.sender)} to {who(d.transaction.recipient)}
                </span>
              </div>
              {d.bank && (
                <section>
                  <h3 className="mb-1 font-semibold">Simulated bank</h3>
                  <p className="text-muted">
                    Scenario {words(d.bank.scenario)}, {d.bank.booked ? "booked" : "not booked"}; first contact {formatDateTime(d.bank.first_contact_at)}
                    {d.bank.settles_at && `, settles ${formatDateTime(d.bank.settles_at)}`}.
                  </p>
                </section>
              )}
              <section>
                <h3 className="mb-3 font-semibold">Status history</h3>
                <Timeline entries={d.timeline} />
              </section>
              <section>
                <h3 className="mb-2 font-semibold">Ledger journals</h3>
                {d.journals.length === 0 ? (
                  <p className="text-muted">No money has moved for this payment.</p>
                ) : (
                  <div className="grid gap-3">
                    {d.journals.map((j) => (
                      <div key={j.reference} className="overflow-x-auto rounded-xl border border-line">
                        <p className="flex flex-wrap justify-between gap-2 border-b border-line bg-surface-2 px-3 py-2 text-sm">
                          <span className="tabular font-medium">{j.reference}</span>
                          <span className="text-muted">
                            {formatDateTime(j.created_at)}
                            {j.reverses && `, reverses ${j.reverses}`}
                          </span>
                        </p>
                        <table className="w-full text-sm">
                          <caption className="sr-only">Entries of journal {j.reference}</caption>
                          <thead className="text-left text-muted">
                            <tr>
                              <th className="px-3 py-1.5 font-normal">Account</th>
                              <th className="px-3 py-1.5 text-right font-normal">Debit</th>
                              <th className="px-3 py-1.5 text-right font-normal">Credit</th>
                            </tr>
                          </thead>
                          <tbody>
                            {j.entries.map((e, i) => (
                              <tr key={i} className="border-t border-line">
                                <td className="px-3 py-1.5">{e.account_name}</td>
                                <td className="tabular px-3 py-1.5 text-right">{e.side === "debit" ? formatCents(e.amount_cents) : ""}</td>
                                <td className="tabular px-3 py-1.5 text-right">{e.side === "credit" ? formatCents(e.amount_cents) : ""}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}
                  </div>
                )}
              </section>
              {d.checks.length > 0 && (
                <section>
                  <h3 className="mb-2 font-semibold">Checks with the bank</h3>
                  <ul className="grid gap-1 text-sm">
                    {d.checks.map((c, i) => (
                      <li key={i}>
                        {formatDateTime(c.created_at)}: bank said {words(c.bank_status)}, {words(c.outcome)} ({c.actor})
                        {c.note && <span className="text-muted">. {c.note}</span>}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          )
        )}
      </DialogContent>
    </Dialog>
  );
}

// --- deciding a payment the bank can't confirm -------------------------------------

function ResolveDialog({ txn, onClose }: { txn: Txn | null; onClose: () => void }) {
  const [outcome, setOutcome] = useState<"COMPLETED" | "FAILED">("COMPLETED");
  const [note, setNote] = useState("");
  const client = useQueryClient();
  const resolve = useMutation({
    mutationFn: () =>
      api<{ transaction: Txn; decided_by: "bank" | "admin" }>(`/api/v1/admin/transactions/${txn!.id}/resolve`, {
        method: "POST",
        body: { outcome, note: note.trim() },
      }),
    onSuccess: ({ transaction, decided_by }) => {
      const status = statusLabel(transaction.status).toLowerCase();
      if (decided_by === "bank") toast.info(`The bank answered first, so its answer was used: ${transaction.reference} is ${status}.`);
      else toast.success(`${transaction.reference} is now ${status}.`);
      void client.invalidateQueries({ queryKey: keys.admin });
      void client.invalidateQueries({ queryKey: ["transaction", transaction.id] });
      setNote("");
      onClose();
    },
    onError: (err) => toast.error(err.message),
  });
  const valid = note.trim().length >= 10;
  return (
    <Dialog open={txn !== null} onOpenChange={(o) => !o && !resolve.isPending && onClose()}>
      <DialogContent
        title={`Resolve ${txn?.reference ?? ""}`}
        description="Use this only with outside evidence, such as a bank statement. PayStream asks the bank once more first; if it answers, its answer wins."
      >
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) resolve.mutate();
          }}
        >
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">What happened at the bank?</legend>
            {[
              ["COMPLETED", "The bank paid it: deliver the money to the recipient"],
              ["FAILED", "The bank never paid it: return the money to the sender"],
            ].map(([value, label]) => (
              <label key={value} className="flex items-start gap-2 text-[15px]">
                <input type="radio" name="outcome" value={value} checked={outcome === value} onChange={() => setOutcome(value as typeof outcome)} className="mt-1 accent-[var(--flow)]" />
                {label}
              </label>
            ))}
          </fieldset>
          <Field label="Evidence" hint="At least 10 characters. Saved in the audit log and the payment's history.">
            {(a) => <Textarea {...a} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} placeholder="Bank statement line 14 shows the payment on 29 Dec" />}
          </Field>
          <Button type="submit" loading={resolve.isPending} disabled={!valid}>
            <Gavel /> Resolve payment
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// --- tabs ------------------------------------------------------------------------------

function ReconciliationTab() {
  const client = useQueryClient();
  const [detailId, setDetailId] = useState<number | null>(null);
  const [resolving, setResolving] = useState<Txn | null>(null);
  const query = useQuery({
    queryKey: [...keys.admin, "reconciliation"],
    queryFn: () => api<Reconciliation>("/api/v1/admin/reconciliation"),
    refetchInterval: 15_000,
  });
  const reconcile = useMutation({
    mutationFn: (id: number) => api<Txn>(`/api/v1/admin/transactions/${id}/reconcile`, { method: "POST" }),
    onSuccess: (txn) => {
      if (txn.status === "UNKNOWN") toast.warning(`${txn.reference}: the bank still isn't answering. The money stays held.`);
      else toast.success(`${txn.reference}: ${statusLabel(txn.status).toLowerCase()}`);
      void client.invalidateQueries({ queryKey: keys.admin });
      void client.invalidateQueries({ queryKey: ["transaction", txn.id] });
    },
    onError: (err) => toast.error(err.message),
  });

  if (query.isPending) return <Loading label="Loading reconciliation" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  const { counts, held, recent_checks } = query.data;
  return (
    <div className="grid grid-cols-1 gap-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Sending" value={(counts.pending ?? 0) + (counts.processing ?? 0)} />
        <Stat label="Awaiting bank" value={counts.unknown ?? 0} tone={counts.unknown ? "wait" : undefined} />
        <Stat label="Needs review" value={counts.needs_review ?? 0} tone={counts.needs_review ? "risk" : undefined} />
        <Stat label="Refunding" value={counts.refund_pending ?? 0} />
        <Stat label="Due a check now" value={counts.due_now ?? 0} />
        <Stat label="Checks shown" value={recent_checks.length} />
      </div>
      <section>
        <h2 className="mb-1 font-semibold">Held payments</h2>
        <p className="mb-3 text-sm text-muted">
          The money is reserved until the bank answers. PayStream asks again with growing gaps; after the last try a payment needs review. Check with bank asks now. Resolve records an outcome from outside evidence.
        </p>
        <Panel>
          {held.length ? (
            <ul>
              {held.map((txn) => (
                <TxnLine key={txn.id} txn={txn}>
                  <Button size="sm" variant="quiet" onClick={() => setDetailId(txn.id)}>
                    <FileSearch /> Details
                  </Button>
                  <Button size="sm" variant="secondary" loading={reconcile.isPending && reconcile.variables === txn.id} disabled={reconcile.isPending} onClick={() => reconcile.mutate(txn.id)}>
                    <Landmark /> Check with bank
                  </Button>
                  {txn.status === "UNKNOWN" && (
                    <Button size="sm" variant="secondary" onClick={() => setResolving(txn)}>
                      <Gavel /> Resolve
                    </Button>
                  )}
                </TxnLine>
              ))}
            </ul>
          ) : (
            <EmptyState icon={CheckCircle2} title="Nothing held">
              Every payment has a final answer from the bank.
            </EmptyState>
          )}
        </Panel>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">Recent checks with the bank</h2>
        <Panel className="overflow-x-auto">
          {recent_checks.length ? (
            <table className="w-full text-sm">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="px-4 py-2 font-normal">When</th>
                  <th className="px-4 py-2 font-normal">Payment</th>
                  <th className="px-4 py-2 font-normal">Bank said</th>
                  <th className="px-4 py-2 font-normal">Result</th>
                  <th className="px-4 py-2 font-normal">By</th>
                </tr>
              </thead>
              <tbody>
                {recent_checks.map((c, i) => (
                  <tr key={i} className="border-b border-line last:border-0">
                    <td className="px-4 py-2 whitespace-nowrap">{formatWhen(c.created_at)}</td>
                    <td className="px-4 py-2">
                      <button type="button" className="tabular text-flow hover:underline" onClick={() => setDetailId(c.transaction_id)}>
                        {c.reference ?? c.transaction_id}
                      </button>
                    </td>
                    <td className="px-4 py-2">{words(c.bank_status)}</td>
                    <td className="px-4 py-2">{words(c.outcome)}</td>
                    <td className="px-4 py-2 text-muted">{c.actor}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <EmptyState icon={Landmark} title="No checks yet" />
          )}
        </Panel>
      </section>
      <DetailDialog id={detailId} onClose={() => setDetailId(null)} />
      <ResolveDialog txn={resolving} onClose={() => setResolving(null)} />
    </div>
  );
}

function FraudTab() {
  const query = useQuery({ queryKey: keys.review, queryFn: () => api<{ flagged: Txn[]; held: Txn[] }>("/api/v1/admin/review") });
  if (query.isPending) return <Loading label="Loading flagged payments" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  return (
    <section>
      <p className="mb-3 text-sm text-muted">Large amounts and bursts of payments from one wallet. Flags don't block a payment.</p>
      <Panel>
        {query.data.flagged.length ? (
          <ul>
            {query.data.flagged.map((txn) => (
              <TxnLine key={txn.id} txn={txn} />
            ))}
          </ul>
        ) : (
          <EmptyState icon={ShieldAlert} title="No flagged payments" />
        )}
      </Panel>
    </section>
  );
}

function LedgerTab() {
  const query = useQuery({ queryKey: [...keys.admin, "ledger"], queryFn: () => api<LedgerReport>("/api/v1/admin/ledger/verify") });
  if (query.isPending) return <Loading label="Checking the ledger" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  const r = query.data;
  const problems = [...r.unbalanced_journals, ...r.account_mismatches, ...r.wallet_mismatches, ...r.hold_mismatches];
  return (
    <div className="grid grid-cols-1 gap-6">
      <Panel className={cn("flex flex-wrap items-center gap-4 p-5", r.balanced ? "" : "border-risk")}>
        <span className={cn("grid size-11 place-items-center rounded-full", r.balanced ? "bg-ok-soft text-ok" : "bg-risk-soft text-risk")} aria-hidden>
          <Scale className="size-5" />
        </span>
        <div className="min-w-0 flex-1 basis-56">
          <p className="font-semibold">{r.balanced ? "The ledger balances" : "The ledger does not balance"}</p>
          <p className="text-sm text-muted">
            Every balance was recomputed from {r.journals.toLocaleString()} journals and compared with the stored figures. Nothing was changed.
          </p>
        </div>
        <Button variant="secondary" onClick={() => query.refetch()} loading={query.isFetching}>
          <RefreshCw /> Check again
        </Button>
      </Panel>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Total debits" value={formatCents(r.total_debits_cents)} />
        <Stat label="Total credits" value={formatCents(r.total_credits_cents)} />
        <Stat label="Owed to wallets" value={formatCents(r.owed_to_wallets_cents)} />
        <Stat label="Cash plus in settlement" value={formatCents(r.cash_cents + r.settlement_cents)} tone={r.cash_cents + r.settlement_cents === r.owed_to_wallets_cents ? "ok" : "risk"} />
      </div>
      {problems.length > 0 && (
        <Panel className="p-5">
          <h2 className="mb-2 font-semibold text-risk">Problems found</h2>
          <ul className="list-disc pl-5 text-sm">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

function SystemTab() {
  const client = useQueryClient();
  const system = useQuery({ queryKey: [...keys.admin, "system"], queryFn: () => api<SystemStatus>("/api/v1/admin/system"), refetchInterval: 15_000 });
  const letters = useQuery({ queryKey: [...keys.admin, "dead-letters"], queryFn: () => api<DeadLetter[]>("/api/v1/admin/dead-letters") });
  const retry = useMutation({
    mutationFn: (id: number) => api<DeadLetter>(`/api/v1/admin/dead-letters/${id}/retry`, { method: "POST" }),
    onSuccess: (l) => {
      if (l.resolved_at) toast.success("The event was handled this time.");
      else toast.warning("It failed again. It stays in the list.");
      void client.invalidateQueries({ queryKey: keys.admin });
    },
    onError: (err) => toast.error(err.message),
  });
  if (system.isPending) return <Loading label="Loading system status" />;
  if (system.isError) return <Panel><ErrorState error={system.error} onRetry={() => system.refetch()} /></Panel>;
  const s = system.data;
  return (
    <div className="grid grid-cols-1 gap-6">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Database" value={s.database} />
        <Stat label="Cache and limits" value={s.store} tone={s.store === "down" ? "risk" : undefined} />
        <Stat label="Event bus" value={s.event_bus} />
        <Stat label="Jobs run in" value={s.jobs_in_process ? "API process" : "Workers"} />
        <Stat label="Events waiting" value={s.outbox.waiting ?? 0} tone={s.outbox.waiting ? "wait" : undefined} />
        <Stat label="Events retrying" value={s.outbox.retrying ?? 0} tone={s.outbox.retrying ? "wait" : undefined} />
        <Stat label="Events published" value={(s.outbox.published ?? 0).toLocaleString()} />
        <Stat label="Failed deliveries" value={s.dead_letters_open + (s.outbox.parked ?? 0)} tone={s.dead_letters_open + (s.outbox.parked ?? 0) ? "risk" : undefined} />
      </div>
      <section>
        <h2 className="mb-3 font-semibold">Background jobs</h2>
        <Panel className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-normal">Job</th>
                <th className="px-4 py-2 font-normal">Runs every</th>
                <th className="px-4 py-2 font-normal">Last run</th>
                <th className="px-4 py-2 text-right font-normal">Failures today</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(s.jobs).map(([name, job]) => (
                <tr key={name} className="border-b border-line last:border-0">
                  <td className="px-4 py-2">{words(name)}</td>
                  <td className="px-4 py-2">{job.every_seconds >= 60 ? `${Math.round(job.every_seconds / 60)} min` : `${job.every_seconds} s`}</td>
                  <td className="px-4 py-2">{job.last ? `${formatWhen(job.last.at)}, ${job.last.outcome}` : "Not yet"}</td>
                  <td className={cn("tabular px-4 py-2 text-right", job.failures_today > 0 && "text-risk")}>{job.failures_today}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </section>
      <section>
        <h2 className="mb-1 font-semibold">Failed event deliveries</h2>
        <p className="mb-3 text-sm text-muted">Events a consumer couldn't handle after its retries. Money is never moved by these; they cover notifications and follow-up work.</p>
        <Panel>
          {letters.isPending ? (
            <Skeleton className="m-4 h-20" />
          ) : letters.isError ? (
            <ErrorState error={letters.error} onRetry={() => letters.refetch()} />
          ) : letters.data.length ? (
            <ul>
              {letters.data.map((l) => (
                <li key={l.id} className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3 last:border-0">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">
                      {l.topic}, {l.consumer}
                    </p>
                    <p className="truncate text-[13px] text-muted" title={l.error}>
                      {formatWhen(l.created_at)}, {l.attempts} attempt{l.attempts === 1 ? "" : "s"}: {l.error}
                    </p>
                  </div>
                  <Button size="sm" variant="secondary" loading={retry.isPending && retry.variables === l.id} disabled={retry.isPending} onClick={() => retry.mutate(l.id)}>
                    <RefreshCw /> Retry
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={CheckCircle2} title="No failed deliveries" />
          )}
        </Panel>
      </section>
    </div>
  );
}

function AuditTab() {
  const [filter, setFilter] = useState("");
  const [pages, setPages] = useState<(number | null)[]>([null]);
  const action = filter.trim();
  return (
    <div className="grid grid-cols-1 gap-4">
      <Field label="Filter by action" hint="The start of an action name, such as auth., payment. or admin." className="max-w-sm">
        {(a) => (
          <Input
            {...a}
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setPages([null]);
            }}
            placeholder="auth."
          />
        )}
      </Field>
      <Panel className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2 font-normal">When</th>
              <th className="px-4 py-2 font-normal">Action</th>
              <th className="px-4 py-2 font-normal">Outcome</th>
              <th className="px-4 py-2 font-normal">Who</th>
              <th className="px-4 py-2 font-normal">Target</th>
              <th className="px-4 py-2 font-normal">Request</th>
            </tr>
          </thead>
          {pages.map((before, i) => (
            <AuditRows key={`${action}-${before}`} action={action} before={before} last={i === pages.length - 1} onMore={(next) => setPages((p) => [...p, next])} />
          ))}
        </table>
      </Panel>
    </div>
  );
}

function AuditRows({ action, before, last, onMore }: { action: string; before: number | null; last: boolean; onMore: (next: number) => void }) {
  const params = new URLSearchParams({ limit: "50" });
  if (action) params.set("action", action);
  if (before) params.set("before_id", String(before));
  const query = useQuery({ queryKey: [...keys.admin, "audit", action, before], queryFn: () => api<AuditPage>(`/api/v1/admin/audit?${params}`) });
  if (query.isPending)
    return (
      <tbody>
        <tr>
          <td colSpan={6} className="p-4">
            <Skeleton className="h-16" />
          </td>
        </tr>
      </tbody>
    );
  if (query.isError)
    return (
      <tbody>
        <tr>
          <td colSpan={6}>
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          </td>
        </tr>
      </tbody>
    );
  const { items, next_before_id } = query.data;
  return (
    <tbody>
      {items.length === 0 && before === null && (
        <tr>
          <td colSpan={6} className="px-4 py-8 text-center text-muted">
            No audit entries{action ? ` starting with "${action}"` : ""}.
          </td>
        </tr>
      )}
      {items.map((a) => (
        <tr key={a.id} className="border-b border-line align-top last:border-0">
          <td className="px-4 py-2 whitespace-nowrap">{formatDateTime(a.created_at)}</td>
          <td className="px-4 py-2 font-medium">
            {a.action}
            {a.details && <span className="block max-w-xs truncate text-[13px] font-normal text-muted" title={a.details}>{a.details}</span>}
          </td>
          <td className={cn("px-4 py-2", a.outcome !== "success" && "text-risk")}>{a.outcome}</td>
          <td className="px-4 py-2">
            {a.actor ?? "Anonymous"}
            {a.ip && <span className="block text-[13px] text-muted">{a.ip}</span>}
          </td>
          <td className="px-4 py-2">{a.target_type ? `${a.target_type} ${a.target_id ?? ""}` : ""}</td>
          <td className="tabular px-4 py-2 text-[13px] text-muted">{a.request_id?.slice(0, 8)}</td>
        </tr>
      ))}
      {last && next_before_id && (
        <tr>
          <td colSpan={6} className="p-3 text-center">
            <Button variant="secondary" size="sm" onClick={() => onMore(next_before_id)}>
              Show older entries
            </Button>
          </td>
        </tr>
      )}
    </tbody>
  );
}

const TABS = [
  { id: "reconciliation", label: "Reconciliation", body: ReconciliationTab },
  { id: "fraud", label: "Fraud flags", body: FraudTab },
  { id: "ledger", label: "Ledger", body: LedgerTab },
  { id: "system", label: "System and events", body: SystemTab },
  { id: "audit", label: "Audit log", body: AuditTab },
] as const;

export default function Admin() {
  const me = useMe();
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.id === params.get("tab")) ? params.get("tab")! : "reconciliation";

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
      <PageHeader title="Operations" description="Payments waiting on the bank, the ledger's health, event deliveries and the audit trail." />
      <Tabs.Root value={tab} onValueChange={(v) => setParams({ tab: v }, { replace: true })}>
        <Tabs.List aria-label="Operations sections" className="mb-6 flex gap-1 overflow-x-auto border-b border-line">
          {TABS.map((t) => (
            <Tabs.Trigger
              key={t.id}
              value={t.id}
              className="-mb-px border-b-2 border-transparent px-3 py-2 text-[15px] whitespace-nowrap text-muted transition-colors hover:text-ink data-[state=active]:border-flow data-[state=active]:font-medium data-[state=active]:text-ink"
            >
              {t.label}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        {TABS.map(({ id, body: Body }) => (
          <Tabs.Content key={id} value={id} className="focus-visible:outline-none">
            {tab === id && <Body />}
          </Tabs.Content>
        ))}
      </Tabs.Root>
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { FlaskConical, Inbox, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, Navigate } from "react-router";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import { AnimatedNumber } from "@/components/fx/AnimatedNumber";
import { ChartCard, Swatch, TooltipBox, axis, tableClass } from "@/components/Charts";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { StatusBadge } from "@/components/Status";
import { Timeline } from "@/components/Timeline";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Select, Textarea } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { RangeTabs } from "@/components/viz/BalanceChart";
import { BAND_COLOR, RiskRadar, useNewAlerts } from "@/components/viz/RiskRadar";
import { RadialGauge } from "@/components/viz/shapes";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatDateTime, formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import { keys, useFraudOverview, useInvalidateMoney, useModelCard } from "@/lib/queries";
import type { Assessment, FraudAlert, FraudCase, FraudOverview, FraudReviewEntry, ModelCard, RiskBand } from "@/lib/types";
import { cn } from "@/lib/utils";

const BAND: Record<RiskBand, { label: string; tone: string }> = {
  low: { label: "Low", tone: "bg-ok-soft text-ok" },
  medium: { label: "Medium", tone: "bg-wait-soft text-wait" },
  high: { label: "High", tone: "bg-flow-soft text-flow-hover" },
  critical: { label: "Critical", tone: "bg-risk text-paper" },
};
const ACTION: Record<string, string> = {
  approve: "Approved",
  verify: "Payer to confirm",
  hold: "Timed hold",
  review: "Analyst review",
};
const count = (n: number) => n.toLocaleString("en-US");
const pct = (x: number) => `${(100 * x).toFixed(1)}%`;

function Score({ assessment }: { assessment: Pick<Assessment, "score" | "band"> }) {
  const band = BAND[assessment.band];
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-lg px-2 py-0.5 text-[13px] font-medium", band.tone)}>
      <span className="tabular font-semibold">{assessment.score}</span>
      {band.label}
    </span>
  );
}

/** What each reason added. Rule points and SHAP values are different units, so each has its own scale. */
function Contributions({ reasons }: { reasons: Assessment["reasons"] }) {
  const max = (source: string) => Math.max(1e-9, ...reasons.filter((r) => r.source === source).map((r) => Math.abs(r.impact)));
  return (
    <ul className="grid gap-3">
      {reasons.map((r, i) => (
        <li key={`${r.source}-${r.feature}`}>
          <div className="flex items-baseline justify-between gap-4 text-[15px]">
            <span>{r.text}</span>
            <span className="tabular shrink-0 text-[13px] text-muted">{r.source === "rule" ? `rule, +${r.impact} points` : r.source === "model" ? `model, SHAP +${r.impact.toFixed(2)}` : "anomaly"}</span>
          </div>
          {r.source !== "anomaly" && (
            <span className="mt-1.5 block h-2 overflow-hidden rounded-full bg-surface-3" aria-hidden>
              <motion.span
                className="block h-full rounded-full"
                style={{ background: r.source === "rule" ? "#ffb347" : "linear-gradient(90deg,#ff5500,#ff8433)" }}
                initial={{ width: 0 }}
                animate={{ width: `${(100 * Math.abs(r.impact)) / max(r.source)}%` }}
                transition={{ duration: 0.7, delay: 0.07 * i, ease: [0.16, 1, 0.3, 1] }}
              />
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

// --- the watch floor ---------------------------------------------------------------------

const useAlerts = (state: "held" | "flagged" | "all") =>
  useQuery({
    queryKey: [...keys.fraud, "alerts", state],
    queryFn: () => api<FraudAlert[]>(`/api/v1/fraud/alerts?state=${state}&limit=100`),
    refetchInterval: 15_000,
  });

function Readout({ label, value, note }: { label: string; value: number; note?: string }) {
  return (
    <div className="border-t border-line pt-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="display text-3xl leading-tight font-semibold">
        <AnimatedNumber value={value} format={count} />
      </dd>
      {note && <dd className="text-[13px] text-muted">{note}</dd>}
    </div>
  );
}

function WatchFloor({ overview: o, days, onOpen }: { overview: FraudOverview; days: number; onOpen: (id: number) => void }) {
  const flagged = useAlerts("flagged");
  const held = useAlerts("held");
  const fresh = useNewAlerts(flagged.data);
  const since = Date.now() - days * 86_400_000;
  const shown = (flagged.data ?? []).filter((a) => new Date(a.transaction.created_at).getTime() >= since);
  const worst = [...(held.data ?? [])].sort((a, b) => b.assessment.score - a.assessment.score)[0];
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <Panel className="p-5 lg:col-span-5 lg:row-span-2">
        <h2 className="font-semibold">Risk radar</h2>
        <p className="mb-9 text-sm text-muted">Each mark is a flagged payment. Closer to the centre is riskier; the angle is the time of day.</p>
        {flagged.isPending ? (
          <Skeleton className="mx-auto aspect-square w-full max-w-[430px] rounded-full" />
        ) : flagged.isError ? (
          <ErrorState error={flagged.error} onRetry={() => flagged.refetch()} />
        ) : (
          <RiskRadar alerts={shown} fresh={fresh} onOpen={onOpen} />
        )}
        <ul className="mt-9 flex flex-wrap justify-center gap-x-5 gap-y-1 text-sm">
          {(["medium", "high", "critical"] as const).map((b) => (
            <li key={b} className="flex items-center gap-2">
              <span className={b === "critical" ? "size-2.5 rotate-45 rounded-[2px]" : "size-2.5 rounded-full"} style={{ background: BAND_COLOR[b] }} aria-hidden />
              {BAND[b].label} <span className="tabular text-muted">{o.by_band[b] ?? 0}</span>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel className="flex flex-col items-center p-5 text-center lg:col-span-3">
        <h2 className="self-start font-semibold">Highest risk waiting</h2>
        {worst ? (
          <button type="button" onClick={() => onOpen(worst.transaction.id)} className="mt-3 grid justify-items-center rounded-2xl p-2 transition-colors hover:bg-surface-2">
            <RadialGauge value={worst.assessment.score} color={BAND_COLOR[worst.assessment.band]} label={`Risk score of ${worst.transaction.reference}`}>
              <span className="text-[13px] text-muted">{BAND[worst.assessment.band].label}</span>
            </RadialGauge>
            <span className="font-medium">{formatCents(worst.transaction.amount_cents)}</span>
            <span className="text-sm text-muted">{worst.transaction.reference}</span>
          </button>
        ) : (
          <div className="my-auto grid justify-items-center gap-2 py-8">
            <ShieldCheck className="size-12 text-ok" aria-hidden />
            <p className="font-medium">Nothing is waiting</p>
            <p className="text-sm text-muted">Held payments show their score here.</p>
          </div>
        )}
      </Panel>
      <Panel className="p-5 lg:col-span-4">
        <dl className="grid h-full grid-cols-2 content-between gap-x-5 gap-y-4 [&>*:nth-child(-n+2)]:border-0 [&>*:nth-child(-n+2)]:pt-0">
          <Readout label="Payments scored" value={o.monitored} note={o.by_mode.rules_only ? `${count(o.by_mode.rules_only)} by the rules alone` : undefined} />
          <Readout label="Flagged" value={o.flagged} note={o.monitored ? `${pct(o.flagged_share)} of those scored` : undefined} />
          <Readout label="Held now" value={o.held_now.verify + o.held_now.hold + o.held_now.review} note={`${o.held_now.review} need an analyst`} />
          <Readout label="Analyst decisions" value={(o.decisions.APPROVED ?? 0) + (o.decisions.REJECTED ?? 0)} note={`${o.decisions.APPROVED ?? 0} approved, ${o.decisions.REJECTED ?? 0} rejected`} />
        </dl>
      </Panel>
      <Panel className="p-5 lg:col-span-7">
        <h2 className="mb-3 font-semibold">Latest flagged</h2>
        {shown.length === 0 ? (
          <p className="py-6 text-sm text-muted">No payments flagged in this period. New ones slide in here as they're scored.</p>
        ) : (
          <ul>
            <AnimatePresence initial={false}>
              {shown.slice(0, 5).map(({ transaction: t, assessment: a }) => (
                <motion.li key={t.id} layout initial={{ opacity: 0, x: 50 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ type: "spring", stiffness: 240, damping: 26 }}>
                  <button type="button" onClick={() => onOpen(t.id)} className={cn("flex w-full items-center gap-3 rounded-r-xl border-l-2 px-3 py-2.5 text-left transition-colors hover:bg-surface-2", fresh.has(t.id) && "bg-flow-soft")} style={{ borderColor: BAND_COLOR[a.band] }}>
                    <span className="display tabular w-9 text-2xl font-semibold">{a.score}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[15px]">{a.reasons[0]?.text ?? "Nothing single stood out"}</span>
                      <span className="block truncate text-[13px] text-muted">
                        {t.sender.name} to {t.recipient.name}, {formatWhen(t.created_at)}
                      </span>
                    </span>
                    <span className="tabular shrink-0 font-semibold">{formatCents(t.amount_cents)}</span>
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        )}
      </Panel>
    </div>
  );
}

// --- one payment, in full --------------------------------------------------------------

function Decision({ txnId, onDone }: { txnId: number; onDone: () => void }) {
  const [note, setNote] = useState("");
  const invalidate = useInvalidateMoney();
  const decide = useMutation({
    mutationFn: (decision: "approve" | "reject") => api(`/api/v1/fraud/transactions/${txnId}/decision`, { method: "POST", body: { decision, note } }),
    onSuccess: (_, decision) => {
      toast.success(decision === "approve" ? "Approved: the payment is going to the bank" : "Rejected: the money is back with the payer");
      void invalidate();
      onDone();
    },
    onError: (err) => toast.error(err.message),
  });
  return (
    <div className="grid gap-3 rounded-xl border border-line p-4">
      <Field label="Note for the investigation history" hint="Optional. The payer doesn't see it.">
        {(a) => <Textarea {...a} maxLength={200} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button loading={decide.isPending && decide.variables === "approve"} disabled={decide.isPending} onClick={() => decide.mutate("approve")}>
          <ShieldCheck /> Approve and send
        </Button>
        <Button variant="danger" loading={decide.isPending && decide.variables === "reject"} disabled={decide.isPending} onClick={() => decide.mutate("reject")}>
          <ShieldAlert /> Reject and return money
        </Button>
      </div>
    </div>
  );
}

function CaseDialog({ txnId, onClose }: { txnId: number | null; onClose: () => void }) {
  const query = useQuery({
    queryKey: [...keys.fraud, "case", txnId],
    queryFn: () => api<FraudCase>(`/api/v1/fraud/transactions/${txnId}`),
    enabled: txnId !== null,
  });
  const c = query.data;
  const a = c?.assessment;
  return (
    <Dialog open={txnId !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={c ? `${c.transaction.reference}, ${formatCents(c.transaction.amount_cents)}` : "Payment"} className="max-h-[90dvh] max-w-3xl overflow-y-auto">
        {query.isPending ? (
          <Skeleton className="h-64" />
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : (
          c && (
            <div className="grid gap-6">
              <div className="flex flex-wrap items-center gap-3">
                {a && <Score assessment={a} />}
                <StatusBadge status={c.transaction.status} />
                {c.hold_until && <span className="text-sm text-muted">Hold ends {formatDateTime(c.hold_until)}</span>}
              </div>
              <dl className="grid grid-cols-[9rem_1fr] gap-x-6 gap-y-2 text-[15px]">
                <dt className="text-muted">From</dt>
                <dd>
                  {c.transaction.sender.name}
                  {c.payer_since && <span className="text-sm text-muted">, customer since {formatWhen(c.payer_since)}</span>}
                </dd>
                <dt className="text-muted">To</dt>
                <dd>
                  {c.transaction.recipient.name} {c.transaction.recipient.handle && <span className="text-sm text-muted">@{c.transaction.recipient.handle}</span>}
                </dd>
                <dt className="text-muted">Sent</dt>
                <dd>{formatDateTime(c.transaction.created_at)}</dd>
                {a && (
                  <>
                    <dt className="text-muted">Scored by</dt>
                    <dd>{a.mode === "hybrid" ? `Model ${a.model_version} with the rules` : "The rules alone (no model loaded)"}</dd>
                    {a.probability !== null && (
                      <>
                        <dt className="text-muted">Fraud probability</dt>
                        <dd>
                          {pct(a.probability)} <span className="text-sm text-muted">calibrated on the synthetic validation split</span>
                        </dd>
                        <dt className="text-muted">Anomaly</dt>
                        <dd>
                          {pct(a.anomaly_percentile ?? 0)} percentile <span className="text-sm text-muted">how unusual, not a probability</span>
                        </dd>
                      </>
                    )}
                  </>
                )}
              </dl>

              {a && (
                <section aria-labelledby="reasons-heading">
                  <h3 id="reasons-heading" className="mb-2 font-semibold">
                    Why it scored {a.score}
                  </h3>
                  {a.reasons.length === 0 ? (
                    <p className="text-sm text-muted">Nothing stood out.</p>
                  ) : (
                    <Contributions reasons={a.reasons} />
                  )}
                </section>
              )}

              {c.transaction.status === "ON_HOLD" && <Decision txnId={c.transaction.id} onDone={() => void query.refetch()} />}

              <section aria-labelledby="reviews-heading">
                <h3 id="reviews-heading" className="mb-2 font-semibold">
                  Investigation history
                </h3>
                <Reviews items={c.reviews} />
              </section>

              <section aria-labelledby="timeline-heading">
                <h3 id="timeline-heading" className="mb-2 font-semibold">
                  Status history
                </h3>
                <Timeline entries={c.timeline} />
              </section>

              {a?.features && (
                <details className="rounded-xl border border-line p-4">
                  <summary className="cursor-pointer font-medium">What the model saw</summary>
                  <table className={cn(tableClass, "mt-2")}>
                    <tbody className="tabular">
                      {Object.entries(a.features).map(([k, v]) => (
                        <tr key={k} className="border-t border-line">
                          <td className="text-muted">{k}</td>
                          <td className="text-right">{v === null ? "unknown" : String(v)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              )}

              {c.payer_recent.length > 0 && (
                <section aria-labelledby="recent-heading">
                  <h3 id="recent-heading" className="mb-2 font-semibold">
                    The payer's other recent payments
                  </h3>
                  <ul className="divide-y divide-line text-sm">
                    {c.payer_recent.map((t) => (
                      <li key={t.id} className="flex items-center justify-between gap-3 py-2">
                        <span>
                          {t.recipient.name} <span className="text-muted">{formatWhen(t.created_at)}</span>
                        </span>
                        <span className="flex items-center gap-2">
                          <StatusBadge status={t.status} />
                          <span className="tabular font-medium">{formatCents(t.amount_cents)}</span>
                        </span>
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

const DECISION: Record<string, string> = {
  HELD: "Held by the check",
  CONFIRMED_BY_PAYER: "Payer confirmed",
  CANCELLED_BY_PAYER: "Payer cancelled",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  HOLD_ELAPSED: "Hold ended, sent",
  EXPIRED: "Not decided in time, returned",
};

function Reviews({ items, showPayment }: { items: FraudReviewEntry[]; showPayment?: (id: number) => void }) {
  if (items.length === 0) return <p className="text-sm text-muted">No decisions yet.</p>;
  return (
    <ol className="grid gap-2">
      {items.map((r, i) => (
        <li key={i} className="grid gap-0.5 text-[15px] sm:grid-cols-[12.5rem_1fr]">
          <span className="text-sm text-muted">{formatDateTime(r.at)}</span>
          <span>
            <span className="font-medium">{DECISION[r.decision] ?? r.decision}</span>
            {r.reference && showPayment && (
              <>
                {" "}
                <button type="button" className="text-flow underline-offset-4 hover:underline" onClick={() => showPayment(r.transaction_id!)}>
                  {r.reference}
                </button>
                {r.amount_cents !== undefined && <span className="text-muted">, {formatCents(r.amount_cents)}</span>}
              </>
            )}
            <span className="text-muted"> by {r.actor_name ?? (r.actor === "risk" ? "the security check" : r.actor === "system" ? "PayStream" : r.actor)}</span>
            {r.note && <span className="block text-sm text-muted">{r.note}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

// --- the queue ---------------------------------------------------------------------------

function Queue({ onOpen }: { onOpen: (id: number) => void }) {
  const [state, setState] = useState<"held" | "flagged" | "all">("held");
  const query = useAlerts(state);
  const tabs = [
    ["held", "Held now"],
    ["flagged", "Flagged"],
    ["all", "All scored"],
  ] as const;
  return (
    <Panel className="p-5" aria-labelledby="queue-heading">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="queue-heading" className="font-semibold">
          Payments
        </h2>
        <RangeTabs id="queue" label="Which payments" value={state} options={tabs} onChange={setState} />
      </div>
      {query.isPending ? (
        <Skeleton className="mt-4 h-40" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : query.data.length === 0 ? (
        <EmptyState icon={Inbox} title={state === "held" ? "Nothing waiting" : "No payments here"} className="py-8">
          {state === "held" ? "Payments the security check holds show here until they're decided." : "Scored payments show here."}
        </EmptyState>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="text-left text-muted [&_th]:pb-2 [&_th]:font-medium">
                <th scope="col">Payment</th>
                <th scope="col">Score</th>
                <th scope="col">Outcome</th>
                <th scope="col">Main reason</th>
                <th scope="col" className="text-right">
                  Amount
                </th>
              </tr>
            </thead>
            <tbody>
              {query.data.map(({ transaction: t, assessment: a, hold_until }) => (
                <tr key={t.id} className="border-t border-line align-top [&_td]:py-2.5">
                  <td>
                    <button type="button" className="text-left hover:text-flow" onClick={() => onOpen(t.id)}>
                      <span className="block font-medium">{t.reference}</span>
                      <span className="text-[13px] text-muted">
                        {t.sender.name} to {t.recipient.name}, {formatWhen(t.created_at)}
                      </span>
                    </button>
                  </td>
                  <td>
                    <Score assessment={a} />
                  </td>
                  <td>
                    <StatusBadge status={t.status} />
                    <span className="mt-1 block text-[13px] text-muted">
                      {ACTION[a.action]}
                      {t.status === "ON_HOLD" && hold_until ? `, until ${formatWhen(hold_until)}` : ""}
                    </span>
                  </td>
                  <td className="max-w-64 text-[13px]">{a.reasons[0]?.text ?? <span className="text-muted">Nothing stood out</span>}</td>
                  <td className="text-right tabular font-semibold">{formatCents(t.amount_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

// --- the model -----------------------------------------------------------------------------

function MetricsTable({ card }: { card: ModelCard }) {
  const m = card.metrics!;
  const rows = [
    { name: "XGBoost classifier", note: `at its threshold, ${m.classifier.threshold}`, auc: m.classifier.roc_auc, pr: m.classifier.pr_auc, b: m.classifier },
    { name: "Combined score at 31+", note: "medium or above: held", auc: m.hybrid_score.roc_auc, pr: m.hybrid_score.pr_auc, b: m.hybrid_score.flag_at_31_medium_or_above },
    { name: "Combined score at 61+", note: "high or above", auc: null, pr: null, b: m.hybrid_score.flag_at_61_high_or_above },
    { name: "Rules alone", note: "the fallback", auc: null, pr: null, b: m.rules_only },
    { name: "Isolation Forest alone", note: "unsupervised", auc: m.isolation_forest.roc_auc, pr: m.isolation_forest.pr_auc, b: null },
  ];
  const f = (x: number | null | undefined) => (x === null || x === undefined ? "–" : x.toFixed(3));
  return (
    <div className="overflow-x-auto">
      <table className={cn(tableClass, "min-w-[620px]")}>
        <thead>
          <tr>
            <th scope="col">Scorer</th>
            <th scope="col" className="!text-right">ROC-AUC</th>
            <th scope="col" className="!text-right">PR-AUC</th>
            <th scope="col" className="!text-right">Precision</th>
            <th scope="col" className="!text-right">Recall</th>
            <th scope="col" className="!text-right">F1</th>
            <th scope="col" className="!text-right">False positives</th>
          </tr>
        </thead>
        <tbody className="tabular">
          {rows.map((r) => (
            <tr key={r.name} className="border-t border-line">
              <td>
                {r.name} <span className="block text-[13px] text-muted">{r.note}</span>
              </td>
              <td className="text-right">{f(r.auc)}</td>
              <td className="text-right">{f(r.pr)}</td>
              <td className="text-right">{f(r.b?.precision)}</td>
              <td className="text-right">{f(r.b?.recall)}</td>
              <td className="text-right">{f(r.b?.f1)}</td>
              <td className="text-right">{r.b ? `${r.b.confusion_matrix.fp} (${pct(r.b.false_positive_rate)})` : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ConfusionMatrix({ cm, title }: { cm: { tn: number; fp: number; fn: number; tp: number }; title: string }) {
  const cell = "rounded-lg px-3 py-2 text-center tabular";
  return (
    <figure>
      <figcaption className="mb-2 text-sm font-medium">{title}</figcaption>
      <div className="grid grid-cols-[auto_1fr_1fr] gap-1.5 text-sm">
        <span />
        <span className="text-center text-[13px] text-muted">Predicted normal</span>
        <span className="text-center text-[13px] text-muted">Predicted fraud</span>
        <span className="self-center pr-2 text-right text-[13px] text-muted">Normal</span>
        <span className={cn(cell, "bg-surface-2")}>{count(cm.tn)}</span>
        <span className={cn(cell, "bg-wait-soft")}>{count(cm.fp)}</span>
        <span className="self-center pr-2 text-right text-[13px] text-muted">Fraud</span>
        <span className={cn(cell, "bg-risk-soft")}>{count(cm.fn)}</span>
        <span className={cn(cell, "bg-ok-soft")}>{count(cm.tp)}</span>
      </div>
    </figure>
  );
}

function Importance({ values }: { values: Record<string, number> }) {
  const rows = Object.entries(values)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10);
  const max = Math.max(...rows.map((r) => r[1]), 1e-9);
  return (
    <ul className="grid gap-1.5" aria-label="Mean absolute SHAP value per feature">
      {rows.map(([name, v]) => (
        <li key={name} className="grid grid-cols-[minmax(0,3fr)_minmax(3rem,2fr)_2.5rem] items-center gap-3 text-sm">
          <span className="truncate">{name.replaceAll("_", " ")}</span>
          <span className="h-2 rounded-full bg-surface-2" aria-hidden>
            <span className="block h-full rounded-full bg-[linear-gradient(90deg,#ff5500,#ff8433)]" style={{ width: `${(100 * v) / max}%` }} />
          </span>
          <span className="text-right text-muted tabular">{v.toFixed(2)}</span>
        </li>
      ))}
    </ul>
  );
}

function ModelPanel() {
  const query = useModelCard();
  if (query.isPending) return <Skeleton className="h-64 rounded-card" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  const card = query.data;
  const bands = Object.entries(card.bands) as [RiskBand, [number, number]][];
  return (
    <Panel className="p-5" aria-labelledby="model-heading">
      <h2 id="model-heading" className="flex items-center gap-2 font-semibold">
        <FlaskConical className="size-4 text-flow" aria-hidden /> The model
      </h2>
      {!card.loaded ? (
        <p className="mt-2 text-[15px]">
          No model is loaded ({card.reason}). Payments are scored by the rules alone, {card.rule_points} points for each rule they trip.
        </p>
      ) : (
        <>
          <p className="mt-1 text-[15px]">
            Version <span className="font-medium">{card.version}</span>: XGBoost, calibrated, blended with an Isolation Forest ({Math.round(100 * card.weights!.model)}% and{" "}
            {Math.round(100 * card.weights!.anomaly)}%) plus {card.rule_points} points per rule hit.
          </p>
          {card.synthetic_data && (
            <p className="mt-3 rounded-xl bg-wait-soft px-4 py-3 text-[13px]">
              Trained and tested on a synthetic, simulated dataset ({count(card.dataset?.rows ?? 0)} payments, {pct(card.dataset?.fraud_share ?? 0)} labelled fraud). The
              figures below describe those simulated patterns, not real-world fraud.
            </p>
          )}
          <h3 className="mt-5 mb-2 text-sm font-semibold">
            Measured on the newest {count(card.metrics!.test_rows)} payments, {card.metrics!.test_fraud} of them fraud
          </h3>
          <MetricsTable card={card} />
          <div className="mt-5 grid gap-6 md:grid-cols-2">
            <ConfusionMatrix cm={card.metrics!.hybrid_score.flag_at_31_medium_or_above.confusion_matrix} title="Combined score, held at 31 and above" />
            <div>
              <p className="mb-2 text-sm font-medium">What drives the model (mean |SHAP|)</p>
              <Importance values={card.metrics!.feature_importance.mean_abs_shap} />
            </div>
          </div>
        </>
      )}
      <h3 className="mt-5 mb-2 text-sm font-semibold">Bands and what happens</h3>
      <table className={tableClass}>
        <tbody>
          {bands.map(([band, [from, to]]) => (
            <tr key={band} className="border-t border-line">
              <td>
                <span className={cn("rounded-full px-2 py-0.5 text-[13px] font-medium", BAND[band].tone)}>{BAND[band].label}</span>
              </td>
              <td className="tabular">
                {from} to {to}
              </td>
              <td>{ACTION[card.actions[band]]}</td>
              {card.metrics && (
                <td className="text-right text-muted tabular">
                  test: {count(card.metrics.hybrid_score.bands[band].payments)} payments, {count(card.metrics.hybrid_score.bands[band].fraud)} fraud
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

// --- the page ---------------------------------------------------------------------------------

/** Staff only. Checked before any request, so other users don't trip the access log. */
export default function Fraud() {
  const me = useMe();
  if (me.role !== "admin" && me.role !== "fraud_analyst") return <Navigate to="/dashboard" replace />;
  return <FraudDashboard />;
}

function FraudDashboard() {
  const client = useQueryClient();
  const [days, setDays] = useState(30);
  const [openCase, setOpenCase] = useState<number | null>(null);
  const overview = useFraudOverview(days);
  const reviews = useQuery({
    queryKey: [...keys.fraud, "reviews"],
    queryFn: () => api<FraudReviewEntry[]>("/api/v1/fraud/reviews?limit=25"),
  });
  const o = overview.data;
  return (
    <>
      <PageHeader
        title="Fraud monitoring"
        description="Every payment is scored before the bank sees it. Everything here is counted from PayStream's own records."
        actions={
          <div className="flex items-center gap-2">
            <label htmlFor="window" className="text-sm text-muted">
              Showing
            </label>
            <Select id="window" className="h-9 w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={1}>Today</option>
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </Select>
          </div>
        }
      />
      {overview.isPending ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-28 rounded-card" />
          ))}
        </div>
      ) : overview.isError ? (
        <Panel>
          <ErrorState error={overview.error} onRetry={() => overview.refetch()} />
        </Panel>
      ) : (
        o && (
          <>
            <WatchFloor overview={o} days={days} onOpen={setOpenCase} />
            <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">
              <ChartCard
                title="Risk scores"
                description="How many payments fell in each score range"
                empty={o.monitored === 0 ? "No payments scored in this period." : undefined}
                table={
                  <table className={tableClass}>
                    <thead>
                      <tr>
                        <th scope="col">Score</th>
                        <th scope="col" className="!text-right">Payments</th>
                      </tr>
                    </thead>
                    <tbody className="tabular">
                      {o.score_histogram.map((b) => (
                        <tr key={b.from} className="border-t border-line">
                          <td>
                            {b.from} to {b.to}
                          </td>
                          <td className="text-right">{b.count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                }
              >
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={o.score_histogram.map((b) => ({ ...b, label: `${b.from}` }))} barCategoryGap={2} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                    <XAxis dataKey="label" {...axis} />
                    <YAxis {...axis} axisLine={false} width={40} allowDecimals={false} />
                    <Tooltip
                      cursor={{ fill: "var(--surface-2)" }}
                      content={({ active, payload }) => {
                        const b = payload?.[0]?.payload as { from: number; to: number; count: number } | undefined;
                        if (!active || !b) return null;
                        return <TooltipBox title={`Score ${b.from} to ${b.to}`} rows={[{ label: "payments", value: b.count, color: "var(--chart-in)" }]} format={count} />;
                      }}
                    />
                    <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={32}>
                      {o.score_histogram.map((b) => (
                        <Cell key={b.from} fill={BAND_COLOR[b.to <= 30 ? "low" : b.to <= 60 ? "medium" : b.to <= 80 ? "high" : "critical"]} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </ChartCard>
              <ChartCard
                title="Scored and flagged, by day"
                description="Flagged means medium risk or above"
                empty={o.monitored === 0 ? "No payments scored in this period." : undefined}
                legend={
                  <>
                    <Swatch color="var(--chart-in)" label="Scored" />
                    <Swatch color="var(--chart-out)" label="Flagged" />
                  </>
                }
                table={
                  <table className={tableClass}>
                    <thead>
                      <tr>
                        <th scope="col">Day</th>
                        <th scope="col" className="!text-right">Scored</th>
                        <th scope="col" className="!text-right">Flagged</th>
                      </tr>
                    </thead>
                    <tbody className="tabular">
                      {[...o.trend].reverse().map((d) => (
                        <tr key={d.date} className="border-t border-line">
                          <td>{d.date}</td>
                          <td className="text-right">{d.monitored}</td>
                          <td className="text-right">{d.flagged}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                }
              >
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={o.trend} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                    <XAxis dataKey="date" {...axis} tickFormatter={(d: string) => d.slice(5)} minTickGap={24} />
                    <YAxis {...axis} axisLine={false} width={40} allowDecimals={false} />
                    <Tooltip
                      cursor={{ stroke: "var(--chart-axis)" }}
                      content={({ active, payload }) => {
                        const d = payload?.[0]?.payload as { date: string; monitored: number; flagged: number } | undefined;
                        if (!active || !d) return null;
                        return (
                          <TooltipBox
                            title={d.date}
                            format={count}
                            rows={[
                              { label: "scored", value: d.monitored, color: "var(--chart-in)" },
                              { label: "flagged", value: d.flagged, color: "var(--chart-out)" },
                            ]}
                          />
                        );
                      }}
                    />
                    <Line dataKey="monitored" stroke="var(--chart-in)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                    <Line dataKey="flagged" stroke="var(--chart-out)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                  </LineChart>
                </ResponsiveContainer>
              </ChartCard>
            </div>
          </>
        )
      )}

      <div className="mt-4">
        <Queue onOpen={setOpenCase} />
      </div>

      <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[3fr_2fr]">
        <ModelPanel />
        <Panel className="p-5" aria-labelledby="history-heading">
          <h2 id="history-heading" className="font-semibold">
            Investigation history
          </h2>
          <p className="mb-3 text-[13px] text-muted">Every hold and decision, newest first.</p>
          {reviews.isPending ? <Skeleton className="h-40" /> : reviews.isError ? <ErrorState error={reviews.error} /> : <Reviews items={reviews.data} showPayment={setOpenCase} />}
        </Panel>
      </div>

      <CaseDialog
        txnId={openCase}
        onClose={() => {
          setOpenCase(null);
          void client.invalidateQueries({ queryKey: keys.fraud });
        }}
      />
      <p className="mt-6 text-[13px] text-muted">
        Payers see a held payment's status and can confirm or cancel it from <Link className="text-flow underline-offset-4 hover:underline" to="/transactions">Transactions</Link>. They never see the score.
      </p>
    </>
  );
}

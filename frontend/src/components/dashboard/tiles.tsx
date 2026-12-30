import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, Eye, EyeOff, Flag, Inbox, Landmark, Plus, QrCode, Repeat, RotateCcw, RotateCw, ScanLine, Send, ShieldAlert, ShieldCheck, Sparkle, Sparkles, Trash2, TrendingUp, Undo2 } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatWhen } from "@/lib/format";
import { formatCents, parseAmount } from "@/lib/money";
import { keys, useGoals, useHealth, useInsights, useNotifications } from "@/lib/queries";
import type { Goal, Summary, TxnPage } from "@/lib/types";
import { cn } from "@/lib/utils";
import { BudgetMeter } from "../BudgetMeter";
import { AnimatedNumber } from "../fx/AnimatedNumber";
import { Chip, EmbossedMark, MetalCard } from "../MetalCard";
import { EmptyState, ErrorState } from "../States";
import { TxnRow } from "../TxnRow";
import { Button } from "../ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "../ui/dialog";
import { Field, Input } from "../ui/field";
import { Skeleton } from "../ui/misc";
import { GOAL_COLORS, GoalRings, RadialGauge, SpendingDonut } from "../viz/shapes";

export function TileHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-4 flex min-h-8 items-center justify-between gap-3">
      <h2 className="font-semibold">{title}</h2>
      {children}
    </div>
  );
}

// --- the wallet card ---------------------------------------------------------------

export function WalletTile({ summary: s, onTopUp }: { summary: Summary; onTopUp: () => void }) {
  const me = useMe();
  const [hidden, setHidden] = useState(() => localStorage.getItem("ps-hide-balance") === "1");
  const [flipped, setFlipped] = useState(false);
  // A balance that just changed says by how much, for a few seconds.
  const before = useRef(s.balance_cents);
  const [change, setChange] = useState<number | null>(null);
  useEffect(() => {
    const diff = s.balance_cents - before.current;
    before.current = s.balance_cents;
    if (!diff) return;
    setChange(diff);
    const timer = setTimeout(() => setChange(null), 4500);
    return () => clearTimeout(timer);
  }, [s.balance_cents]);
  const toggle = () =>
    setHidden((h) => {
      localStorage.setItem("ps-hide-balance", h ? "0" : "1");
      return !h;
    });
  const masked = `•••• ${String(me.account_id).padStart(4, "0")}`;
  const cardButton = "grid size-10 place-items-center rounded-[11px] border border-white/12 bg-black/45 text-ink transition-colors hover:border-flow hover:text-amber [&_svg]:size-[18px]";
  return (
    <div className="flex h-full flex-col gap-5">
      <MetalCard
        flipped={flipped}
        className="mx-auto max-w-[480px]"
        front={
          <>
            <div className="flex items-start justify-between">
              <EmbossedMark />
              <div className="flex gap-2">
                <button type="button" className={cardButton} onClick={toggle} aria-pressed={hidden} aria-label={hidden ? "Show balance" : "Hide balance"}>
                  {hidden ? <EyeOff /> : <Eye />}
                </button>
                <button type="button" className={cardButton} onClick={() => setFlipped(true)} aria-label="Turn the card over">
                  <RotateCw />
                </button>
              </div>
            </div>
            <div className="mt-auto">
              <p className="text-sm text-[#c9c4bf]">Available balance</p>
              <div className="flex flex-wrap items-baseline gap-x-3">
                {hidden ? (
                  <p className="display text-[clamp(2rem,3.6vw,2.9rem)] leading-tight font-semibold">
                    <span aria-hidden>$ ••••••</span>
                    <span className="sr-only">Balance hidden</span>
                  </p>
                ) : (
                  <p className="display text-[clamp(2rem,3.6vw,2.9rem)] leading-tight font-semibold">
                    <AnimatedNumber value={s.balance_cents} />
                  </p>
                )}
                <AnimatePresence>
                  {change !== null && !hidden && (
                    <motion.span initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -14 }} className={cn("tabular text-lg font-semibold", change > 0 ? "text-ok" : "text-amber")} role="status">
                      {formatCents(change, { sign: true })}
                    </motion.span>
                  )}
                </AnimatePresence>
              </div>
            </div>
            <div className="mt-3 flex items-end justify-between text-[15px]">
              <span className="text-[#c9c4bf]">@{me.handle}</span>
              <span className="tabular text-[#c9c4bf]" aria-label={`Wallet number ending ${me.account_id}`}>
                {masked}
              </span>
            </div>
          </>
        }
        back={
          <>
            <div className="-mx-[8%] mt-[6%] h-[17%] bg-black/80" aria-hidden />
            <div className="mt-[6%] flex items-start justify-between gap-4">
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-[15px]">
                <dt className="text-muted">Name</dt>
                <dd className="truncate">{me.full_name}</dd>
                <dt className="text-muted">Handle</dt>
                <dd>@{me.handle}</dd>
                <dt className="text-muted">Held</dt>
                <dd className="tabular">{hidden ? "••••" : formatCents(s.held_cents)}</dd>
              </dl>
              <Chip />
            </div>
            <div className="mt-auto flex items-end justify-between">
              <p className="text-[13px] text-muted">Simulated wallet. Holds no real money.</p>
              <button type="button" className={cardButton} onClick={() => setFlipped(false)} aria-label="Turn the card back">
                <RotateCcw />
              </button>
            </div>
          </>
        }
      />
      {s.held_cents > 0 && (
        <p className="text-center text-sm text-wait">
          {hidden ? "Some money is" : `${formatCents(s.held_cents)} is`} held while payments are checked or confirmed.{" "}
          <Link to="/transactions?status=PENDING" className="underline underline-offset-2">
            See which
          </Link>
        </p>
      )}
      <div className="mt-auto grid grid-cols-4 gap-2">
        {(
          [
            ["Send", Send, "/send"],
            ["Receive", QrCode, "/receive"],
            ["Scan", ScanLine, "/scan"],
          ] as const
        ).map(([label, Icon, to], i) => (
          <Link
            key={to}
            to={to}
            className={cn(
              "lit group relative flex flex-col items-center gap-2 rounded-2xl border py-3.5 text-sm font-medium transition-[border-color,transform] active:scale-95",
              i === 0 ? "border-flow/60 bg-[linear-gradient(180deg,#ff8433,#ff5f05)] text-flow-ink" : "border-line-strong bg-surface-2 hover:border-flow/60",
            )}
          >
            <Icon className="size-5 transition-transform duration-300 group-hover:-translate-y-0.5" aria-hidden /> {label}
          </Link>
        ))}
        <button type="button" onClick={onTopUp} className="lit group relative flex flex-col items-center gap-2 rounded-2xl border border-line-strong bg-surface-2 py-3.5 text-sm font-medium transition-[border-color,transform] hover:border-flow/60 active:scale-95">
          <Plus className="size-5 transition-transform duration-300 group-hover:rotate-90" aria-hidden /> Add funds
        </button>
      </div>
    </div>
  );
}

// --- what stands out ------------------------------------------------------------------

export function InsightsTile() {
  const query = useInsights("");
  if (query.isPending) return <Skeleton className="h-52" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const d = query.data;
  const now = d.series.at(-1);
  const last = d.series.at(-2);
  const notes = [
    ...d.unusual.map((u) => ({ icon: TrendingUp, tone: "text-wait", text: u.text, to: u.transaction_id ? `/transactions/${u.transaction_id}` : "/insights" })),
    ...d.budgets
      .filter((b) => b.state !== "ok")
      .map((b) => ({ icon: AlertTriangle, tone: b.state === "over" ? "text-risk" : "text-wait", text: `${b.label}: ${b.used_percent}% of the ${formatCents(b.budget_cents)} budget used.`, to: "/insights" })),
    ...d.recurring.slice(0, 1).map((r) => ({ icon: Repeat, tone: "text-flow", text: `${r.payee}, usually ${formatCents(r.typical_cents)}, is next expected around ${formatWhen(r.next_expected_at)}.`, to: "/insights" })),
  ].slice(0, 3);
  return (
    <div className="flex h-full flex-col">
      <TileHead title="What stands out" />
      {now && last && (
        <p className="display text-[1.45rem] leading-snug font-medium text-balance">
          You've spent <span className="font-semibold text-amber">{formatCents(now.spent_cents)}</span> this month
          {last.spent_cents > 0 ? <>, against {formatCents(last.spent_cents)} in all of {last.label.split(" ")[0]}.</> : "."}
        </p>
      )}
      <ul className="my-4 grid gap-1">
        {notes.map((n) => (
          <li key={n.text}>
            <Link to={n.to} className="flex gap-2.5 rounded-xl px-2 py-1.5 text-[15px] transition-colors hover:bg-surface-3">
              <n.icon className={cn("mt-1 size-4 shrink-0", n.tone)} aria-hidden /> {n.text}
            </Link>
          </li>
        ))}
        {notes.length === 0 && <li className="px-2 text-[15px] text-muted">Nothing unusual in your payments or budgets.</li>}
      </ul>
      <Button asChild variant="secondary" className="mt-auto justify-start">
        <Link to="/assistant" state={{ ask: "Generate my monthly financial summary." }}>
          <Sparkle className="text-flow" /> Ask the assistant for a summary
        </Link>
      </Button>
    </div>
  );
}

export function SpendingTile() {
  const query = useInsights("");
  return (
    <>
      <TileHead title="Spending by category">
        <Button asChild variant="quiet" size="sm">
          <Link to="/insights">Insights</Link>
        </Button>
      </TileHead>
      {query.isPending ? (
        <Skeleton className="h-48" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : query.data.categories.length ? (
        <>
          <SpendingDonut data={query.data} />
          {query.data.budgets.length > 0 && (
            <div className="mt-6 grid gap-4 border-t border-line pt-5">
              {query.data.budgets.slice(0, 2).map((b) => (
                <BudgetMeter key={b.id} budget={b} />
              ))}
            </div>
          )}
        </>
      ) : (
        <p className="py-14 text-center text-sm text-muted">Nothing spent in {query.data.label} yet.</p>
      )}
    </>
  );
}

// --- health -------------------------------------------------------------------------------

export function HealthTile() {
  const query = useHealth();
  if (query.isPending) return <Skeleton className="h-64" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const h = query.data;
  if (h.score === null)
    return (
      <>
        <TileHead title="Financial health" />
        <p className="text-sm text-muted">A few payments from now, this shows a score out of 100 and what it's made of.</p>
      </>
    );
  return (
    <>
      <TileHead title="Financial health" />
      <div className="grid place-items-center">
        <RadialGauge value={h.score} label="Financial health score">
          <span className="text-[13px] text-muted">of 100</span>
        </RadialGauge>
      </div>
      <ul className="mt-3 grid gap-2.5">
        {h.parts.map((p) => (
          <li key={p.key} title={p.detail}>
            <div className="flex justify-between text-sm">
              <span>{p.label}</span>
              <span className="tabular text-muted">{p.score}</span>
            </div>
            <span className="mt-1 block h-1.5 overflow-hidden rounded-full bg-surface-3" aria-hidden>
              <motion.span className="block h-full origin-left rounded-full bg-[linear-gradient(90deg,#ff5500,#ffb347)]" initial={{ scaleX: 0 }} animate={{ scaleX: p.score / 100 }} transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }} />
            </span>
            <p className="mt-1 text-[13px] text-muted">{p.detail}</p>
          </li>
        ))}
      </ul>
    </>
  );
}

// --- recent payments ------------------------------------------------------------------------

export function RecentTile({ summary, onTopUp }: { summary: Summary; onTopUp: () => void }) {
  return (
    <>
      <TileHead title="Recent payments">
        <Button asChild variant="quiet" size="sm">
          <Link to="/transactions">All transactions</Link>
        </Button>
      </TileHead>
      {summary.recent.length ? (
        <ul className="-mx-2">
          <AnimatePresence initial={false}>
            {summary.recent.map((txn) => (
              <TxnRow key={txn.id} txn={txn} />
            ))}
          </AnimatePresence>
        </ul>
      ) : (
        <EmptyState icon={Inbox} title="No payments yet" action={<Button onClick={onTopUp}><Plus /> Add demo funds</Button>}>
          Add some demo funds, then send your first payment by handle or QR code.
        </EmptyState>
      )}
    </>
  );
}

// --- security checks ---------------------------------------------------------------------------

/** The payer's own held payments. Scores are for staff, so none is shown here. */
export function SecurityTile() {
  const query = useQuery({ queryKey: ["transactions", "held"], queryFn: () => api<TxnPage>("/api/v1/transactions?status=PENDING&page_size=50"), refetchInterval: 20_000 });
  if (query.isPending) return <Skeleton className="h-32" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const items = query.data.items.filter((t) => t.status === "ON_HOLD" && t.direction === "out");
  const total = items.length;
  return (
    <>
      <TileHead title="Security checks" />
      <div className="flex items-start gap-4">
        <span className={cn("grid size-14 shrink-0 place-items-center rounded-2xl border", total ? "border-wait-mark/60 bg-wait-soft text-wait" : "border-ok/40 bg-ok-soft text-ok")}>
          {total ? <ShieldAlert className="size-7" aria-hidden /> : <ShieldCheck className="size-7" aria-hidden />}
        </span>
        <div>
          <p className="display text-xl font-semibold">{total ? `${total} payment${total === 1 ? "" : "s"} held` : "Nothing held"}</p>
          <p className="text-sm text-muted">{total ? "The money is reserved, not sent. Open one to confirm or cancel it." : "Every payment you send is checked before the bank sees it."}</p>
        </div>
      </div>
      {items.length > 0 && (
        <ul className="mt-4 grid gap-2">
          {items.slice(0, 4).map((t) => (
            <li key={t.id}>
              <Link to={`/transactions/${t.id}`} className="flex items-center justify-between gap-3 rounded-xl border border-wait-mark/30 bg-wait-soft/60 px-3 py-2.5 text-[15px] transition-colors hover:border-wait-mark">
                <span className="truncate">{t.recipient.name}</span>
                <span className="tabular font-semibold">{formatCents(t.amount_cents)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

// --- the feed --------------------------------------------------------------------------------------

const FEED: Record<string, { icon: typeof Send; tone: string }> = {
  payment_sent: { icon: ArrowUpRight, tone: "text-flow" },
  money_received: { icon: ArrowDownLeft, tone: "text-ok" },
  payment_failed: { icon: Undo2, tone: "text-back" },
  payment_pending: { icon: Landmark, tone: "text-wait" },
  refund_received: { icon: RotateCcw, tone: "text-ok" },
  refund_sent: { icon: RotateCcw, tone: "text-back" },
  funds_added: { icon: Sparkles, tone: "text-amber" },
  budget_alert: { icon: AlertTriangle, tone: "text-wait" },
  suspicious_payment: { icon: ShieldAlert, tone: "text-wait" },
  payment_flagged: { icon: ShieldAlert, tone: "text-risk" },
};

/** Real notifications, newest first. A new one arrives over the live socket and slides in. */
export function FeedTile() {
  const query = useNotifications(false);
  if (query.isPending) return <Skeleton className="h-64" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const items = query.data.items.slice(0, 7);
  return (
    <>
      <TileHead title="As it happens">
        <Button asChild variant="quiet" size="sm">
          <Link to="/notifications">All</Link>
        </Button>
      </TileHead>
      {items.length === 0 && <p className="text-sm text-muted">Payments, refunds and alerts show here the moment they happen.</p>}
      <ul className="relative grid">
        <AnimatePresence initial={false}>
          {items.map((n) => {
            const { icon: Icon, tone } = FEED[n.kind] ?? { icon: Flag, tone: "text-muted" };
            return (
              <motion.li key={n.id} layout initial={{ opacity: 0, x: 40, height: 0 }} animate={{ opacity: 1, x: 0, height: "auto" }} exit={{ opacity: 0, height: 0 }} transition={{ type: "spring", stiffness: 260, damping: 28 }} className="overflow-hidden">
                <Link to={n.transaction_id ? `/transactions/${n.transaction_id}` : "/notifications"} className="flex gap-3 rounded-xl px-2 py-2 transition-colors hover:bg-surface-3">
                  <Icon className={cn("mt-1 size-4 shrink-0", tone)} aria-hidden />
                  <span className="min-w-0">
                    <span className="block text-[15px] leading-snug">{n.title}</span>
                    <span className="text-[13px] text-muted">{formatWhen(n.created_at)}</span>
                  </span>
                </Link>
              </motion.li>
            );
          })}
        </AnimatePresence>
      </ul>
    </>
  );
}

// --- savings goals ------------------------------------------------------------------------------------

function GoalForm({ onDone }: { onDone: () => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: (body: { name: string; target_cents: number; target_date: string }) => api<Goal[]>("/api/v1/goals", { method: "POST", body }),
    onSuccess: (goals) => {
      client.setQueryData(keys.goals, goals);
      toast.success(`Goal set: ${name.trim()}`);
      onDone();
    },
    onError: (err) => setError(err.message),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseAmount(amount);
    if (!name.trim()) return setError("Give the goal a name.");
    if (cents === null) return setError("Enter an amount like 500 or 500.00.");
    if (!date) return setError("Choose a date to reach it by.");
    setError(null);
    add.mutate({ name: name.trim(), target_cents: cents, target_date: date });
  };
  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <Field label="What's it for?">{(a) => <Input {...a} autoFocus maxLength={40} placeholder="Winter trip" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Amount">{(a) => <Input {...a} inputMode="decimal" placeholder="500.00" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
        <Field label="By">{(a) => <Input {...a} type="date" value={date} onChange={(e) => setDate(e.target.value)} />}</Field>
      </div>
      <p className="text-[13px] text-muted">No money is moved or locked. Progress is what came into your wallet minus what went out, from today on.</p>
      {error && (
        <p role="alert" className="text-sm text-risk">
          {error}
        </p>
      )}
      <Button type="submit" size="lg" loading={add.isPending}>
        Set goal
      </Button>
    </form>
  );
}

export function GoalsTile() {
  const query = useGoals();
  const client = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Goal | null>(null);
  const remove = useMutation({
    mutationFn: (g: Goal) => api(`/api/v1/goals/${g.id}`, { method: "DELETE" }),
    onSuccess: () => {
      setRemoving(null);
      void client.invalidateQueries({ queryKey: keys.goals });
    },
    onError: (err) => toast.error(err.message),
  });
  if (query.isPending) return <Skeleton className="h-44" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const goals = query.data;
  return (
    <>
      <TileHead title="Savings goals">
        <Button variant="quiet" size="sm" onClick={() => setAdding(true)}>
          <Plus /> New goal
        </Button>
      </TileHead>
      {goals.length === 0 ? (
        <button type="button" onClick={() => setAdding(true)} className="group flex w-full items-center gap-4 rounded-2xl border border-dashed border-line-strong p-5 text-left transition-colors hover:border-flow">
          <svg viewBox="0 0 60 60" className="size-14 shrink-0 transition-transform duration-700 group-hover:rotate-90" aria-hidden fill="none" stroke="#ff6a13" strokeWidth="4" strokeLinecap="round">
            <circle cx="30" cy="30" r="25" strokeDasharray="60 200" />
            <circle cx="30" cy="30" r="16" strokeDasharray="70 200" stroke="#ffb347" />
          </svg>
          <span>
            <span className="block font-medium">Save towards something</span>
            <span className="text-sm text-muted">Set an amount and a date, and see how you're doing.</span>
          </span>
        </button>
      ) : (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-4">
          <GoalRings goals={goals} />
          <ul className="grid min-w-52 flex-1 gap-3">
            {goals.map((g, i) => (
              <li key={g.id} className="group flex items-start gap-2.5">
                <span className="mt-1.5 size-2.5 shrink-0 rounded-[3px]" style={{ background: GOAL_COLORS[i] ?? "#5c5753" }} aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="flex justify-between gap-2 font-medium">
                    <span className="truncate">{g.name}</span>
                    <span className="tabular">{g.percent}%</span>
                  </p>
                  <p className="text-[13px] text-muted">
                    {formatCents(g.saved_cents)} of {formatCents(g.target_cents)}.{" "}
                    {g.percent >= 100 ? "Reached." : g.days_left > 0 ? `About ${formatCents(g.weekly_cents)} a week to go.` : "The date has passed."}
                  </p>
                </div>
                <Button variant="quiet" size="icon-sm" className="-mt-1" aria-label={`Remove the goal ${g.name}`} onClick={() => setRemoving(g)}>
                  <Trash2 />
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Dialog open={adding} onOpenChange={setAdding}>
        <DialogContent title="New savings goal">
          <GoalForm onDone={() => setAdding(false)} />
        </DialogContent>
      </Dialog>
      <ConfirmDialog open={removing !== null} onOpenChange={(o) => !o && setRemoving(null)} title={`Remove "${removing?.name}"?`} description="Only the goal goes. Your money isn't touched." confirmLabel="Remove goal" danger loading={remove.isPending} onConfirm={() => removing && remove.mutate(removing)} />
    </>
  );
}

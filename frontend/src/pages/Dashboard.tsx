import { ArrowLeftRight, Inbox, KeyRound, Plus, QrCode, ScanLine, Send } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { CashFlowChart, SpendingTrendChart } from "@/components/Charts";
import { EmptyState, ErrorState } from "@/components/States";
import { TopUpDialog } from "@/components/TopUpDialog";
import { TxnRow } from "@/components/TxnRow";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { useMe } from "@/lib/auth";
import { formatCents } from "@/lib/money";
import { useSummary } from "@/lib/queries";

function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="px-5 py-4">
      <p className="text-[13px] text-muted">{label}</p>
      <p className="mt-0.5 text-xl font-semibold tracking-[-0.01em]">{value}</p>
      {note && <p className="text-[13px] text-muted">{note}</p>}
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="grid gap-6" role="status" aria-label="Loading your dashboard">
      <Skeleton className="h-44 rounded-card" />
      <Skeleton className="h-24 rounded-card" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-80 rounded-card" />
        <Skeleton className="h-80 rounded-card" />
      </div>
    </div>
  );
}

export default function Dashboard() {
  const me = useMe();
  const summary = useSummary();
  const [topUpOpen, setTopUpOpen] = useState(false);

  if (summary.isPending) return <DashboardSkeleton />;
  if (summary.isError) return <ErrorState error={summary.error} onRetry={() => summary.refetch()} />;
  const s = summary.data;
  const firstName = me.full_name.replace(/\(.*?\)/, "").trim().split(" ")[0];

  return (
    <div className="grid gap-6">
      {!me.has_pin && (
        <div className="flex flex-wrap items-center gap-3 rounded-card border border-wait-mark/40 bg-wait-soft px-4 py-3">
          <KeyRound className="size-5 text-wait" aria-hidden />
          <p className="flex-1 text-[15px]">
            <span className="font-medium">Set a transaction PIN to send money.</span>{" "}
            <span className="text-muted">You'll confirm every payment with it.</span>
          </p>
          <Button asChild size="sm" variant="secondary">
            <Link to="/settings#pin">Set PIN</Link>
          </Button>
        </div>
      )}

      <Panel className="p-6 sm:p-8">
        <p className="text-muted">
          {greeting()}, {firstName}
        </p>
        <div className="mt-4 flex flex-wrap items-end justify-between gap-6">
          <div>
            <p className="text-sm text-muted">Available balance</p>
            <p className="text-[clamp(2.6rem,6vw,3.6rem)] leading-none font-semibold tracking-[-0.035em]">
              {formatCents(s.balance_cents)}
            </p>
            {s.held_cents > 0 && (
              <p className="mt-2 text-sm text-wait">
                {formatCents(s.held_cents)} held while the bank confirms{" "}
                <Link to="/transactions?status=UNKNOWN" className="underline underline-offset-2">
                  See which
                </Link>
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button asChild size="lg">
              <Link to="/send">
                <Send /> Send
              </Link>
            </Button>
            <Button asChild size="lg" variant="secondary">
              <Link to="/receive">
                <QrCode /> Receive
              </Link>
            </Button>
            <Button asChild size="lg" variant="secondary">
              <Link to="/scan">
                <ScanLine /> Scan and pay
              </Link>
            </Button>
            <Button size="lg" variant="secondary" onClick={() => setTopUpOpen(true)}>
              <Plus /> Add demo funds
            </Button>
            <Button asChild size="lg" variant="secondary">
              <Link to="/transactions">
                <ArrowLeftRight /> Transactions
              </Link>
            </Button>
          </div>
        </div>
      </Panel>

      <Panel className="grid grid-cols-2 divide-line max-md:[&>*:nth-child(-n+2)]:border-b max-md:[&>*:nth-child(odd)]:border-r md:grid-cols-4 md:divide-x">
        <Stat label="Money in" value={formatCents(s.received_cents)} note={s.topped_up_cents ? `plus ${formatCents(s.topped_up_cents)} demo funds` : "from other people"} />
        <Stat label="Money out" value={formatCents(s.sent_cents)} note="all time" />
        <Stat label="Spent this month" value={formatCents(s.month_spent_cents)} note={new Date().toLocaleDateString(undefined, { month: "long" })} />
        <Stat
          label="Payments sent"
          value={`${s.completed_count} completed`}
          note={[s.failed_count && `${s.failed_count} failed`, s.in_progress_count && `${s.in_progress_count} awaiting bank`].filter(Boolean).join(", ") || "none failed"}
        />
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <CashFlowChart months={s.months} />
        <SpendingTrendChart days={s.days} />
      </div>

      <Panel className="p-2 sm:p-3">
        <div className="flex items-center justify-between px-3 pt-2 pb-1">
          <h2 className="font-semibold">Recent activity</h2>
          <Button asChild variant="quiet" size="sm">
            <Link to="/transactions">
              <ArrowLeftRight /> All transactions
            </Link>
          </Button>
        </div>
        {s.recent.length ? (
          <ul>
            {s.recent.map((txn) => (
              <TxnRow key={txn.id} txn={txn} />
            ))}
          </ul>
        ) : (
          <EmptyState
            icon={Inbox}
            title="No payments yet"
            action={
              <Button onClick={() => setTopUpOpen(true)}>
                <Plus /> Add demo funds
              </Button>
            }
          >
            Add some demo funds, then send your first payment by handle or QR code.
          </EmptyState>
        )}
      </Panel>

      <TopUpDialog open={topUpOpen} onOpenChange={setTopUpOpen} />
    </div>
  );
}

import { AnimatePresence, LayoutGroup, motion } from "framer-motion";
import { KeyRound } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { CashFlowChart, SpendingTrendChart } from "@/components/Charts";
import { FeedTile, GoalsTile, HealthTile, InsightsTile, RecentTile, SecurityTile, SpendingTile, TileHead, WalletTile } from "@/components/dashboard/tiles";
import { ErrorState } from "@/components/States";
import { TopUpDialog } from "@/components/TopUpDialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/misc";
import { BalanceChart, RangeTabs } from "@/components/viz/BalanceChart";
import { ActivityHeatmap, MoneyFlow } from "@/components/viz/shapes";
import { useMe } from "@/lib/auth";
import { useActivity, useInsights, useSummary } from "@/lib/queries";
import { cn } from "@/lib/utils";

type View = "overview" | "flow" | "activity";
type TileId = "wallet" | "history" | "insights" | "spending" | "health" | "recent" | "goals" | "security" | "feed" | "heat" | "flow" | "cash" | "daily";

/** Each view arranges the same tiles differently, so a tile in both glides to its new place. */
const VIEWS: Record<View, [TileId, string][]> = {
  overview: [
    ["wallet", "lg:col-span-5"],
    ["history", "lg:col-span-7"],
    ["insights", "lg:col-span-4"],
    ["spending", "lg:col-span-5"],
    ["health", "lg:col-span-3"],
    ["recent", "lg:col-span-7 lg:row-span-2"],
    ["goals", "lg:col-span-5"],
    ["security", "lg:col-span-5"],
  ],
  flow: [
    ["flow", "lg:col-span-12"],
    ["spending", "lg:col-span-5"],
    ["cash", "lg:col-span-7"],
    ["daily", "lg:col-span-8"],
    ["insights", "lg:col-span-4"],
  ],
  activity: [
    ["feed", "lg:col-span-4 lg:row-span-2"],
    ["heat", "lg:col-span-8"],
    ["recent", "lg:col-span-8"],
    ["security", "lg:col-span-5"],
    ["goals", "lg:col-span-7"],
  ],
};
const VIEW_NAMES = [
  ["overview", "Overview"],
  ["flow", "Money flow"],
  ["activity", "Activity"],
] as const;
/** These draw their own panel. */
const BARE = new Set<TileId>(["cash", "daily"]);

function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

function FlowTile() {
  const query = useInsights("");
  return (
    <>
      <TileHead title={query.data ? `Where ${query.data.label}'s money went` : "Money flow"} />
      {query.isPending ? <Skeleton className="h-64" /> : query.isError ? <ErrorState error={query.error} onRetry={() => query.refetch()} /> : <MoneyFlow data={query.data} />}
    </>
  );
}

function HeatTile() {
  const query = useActivity();
  return (
    <>
      <TileHead title="Payments, day by day" />
      {query.isPending ? <Skeleton className="h-52" /> : query.isError ? <ErrorState error={query.error} onRetry={() => query.refetch()} /> : <ActivityHeatmap days={query.data} />}
    </>
  );
}

export default function Dashboard() {
  const me = useMe();
  const summary = useSummary();
  const [topUpOpen, setTopUpOpen] = useState(false);
  const [view, setView] = useState<View>("overview");

  if (summary.isPending)
    return (
      <div className="grid gap-4 lg:grid-cols-12" role="status" aria-label="Loading your dashboard">
        <Skeleton className="h-12 rounded-card lg:col-span-12" />
        <Skeleton className="h-[420px] rounded-card lg:col-span-5" />
        <Skeleton className="h-[420px] rounded-card lg:col-span-7" />
        <Skeleton className="h-72 rounded-card lg:col-span-4" />
        <Skeleton className="h-72 rounded-card lg:col-span-5" />
        <Skeleton className="h-72 rounded-card lg:col-span-3" />
      </div>
    );
  if (summary.isError) return <ErrorState error={summary.error} onRetry={() => summary.refetch()} />;
  const s = summary.data;
  const firstName = me.full_name.replace(/\(.*?\)/, "").trim().split(" ")[0];

  const tiles: Record<TileId, ReactNode> = {
    wallet: <WalletTile summary={s} onTopUp={() => setTopUpOpen(true)} />,
    history: <BalanceChart />,
    insights: <InsightsTile />,
    spending: <SpendingTile />,
    health: <HealthTile />,
    recent: <RecentTile summary={s} onTopUp={() => setTopUpOpen(true)} />,
    goals: <GoalsTile />,
    security: <SecurityTile />,
    feed: <FeedTile />,
    heat: <HeatTile />,
    flow: <FlowTile />,
    cash: <CashFlowChart months={s.months} />,
    daily: <SpendingTrendChart days={s.days} />,
  };

  return (
    <div className="grid gap-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-[clamp(1.9rem,3.6vw,2.6rem)] leading-[1.05] font-semibold tracking-[-0.03em]">
          {greeting()}, {firstName}
        </h1>
        <RangeTabs id="view" label="Dashboard view" value={view} options={VIEW_NAMES} onChange={setView} />
      </header>
      {!me.has_pin && (
        <div className="flex flex-wrap items-center gap-3 rounded-card border border-wait-mark/40 bg-wait-soft px-4 py-3">
          <KeyRound className="size-5 text-wait" aria-hidden />
          <p className="flex-1 text-[15px]">
            <span className="font-medium">Set a transaction PIN to send money.</span> <span className="text-muted">You'll confirm every payment with it.</span>
          </p>
          <Button asChild size="sm" variant="secondary">
            <Link to="/settings#pin">Set PIN</Link>
          </Button>
        </div>
      )}
      <LayoutGroup>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
          <AnimatePresence mode="popLayout" initial>
            {VIEWS[view].map(([id, span], i) => (
              <motion.div
                key={id}
                layout="position"
                initial={{ opacity: 0, y: 28 }}
                animate={{ opacity: 1, y: 0, transition: { delay: 0.05 * i, duration: 0.6, ease: [0.16, 1, 0.3, 1] } }}
                exit={{ opacity: 0, scale: 0.97, transition: { duration: 0.16 } }}
                transition={{ layout: { type: "spring", stiffness: 210, damping: 28 } }}
                className={cn("min-w-0", span, BARE.has(id) ? "*:h-full" : "plate lit rounded-[22px] p-5", id === "wallet" && "bg-none! bg-transparent! border-transparent! p-0! shadow-none!")}
              >
                {tiles[id]}
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      </LayoutGroup>
      <TopUpDialog open={topUpOpen} onOpenChange={setTopUpOpen} />
    </div>
  );
}

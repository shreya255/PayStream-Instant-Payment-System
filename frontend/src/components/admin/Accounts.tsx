import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, RotateCcw, Store, UserX } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Stat } from "@/components/Stat";
import { EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import { keys } from "@/lib/queries";
import type { AdminMerchant, AdminOverview, AdminUser, SystemStatus } from "@/lib/types";

const BASE = "/api/v1/admin";

export function OverviewTab() {
  const overview = useQuery({ queryKey: [...keys.admin, "overview"], queryFn: () => api<AdminOverview>(`${BASE}/overview`), refetchInterval: 30_000 });
  const system = useQuery({ queryKey: [...keys.admin, "system"], queryFn: () => api<SystemStatus>(`${BASE}/system`), refetchInterval: 30_000 });
  if (overview.isPending) return <Skeleton className="h-64 rounded-card" role="status" aria-label="Loading overview" />;
  if (overview.isError) return <Panel><ErrorState error={overview.error} onRetry={() => overview.refetch()} /></Panel>;
  const o = overview.data;
  const s = system.data;
  const failing = s ? Object.entries(s.jobs).filter(([, j]) => j.failures_today > 0).map(([n]) => n.replaceAll("_", " ")) : [];
  const healthy = s && s.store !== "down" && failing.length === 0 && s.dead_letters_open === 0;
  const review = o.reconciliation.needs_review ?? 0;
  return (
    <div className="grid grid-cols-1 gap-8">
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-[1.2fr_1fr]">
        <div>
          <h2 className="text-muted">Completed payment volume</h2>
          <p className="display tabular text-[clamp(2.6rem,7vw,4.6rem)] leading-none font-semibold">{formatCents(o.volume_cents)}</p>
          <p className="mt-3 text-sm text-muted">Simulated money, all time. Demo top-ups and business settlements aren't counted.</p>
        </div>
        <Panel className="p-5">
          <h2 className="font-semibold">System health</h2>
          {system.isError ? (
            <p className="mt-1 text-sm text-risk">Couldn't read the system status.</p>
          ) : !s ? (
            <Skeleton className="mt-3 h-10" />
          ) : (
            <>
              <p className={healthy ? "mt-1 text-ok" : "mt-1 text-risk"}>{healthy ? "Everything is answering" : "Something needs attention"}</p>
              <p className="mt-1 text-sm text-muted">
                Database {s.database}, cache {s.store}, events through {s.event_bus}.
                {failing.length > 0 && ` Jobs that failed today: ${failing.join(", ")}.`}
                {s.dead_letters_open > 0 && ` ${s.dead_letters_open} failed event deliveries.`}
              </p>
            </>
          )}
          <Link to="?tab=system" className="mt-3 inline-block text-sm text-flow hover:underline">See details</Link>
        </Panel>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">Payments</h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Successful" value={o.completed.toLocaleString()} />
          <Stat label="Failed or returned" value={o.failed.toLocaleString()} />
          <Stat label="In progress" value={o.pending} tone={o.pending ? "wait" : undefined} />
          <Stat label="Refunded" value={o.refunded} />
        </div>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">People and businesses</h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Users" value={o.users} />
          <Stat label="Wallets active in 30 days" value={`${o.active_wallets} of ${o.wallets}`} />
          <Stat label="Businesses" value={o.merchants} />
          <Stat label="Suspended" value={o.suspended_users + o.suspended_merchants} tone={o.suspended_users + o.suspended_merchants ? "risk" : undefined} />
        </div>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">Needs a look</h2>
        <ul className="grid gap-2 text-[15px]">
          {[
            [o.fraud_waiting, "held by the security check", "/fraud"],
            [o.fraud_alerts, "flagged as risky, all time", "/fraud"],
            [review, "the bank can't confirm", "?tab=reconciliation"],
            [o.webhooks_failed, "business webhooks given up on", "?tab=businesses"],
          ].map(([n, text, to]) => (
            <li key={text as string}>
              <Link to={to as string} className="flex items-baseline gap-4 rounded-xl bg-surface-2 px-4 py-3 hover:bg-surface-3">
                <span className="tabular w-10 text-xl font-semibold">{n}</span> {text}
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

interface Target {
  name: string;
  url: string;
  suspend: boolean;
  effect: string;
}

/** Suspending and reinstating both need a reason, which goes in the audit log. */
function ReasonDialog({ target, onClose }: { target: Target | null; onClose: () => void }) {
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const act = useMutation({
    mutationFn: () => api(target!.url, { method: "POST", body: { reason: reason.trim() } }),
    onSuccess: () => {
      toast.success(`${target!.name} is ${target!.suspend ? "suspended" : "active again"}.`);
      setReason("");
      onClose();
      return client.invalidateQueries({ queryKey: keys.admin });
    },
    onError: (e) => toast.error(e.message),
  });
  return (
    <Dialog open={target !== null} onOpenChange={(o) => !o && !act.isPending && onClose()}>
      <DialogContent title={`${target?.suspend ? "Suspend" : "Reinstate"} ${target?.name ?? ""}`} description={target?.effect}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim().length >= 5) act.mutate();
          }}
        >
          <Field label="Reason" hint="At least 5 characters. Saved in the audit log.">{(a) => <Textarea {...a} autoFocus maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
          <Button type="submit" variant={target?.suspend ? "danger" : "primary"} loading={act.isPending} disabled={reason.trim().length < 5}>{target?.suspend ? "Suspend" : "Reinstate"}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const cell = "px-4 py-3";

export function PeopleTab() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<Target | null>(null);
  const params = new URLSearchParams({ page: String(page) });
  const text = useDeferredValue(q.trim());
  if (text) params.set("q", text);
  if (status) params.set("status", status);
  const query = useQuery({
    queryKey: [...keys.admin, "users", params.toString()],
    queryFn: () => api<{ items: AdminUser[]; total: number; page_size: number }>(`${BASE}/users?${params}`),
    placeholderData: (p) => p,
  });
  const pages = query.data ? Math.max(1, Math.ceil(query.data.total / query.data.page_size)) : 1;
  return (
    <div className="grid grid-cols-1 gap-4">
      <div className="flex flex-wrap gap-4">
        <Field label="Find someone" className="min-w-0 flex-1 basis-60">{(a) => <Input {...a} type="search" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Name, email or @handle" />}</Field>
        <Field label="Show" className="w-40">
          {(a) => (
            <Select {...a} value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
              <option value="">Everyone</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
            </Select>
          )}
        </Field>
      </div>
      <Panel className="overflow-x-auto">
        {query.isPending ? (
          <Skeleton className="m-4 h-40" />
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : query.data.items.length === 0 ? (
          <EmptyState icon={UserX} title="Nobody matches" />
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                {["Person", "Role", "Balance", "Joined", "Status"].map((h) => <th key={h} className="px-4 py-2 font-normal">{h}</th>)}
                <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((u) => (
                <tr key={u.id} className="border-b border-line last:border-0">
                  <td className={cell}>
                    <span className="block font-medium">{u.full_name}</span>
                    <span className="text-[13px] text-muted">{u.email}{u.handle && `, @${u.handle}`}</span>
                  </td>
                  <td className={cell}>{u.role.replaceAll("_", " ")}</td>
                  <td className={`${cell} tabular`}>{formatCents(u.balance_cents)}</td>
                  <td className={`${cell} whitespace-nowrap`}>{formatWhen(u.created_at)}</td>
                  <td className={cell}>{u.suspended_at ? <span className="text-risk" title={u.suspended_reason ?? undefined}>Suspended</span> : "Active"}</td>
                  <td className={`${cell} text-right`}>
                    {u.can_suspend && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() =>
                          setTarget({
                            name: u.full_name,
                            url: `${BASE}/users/${u.id}/${u.suspended_at ? "reinstate" : "suspend"}`,
                            suspend: !u.suspended_at,
                            effect: u.suspended_at ? "They can sign in and pay again." : "Signs them out everywhere and stops payments from and to them. Payments already at the bank still finish.",
                          })
                        }
                      >
                        {u.suspended_at ? <RotateCcw /> : <Ban />} {u.suspended_at ? "Reinstate" : "Suspend"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      {pages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted">
          <Button size="sm" variant="secondary" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span className="tabular">Page {page} of {pages}</span>
          <Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </div>
      )}
      <ReasonDialog target={target} onClose={() => setTarget(null)} />
    </div>
  );
}

export function BusinessesTab() {
  const [target, setTarget] = useState<Target | null>(null);
  const query = useQuery({ queryKey: [...keys.admin, "merchants"], queryFn: () => api<AdminMerchant[]>(`${BASE}/merchants`) });
  if (query.isPending) return <Skeleton className="h-64 rounded-card" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  return (
    <Panel className="overflow-x-auto">
      {query.data.length === 0 ? (
        <EmptyState icon={Store} title="No businesses yet" />
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-muted">
            <tr className="border-b border-line">
              {["Business", "Owner", "Sales", "Balance", "Status"].map((h) => <th key={h} className="px-4 py-2 font-normal">{h}</th>)}
              <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {query.data.map((m) => (
              <tr key={m.id} className="border-b border-line last:border-0">
                <td className={cell}>
                  <span className="block font-medium">{m.name}</span>
                  <span className="text-[13px] text-muted">@{m.handle}, {m.category?.replaceAll("_", " ")}</span>
                </td>
                <td className={cell}>{m.owner_email}</td>
                <td className={`${cell} tabular whitespace-nowrap`}>{m.sales}, {formatCents(m.sales_cents)}</td>
                <td className={`${cell} tabular`}>{formatCents(m.balance_cents)}</td>
                <td className={cell}>{m.status === "suspended" ? <span className="text-risk">Suspended</span> : "Active"}</td>
                <td className={`${cell} text-right`}>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      setTarget({
                        name: m.name,
                        url: `${BASE}/merchants/${m.id}/${m.status === "suspended" ? "reinstate" : "suspend"}`,
                        suspend: m.status !== "suspended",
                        effect: m.status === "suspended" ? "It can take payments and settle again." : "It takes no payments, its keys stop working and its money stays in its wallet. Refunds still work.",
                      })
                    }
                  >
                    {m.status === "suspended" ? <RotateCcw /> : <Ban />} {m.status === "suspended" ? "Reinstate" : "Suspend"}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ReasonDialog target={target} onClose={() => setTarget(null)} />
    </Panel>
  );
}

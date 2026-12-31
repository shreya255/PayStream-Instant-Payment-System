import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Link2, Receipt, Store, Undo2, Wallet } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { CopyButton } from "@/components/Copy";
import { PageTabs } from "@/components/PageTabs";
import { PinDialog } from "@/components/PinDialog";
import { SalesChart } from "@/components/SalesChart";
import { Stat } from "@/components/Stat";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { StatusBadge } from "@/components/Status";
import { TxnRow } from "@/components/TxnRow";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { Panel, Skeleton, Switch } from "@/components/ui/misc";
import { ApiError, api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { centsToInput, formatCents, parseAmount } from "@/lib/money";
import { keys, useInvalidateMoney, useMerchant } from "@/lib/queries";
import type { Merchant, MerchantFigures, MerchantPayments, PaymentLink, Txn, TxnPage } from "@/lib/types";
import { newKey } from "@/lib/utils";

const CATEGORIES: [string, string][] = [
  ["shopping", "Shopping"],
  ["food_drink", "Food and drink"],
  ["groceries", "Groceries"],
  ["travel", "Travel"],
  ["electronics", "Electronics"],
  ["gaming", "Gaming"],
  ["gift_cards", "Gift cards"],
  ["utilities", "Utilities"],
];
const URL_ = "/api/v1/merchant";
const fieldsOf = (err: Error | null) => (err instanceof ApiError ? err.fields : {});

function Block({ label }: { label: string }) {
  return <Skeleton className="h-64 rounded-card" role="status" aria-label={label} />;
}

function Register() {
  const client = useQueryClient();
  const [form, setForm] = useState({ name: "", handle: "", category: "shopping", website: "", support_email: "" });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const save = useMutation({
    mutationFn: () => api<Merchant>(URL_, { method: "POST", body: { ...form, handle: form.handle.replace(/^@/, "").toLowerCase(), website: form.website || null, support_email: form.support_email || null } }),
    onSuccess: (m) => {
      toast.success(`${m.name} is open.`);
      void client.invalidateQueries({ queryKey: keys.merchant });
    },
  });
  const errors = fieldsOf(save.error);
  return (
    <div className="grid items-start gap-8 lg:grid-cols-[1fr_1.1fr]">
      <div>
        <h1 className="display text-[clamp(2.2rem,5vw,3.6rem)] leading-[1.02] font-semibold text-balance">Take payments for your business</h1>
        <p className="mt-4 max-w-prose text-lg text-muted">
          Open a business wallet, share a payment link or connect your site through the API, then settle what you earn into your own wallet.
        </p>
        <p className="mt-4 max-w-prose text-muted">This is a sandbox: sales use simulated money, and nothing about the business is verified.</p>
      </div>
      <Panel className="p-6">
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Business name" error={errors.name}>{(a) => <Input {...a} required maxLength={100} value={form.name} onChange={set("name")} />}</Field>
          <Field label="Handle" hint="Customers can pay this handle directly. It can't be changed later." error={errors.handle}>
            {(a) => <Input {...a} required value={form.handle} onChange={set("handle")} placeholder="beanthere" autoCapitalize="none" />}
          </Field>
          <Field label="Category" error={errors.category}>
            {(a) => (
              <Select {...a} value={form.category} onChange={set("category")}>
                {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Website (optional)" error={errors.website}>{(a) => <Input {...a} type="url" value={form.website} onChange={set("website")} placeholder="https://" />}</Field>
          <Field label="Support email (optional)" hint="Shown to customers at checkout." error={errors.support_email}>
            {(a) => <Input {...a} type="email" value={form.support_email} onChange={set("support_email")} />}
          </Field>
          {save.error && Object.keys(errors).length === 0 && <p role="alert" className="text-sm text-risk">{save.error.message}</p>}
          <Button type="submit" size="lg" loading={save.isPending}>Open business account</Button>
        </form>
      </Panel>
    </div>
  );
}

function Overview() {
  const [days, setDays] = useState(30);
  const figures = useQuery({
    queryKey: [...keys.merchant, "figures", days],
    queryFn: () => api<MerchantFigures>(`${URL_}/figures?days=${days}`),
    placeholderData: (p) => p,
  });
  if (figures.isPending) return <Block label="Loading figures" />;
  if (figures.isError) return <Panel><ErrorState error={figures.error} onRetry={() => figures.refetch()} /></Panel>;
  const f = figures.data;
  return (
    <div className="grid grid-cols-1 gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-muted">Ready to settle</p>
          <p className="display tabular text-[clamp(2.6rem,7vw,4.4rem)] leading-none font-semibold">{formatCents(f.available_cents)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Select aria-label="Period" className="w-36" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </Select>
          <Button asChild><Link to="?tab=settlements"><Wallet /> Settle</Link></Button>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[2fr_1fr]">
        <SalesChart figures={f} />
        <div className="grid grid-cols-2 content-start gap-3 lg:grid-cols-1">
          <Stat label="Sales" value={f.sales} />
          <Stat label="Average sale" value={f.average_cents === null ? "None yet" : formatCents(f.average_cents)} />
          <Stat label="Refunded" value={formatCents(f.refunded_cents)} />
          <Stat label="Failed tries" value={f.failed} />
          <Stat label="Waiting on the bank" value={f.pending} tone={f.pending ? "wait" : undefined} />
        </div>
      </div>
      <p className="text-sm text-muted">
        Checkouts started in this period: <span className="tabular text-ink">{Object.values(f.checkouts).reduce((a, b) => a + b, 0)}</span>, of which{" "}
        <span className="tabular text-ink">{f.checkouts.succeeded + f.checkouts.refunded}</span> were paid and{" "}
        <span className="tabular text-ink">{f.checkouts.requires_payment}</span> are still open or were left unpaid. All money is simulated.
      </p>
    </div>
  );
}

function Payments() {
  const [page, setPage] = useState(1);
  const [refunding, setRefunding] = useState<Txn | null>(null);
  const client = useQueryClient();
  const invalidate = useInvalidateMoney();
  const query = useQuery({
    queryKey: [...keys.merchant, "payments", page],
    queryFn: () => api<MerchantPayments>(`${URL_}/payments?page=${page}`),
    placeholderData: (p) => p,
  });
  const refund = useMutation({
    mutationFn: (pin: string) => api<Txn>(`${URL_}/payments/${refunding!.id}/refund`, { method: "POST", body: { pin } }),
    onSuccess: (t) => {
      toast.success(t.status === "REFUNDED" ? "Refunded in full." : "Refund started. It finishes when the bank confirms.");
      setRefunding(null);
      void client.invalidateQueries({ queryKey: keys.merchant });
      void invalidate();
    },
  });
  if (query.isPending) return <Block label="Loading payments" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  const { items, total, page_size } = query.data;
  const pages = Math.max(1, Math.ceil(total / page_size));
  return (
    <>
      <Panel>
        {items.length === 0 ? (
          <EmptyState icon={Receipt} title="No payments yet">Payments through your links, your checkout and straight to your handle show up here.</EmptyState>
        ) : (
          <ul>
            {items.map(({ transaction: t, order_ref }) => (
              <li key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 last:border-0">
                <div className="min-w-0 flex-1 basis-48">
                  <p className="truncate font-medium">{t.counterparty.name}</p>
                  <p className="text-[13px] text-muted">
                    <span className="tabular">{t.reference}</span>, {formatDateTime(t.created_at)}
                    {order_ref && `, order ${order_ref}`}
                  </p>
                  {t.description && <p className="truncate text-[13px] text-muted">{t.description}</p>}
                </div>
                <StatusBadge status={t.status} />
                <span className="tabular w-24 text-right font-semibold">{formatCents(t.amount_cents)}</span>
                {t.can_refund && (
                  <Button size="sm" variant="secondary" onClick={() => setRefunding(t)}><Undo2 /> Refund</Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {pages > 1 && (
        <div className="mt-4 flex items-center justify-between gap-3 text-sm text-muted">
          <Button size="sm" variant="secondary" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>Newer</Button>
          <span className="tabular">Page {page} of {pages}</span>
          <Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Older</Button>
        </div>
      )}
      <PinDialog
        open={refunding !== null}
        onOpenChange={(o) => {
          if (!o) {
            setRefunding(null);
            refund.reset();
          }
        }}
        pending={refund.isPending}
        error={refund.error?.message ?? null}
        description={refunding ? `Give ${refunding.counterparty.name} back ${formatCents(refunding.amount_cents)}, the full amount.` : ""}
        confirmLabel="Refund in full"
        onSubmit={(pin) => refund.mutate(pin)}
      />
    </>
  );
}

function Links() {
  const client = useQueryClient();
  const [title, setTitle] = useState("");
  const [amount, setAmount] = useState("");
  const cents = parseAmount(amount);
  const query = useQuery({ queryKey: [...keys.merchant, "links"], queryFn: () => api<PaymentLink[]>(`${URL_}/links`) });
  const done = () => client.invalidateQueries({ queryKey: [...keys.merchant, "links"] });
  const create = useMutation({
    mutationFn: () => api<PaymentLink>(`${URL_}/links`, { method: "POST", body: { title: title.trim(), amount_cents: cents } }),
    onSuccess: () => {
      setTitle("");
      setAmount("");
      toast.success("Link created. Copy it from the list.");
      return done();
    },
    onError: (e) => toast.error(e.message),
  });
  const toggle = useMutation({
    mutationFn: (l: PaymentLink) => api(`${URL_}/links/${l.id}`, { method: "PATCH", body: { active: !l.active } }),
    onSettled: done,
    onError: (e) => toast.error(e.message),
  });
  return (
    <div className="grid grid-cols-1 gap-6">
      <Panel className="p-5">
        <form
          className="grid items-end gap-4 sm:grid-cols-[1fr_10rem_auto]"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (title.trim() && cents) create.mutate();
          }}
        >
          <Field label="What is it for?">{(a) => <Input {...a} value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} placeholder="Coffee tasting class" />}</Field>
          <Field label="Amount">{(a) => <Input {...a} value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} placeholder="30.00" />}</Field>
          <Button type="submit" loading={create.isPending} disabled={!title.trim() || !cents}><Link2 /> Create link</Button>
        </form>
      </Panel>
      {query.isPending ? (
        <Block label="Loading links" />
      ) : query.isError ? (
        <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>
      ) : (
        <Panel>
          {query.data.length === 0 ? (
            <EmptyState icon={Link2} title="No payment links yet">One link can be paid by any number of customers.</EmptyState>
          ) : (
            <ul>
              {query.data.map((l) => (
                <li key={l.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-line px-4 py-3 last:border-0">
                  <div className="min-w-0 flex-1 basis-52">
                    <p className="truncate font-medium">{l.title}</p>
                    <p className="text-[13px] text-muted">
                      <span className="tabular">{formatCents(l.amount_cents)}</span>, paid {l.paid_count} {l.paid_count === 1 ? "time" : "times"}
                    </p>
                  </div>
                  <CopyButton text={l.url} label="Copy link" />
                  <Button asChild size="sm" variant="quiet"><Link to={`/l/${l.id}`}><ExternalLink /> Open</Link></Button>
                  <label className="flex items-center gap-2 text-sm text-muted">
                    {l.active ? "On" : "Off"}
                    <Switch checked={l.active} disabled={toggle.isPending} onCheckedChange={() => toggle.mutate(l)} aria-label={`Accept payments through ${l.title}`} />
                  </label>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}
    </div>
  );
}

function Settlements() {
  const invalidate = useInvalidateMoney();
  const figures = useQuery({ queryKey: [...keys.merchant, "figures", 30], queryFn: () => api<MerchantFigures>(`${URL_}/figures?days=30`) });
  const past = useQuery({ queryKey: [...keys.merchant, "settlements"], queryFn: () => api<TxnPage>(`${URL_}/settlements`) });
  const [amount, setAmount] = useState("");
  const [asking, setAsking] = useState(false);
  const attempt = useRef(newKey()); // one key per settlement, kept for its retries
  const cents = parseAmount(amount);
  const available = figures.data?.available_cents ?? 0;
  const settle = useMutation({
    mutationFn: (pin: string) => api<Txn>(`${URL_}/settlements`, { method: "POST", body: { amount_cents: cents, pin }, idempotencyKey: attempt.current }),
    onSuccess: (t) => {
      toast.success(`${formatCents(t.amount_cents)} is in your wallet.`);
      attempt.current = newKey();
      setAmount("");
      setAsking(false);
      void invalidate();
    },
  });
  const tooMuch = cents !== null && cents > available;
  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[1fr_1.4fr]">
      <Panel className="p-5">
        <h2 className="font-semibold">Move sales to your wallet</h2>
        <p className="mt-1 text-sm text-muted">
          <span className="tabular text-ink">{formatCents(available)}</span> is ready. Keep enough back for refunds: those are paid from the business wallet.
        </p>
        <form
          className="mt-4 grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (cents && !tooMuch) setAsking(true);
          }}
        >
          <Field label="Amount" error={tooMuch ? "That's more than the business wallet holds." : undefined}>
            {(a) => (
              <div className="flex gap-2">
                <Input
                  {...a}
                  value={amount}
                  inputMode="decimal"
                  placeholder="0.00"
                  onChange={(e) => {
                    setAmount(e.target.value);
                    attempt.current = newKey();
                  }}
                />
                <Button type="button" variant="secondary" disabled={!available} onClick={() => { setAmount(centsToInput(available)); attempt.current = newKey(); }}>All</Button>
              </div>
            )}
          </Field>
          <Button type="submit" disabled={!cents || tooMuch}>Settle to my wallet</Button>
        </form>
      </Panel>
      <Panel className="p-2">
        {past.isPending ? (
          <Skeleton className="m-3 h-40" />
        ) : past.isError ? (
          <ErrorState error={past.error} onRetry={() => past.refetch()} />
        ) : past.data.items.length === 0 ? (
          <EmptyState icon={Wallet} title="No settlements yet">Each one moves money from the business wallet to yours and is recorded here.</EmptyState>
        ) : (
          <ul>{past.data.items.map((t) => <TxnRow key={t.id} txn={t} />)}</ul>
        )}
      </Panel>
      <PinDialog
        open={asking}
        onOpenChange={(o) => {
          setAsking(o);
          if (!o) settle.reset();
        }}
        pending={settle.isPending}
        error={settle.error?.message ?? null}
        description={`Move ${formatCents(cents ?? 0)} from the business wallet to your own.`}
        confirmLabel="Settle"
        onSubmit={(pin) => settle.mutate(pin)}
      />
    </div>
  );
}

function Profile() {
  const { data: m } = useMerchant();
  return m ? <ProfileForm key={m.id} merchant={m} /> : null;
}

function ProfileForm({ merchant }: { merchant: Merchant }) {
  const client = useQueryClient();
  const [name, setName] = useState(merchant.name);
  const [website, setWebsite] = useState(merchant.website ?? "");
  const [email, setEmail] = useState(merchant.support_email ?? "");
  const save = useMutation({
    mutationFn: () => api<Merchant>(URL_, { method: "PATCH", body: { name: name.trim(), website: website || null, support_email: email || null } }),
    onSuccess: () => {
      toast.success("Profile saved.");
      return client.invalidateQueries({ queryKey: keys.merchant });
    },
  });
  const errors = fieldsOf(save.error);
  return (
    <Panel className="max-w-xl p-6">
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="Business name" error={errors.name}>{(a) => <Input {...a} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Website" error={errors.website}>{(a) => <Input {...a} type="url" value={website} onChange={(e) => setWebsite(e.target.value)} />}</Field>
        <Field label="Support email" hint="Shown to customers at checkout." error={errors.support_email}>{(a) => <Input {...a} type="email" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        <p className="text-sm text-muted">
          @{merchant.handle}, {CATEGORIES.find(([v]) => v === merchant.category)?.[1] ?? merchant.category}, open since {formatDateTime(merchant.created_at)}
        </p>
        {save.error && Object.keys(errors).length === 0 && <p role="alert" className="text-sm text-risk">{save.error.message}</p>}
        <Button type="submit" className="justify-self-start" loading={save.isPending}>Save changes</Button>
      </form>
    </Panel>
  );
}

const TABS = [
  { id: "overview", label: "Overview", body: Overview },
  { id: "payments", label: "Payments", body: Payments },
  { id: "links", label: "Payment links", body: Links },
  { id: "settlements", label: "Settlements", body: Settlements },
  { id: "profile", label: "Profile", body: Profile },
];

export default function Business() {
  const merchant = useMerchant();
  if (merchant.isPending) return <Block label="Loading your business" />;
  if (merchant.isError) return <Panel><ErrorState error={merchant.error} onRetry={() => merchant.refetch()} /></Panel>;
  if (merchant.data === null) return <Register />;
  return (
    <div>
      <PageHeader
        title={merchant.data.name}
        description={`@${merchant.data.handle}. A sandbox business: every sale uses simulated money.`}
        actions={<Button asChild variant="secondary"><Link to="/developers">Connect your site</Link></Button>}
      />
      {merchant.data.status === "suspended" && (
        <p role="alert" className="mb-6 flex items-center gap-3 rounded-xl bg-risk-soft px-4 py-3 text-risk">
          <Store className="size-5 shrink-0" aria-hidden /> This business is suspended. It can't take payments or settle, but you can still refund customers.
        </p>
      )}
      <PageTabs tabs={TABS} label="Business sections" />
    </div>
  );
}

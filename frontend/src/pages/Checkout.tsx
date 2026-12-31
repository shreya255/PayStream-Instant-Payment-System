import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, Clock3, Link2Off, Store } from "lucide-react";
import { type ReactNode, useRef } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { Ambient } from "@/components/fx/Ambient";
import { Logo } from "@/components/Logo";
import { PinForm } from "@/components/PinDialog";
import { ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/misc";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCents } from "@/lib/money";
import { keys, useInvalidateMoney, useWallet } from "@/lib/queries";
import type { Checkout as CheckoutData, PublicLink, Txn } from "@/lib/types";
import { cn, newKey } from "@/lib/utils";

/** What you're paying for on one side, how you pay on the other. */
function Frame({ order, children }: { order?: ReactNode; children: ReactNode }) {
  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr_auto]">
      <Ambient />
      <header className="flex items-center justify-between gap-4 px-5 py-5 sm:px-10">
        <Link to="/" aria-label="PayStream AI home">
          <Logo />
        </Link>
        <span className="rounded-full border border-amber/50 px-3 py-1 text-[13px] font-medium text-amber">Test mode</span>
      </header>
      <main className={cn("mx-auto grid w-full items-center gap-8 px-5 pb-10 sm:px-10", order ? "max-w-[980px] md:grid-cols-[1.1fr_1fr] md:gap-16" : "max-w-[460px]")}>
        {order}
        <section className="plate lit rounded-card p-6 sm:p-8">{children}</section>
      </main>
      <p className="px-5 pb-6 text-center text-[13px] text-muted">Simulated payment. No real money moves, and PayStream never asks for a card number.</p>
    </div>
  );
}

function Order({ name, handle, cents, what }: { name: string; handle: string; cents: number; what: string | null }) {
  return (
    <section>
      <p className="flex items-center gap-3">
        <span className="grid size-11 place-items-center rounded-[13px] bg-flow-soft text-flow" aria-hidden>
          <Store className="size-5" />
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium">{name}</span>
          <span className="block text-[13px] text-muted">@{handle}</span>
        </span>
      </p>
      <h1 className="display tabular mt-6 text-[clamp(2.8rem,9vw,5rem)] leading-none font-semibold">{formatCents(cents)}</h1>
      {what && <p className="mt-4 max-w-prose text-lg text-muted [overflow-wrap:anywhere]">{what}</p>}
    </section>
  );
}

function Outcome({ icon: Icon, tone, title, children, actions }: { icon: typeof Check; tone: "ok" | "wait" | "risk"; title: string; children: ReactNode; actions?: ReactNode }) {
  const color = { ok: "bg-ok-soft text-ok", wait: "bg-wait-soft text-wait", risk: "bg-risk-soft text-risk" }[tone];
  return (
    <div className="grid justify-items-start gap-4" role="status">
      <span className={cn("grid size-12 place-items-center rounded-full", color)} aria-hidden>
        <Icon className="size-6" />
      </span>
      <div>
        <h2 className="text-xl font-semibold">{title}</h2>
        <div className="mt-1 text-muted">{children}</div>
      </div>
      {actions}
    </div>
  );
}

/** Leaving PayStream is always a click, and the button says where it goes. */
function Leave({ url, label }: { url: string; label: string }) {
  let host: string;
  try {
    const parsed = new URL(url);
    if (!["http:", "https:"].includes(parsed.protocol)) return null;
    host = parsed.host;
  } catch {
    return null;
  }
  return (
    <Button asChild variant="secondary">
      <a href={url} rel="noreferrer">
        {label} {host} <ArrowUpRight />
      </a>
    </Button>
  );
}

function SignIn() {
  const { pathname } = useLocation();
  const next = encodeURIComponent(pathname);
  return (
    <div className="grid gap-5">
      <div>
        <h2 className="text-xl font-semibold">Sign in to pay</h2>
        <p className="mt-1 text-muted">You pay from your PayStream wallet, then come straight back here.</p>
      </div>
      <Button asChild size="lg">
        <Link to={`/login?next=${next}`}>Sign in</Link>
      </Button>
      <Button asChild variant="secondary" size="lg">
        <Link to={`/register?next=${next}`}>Create an account</Link>
      </Button>
    </div>
  );
}

function PayPanel({ checkout }: { checkout: CheckoutData }) {
  const { user } = useAuth();
  const wallet = useWallet();
  const client = useQueryClient();
  const refreshMoney = useInvalidateMoney();
  const pay = useMutation({
    mutationFn: (pin: string) => api<Txn>(`/api/v1/checkout/${checkout.id}/pay`, { method: "POST", body: { pin } }),
    onSettled: () => {
      void refreshMoney();
      return client.invalidateQueries({ queryKey: keys.checkout(checkout.id) });
    },
  });
  if (user && !user.has_pin)
    return (
      <div className="grid gap-4">
        <h2 className="text-xl font-semibold">Set a PIN first</h2>
        <p className="text-muted">Every payment needs your transaction PIN. Set one in Settings, then open this checkout again.</p>
        <Button asChild>
          <Link to="/settings">Open Settings</Link>
        </Button>
      </div>
    );
  const short = wallet.data && wallet.data.balance_cents < checkout.amount_cents;
  return (
    <div className="grid gap-5">
      <div>
        <h2 className="text-xl font-semibold">Pay from your wallet</h2>
        <p className="mt-1 text-muted">
          @{user?.handle} has {wallet.data ? <span className="tabular">{formatCents(wallet.data.balance_cents)}</span> : "…"} available.
        </p>
      </div>
      {checkout.last_error && !pay.isPending && (
        <p role="alert" className="rounded-[10px] bg-risk-soft px-3 py-2.5 text-sm text-risk">
          The last try didn't go through, and the money was returned. You can try again.
        </p>
      )}
      {short ? (
        <p role="alert" className="rounded-[10px] bg-wait-soft px-3 py-2.5 text-sm text-wait">
          Your balance is too low for this payment. <Link to="/dashboard" className="font-medium underline">Add demo funds</Link>
        </p>
      ) : (
        <PinForm pending={pay.isPending} error={pay.error?.message ?? null} confirmLabel={`Pay ${formatCents(checkout.amount_cents)}`} onSubmit={(pin) => pay.mutate(pin)} />
      )}
      {checkout.cancel_url && <Leave url={checkout.cancel_url} label="Cancel and return to" />}
    </div>
  );
}

function Waiting() {
  return <Skeleton className="h-72 rounded-card" role="status" aria-label="Loading checkout" />;
}

function Missing({ error, retry }: { error: Error; retry: () => void }) {
  if (error instanceof ApiError && error.status === 404)
    return (
      <Outcome icon={Link2Off} tone="risk" title="This page doesn't exist">
        Check the link, or ask the business for a new one.
      </Outcome>
    );
  return <ErrorState error={error} onRetry={retry} />;
}

export function Checkout() {
  const { id = "" } = useParams();
  const { status } = useAuth();
  const query = useQuery({
    queryKey: keys.checkout(id),
    queryFn: () => api<CheckoutData>(`/api/v1/checkout/${encodeURIComponent(id)}`),
    retry: false,
    refetchInterval: (q) => (q.state.data?.status === "processing" ? 3000 : false),
  });
  if (query.isPending || status === "loading") return <Frame><Waiting /></Frame>;
  if (query.isError) return <Frame><Missing error={query.error} retry={() => query.refetch()} /></Frame>;
  const c = query.data;
  const contact = c.support_email && (
    <>
      {" "}Questions? <a className="text-flow hover:underline" href={`mailto:${c.support_email}`}>{c.support_email}</a>
    </>
  );
  let body: ReactNode;
  if (c.status === "succeeded")
    body = (
      <Outcome icon={Check} tone="ok" title="Paid" actions={c.success_url && <Leave url={c.success_url} label="Return to" />}>
        {c.merchant_name} has your payment.{contact}
      </Outcome>
    );
  else if (c.status === "refunded")
    body = <Outcome icon={Check} tone="wait" title="Refunded">{c.merchant_name} gave this payment back.{contact}</Outcome>;
  else if (c.status === "processing")
    body = (
      <Outcome icon={Clock3} tone="wait" title="Not confirmed yet">
        The money is reserved, but the payment isn't final. Don't pay again: this page updates by itself.{contact}
      </Outcome>
    );
  else if (c.status === "canceled" || c.expired)
    body = (
      <Outcome icon={Link2Off} tone="risk" title={c.expired ? "This checkout has expired" : "This checkout was cancelled"} actions={c.cancel_url && <Leave url={c.cancel_url} label="Return to" />}>
        Nothing was charged. Start again from the shop.
      </Outcome>
    );
  else if (!c.available) body = <Outcome icon={Link2Off} tone="risk" title="Payments are paused">{c.merchant_name} can't take payments right now. Nothing was charged.</Outcome>;
  else body = status === "signed-in" ? <PayPanel checkout={c} /> : <SignIn />;
  return <Frame order={<Order name={c.merchant_name} handle={c.merchant_handle} cents={c.amount_cents} what={c.description} />}>{body}</Frame>;
}

/** A reusable link: it shows the offer, then starts a checkout for this customer. */
export function PaymentLinkPage() {
  const { id = "" } = useParams();
  const { status } = useAuth();
  const navigate = useNavigate();
  const visit = useRef(newKey());
  const query = useQuery({
    queryKey: keys.payLink(id),
    queryFn: () => api<PublicLink>(`/api/v1/payment-links/${encodeURIComponent(id)}`),
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => api<{ checkout_id: string }>(`/api/v1/payment-links/${encodeURIComponent(id)}/checkout`, { method: "POST", idempotencyKey: visit.current }),
    onSuccess: (r) => navigate(`/checkout/${r.checkout_id}`, { replace: true }),
  });
  if (query.isPending || status === "loading") return <Frame><Waiting /></Frame>;
  if (query.isError) return <Frame><Missing error={query.error} retry={() => query.refetch()} /></Frame>;
  const link = query.data;
  return (
    <Frame order={<Order name={link.merchant_name} handle={link.merchant_handle} cents={link.amount_cents} what={link.title} />}>
      {!link.available ? (
        <Outcome icon={Link2Off} tone="risk" title="This link is turned off">Ask {link.merchant_name} for a new one.</Outcome>
      ) : status === "signed-in" ? (
        <div className="grid gap-5">
          <div>
            <h2 className="text-xl font-semibold">Ready to pay?</h2>
            <p className="mt-1 text-muted">Next you confirm with your PIN. Nothing is charged before that.</p>
          </div>
          {start.error && <p role="alert" className="text-sm text-risk">{start.error.message}</p>}
          <Button size="lg" loading={start.isPending} onClick={() => start.mutate()}>
            Continue to payment
          </Button>
        </div>
      ) : (
        <SignIn />
      )}
    </Frame>
  );
}

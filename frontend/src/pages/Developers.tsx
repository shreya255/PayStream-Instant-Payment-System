import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Eye, KeyRound, RefreshCw, RotateCw, Send, Trash2, TriangleAlert, Webhook } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { CodeBlock, CopyButton } from "@/components/Copy";
import { PageTabs } from "@/components/PageTabs";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { Panel, Skeleton, Switch } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatDateTime, formatWhen } from "@/lib/format";
import { keys, useMerchant } from "@/lib/queries";
import type { ApiErrorEntry, MerchantKey, WebhookEndpoint, WebhookEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

const URL_ = "/api/v1/merchant";
const EVENTS: [string, string][] = [
  ["payment.completed", "A customer's payment reached you"],
  ["payment.failed", "A payment didn't go through"],
  ["payment.refunded", "You gave a payment back"],
  ["fraud.detected", "A payment to you is being checked"],
];
const DELIVERY = { pending: ["Waiting", "text-wait"], succeeded: ["Delivered", "text-ok"], failed: ["Gave up", "text-risk"] } as const;

function Secret({ title, note, value, onClose }: { title: string; note: string; value: string | null; onClose: () => void }) {
  return (
    <Dialog open={value !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={title} description={note}>
        <code className="block rounded-xl border border-line bg-void p-3 font-mono text-sm break-all">{value}</code>
        <div className="flex justify-end gap-2">
          <CopyButton text={value ?? ""} />
          <Button size="sm" onClick={onClose}>Done</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Keys() {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [secret, setSecret] = useState<string | null>(null);
  const [act, setAct] = useState<{ key: MerchantKey; what: "rotate" | "revoke" } | null>(null);
  const query = useQuery({ queryKey: [...keys.merchant, "keys"], queryFn: () => api<MerchantKey[]>(`${URL_}/keys`) });
  const done = () => client.invalidateQueries({ queryKey: [...keys.merchant, "keys"] });
  const create = useMutation({
    mutationFn: () => api<MerchantKey>(`${URL_}/keys`, { method: "POST", body: { name: name.trim() } }),
    onSuccess: (k) => {
      setSecret(k.secret ?? null);
      setName("");
      return done();
    },
    onError: (e) => toast.error(e.message),
  });
  const change = useMutation({
    mutationFn: ({ key, what }: NonNullable<typeof act>) =>
      what === "rotate" ? api<MerchantKey>(`${URL_}/keys/${key.id}/rotate`, { method: "POST" }) : api<undefined>(`${URL_}/keys/${key.id}`, { method: "DELETE" }),
    onSuccess: (k) => {
      if (k?.secret) setSecret(k.secret);
      else toast.success("Key revoked. It stopped working.");
      setAct(null);
      return done();
    },
    onError: (e) => toast.error(e.message),
  });
  return (
    <div className="grid grid-cols-1 gap-6">
      <Panel className="p-5">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate();
          }}
        >
          <Field label="New test key" hint="Name it after where you'll use it." className="min-w-0 flex-1 basis-60">
            {(a) => <Input {...a} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="Shop server" />}
          </Field>
          <Button type="submit" className="mb-[25px]" disabled={!name.trim()} loading={create.isPending}><KeyRound /> Create key</Button>
        </form>
      </Panel>
      <Panel>
        {query.isPending ? (
          <Skeleton className="m-4 h-32" />
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : query.data.length === 0 ? (
          <EmptyState icon={KeyRound} title="No keys yet">Your server sends a key with every request. Keys only work with simulated money.</EmptyState>
        ) : (
          <ul>
            {query.data.map((k) => (
              <li key={k.id} className={cn("flex flex-wrap items-center gap-3 border-b border-line px-4 py-3 last:border-0", !k.usable && "opacity-60")}>
                <div className="min-w-0 flex-1 basis-60">
                  <p className="font-medium">{k.name}</p>
                  <p className="text-[13px] text-muted">
                    <span className="font-mono">{k.hint}</span>, made {formatWhen(k.created_at)}, {k.last_used_at ? `last used ${formatWhen(k.last_used_at)}` : "never used"}
                    {k.revoked_at ? ". Revoked" : k.expires_at ? `. ${k.usable ? "Stops working" : "Stopped working"} ${formatDateTime(k.expires_at)}` : ""}
                  </p>
                </div>
                {k.usable && (
                  <div className="flex gap-2">
                    {!k.expires_at && <Button size="sm" variant="secondary" onClick={() => setAct({ key: k, what: "rotate" })}><RotateCw /> Rotate</Button>}
                    <Button size="sm" variant="quiet" onClick={() => setAct({ key: k, what: "revoke" })}><Trash2 /> Revoke</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Secret title="Copy your key now" note="This is the only time it's shown. PayStream keeps a hash, not the key. Store it on your server, never in a web page." value={secret} onClose={() => setSecret(null)} />
      <ConfirmDialog
        open={act !== null}
        onOpenChange={(o) => !o && setAct(null)}
        title={act?.what === "rotate" ? `Rotate ${act.key.name}?` : `Revoke ${act?.key.name ?? "key"}?`}
        description={act?.what === "rotate" ? "You get a new key now. The old one keeps working for 24 hours, so you can switch without downtime." : "Requests using it fail right away. This can't be undone."}
        confirmLabel={act?.what === "rotate" ? "Rotate key" : "Revoke key"}
        danger={act?.what === "revoke"}
        loading={change.isPending}
        onConfirm={() => act && change.mutate(act)}
      />
    </div>
  );
}

function Endpoints() {
  const client = useQueryClient();
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState(EVENTS.map(([e]) => e));
  const [secret, setSecret] = useState<string | null>(null);
  const [rolling, setRolling] = useState<WebhookEndpoint | null>(null);
  const [removing, setRemoving] = useState<WebhookEndpoint | null>(null);
  const query = useQuery({ queryKey: [...keys.merchant, "webhooks"], queryFn: () => api<WebhookEndpoint[]>(`${URL_}/webhooks`) });
  const done = () => client.invalidateQueries({ queryKey: keys.merchant });
  const onError = (e: Error) => toast.error(e.message);
  const add = useMutation({
    mutationFn: () => api<WebhookEndpoint>(`${URL_}/webhooks`, { method: "POST", body: { url: url.trim(), events } }),
    onSuccess: () => {
      setUrl("");
      toast.success("Endpoint added. Show its secret to verify what it receives.");
      return done();
    },
  });
  const toggle = useMutation({
    mutationFn: (e: WebhookEndpoint) => api(`${URL_}/webhooks/${e.id}`, { method: "PATCH", body: { active: !e.active } }),
    onSettled: done,
    onError,
  });
  const reveal = useMutation({
    mutationFn: ({ id, roll }: { id: string; roll: boolean }) => api<{ secret: string }>(`${URL_}/webhooks/${id}/secret${roll ? "?roll=true" : ""}`, { method: "POST" }),
    onSuccess: (r) => {
      setRolling(null);
      setSecret(r.secret);
    },
    onError,
  });
  const test = useMutation({
    mutationFn: (id: string) => api(`${URL_}/webhooks/${id}/test`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Test event queued. Its result shows under Events.");
      return done();
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`${URL_}/webhooks/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setRemoving(null);
      return done();
    },
    onError,
  });
  return (
    <div className="grid grid-cols-1 gap-6">
      <Panel className="p-5">
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Send events to" hint="A public https:// address on your server." error={add.error?.message}>
            {(a) => <Input {...a} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://shop.example.com/webhooks/paystream" />}
          </Field>
          <fieldset className="grid gap-2 sm:grid-cols-2">
            <legend className="mb-2 text-sm font-medium">Events</legend>
            {EVENTS.map(([id, text]) => (
              <label key={id} className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 accent-[var(--flow)]" checked={events.includes(id)} onChange={(e) => setEvents((s) => (e.target.checked ? [...s, id] : s.filter((x) => x !== id)))} />
                <span>
                  <span className="block font-mono text-[13px]">{id}</span>
                  <span className="text-muted">{text}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <Button type="submit" className="justify-self-start" loading={add.isPending} disabled={!url.trim() || events.length === 0}><Webhook /> Add endpoint</Button>
        </form>
      </Panel>
      <Panel>
        {query.isPending ? (
          <Skeleton className="m-4 h-32" />
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : query.data.length === 0 ? (
          <EmptyState icon={Webhook} title="No endpoints yet">PayStream tells your server when a payment completes, fails or is refunded.</EmptyState>
        ) : (
          <ul>
            {query.data.map((e) => (
              <li key={e.id} className="grid gap-3 border-b border-line px-4 py-4 last:border-0">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className="font-mono text-sm break-all">{e.url}</p>
                    <p className="mt-1 text-[13px] text-muted">{e.events.join(", ")}</p>
                  </div>
                  <Switch checked={e.active} disabled={toggle.isPending} onCheckedChange={() => toggle.mutate(e)} aria-label={`Send events to ${e.url}`} />
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" disabled={!e.active || test.isPending} onClick={() => test.mutate(e.id)}><Send /> Send test</Button>
                  <Button size="sm" variant="secondary" disabled={reveal.isPending} onClick={() => reveal.mutate({ id: e.id, roll: false })}><Eye /> Show secret</Button>
                  <Button size="sm" variant="quiet" onClick={() => setRolling(e)}><RotateCw /> Replace secret</Button>
                  <Button size="sm" variant="quiet" onClick={() => setRemoving(e)}><Trash2 /> Remove</Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Secret title="Signing secret" note="Your server uses it to check that an event really came from PayStream." value={secret} onClose={() => setSecret(null)} />
      <ConfirmDialog open={rolling !== null} onOpenChange={(o) => !o && setRolling(null)} title="Replace this secret?" description="The old secret stops working at once. Update your server right after." confirmLabel="Replace secret" loading={reveal.isPending} onConfirm={() => rolling && reveal.mutate({ id: rolling.id, roll: true })} />
      <ConfirmDialog open={removing !== null} onOpenChange={(o) => !o && setRemoving(null)} title="Remove this endpoint?" description="It gets no more events. Its delivery history stays." confirmLabel="Remove endpoint" danger loading={remove.isPending} onConfirm={() => removing && remove.mutate(removing.id)} />
    </div>
  );
}

function Events() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: [...keys.merchant, "events"], queryFn: () => api<WebhookEvent[]>(`${URL_}/events`), refetchInterval: 10_000 });
  const resend = useMutation({
    mutationFn: (id: number) => api(`${URL_}/deliveries/${id}/resend`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Queued again.");
      return client.invalidateQueries({ queryKey: [...keys.merchant, "events"] });
    },
    onError: (e) => toast.error(e.message),
  });
  if (query.isPending) return <Skeleton className="h-64 rounded-card" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  return (
    <Panel>
      {query.data.length === 0 ? (
        <EmptyState icon={Send} title="No events yet">Each payment to your business makes one. Send a test from Webhooks to try it.</EmptyState>
      ) : (
        <ul>
          {query.data.map((e) => (
            <li key={e.id} className="border-b border-line last:border-0">
              <details className="group">
                <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-surface-2">
                  <span className="font-mono text-sm">{e.type}</span>
                  <span className="text-[13px] text-muted">{formatWhen(e.created_at)}</span>
                  <span className="ml-auto flex gap-3 text-sm">
                    {e.deliveries.length === 0 && <span className="text-muted">No endpoint listening</span>}
                    {e.deliveries.map((d) => <span key={d.id} className={DELIVERY[d.status][1]}>{DELIVERY[d.status][0]}</span>)}
                  </span>
                </summary>
                <div className="grid grid-cols-1 gap-4 px-4 pb-4">
                  {e.deliveries.map((d) => (
                    <div key={d.id} className="rounded-xl bg-surface-2 p-3 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="min-w-0 font-mono text-[13px] break-all">{d.url}</span>
                        <Button size="sm" variant="secondary" disabled={resend.isPending} onClick={() => resend.mutate(d.id)}><RefreshCw /> Resend</Button>
                      </div>
                      <ul className="mt-2 grid gap-1 text-muted">
                        {d.log.map((t) => (
                          <li key={`${t.attempt}-${t.created_at}`}>
                            Try {t.attempt}, {formatWhen(t.created_at)}: {t.response_status ? `answered ${t.response_status}` : t.error} in <span className="tabular">{t.duration_ms} ms</span>
                          </li>
                        ))}
                        {d.status === "pending" && d.next_attempt_at && <li>Next try {formatDateTime(d.next_attempt_at)}</li>}
                      </ul>
                    </div>
                  ))}
                  <CodeBlock label={e.id} code={JSON.stringify(e.payload, null, 2)} />
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function Errors() {
  const query = useQuery({ queryKey: [...keys.merchant, "errors"], queryFn: () => api<ApiErrorEntry[]>(`${URL_}/api-errors`) });
  if (query.isPending) return <Skeleton className="h-64 rounded-card" />;
  if (query.isError) return <Panel><ErrorState error={query.error} onRetry={() => query.refetch()} /></Panel>;
  return (
    <Panel>
      {query.data.length === 0 ? (
        <EmptyState icon={TriangleAlert} title="No failed requests">Refused calls made with your keys are listed here for 30 days, without their contents.</EmptyState>
      ) : (
        <ul>
          {query.data.map((e) => (
            <li key={e.id} className="grid gap-1 border-b border-line px-4 py-3 last:border-0">
              <p className="flex flex-wrap items-baseline gap-x-3">
                <span className="tabular font-semibold text-risk">{e.status}</span>
                <span className="font-mono text-[13px] break-all">{e.method} {e.path}</span>
                <span className="ml-auto text-[13px] text-muted">{formatWhen(e.created_at)}</span>
              </p>
              <p className="text-sm">{e.message}</p>
              {e.request_id && <p className="font-mono text-[13px] text-muted">Request {e.request_id}</p>}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function Guide() {
  const base = window.location.origin;
  const session = `curl ${base}/api/v1/gateway/checkout_sessions \\
  -H "Authorization: Bearer $PAYSTREAM_KEY" \\
  -H "Idempotency-Key: order-1001" \\
  -H "Content-Type: application/json" \\
  -d '{"amount_cents": 1250, "description": "Two coffees", "order_ref": "1001"}'`;
  const verify = `def is_genuine(secret, body, header):
    parts = dict(p.split("=", 1) for p in header.split(","))
    if abs(time.time() - int(parts["t"])) > 300:
        return False  # too old: a replay
    signed = parts["t"].encode() + b"." + body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts["v1"])`;
  const refund = `curl ${base}/api/v1/gateway/refunds \\
  -H "Authorization: Bearer $PAYSTREAM_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"payment_intent": "pi_test_..."}'`;
  const steps: [string, string, string, string][] = [
    ["Create a checkout", "Call this from your server. Send the customer to the url in the reply. Use the same Idempotency-Key when you retry an order.", "Request", session],
    ["Listen for the result", "Ship when payment.completed arrives, not when the customer comes back. Check the signature over the exact bytes you received, and skip event ids you have already handled.", "Python", verify],
    ["Refund if you need to", "Refunds return the full amount from your business wallet.", "Request", refund],
  ];
  return (
    <div className="grid grid-cols-1 gap-10">
      <ol className="grid grid-cols-1 gap-10">
        {steps.map(([title, text, label, code], i) => (
          <li key={title} className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_1.6fr] lg:gap-10">
            <div>
              <h2 className="text-xl font-semibold">{i + 1}. {title}</h2>
              <p className="mt-2 text-muted">{text}</p>
            </div>
            <CodeBlock label={label} code={code} />
          </li>
        ))}
      </ol>
      <p className="text-muted">
        Complete Python and JavaScript samples are in the project's <span className="font-mono text-sm text-ink">examples</span> folder.
      </p>
    </div>
  );
}

const TABS = [
  { id: "guide", label: "Get started", body: Guide },
  { id: "keys", label: "API keys", body: Keys },
  { id: "webhooks", label: "Webhooks", body: Endpoints },
  { id: "events", label: "Events", body: Events },
  { id: "errors", label: "Errors", body: Errors },
];

export default function Developers() {
  const merchant = useMerchant();
  if (merchant.isPending) return <Skeleton className="h-64 rounded-card" role="status" aria-label="Loading" />;
  if (merchant.isError) return <Panel><ErrorState error={merchant.error} onRetry={() => merchant.refetch()} /></Panel>;
  return (
    <div>
      <PageHeader
        title="Developers"
        description="Take payments from your own site with test keys and signed webhooks. Everything here is simulated."
        actions={<Button asChild variant="secondary"><a href="/docs" target="_blank" rel="noreferrer"><BookOpen /> API reference</a></Button>}
      />
      {merchant.data === null ? (
        <Panel>
          <EmptyState icon={KeyRound} title="Open a business account first" action={<Button asChild><Link to="/business">Open a business account</Link></Button>}>
            Keys and webhooks belong to a business.
          </EmptyState>
        </Panel>
      ) : (
        <PageTabs tabs={TABS} label="Developer sections" />
      )}
    </div>
  );
}

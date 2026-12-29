import {
  Check,
  Fingerprint,
  KeyRound,
  QrCode,
  ReceiptText,
  ShieldAlert,
  Users,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Logo } from "@/components/Logo";
import { SettlementTrack } from "@/components/SettlementTrack";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import type { Txn } from "@/lib/types";

const REPO = "https://github.com/shreya255/PayStream-Instant-Payment-System";

function example(status: Txn["status"], attempts: number): Txn {
  return {
    id: 0,
    reference: "PS-EXAMPLE",
    kind: "TRANSFER",
    status,
    direction: "out",
    amount_cents: 1420,
    description: "Flat white and a croissant",
    counterparty: { name: "Corner Café", handle: "cornercafe" },
    sender: { name: "You", handle: "you" },
    recipient: { name: "Corner Café", handle: "cornercafe" },
    attempts,
    created_at: new Date().toISOString(),
    updated_at: null,
    failure_reason: null,
    can_refund: false,
  };
}

/** The hero: one example payment, and what happens when the bank goes quiet. */
function PaymentExample() {
  const [timedOut, setTimedOut] = useState(false);
  const txn = timedOut ? example("UNKNOWN", 3) : example("COMPLETED", 1);
  return (
    <div className="rounded-[18px] border border-line bg-surface p-5 shadow-[0_30px_80px_-40px_rgba(42,33,71,0.5)] sm:p-7">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-sm text-muted">Example payment to @cornercafe</p>
          <p className="mt-1 text-[40px] leading-none font-semibold tracking-[-0.03em]">$14.20</p>
        </div>
        <span className="rounded-full bg-flow-soft px-2.5 py-1 text-[13px] text-flow">Simulated</span>
      </div>
      <SettlementTrack key={String(timedOut)} txn={txn} animate className="mt-8" />
      <p className="mt-6 min-h-[4.5rem] text-[15px] text-muted" aria-live="polite">
        {timedOut
          ? "The bank didn't answer after three tries. PayStream doesn't guess: the $14.20 stays held while it asks the bank what happened, then delivers or refunds it."
          : "Money leaves your balance, goes through the bank, and lands with Corner Café. Every step is recorded."}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button variant={timedOut ? "secondary" : "primary"} size="sm" onClick={() => setTimedOut((t) => !t)}>
          {timedOut ? "Replay a normal payment" : "Make the bank time out"}
        </Button>
      </div>
    </div>
  );
}

const STEPS = [
  { title: "Create your account", body: "You get a handle, like @alice, and a personal QR code to get paid." },
  { title: "Add demo funds", body: "Top up with up to $1,000 at a time. It's simulated money, so add as much as you like." },
  { title: "Pay by handle or scan", body: "Review the amount and recipient, then confirm with your transaction PIN." },
  { title: "Follow it to the end", body: "Watch the payment settle, then download a receipt or export your history." },
];

const FEATURES = [
  { icon: QrCode, title: "Handles and QR codes", body: "Share @yourname or a QR code with an amount already filled in. Scan with your camera or from a photo." },
  { icon: Fingerprint, title: "No double charges", body: "Each payment carries its own key. A double tap or a network retry is recognised, never charged twice." },
  { icon: KeyRound, title: "Transaction PIN", body: "Every payment needs your PIN. Five wrong tries lock payments for 15 minutes." },
  { icon: Users, title: "Saved beneficiaries", body: "Keep the people you pay often, with your own nicknames, one tap from the send screen." },
  { icon: ReceiptText, title: "History you can use", body: "Search, filter by date, amount or status, export to CSV, and download PDF receipts." },
  { icon: ShieldAlert, title: "Fraud rules", body: "Unusually large or rapid payments are flagged for an administrator to review." },
];

const SECURITY = [
  "Passwords and PINs are hashed with Argon2, never stored as typed.",
  "Sign-ins last 15 minutes and renew quietly. A renewal token works once; if a copy is reused, the session ends everywhere.",
  "Each wallet, payment and receipt is visible only to the people in it.",
  "Amounts are whole cents from the database to the screen. No floating-point rounding.",
  "PayStream never asks for card numbers or bank logins.",
];

export function Landing() {
  const { status } = useAuth();
  const signedIn = status === "signed-in";
  return (
    <div className="min-h-dvh">
      <header className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5 sm:px-8">
        <Link to="/" aria-label="PayStream AI home">
          <Logo />
        </Link>
        <nav aria-label="Sections" className="hidden items-center gap-6 text-[15px] text-muted md:flex">
          <a href="#how" className="hover:text-ink">How it works</a>
          <a href="#features" className="hover:text-ink">Features</a>
          <a href="#security" className="hover:text-ink">Security</a>
        </nav>
        <div className="flex items-center gap-2">
          {signedIn ? (
            <Button asChild>
              <Link to="/dashboard">Open dashboard</Link>
            </Button>
          ) : (
            <>
              <Button asChild variant="ghost" className="hidden sm:inline-flex">
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild>
                <Link to="/register">Create account</Link>
              </Button>
            </>
          )}
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pt-10 pb-20 sm:px-8 lg:grid-cols-[1.05fr_1fr] lg:pt-20">
          <div>
            <h1 className="text-[clamp(2.4rem,5.4vw,4.1rem)] leading-[1.02] font-semibold tracking-[-0.035em] text-balance">
              Send money by handle. Know where it is at every step.
            </h1>
            <p className="mt-6 max-w-xl text-lg text-muted">
              PayStream moves money between wallets in seconds. If the bank stops answering
              mid-payment, your money is held and checked with the bank, never refunded on a
              guess or sent twice.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button asChild size="lg">
                <Link to={signedIn ? "/dashboard" : "/register"}>{signedIn ? "Open dashboard" : "Create an account"}</Link>
              </Button>
              {!signedIn && (
                <Button asChild size="lg" variant="secondary">
                  <Link to="/login">Sign in</Link>
                </Button>
              )}
            </div>
            <p className="mt-5 text-sm text-muted">
              A simulated payment platform for demos and learning. No real money moves.
            </p>
          </div>
          <PaymentExample />
        </section>

        <section id="how" className="border-y border-line bg-surface">
          <div className="mx-auto max-w-6xl px-5 py-20 sm:px-8">
            <h2 className="text-3xl font-semibold tracking-[-0.02em]">How it works</h2>
            <ol className="mt-10 grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map((step, i) => (
                <li key={step.title}>
                  <span className="grid size-9 place-items-center rounded-full border-2 border-flow text-sm font-semibold text-flow" aria-hidden>
                    {i + 1}
                  </span>
                  <h3 className="mt-4 text-lg font-semibold">{step.title}</h3>
                  <p className="mt-1.5 text-muted">{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl px-5 py-20 sm:px-8">
          <div className="grid gap-10 lg:grid-cols-[1fr_2fr]">
            <div>
              <h2 className="text-3xl font-semibold tracking-[-0.02em]">Everything a wallet needs</h2>
              <p className="mt-3 text-muted">
                Payments, the tools around them, and a clear record of all of it.
              </p>
            </div>
            <ul className="grid gap-px overflow-hidden rounded-card border border-line bg-line sm:grid-cols-2">
              {FEATURES.map(({ icon: Icon, title, body }) => (
                <li key={title} className="bg-paper p-6">
                  <Icon className="size-5 text-flow" aria-hidden />
                  <h3 className="mt-3 font-semibold">{title}</h3>
                  <p className="mt-1 text-[15px] text-muted">{body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="security" className="bg-[#2a2147] text-[#f3f0fb] dark:bg-surface">
          <div className="mx-auto grid max-w-6xl gap-10 px-5 py-20 sm:px-8 lg:grid-cols-2">
            <div>
              <h2 className="text-3xl font-semibold tracking-[-0.02em]">Built like the real thing, without the real money</h2>
              <p className="mt-3 text-[#cfc7e4] dark:text-muted">
                PayStream is a simulation, but its safeguards are the ones a real payment
                service needs.
              </p>
            </div>
            <ul className="grid gap-4">
              {SECURITY.map((line) => (
                <li key={line} className="flex gap-3">
                  <Check className="mt-1 size-4 shrink-0 text-[#c4b5fd] dark:text-flow" aria-hidden />
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </main>

      <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-6 px-5 py-10 text-sm text-muted sm:px-8">
        <div className="flex items-center gap-3">
          <Logo />
          <span>Simulated payments. No real money moves.</span>
        </div>
        <nav aria-label="Footer" className="flex flex-wrap gap-5">
          <a href="/checkout.html" className="hover:text-ink">Demo shop</a>
          <a href="/docs" className="hover:text-ink">API documentation</a>
          <a href={REPO} className="hover:text-ink" rel="noreferrer" target="_blank">Source code</a>
        </nav>
      </footer>
    </div>
  );
}

import { motion, useReducedMotion, useScroll, useSpring, useTransform } from "framer-motion";
import { Fingerprint, KeyRound, Lock, ShieldCheck, Store } from "lucide-react";
import { type ReactNode, useLayoutEffect, useRef, useState } from "react";

/** Each panel is drawn differently because each does a different job. Figures are examples, and say so. */
function Instant() {
  return (
    <div className="relative mt-auto h-40" aria-hidden>
      <svg viewBox="0 0 520 160" className="size-full overflow-visible">
        <path d="M60 80C160-10 360-10 460 80" fill="none" stroke="#393633" strokeWidth="2" />
        <path d="M60 80C160-10 360-10 460 80" fill="none" stroke="#ff6a13" strokeWidth="3" strokeDasharray="10 18" style={{ animation: "flow-dash 1.1s linear infinite" }} />
        {[
          [60, "A"],
          [460, "B"],
        ].map(([x, t]) => (
          <g key={t}>
            <circle cx={x} cy="80" r="38" fill="#141212" stroke="#ff6a13" />
            <text x={x} y="89" textAnchor="middle" fill="#f5f5f5" fontSize="26" fontFamily="Space Grotesk Variable">{t}</text>
          </g>
        ))}
        <text x="260" y="122" textAnchor="middle" fill="#f5f5f5" fontSize="30" fontWeight="600" fontFamily="Space Grotesk Variable">$14.20</text>
      </svg>
    </div>
  );
}

function Intelligence() {
  return (
    <div className="mt-auto grid gap-3 text-[15px]">
      <p className="ml-auto w-fit rounded-2xl rounded-br-md bg-flow px-4 py-2.5 text-flow-ink">Am I exceeding my budget?</p>
      <div className="w-fit max-w-[90%] rounded-2xl rounded-bl-md border border-line-strong bg-surface-2 px-4 py-3">
        <p>You've used 82% of your food budget with nine days left.</p>
        <span className="mt-3 block h-2 overflow-hidden rounded-full bg-surface-3">
          <span className="block h-full w-[82%] rounded-full bg-[linear-gradient(90deg,#ff5500,#ffb347)]" />
        </span>
      </div>
    </div>
  );
}

function Fraud() {
  const bands: [string, string, number][] = [
    ["0 to 30", "Goes straight to the bank", 30],
    ["31 to 60", "You confirm it was you", 60],
    ["61 to 80", "Held for a while, cancel any time", 80],
    ["81 to 100", "An analyst decides", 100],
  ];
  return (
    <ul className="mt-auto grid gap-2.5">
      {bands.map(([range, what, to], i) => (
        <li key={range} className="grid grid-cols-[5rem_1fr] items-center gap-4 text-[15px]">
          <span className="tabular text-muted">{range}</span>
          <span className="relative overflow-hidden rounded-lg border border-line bg-surface-2 px-3 py-2">
            <span className="absolute inset-y-0 left-0" style={{ width: `${to}%`, background: `rgb(255 ${106 - i * 24} ${19 + i * 12} / ${0.1 + i * 0.09})` }} aria-hidden />
            <span className="relative">{what}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Secure() {
  const facts = [
    [KeyRound, "A PIN on every payment. Five wrong tries lock payments for 15 minutes."],
    [Fingerprint, "A key on every attempt, so a double tap is charged once."],
    [Lock, "Passwords and PINs hashed with Argon2, never stored as typed."],
    [ShieldCheck, "Sign-in renewals work once. A stolen copy ends the session everywhere."],
  ] as const;
  return (
    <ul className="mt-auto grid gap-4">
      {facts.map(([Icon, text]) => (
        <li key={text} className="flex gap-3 text-[15px]">
          <Icon className="mt-0.5 size-5 shrink-0 text-flow" aria-hidden /> {text}
        </li>
      ))}
    </ul>
  );
}

function Merchant() {
  return (
    <div className="mt-auto">
      <div className="mb-5 flex items-center gap-4 rounded-2xl border border-line-strong bg-surface-2 p-4">
        <span className="grid size-12 place-items-center rounded-xl bg-[linear-gradient(145deg,#ff7a00,#e04a00)] text-flow-ink">
          <Store className="size-6" aria-hidden />
        </span>
        <p>
          <span className="block font-semibold">Corner Café</span>
          <span className="text-sm text-muted">@cornercafe, a demo shop</span>
        </p>
      </div>
      <a href="/checkout.html" className="inline-flex h-11 items-center rounded-[11px] border border-line-strong bg-surface-2 px-4 font-medium transition-colors hover:border-flow/60">
        Try the demo shop
      </a>
    </div>
  );
}

const PANELS: { title: string; body: string; art: ReactNode; wide?: boolean }[] = [
  { title: "Instant payments", body: "Send to a handle like @alice. The money is reserved, sent and delivered in seconds.", art: <Instant />, wide: true },
  { title: "AI financial intelligence", body: "Ask about your money in plain words. Every figure is checked against your own records. This is an example.", art: <Intelligence /> },
  { title: "Fraud detection", body: "Each payment gets a score from 0 to 100 before the bank sees it. The score decides what happens next.", art: <Fraud />, wide: true },
  { title: "Secure transactions", body: "The safeguards a real payment service needs, on simulated money.", art: <Secure /> },
  { title: "Merchant payments", body: "Shops get paid by QR code or a checkout link with the amount filled in.", art: <Merchant /> },
];

function PanelCard({ title, body, art, wide }: (typeof PANELS)[number]) {
  return (
    <article className={`plate lit flex h-[430px] shrink-0 snap-center flex-col rounded-[26px] p-7 ${wide ? "w-[min(86vw,600px)]" : "w-[min(86vw,440px)]"}`}>
      <h3 className="text-[clamp(1.6rem,3vw,2.1rem)] leading-tight font-semibold">{title}</h3>
      <p className="mt-2 text-muted">{body}</p>
      {art}
    </article>
  );
}

/** Scrolling down moves the row sideways. Phones and reduced motion swipe it instead. */
export function Showcase() {
  const section = useRef<HTMLElement>(null);
  const row = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();
  const [travel, setTravel] = useState(0);
  const { scrollYProgress } = useScroll({ target: section, offset: ["start start", "end end"] });
  const x = useSpring(useTransform(scrollYProgress, [0, 1], [0, -travel]), { stiffness: 160, damping: 32 });
  useLayoutEffect(() => {
    const measure = () => setTravel(window.innerWidth >= 1024 && row.current ? Math.max(0, row.current.scrollWidth - window.innerWidth) : 0);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);
  const pinned = travel > 0 && !reduce;
  return (
    <section ref={section} id="features" aria-label="What PayStream does" style={pinned ? { height: `calc(100vh + ${travel}px)` } : undefined} className={pinned ? "" : "py-20"}>
      <div className={pinned ? "sticky top-0 flex h-screen flex-col justify-center overflow-hidden" : "overflow-x-auto snap-x snap-mandatory"}>
        <h2 className="sticky left-0 mb-8 max-w-3xl px-5 text-[clamp(2rem,5vw,3.6rem)] leading-[1.02] font-semibold sm:px-8 lg:px-[max(2rem,calc((100vw-1240px)/2))]">Five things it does, each one working</h2>
        <motion.div ref={row} style={pinned ? { x } : undefined} className="flex w-max gap-5 px-5 pb-6 sm:px-8 lg:px-[max(2rem,calc((100vw-1240px)/2))]">
          {PANELS.map((p) => (
            <PanelCard key={p.title} {...p} />
          ))}
        </motion.div>
      </div>
    </section>
  );
}

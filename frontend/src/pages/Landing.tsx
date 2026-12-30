import Lenis from "lenis";
import "lenis/dist/lenis.css";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import { ArrowDown, Check, Clock3, ShieldCheck } from "lucide-react";
import { type ReactNode, lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Ambient } from "@/components/fx/Ambient";
import { Magnetic } from "@/components/fx/Magnetic";
import { useOnScreen, useRich3D } from "@/components/fx/pointer";
import { PaymentPath } from "@/components/landing/PaymentPath";
import { Showcase } from "@/components/landing/Showcase";
import { Logo } from "@/components/Logo";
import { Chip, EmbossedMark, MetalCard } from "@/components/MetalCard";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";

const HeroScene = lazy(() => import("@/components/three/HeroScene"));
const REPO = "https://github.com/shreya255/PayStream-Instant-Payment-System";
const rise = { duration: 0.9, ease: [0.16, 1, 0.3, 1] as const };

function Line({ children, delay }: { children: ReactNode; delay: number }) {
  return (
    <span className="block overflow-hidden pb-[0.12em] [margin-bottom:-0.12em]">
      <motion.span className="block" initial={{ y: "108%" }} animate={{ y: 0 }} transition={{ ...rise, delay }}>
        {children}
      </motion.span>
    </span>
  );
}

function FloatingNote({ className, delay, children }: { className: string; delay: number; children: ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 26 }} animate={{ opacity: 1, y: 0 }} transition={{ ...rise, delay }} className={cn("absolute hidden lg:block", className)}>
      <div className="plate flex items-center gap-3 rounded-2xl px-4 py-3 text-[15px]" style={{ animation: `float-y ${6 + delay}s ease-in-out infinite` }}>
        {children}
      </div>
    </motion.div>
  );
}

function FlatCard() {
  return (
    <MetalCard
      float
      className="mx-auto max-w-md"
      front={
        <>
          <div className="flex items-start justify-between">
            <EmbossedMark />
            <Chip />
          </div>
          <p className="display mt-auto text-2xl font-medium">@yourname</p>
          <p className="text-sm text-muted">Simulated wallet</p>
        </>
      }
      back={null}
    />
  );
}

function Hero({ signedIn }: { signedIn: boolean }) {
  const section = useRef<HTMLElement>(null);
  const rich = useRich3D();
  const running = useOnScreen(section);
  const { scrollYProgress } = useScroll({ target: section, offset: ["start start", "end start"] });
  const y = useTransform(scrollYProgress, [0, 1], [0, -90]);
  const fade = useTransform(scrollYProgress, [0, 0.75], [1, 0]);
  return (
    <section ref={section} className="relative flex min-h-dvh flex-col justify-center overflow-hidden">
      {rich && (
        <div className="absolute inset-0" aria-hidden>
          <Suspense fallback={null}>
            <motion.div className="size-full" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 1.4 }}>
              <HeroScene running={running} />
            </motion.div>
          </Suspense>
          <div className="absolute inset-y-0 left-0 w-3/5 bg-[linear-gradient(90deg,rgb(5_5_5/0.85)_25%,transparent)]" />
          <div className="absolute inset-x-0 bottom-0 h-40 bg-[linear-gradient(0deg,var(--void),transparent)]" />
        </div>
      )}
      <motion.div style={{ y, opacity: fade }} className="relative mx-auto grid w-full max-w-[1240px] gap-12 px-5 pt-28 pb-16 sm:px-8">
        <div className="max-w-[820px]">
          <h1 className="font-semibold tracking-[-0.05em]">
            <span className="block text-[clamp(3.4rem,10.4vw,9rem)] leading-[0.88]">
              <Line delay={0.1}>Money in</Line>
              <Line delay={0.2}>
                <span className="molten">Motion.</span>
              </Line>
            </span>
            <span className="mt-5 block text-[clamp(1.55rem,3.2vw,2.6rem)] leading-[1.04] tracking-[-0.035em]">
              <Line delay={0.38}>
                <span className="molten">Intelligence</span> in Every Transaction.
              </Line>
            </span>
          </h1>
          <motion.div initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ ...rise, delay: 0.6 }}>
            <p className="mt-7 max-w-lg text-lg text-[#c9c6c2]">
              Send money by handle, have every payment checked before it leaves, and ask an assistant where it all went. A simulated platform: no real money moves.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Magnetic>
                <Button asChild size="lg" className="h-14 px-7 text-[17px]">
                  <Link to={signedIn ? "/dashboard" : "/register"}>{signedIn ? "Open dashboard" : "Create an account"}</Link>
                </Button>
              </Magnetic>
              <Button asChild size="lg" variant="secondary" className="h-14 px-6">
                <a href="#path">
                  <ArrowDown /> Follow a payment
                </a>
              </Button>
            </div>
          </motion.div>
        </div>
        {!rich && <FlatCard />}
      </motion.div>
      {rich && (
        <>
          <FloatingNote className="top-[19%] right-[6%]" delay={1.1}>
            <Check className="size-5 text-ok" aria-hidden />
            <span>
              Example payment <span className="font-semibold">$14.20 delivered</span>
            </span>
          </FloatingNote>
          <FloatingNote className="right-[31%] bottom-[15%]" delay={1.35}>
            <ShieldCheck className="size-5 text-flow" aria-hidden />
            <span>Checked before the bank sees it</span>
          </FloatingNote>
          <FloatingNote className="right-[4%] bottom-[24%]" delay={1.6}>
            <Clock3 className="size-5 text-amber" aria-hidden />
            <span>Bank quiet? Held, not lost</span>
          </FloatingNote>
        </>
      )}
    </section>
  );
}

const STEPS = [
  ["Create your account", "You get a handle, like @alice, and a personal QR code to get paid."],
  ["Add demo funds", "Top up by as much as $1,000 at a time. It's simulated, so there's always more."],
  ["Pay by handle or scan", "Review who and how much, then confirm with your PIN."],
  ["Follow it to the end", "Watch it settle, download the receipt, and ask the assistant about it later."],
];

function TopBar({ signedIn }: { signedIn: boolean }) {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 24);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  return (
    <motion.header initial={{ y: -80 }} animate={{ y: 0 }} transition={{ ...rise, delay: 0.3 }} className="fixed inset-x-0 top-0 z-40 px-3 pt-3">
      <div
        className={cn(
          "mx-auto flex h-14 max-w-[1240px] items-center justify-between gap-4 rounded-2xl border px-4 transition-[background-color,border-color] duration-500",
          scrolled ? "border-line-strong bg-[#0d0c0c]/92 backdrop-blur-md" : "border-transparent",
        )}
      >
        <Link to="/" aria-label="PayStream AI home">
          <Logo />
        </Link>
        <nav aria-label="Sections" className="hidden items-center gap-1 text-[15px] md:flex">
          {[
            ["#features", "Features"],
            ["#path", "How payments move"],
            ["#start", "Get started"],
          ].map(([href, label]) => (
            <a key={href} href={href} className="group relative px-3 py-2 text-muted transition-colors hover:text-ink">
              {label}
              <span className="absolute inset-x-3 bottom-1 h-px origin-left scale-x-0 bg-flow transition-transform duration-300 group-hover:scale-x-100" aria-hidden />
            </a>
          ))}
        </nav>
        <div className="flex items-center gap-2">
          {signedIn ? (
            <Button asChild size="sm">
              <Link to="/dashboard">Open dashboard</Link>
            </Button>
          ) : (
            <>
              <Button asChild variant="quiet" size="sm">
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild size="sm" className="hidden sm:inline-flex">
                <Link to="/register">Create account</Link>
              </Button>
            </>
          )}
        </div>
      </div>
    </motion.header>
  );
}

export function Landing() {
  const { status } = useAuth();
  const signedIn = status === "signed-in";
  const reduce = useReducedMotion();
  useEffect(() => {
    if (reduce) return;
    const lenis = new Lenis({ autoRaf: true, anchors: { offset: -72 }, lerp: 0.12 });
    return () => lenis.destroy();
  }, [reduce]);
  return (
    <div className="min-h-dvh">
      <Ambient strong />
      <TopBar signedIn={signedIn} />
      <main>
        <Hero signedIn={signedIn} />
        <Showcase />

        <section id="path" className="mx-auto max-w-[1240px] scroll-mt-24 px-5 py-24 sm:px-8">
          <div className="mb-10 grid gap-4 lg:grid-cols-[1.3fr_1fr] lg:items-end">
            <h2 className="text-[clamp(2rem,5vw,3.6rem)] leading-[1.02] font-semibold">Four stops between you and them</h2>
            <p className="text-lg text-muted">This is the path the code takes. Choose what goes wrong and see where the money is when it does.</p>
          </div>
          <PaymentPath />
        </section>

        <section id="start" className="overflow-x-clip mx-auto max-w-[1240px] scroll-mt-24 px-5 py-24 sm:px-8">
          <div className="grid gap-12 lg:grid-cols-[1fr_1.25fr]">
            <div className="lg:sticky lg:top-28 lg:self-start">
              <h2 className="text-[clamp(2rem,5vw,3.6rem)] leading-[1.02] font-semibold">Your first payment in about a minute</h2>
              <p className="mt-4 max-w-md text-lg text-muted">PayStream never asks for a card number or a bank login. There's nothing real to lose.</p>
              <Magnetic className="mt-8">
                <Button asChild size="lg" className="h-14 px-7 text-[17px]">
                  <Link to={signedIn ? "/dashboard" : "/register"}>{signedIn ? "Open dashboard" : "Create an account"}</Link>
                </Button>
              </Magnetic>
            </div>
            <ol className="relative grid gap-3">
              {STEPS.map(([title, body], i) => (
                <motion.li
                  key={title}
                  initial={{ opacity: 0, x: 40 }}
                  whileInView={{ opacity: 1, x: 0 }}
                  viewport={{ once: true, margin: "-80px" }}
                  transition={{ ...rise, duration: 0.7 }}
                  className="plate lit grid grid-cols-[auto_1fr] items-baseline gap-6 rounded-[22px] p-6 sm:p-7"
                  style={{ marginLeft: `calc(${i} * clamp(0px, 2vw, 28px))` }}
                >
                  <span className="display text-4xl font-semibold text-flow" aria-hidden>
                    {i + 1}
                  </span>
                  <div>
                    <h3 className="text-xl font-semibold">{title}</h3>
                    <p className="mt-1 text-muted">{body}</p>
                  </div>
                </motion.li>
              ))}
            </ol>
          </div>
        </section>
      </main>
      <footer className="border-t border-line bg-void/60">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-6 px-5 py-10 text-sm text-muted sm:px-8">
          <div className="flex flex-wrap items-center gap-3">
            <Logo className="text-ink" />
            <span>Simulated payments. No real money moves.</span>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap gap-5">
            <a href="/checkout.html" className="hover:text-ink">Demo shop</a>
            <a href="/docs" className="hover:text-ink">API documentation</a>
            <a href={REPO} className="hover:text-ink" rel="noreferrer" target="_blank">Source code</a>
          </nav>
        </div>
      </footer>
    </div>
  );
}

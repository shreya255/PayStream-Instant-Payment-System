import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { BookOpenCheck, Landmark, RotateCcw, ScanSearch, Wallet } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "../ui/button";
import { useOnScreen } from "../fx/pointer";

type Tone = "done" | "wait" | "skip";
interface Stage {
  title: string;
  body: string;
  tone: Tone;
}

const ICONS = [Wallet, ScanSearch, Landmark, BookOpenCheck];
const NAMES = ["Reserve", "Fraud check", "Bank", "Ledger"];
const SCENARIOS: { id: string; label: string; stages: Stage[]; end: string }[] = [
  {
    id: "ok",
    label: "It goes through",
    stages: [
      { tone: "done", title: "$14.20 leaves your available balance", body: "The amount is set aside in the same database transaction that records the payment, so it can't be spent twice." },
      { tone: "done", title: "Scored before the bank sees it", body: "A trained model and a set of rules look at the amount, the payee, the device and your usual pattern. This one looks ordinary." },
      { tone: "done", title: "The bank confirms", body: "The simulated bank books it and answers. Its answer is the only thing that can complete a payment." },
      { tone: "done", title: "Debits equal credits", body: "Balanced entries move the money from settlement to the café's wallet. They are never edited afterwards." },
    ],
    end: "Delivered. Both sides are notified.",
  },
  {
    id: "timeout",
    label: "The bank goes quiet",
    stages: [
      { tone: "done", title: "$14.20 leaves your available balance", body: "Same as before: set aside first, sent second." },
      { tone: "done", title: "Nothing unusual", body: "The payment is approved and handed to the bank." },
      { tone: "wait", title: "No answer after three tries", body: "Did the bank book it or not? PayStream doesn't guess. The payment is marked unknown and the money stays held." },
      { tone: "wait", title: "Settled once the bank is sure", body: "A background job keeps asking. If the bank has it, it's delivered. If the bank never received it, a reversing entry gives it back." },
    ],
    end: "Held, never lost, and never sent twice.",
  },
  {
    id: "fraud",
    label: "It looks like fraud",
    stages: [
      { tone: "done", title: "$900.00 leaves your available balance", body: "Reserved, but going nowhere yet." },
      { tone: "wait", title: "Stopped here", body: "A new device, a new payee and far more than you usually send. The payment is held until you confirm it was you, or an analyst looks at it." },
      { tone: "skip", title: "The bank never hears about it", body: "Nothing is sent while the check is open." },
      { tone: "skip", title: "Cancel, and it all comes back", body: "If it wasn't you, one tap returns the full amount to your balance." },
    ],
    end: "Stopped before any money moved.",
  },
];
const TONE: Record<Tone, string> = {
  done: "border-flow bg-[linear-gradient(145deg,#ff7a00,#e04a00)] text-flow-ink shadow-[0_0_44px_-6px_rgb(255_85_0/0.85)]",
  wait: "border-wait-mark bg-wait-soft text-wait shadow-[0_0_34px_-10px_rgb(255_179_71/0.7)]",
  skip: "border-dashed border-line-strong bg-surface text-muted",
};

/** How a payment moves through PayStream, one stage at a time. Pick what happens to it. */
export function PaymentPath() {
  const [scenario, setScenario] = useState(0);
  const [stage, setStage] = useState(0);
  const [auto, setAuto] = useState(true);
  const reduce = useReducedMotion();
  const box = useRef<HTMLDivElement>(null);
  const onScreen = useOnScreen(box);
  const current = SCENARIOS[scenario];

  // Walks through once, then waits. Choosing a stage yourself stops the walk.
  useEffect(() => {
    if (!auto || !onScreen || reduce || stage >= 3) return;
    const timer = setTimeout(() => setStage((s) => s + 1), 2600);
    return () => clearTimeout(timer);
  }, [auto, onScreen, reduce, stage]);

  const play = (index: number) => {
    setScenario(index);
    setStage(0);
    setAuto(true);
  };

  return (
    <div ref={box} className="plate lit overflow-hidden rounded-[26px] p-5 sm:p-9">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="What happens to the payment">
        {SCENARIOS.map((s, i) => (
          <button
            key={s.id}
            type="button"
            aria-pressed={i === scenario}
            onClick={() => play(i)}
            className={cn("relative rounded-[11px] px-4 py-2 text-[15px] transition-colors", i === scenario ? "text-ink" : "text-muted hover:text-ink")}
          >
            {i === scenario && <motion.span layoutId="scenario" className="absolute inset-0 rounded-[11px] border border-flow/50 bg-flow-soft" transition={{ type: "spring", stiffness: 380, damping: 32 }} />}
            <span className="relative">{s.label}</span>
          </button>
        ))}
        <Button variant="quiet" size="sm" className="sm:ml-auto" onClick={() => play(scenario)}>
          <RotateCcw /> Replay
        </Button>
      </div>

      <ol className="relative mt-10 grid grid-cols-4">
        {NAMES.map((name, i) => {
          const Icon = ICONS[i];
          const tone = current.stages[i].tone;
          const reached = i <= stage;
          return (
            <li key={name} className="relative flex flex-col items-center">
              {i > 0 && (
                <span className="absolute top-7 right-1/2 h-[2px] w-full bg-line-strong sm:top-9" aria-hidden>
                  <motion.span
                    className={cn("absolute inset-0 origin-left", tone === "skip" ? "bg-line-strong" : tone === "wait" ? "bg-wait-mark" : "bg-flow")}
                    animate={{ scaleX: reached ? 1 : 0 }}
                    transition={{ duration: reduce ? 0 : 0.7, ease: [0.16, 1, 0.3, 1] }}
                  />
                </span>
              )}
              <button
                type="button"
                aria-current={i === stage ? "step" : undefined}
                onClick={() => {
                  setAuto(false);
                  setStage(i);
                }}
                className="group relative z-10 flex flex-col items-center"
              >
                <motion.span
                  className={cn("grid size-14 place-items-center rounded-[17px] border transition-colors duration-500 sm:size-[72px] sm:rounded-[22px]", reached ? TONE[tone] : "border-line-strong bg-surface-2 text-muted")}
                  animate={{ scale: i === stage ? 1.1 : 1 }}
                  transition={{ type: "spring", stiffness: 320, damping: 18 }}
                >
                  <Icon className="size-6 sm:size-7" aria-hidden />
                </motion.span>
                <span className={cn("mt-3 text-center text-[13px] font-medium sm:text-base", i === stage ? "text-ink" : "text-muted group-hover:text-ink")}>{name}</span>
              </button>
            </li>
          );
        })}
      </ol>

      <div className="mt-8 min-h-[13.5rem] border-t border-line pt-6 sm:min-h-[9.5rem]" aria-live="polite">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={`${scenario}-${stage}`} initial={{ opacity: 0, x: 18 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -12 }} transition={{ duration: 0.22 }} className="max-w-2xl">
            <h3 className="text-xl font-semibold sm:text-2xl">{current.stages[stage].title}</h3>
            <p className="mt-2 text-[17px] text-muted">{current.stages[stage].body}</p>
            {stage === 3 && <p className="mt-3 text-[17px] text-amber">{current.end}</p>}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}

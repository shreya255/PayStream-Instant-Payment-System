import { Suspense, lazy, useRef } from "react";
import { cn } from "@/lib/utils";
import { useOnScreen, useRich3D } from "./pointer";

const OrbScene = lazy(() => import("../three/OrbScene"));

/** What the assistant is really doing, as its event stream reports it. */
export type OrbState = "idle" | "thinking" | "tools" | "responding";

const PACE: Record<OrbState, number> = { idle: 14, thinking: 4, tools: 2, responding: 6 };

/** The orb without WebGL: for phones, small sizes and reduced motion. */
export function FlatOrb({ state, className }: { state: OrbState; className?: string }) {
  const pace = PACE[state];
  return (
    <span className={cn("relative grid shrink-0 place-items-center", className)} aria-hidden>
      <span className="absolute inset-[-18%] rounded-full bg-[radial-gradient(circle,rgb(255_85_0/.4),transparent_65%)]" style={{ opacity: state === "idle" ? 0.6 : 1 }} />
      <span className="absolute inset-0 rounded-full border border-transparent border-t-[#ffb347] border-r-[#ff7a00]/60" style={{ animation: `sweep ${pace}s linear infinite` }} />
      <span className="absolute inset-[9%] rounded-full border border-transparent border-b-[#ff5500] border-l-[#ff7a00]/50" style={{ animation: `sweep ${pace * 1.5}s linear infinite reverse` }} />
      <span
        className="absolute inset-[21%] rounded-full bg-[radial-gradient(circle_at_38%_32%,#ffd9a0,#ff7a00_32%,#c23a00_66%,#3a1002)] shadow-[0_0_18px_rgb(255_85_0/.55)]"
        style={{ animation: `breathe ${Math.max(1.4, pace / 3)}s ease-in-out infinite` }}
      />
    </span>
  );
}

export function Orb({ state, className }: { state: OrbState; className?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const rich = useRich3D();
  const running = useOnScreen(box);
  return (
    <div ref={box} className={cn("relative grid place-items-center", className)} aria-hidden>
      {rich ? (
        <Suspense fallback={<FlatOrb state={state} className="size-3/5" />}>
          <div className="absolute inset-0">
            <OrbScene state={state} running={running} />
          </div>
        </Suspense>
      ) : (
        <FlatOrb state={state} className="size-3/5" />
      )}
    </div>
  );
}

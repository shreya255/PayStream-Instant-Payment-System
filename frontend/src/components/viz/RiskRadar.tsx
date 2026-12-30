import { useEffect, useRef, useState } from "react";
import { formatWhen } from "@/lib/format";
import { formatCents } from "@/lib/money";
import type { FraudAlert, RiskBand } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Tip } from "../ui/misc";

export const BAND_COLOR: Record<RiskBand, string> = { low: "#4fd597", medium: "#ffb347", high: "#ff5500", critical: "#ff4d55" };

/**
 * Which alerts turned up since this page first loaded. Only those animate in, so
 * movement on the page always means something happened.
 */
export function useNewAlerts(alerts: FraudAlert[] | undefined) {
  const seen = useRef<Set<number> | null>(null);
  const [fresh, setFresh] = useState<ReadonlySet<number>>(new Set());
  useEffect(() => {
    if (!alerts) return;
    const ids = alerts.map((a) => a.transaction.id);
    if (!seen.current) {
      seen.current = new Set(ids);
      return;
    }
    const added = ids.filter((id) => !seen.current!.has(id));
    if (!added.length) return;
    for (const id of added) seen.current.add(id);
    setFresh((f) => new Set([...f, ...added]));
  }, [alerts]);
  return fresh;
}

/** Closer to the centre is riskier. The angle is the hour it was sent, midnight at the top. */
export function RiskRadar({ alerts, fresh, onOpen }: { alerts: FraudAlert[]; fresh: ReadonlySet<number>; onOpen: (id: number) => void }) {
  const place = (score: number, at: Date) => {
    const angle = ((at.getHours() + at.getMinutes() / 60) / 24) * Math.PI * 2 - Math.PI / 2;
    const r = 46 * (1 - Math.min(score, 97) / 108);
    return { left: `${50 + Math.cos(angle) * r}%`, top: `${50 + Math.sin(angle) * r}%` };
  };
  const ring = (score: number) => 46 * (1 - score / 108);
  return (
    <div className="relative mx-auto aspect-square w-full max-w-[430px]">
      <svg viewBox="0 0 100 100" className="absolute inset-0" aria-hidden fill="none">
        <defs>
          <radialGradient id="radar-floor">
            <stop offset="0" stopColor="#ff5500" stopOpacity=".2" />
            <stop offset="1" stopColor="#ff5500" stopOpacity=".02" />
          </radialGradient>
        </defs>
        <circle cx="50" cy="50" r="46" fill="url(#radar-floor)" stroke="#3a2415" strokeWidth=".4" />
        {[31, 61, 81].map((s) => (
          <circle key={s} cx="50" cy="50" r={ring(s)} stroke={s === 81 ? "#ff4d55" : "#ff7a00"} strokeOpacity={s === 81 ? 0.55 : 0.28} strokeWidth=".35" strokeDasharray={s === 81 ? undefined : "1.2 1.4"} />
        ))}
        <path d="M50 4V96M4 50H96" stroke="#ff7a00" strokeOpacity=".13" strokeWidth=".3" />
        {[31, 61, 81].map((s) => (
          <text key={s} x="51" y={50 - ring(s) - 0.8} fill="var(--muted)" fontSize="3.1">
            {s}
          </text>
        ))}
      </svg>
      <span className="absolute inset-[4%] rounded-full bg-[conic-gradient(from_0deg,transparent_74%,rgb(255_106_19/.05)_78%,rgb(255_122_0/.38))]" style={{ animation: "sweep 7s linear infinite" }} aria-hidden />
      {(
        [
          ["Midnight", "left-1/2 -top-5 -translate-x-1/2"],
          ["6 am", "top-1/2 -right-1 translate-x-1/4 -translate-y-6"],
          ["Noon", "left-1/2 -bottom-5 -translate-x-1/2"],
          ["6 pm", "top-1/2 -left-1 -translate-x-1/4 -translate-y-6"],
        ] as const
      ).map(([text, at]) => (
        <span key={text} className={cn("absolute text-[13px] whitespace-nowrap text-muted", at)} aria-hidden>
          {text}
        </span>
      ))}
      <ul aria-label="Flagged payments on the radar">
        {alerts.map(({ transaction: t, assessment: a }) => {
          const color = BAND_COLOR[a.band];
          return (
            <li key={t.id} className="absolute -translate-1/2" style={place(a.score, new Date(t.created_at))}>
              <Tip side="top" label={`${t.reference}: score ${a.score}, ${formatCents(t.amount_cents)}, ${formatWhen(t.created_at)}`}>
                <button type="button" onClick={() => onOpen(t.id)} aria-label={`${t.reference}, score ${a.score}, ${a.band} risk`} className="group relative grid size-7 place-items-center">
                  {(fresh.has(t.id) || t.status === "ON_HOLD") && <span className="absolute size-5 animate-ping rounded-full opacity-50" style={{ background: color }} />}
                  <span className={cn("relative transition-transform group-hover:scale-150", a.band === "critical" ? "size-3.5 rotate-45 rounded-[3px]" : "size-3 rounded-full")} style={{ background: color, boxShadow: `0 0 12px ${color}` }} />
                </button>
              </Tip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

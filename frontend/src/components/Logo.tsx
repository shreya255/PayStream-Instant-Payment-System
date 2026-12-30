import { useId } from "react";
import { cn } from "@/lib/utils";

export function WaveMark({ className }: { className?: string }) {
  const id = useId();
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8", className)} aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#ff5500" />
          <stop offset="1" stopColor="#ffb347" />
        </linearGradient>
      </defs>
      <rect x=".5" y=".5" width="31" height="31" rx="8" fill="#0e0d0d" stroke="#393633" />
      <path d="M6 13c3.3-4 6.7-4 10 0s6.7 4 10 0" fill="none" strokeWidth="2.6" strokeLinecap="round" stroke={`url(#${id})`} />
      <path d="M6 20c3.3-4 6.7-4 10 0s6.7 4 10 0" fill="none" strokeWidth="2.6" strokeLinecap="round" stroke="#f5f5f5" />
    </svg>
  );
}

export function Logo({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5 font-display font-semibold tracking-[-0.02em]", className)}>
      <WaveMark />
      {!compact && <span className="text-[17px]">PayStream AI</span>}
    </span>
  );
}

import { cn } from "@/lib/utils";

export function WaveMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8", className)} aria-hidden>
      <rect width="32" height="32" rx="8" className="fill-[#2a2147] dark:fill-[#a08cf0]" />
      <path d="M6 13c3.3-4 6.7-4 10 0s6.7 4 10 0" fill="none" strokeWidth="2.6" strokeLinecap="round" className="stroke-[#c4b5fd] dark:stroke-[#2a2147]/60" />
      <path d="M6 20c3.3-4 6.7-4 10 0s6.7 4 10 0" fill="none" strokeWidth="2.6" strokeLinecap="round" className="stroke-white dark:stroke-[#14111d]" />
    </svg>
  );
}

export function Logo({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5 font-semibold tracking-[-0.01em]", className)}>
      <WaveMark />
      {!compact && <span className="text-[17px]">PayStream AI</span>}
    </span>
  );
}

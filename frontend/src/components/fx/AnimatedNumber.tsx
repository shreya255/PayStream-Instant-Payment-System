import { animate, useReducedMotion } from "framer-motion";
import { useEffect, useRef } from "react";
import { formatCents } from "@/lib/money";
import { cn } from "@/lib/utils";

/**
 * A figure that rolls to its new value when the value changes, and only then. Pass `from`
 * to roll once on arrival (a payment's result). Screen readers get the final value.
 */
export function AnimatedNumber({
  value,
  from,
  format = formatCents,
  className,
}: {
  value: number;
  from?: number;
  format?: (value: number) => string;
  className?: string;
}) {
  const shown = useRef<HTMLSpanElement>(null);
  const last = useRef(from ?? value);
  const reduce = useReducedMotion();
  const formatter = useRef(format);
  formatter.current = format;

  useEffect(() => {
    const write = (n: number) => {
      last.current = n;
      if (shown.current) shown.current.textContent = formatter.current(Math.round(n));
    };
    if (reduce || last.current === value) {
      write(value);
      return;
    }
    const run = animate(last.current, value, { duration: 0.9, ease: [0.16, 1, 0.3, 1], onUpdate: write, onComplete: () => write(value) });
    return () => run.stop();
  }, [value, reduce]);

  return (
    <span className={cn("tabular", className)}>
      <span ref={shown} aria-hidden>
        {format(Math.round(last.current))}
      </span>
      <span className="sr-only">{format(value)}</span>
    </span>
  );
}

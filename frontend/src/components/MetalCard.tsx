import { motion, useMotionTemplate, useMotionValue, useReducedMotion, useSpring, useTransform } from "framer-motion";
import { type ReactNode, useEffect } from "react";
import { cn } from "@/lib/utils";
import { useFinePointer } from "./fx/pointer";

const BRUSHED =
  "repeating-linear-gradient(92deg, rgb(255 255 255 / 0.018) 0 1px, transparent 1px 3px), linear-gradient(128deg, #2b2826 0%, #131211 30%, #0a0a0a 52%, #1d1a18 74%, #0c0b0b 100%)";

function Face({ children, back, glare }: { children: ReactNode; back?: boolean; glare: ReturnType<typeof useMotionTemplate> }) {
  return (
    <div
      className="absolute inset-0 overflow-hidden rounded-[22px] [backface-visibility:hidden]"
      style={{
        transform: back ? "rotateY(180deg)" : undefined,
        background: BRUSHED,
        boxShadow: "inset 0 1px 0 rgb(255 255 255 / 0.16), inset 0 0 0 1px rgb(255 122 0 / 0.32), inset 0 -14px 40px -22px rgb(255 85 0 / 0.9)",
      }}
    >
      <svg viewBox="0 0 400 250" className="absolute inset-0 size-full" aria-hidden preserveAspectRatio="xMidYMid slice">
        {[0, 1, 2, 3].map((i) => (
          <path key={i} d={`M-20 ${150 + i * 24}c70-62 140-62 210 0s140 62 230 0`} fill="none" stroke="#ff7a00" strokeOpacity={0.16 - i * 0.032} strokeWidth="1.4" />
        ))}
      </svg>
      <motion.div className="absolute inset-0 mix-blend-screen" style={{ background: glare }} aria-hidden />
      <div className="relative flex size-full flex-col p-[clamp(1.1rem,5%,1.75rem)]">{children}</div>
    </div>
  );
}

/** A black metal card that tilts to the cursor, catches the light and turns over. */
export function MetalCard({ front, back, flipped = false, float = false, className }: { front: ReactNode; back?: ReactNode; flipped?: boolean; float?: boolean; className?: string }) {
  const reduce = useReducedMotion();
  const tilts = useFinePointer() && !reduce;
  const px = useMotionValue(0.5);
  const py = useMotionValue(0.2);
  const spring = { stiffness: 170, damping: 20 };
  const rx = useSpring(useTransform(py, [0, 1], [7, -7]), spring);
  const tiltY = useSpring(useTransform(px, [0, 1], [-9, 9]), spring);
  const turn = useSpring(flipped ? 180 : 0, { stiffness: 120, damping: 17 });
  useEffect(() => {
    turn.set(flipped ? 180 : 0);
  }, [flipped, turn]);
  const ry = useTransform(() => tiltY.get() + turn.get());
  const gx = useTransform(px, (v) => `${v * 100}%`);
  const gy = useTransform(py, (v) => `${v * 100}%`);
  const glare = useMotionTemplate`radial-gradient(60% 80% at ${gx} ${gy}, rgb(255 179 71 / 0.24), rgb(255 85 0 / 0.07) 45%, transparent 75%)`;
  return (
    <div className={cn("relative aspect-[1.6] w-full [perspective:1200px]", className)} style={float && !reduce ? { animation: "float-y 7s ease-in-out infinite" } : undefined}>
      <div className="absolute inset-x-[8%] -bottom-3 h-10 rounded-full bg-electric/30 blur-2xl" aria-hidden />
      <motion.div
        className="absolute inset-0 [transform-style:preserve-3d]"
        style={{ rotateX: tilts ? rx : 0, rotateY: ry }}
        onPointerMove={(e) => {
          if (!tilts) return;
          const box = e.currentTarget.parentElement!.getBoundingClientRect();
          px.set((e.clientX - box.left) / box.width);
          py.set((e.clientY - box.top) / box.height);
        }}
        onPointerLeave={() => {
          px.set(0.5);
          py.set(0.2);
        }}
      >
        <div inert={flipped} className="absolute inset-0">
          <Face glare={glare}>{front}</Face>
        </div>
        <div inert={!flipped} className="absolute inset-0 [transform-style:preserve-3d]">
          <Face back glare={glare}>
            {back}
          </Face>
        </div>
      </motion.div>
    </div>
  );
}

export function Chip({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 44 34" className={cn("h-8 w-[42px]", className)} aria-hidden>
      <defs>
        <linearGradient id="chip" x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#ffd9a0" />
          <stop offset=".5" stopColor="#c67a2c" />
          <stop offset="1" stopColor="#ffc777" />
        </linearGradient>
      </defs>
      <rect width="44" height="34" rx="7" fill="url(#chip)" />
      <path d="M0 11h14M0 23h14M30 11h14M30 23h14M14 0v34M30 0v34M14 17h16" stroke="#5b330f" strokeOpacity=".6" fill="none" />
    </svg>
  );
}

/** The mark pressed into the metal: a dark line with a lit lower edge. */
export function EmbossedMark({ className }: { className?: string }) {
  const waves = "M6 13c3.3-4 6.7-4 10 0s6.7 4 10 0M6 20c3.3-4 6.7-4 10 0s6.7 4 10 0";
  return (
    <svg viewBox="0 0 32 32" className={cn("size-9", className)} aria-hidden fill="none" strokeWidth="2.8" strokeLinecap="round">
      <path d={waves} stroke="#ffb347" strokeOpacity=".55" transform="translate(0 .7)" />
      <path d={waves} stroke="#050505" transform="translate(0 -.5)" />
      <path d={waves} stroke="#4b4642" />
    </svg>
  );
}

import { cn } from "@/lib/utils";

const NOISE =
  "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 .5 0'/></filter><rect width='180' height='180' filter='url(%23n)'/></svg>\")";

/** The room every page sits in: black, a grid you barely see, and two slow warm lights. */
export function Ambient({ strong = false }: { strong?: boolean }) {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden bg-void">
      <div
        className={cn("absolute -top-[30vh] right-[-12vw] size-[70vw] rounded-full will-change-transform", strong ? "opacity-90" : "opacity-55")}
        style={{ background: "radial-gradient(closest-side, rgb(255 85 0 / 0.2), rgb(255 85 0 / 0.05) 55%, transparent)", animation: "drift-a 38s ease-in-out infinite alternate" }}
      />
      <div
        className={cn("absolute bottom-[-38vh] left-[-14vw] size-[62vw] rounded-full will-change-transform", strong ? "opacity-80" : "opacity-45")}
        style={{ background: "radial-gradient(closest-side, rgb(255 179 71 / 0.12), rgb(255 122 0 / 0.04) 55%, transparent)", animation: "drift-b 46s ease-in-out infinite alternate" }}
      />
      <div className="grid-lines absolute inset-0 [mask-image:radial-gradient(ellipse_at_60%_10%,black,transparent_72%)]" />
      <div className="absolute inset-0 opacity-[0.05]" style={{ backgroundImage: NOISE }} />
    </div>
  );
}

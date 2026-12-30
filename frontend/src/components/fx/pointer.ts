import { useReducedMotion } from "framer-motion";
import { useEffect, useState } from "react";

/**
 * One listener for every `.lit` surface: tells it where the cursor is, so its light can
 * follow. Writes CSS variables only, so nothing re-renders.
 */
export function installPointerLight() {
  if (!window.matchMedia("(pointer: fine)").matches) return;
  let lit: HTMLElement | null = null;
  let frame = 0;
  document.addEventListener(
    "pointermove",
    (event) => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const next = event.target instanceof Element ? event.target.closest<HTMLElement>(".lit") : null;
        if (lit && lit !== next) delete lit.dataset.lit;
        lit = next;
        if (!lit) return;
        const box = lit.getBoundingClientRect();
        lit.style.setProperty("--mx", `${event.clientX - box.left}px`);
        lit.style.setProperty("--my", `${event.clientY - box.top}px`);
        lit.dataset.lit = "";
      });
    },
    { passive: true },
  );
}

function useMedia(query: string) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);
  return matches;
}

export const useFinePointer = () => useMedia("(pointer: fine)");

/** True where 3D scenes are worth their cost: a wide screen, WebGL, and motion allowed. */
export function useRich3D() {
  const reduce = useReducedMotion();
  const wide = useMedia("(min-width: 900px)");
  const [webgl] = useState(() => {
    try {
      return Boolean(document.createElement("canvas").getContext("webgl2"));
    } catch {
      return false;
    }
  });
  return wide && webgl && !reduce;
}

/** Whether an element is on screen, so its animation can stop when it isn't. */
export function useOnScreen(ref: React.RefObject<Element | null>) {
  const [on, setOn] = useState(true);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new IntersectionObserver(([entry]) => setOn(entry.isIntersecting), { rootMargin: "80px" });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return on;
}

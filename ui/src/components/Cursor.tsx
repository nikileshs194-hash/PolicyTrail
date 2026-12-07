import { useEffect, useRef } from "react";

/**
 * A quiet cursor ring for the marketing hero only. It grows over links and buttons and says "Open"
 * over the citation targets. Off on touch, off over text fields, and never replaces the real cursor.
 */
export default function Cursor() {
  const el = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ring = el.current!;
    let x = 0;
    let y = 0;
    let tx = 0;
    let ty = 0;
    let raf = 0;
    const loop = () => {
      x += (tx - x) * 0.2;
      y += (ty - y) * 0.2;
      ring.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      raf = requestAnimationFrame(loop);
    };
    const move = (e: PointerEvent) => {
      tx = e.clientX;
      ty = e.clientY;
      const t = e.target as HTMLElement | null;
      const field = t?.closest("input, textarea, select, [contenteditable]");
      ring.classList.toggle("on", !field);
      const hot = t?.closest("a, button, summary, [role=option]");
      ring.classList.toggle("big", !!hot && !field);
    };
    const leave = () => ring.classList.remove("on");
    window.addEventListener("pointermove", move, { passive: true });
    document.addEventListener("pointerleave", leave);
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("pointermove", move);
      document.removeEventListener("pointerleave", leave);
    };
  }, []);

  return <div ref={el} className="cursor" aria-hidden="true" />;
}

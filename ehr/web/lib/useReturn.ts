import { useEffect, useRef } from "react";

// Runs fn when the person comes back to this window (not on a timer: every look at a chart is written to the audit log).
export function useReturn(fn: () => void) {
  const f = useRef(fn); f.current = fn;
  useEffect(() => {
    let last = Date.now();
    const back = () => { if (document.visibilityState !== "visible" || Date.now() - last < 5000) return; last = Date.now(); f.current(); };
    const checked = () => f.current();   // public demo: the checks of this chart are ready (lib/demo.ts)
    window.addEventListener("demo-checked", checked);
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    return () => { window.removeEventListener("demo-checked", checked); window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); };
  }, []);
}

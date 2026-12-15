import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "./Icons";

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

/**
 * Accessible dialog: moves focus in, traps Tab, closes on Escape, and on close puts focus back on the control that
 * opened it and restores the page scroll position. `sheet` = a side panel from the right edge.
 */
export function Dialog({ title, onClose, children, footer, sheet = false, testId }: {
  title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; sheet?: boolean; testId?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const scroll = window.scrollY;
    const root = ref.current!;
    (root.querySelector<HTMLElement>("[data-autofocus]") ?? root.querySelector<HTMLElement>(FOCUSABLE) ?? root).focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
      if (e.key !== "Tab") return;
      const items = [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!items.length) { e.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === root)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      // Restore focus (without scrolling the page) and the scroll position the physician left.
      if (opener && document.contains(opener)) opener.focus({ preventScroll: true });
      window.scrollTo({ top: scroll });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className={"scrim" + (sheet ? " sheet" : "")} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title} ref={ref} tabIndex={-1} data-testid={testId}>
        <header>
          <h2>{title}</h2>
          <button className="iconbtn" onClick={onClose} aria-label={`Close ${title}`}><Icon n="x" /></button>
        </header>
        <div className="body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  );
}

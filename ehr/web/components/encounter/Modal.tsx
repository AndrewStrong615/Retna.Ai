"use client";
// A modal dialog drawn on document.body (so no column or bar can sit on top of it), with focus moved in and Escape to close.
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

// Keyboard: the dialog owns it while open. Tab / Shift Tab cycle inside it (focus trap), Escape closes, and global
// shortcuts (J / K patients, Ctrl K search, ...) stay off because lib/keys.ts sees an open aria-modal dialog.
const FOCUSABLE = "button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex='-1'])";
export function Modal({ label, onClose, children, testId, narrow, attrs, className }: { label: string; onClose: () => void; children: React.ReactNode; testId?: string; narrow?: boolean; attrs?: Record<string, string>; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    // The element marked data-autofocus, else the dialog itself (never a button by default): a key still held from the
    // press that opened the dialog repeats onto whatever has focus, so focus must not start on an action. The sign
    // dialog marks nothing, so Tab is needed to reach its Sign button (a separate, deliberate key press).
    (ref.current?.querySelector<HTMLElement>("[data-autofocus]:not([disabled])") ?? ref.current)?.focus();
    return () => prev?.focus?.();
  }, []);
  // A button that is switched off by its own press (Sign, while it saves) loses the focus to the page behind: Escape and Tab must still belong to the dialog.
  const close = useRef(onClose); close.current = onClose;
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.target !== document.body || e.key !== "Escape" && e.key !== "Tab" || [...document.querySelectorAll(".dlg2")].pop() !== ref.current) return;
      e.preventDefault(); e.stopPropagation(); if (e.key === "Escape") close.current(); else ref.current?.focus();
    };
    document.addEventListener("keydown", on, true); return () => document.removeEventListener("keydown", on, true);
  }, []);
  return createPortal(
    <div className="ws"><div className="scrim2" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={"dlg2" + (narrow ? " narrow" : "") + (className ? ` ${className}` : "")} role="dialog" aria-modal="true" aria-label={label} data-testid={testId} tabIndex={-1} {...attrs} onKeyDown={(e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); return; }
        if (e.key !== "Tab" || !ref.current) return;
        const f = [...ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
        if (!f.length) return;
        // data-tablast: reached after everything else, wherever it is drawn (the sign dialog's questions stand above Sign, but Sign stays the first stop)
        const last = f.filter((x) => x.closest("[data-tablast]"));
        if (last.length) {
          const o = [...f.filter((x) => !last.includes(x)), ...last], at = o.indexOf(document.activeElement as HTMLElement);
          e.preventDefault(); o[e.shiftKey ? (at <= 0 ? o.length - 1 : at - 1) : (at + 1) % o.length].focus(); return;
        }
        const i = f.indexOf(document.activeElement as HTMLElement);
        if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
        else if (!e.shiftKey && (i === -1 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
      }}>{children}</div>
    </div></div>, document.body);
}

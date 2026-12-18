"use client";
// A modal dialog drawn on document.body (so no column or bar can sit on top of it), with focus moved in and Escape to close.
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

// Keyboard: the dialog owns it while open. Tab / Shift Tab cycle inside it (focus trap), Escape closes, and global
// shortcuts (J / K patients, Ctrl K search, ...) stay off because lib/keys.ts sees an open aria-modal dialog.
const FOCUSABLE = "button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex='-1'])";
export function Modal({ label, onClose, children, testId, narrow, attrs }: { label: string; onClose: () => void; children: React.ReactNode; testId?: string; narrow?: boolean; attrs?: Record<string, string> }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    // the element marked data-autofocus first (the sign dialog: its Sign button, so Enter confirms), else the first button
    (ref.current?.querySelector<HTMLElement>("[data-autofocus]:not([disabled])") ?? ref.current?.querySelector<HTMLElement>("button"))?.focus();
    return () => prev?.focus?.();
  }, []);
  return createPortal(
    <div className="ws"><div className="scrim2" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={"dlg2" + (narrow ? " narrow" : "")} role="dialog" aria-modal="true" aria-label={label} data-testid={testId} {...attrs} onKeyDown={(e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); return; }
        if (e.key !== "Tab" || !ref.current) return;
        const f = [...ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
        if (!f.length) return;
        const i = f.indexOf(document.activeElement as HTMLElement);
        if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
        else if (!e.shiftKey && (i === -1 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
      }}>{children}</div>
    </div></div>, document.body);
}

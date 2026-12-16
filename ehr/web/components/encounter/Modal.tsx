"use client";
// A modal dialog drawn on document.body (so no column or bar can sit on top of it), with focus moved in and Escape to close.
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

export function Modal({ label, onClose, children, testId, narrow }: { label: string; onClose: () => void; children: React.ReactNode; testId?: string; narrow?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("[data-autofocus],button")?.focus();
    return () => prev?.focus?.();
  }, []);
  return createPortal(
    <div className="ws"><div className="scrim2" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={"dlg2" + (narrow ? " narrow" : "")} role="dialog" aria-modal="true" aria-label={label} data-testid={testId} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>{children}</div>
    </div></div>, document.body);
}

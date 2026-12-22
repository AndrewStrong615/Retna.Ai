"use client";
// One line for the signing window: today's scans that nobody has read. Says it, never blocks signing (they stay on Tasks until read).
// It asks the server nothing: the scans on this page already know, so the line is there when the window opens and never moves its buttons.
import { useEffect, useReducer, useState } from "react";
import { SCANS_CHANGED, unreadScans, unsaved } from "@/components/ScanReads";

export function ScanHint({ encounterId, onGo }: { encounterId: string; onGo?: () => void }) {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => { window.addEventListener(SCANS_CHANGED, redraw); return () => window.removeEventListener(SCANS_CHANGED, redraw); }, []);
  const n = unreadScans.get(encounterId) ?? 0, [atFirst] = useState(n);
  if (!atFirst) return null;                                          // a line that appears later would push the Sign button away under the finger
  return !n ? <p className="muted" data-testid="scan-hint">Every scan of this visit is read.</p> : <p className="warn" data-testid="scan-hint" data-tablast>{n === 1 ? "1 scan of this visit is not read yet." : `${n} scans of this visit are not read yet.`}{unsaved() ? " What you typed for a scan is not saved." : ""} <button type="button" className="link" onClick={() => { onGo?.(); setTimeout(() => document.getElementById("scans")?.scrollIntoView({ block: "start" })); }}>Show {n === 1 ? "it" : "them"}</button></p>;
}

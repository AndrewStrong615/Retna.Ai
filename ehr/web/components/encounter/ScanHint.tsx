"use client";
// The signing window's part about today's scans that nobody has read: one line, and under it the scans themselves (SignScans).
// Says it, never blocks signing (they stay on Tasks until read). It asks the server nothing: the scans on this page already know.
import { useEffect, useReducer, useState } from "react";
import { openReads, SCANS_CHANGED, unknownScans, unreadScans, unsaved } from "@/components/ScanReads";
import { noRepeat } from "@/lib/keys";
import { SignScans } from "./SignScans";

/** Redraws when the page's scans change; the visit's number of unread scans. */
export function useUnread(encounterId?: string): number {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => { window.addEventListener(SCANS_CHANGED, redraw); return () => window.removeEventListener(SCANS_CHANGED, redraw); }, []);
  return encounterId ? unreadScans.get(encounterId) ?? 0 : 0;
}

export function ScanHint({ encounterId, onGo }: { encounterId: string; onGo?: () => void }) {
  const now = useUnread(encounterId), [atFirst] = useState({ n: now, typed: unsaved(), unknown: unknownScans.has(encounterId), list: openReads.get(encounterId) }), { n } = atFirst, props = openReads.get(encounterId) ?? atFirst.list;
  const page = <button type="button" className="link" onClick={() => { onGo?.(); setTimeout(() => document.getElementById("scans")?.scrollIntoView({ block: "start" })); }}>Show on the page</button>;
  if (!n && atFirst.unknown) return <section className="scanask" aria-label="Scans not checked" data-tablast onKeyDown={noRepeat}><p className="warn" data-testid="scan-hint">Today&rsquo;s scans could not be checked, so it is not known whether one is still unread. {page}</p></section>;
  if (!n) return null;
  // One line whatever happens meanwhile: a line that appears, wraps or goes would move the buttons below it under the finger.
  return (
    <section className="scanask" aria-label="Scans not read yet" data-tablast onKeyDown={noRepeat}>
      <p className={now ? "warn" : "ok"} data-testid="scan-hint">{!now ? "Every scan of this visit is read." : now === 1 ? "1 scan of this visit is not read yet." : `${now} scans of this visit are not read yet.`}{now > 0 && atFirst.typed && !props ? " What you typed for a scan is not saved." : ""} {page}</p>
      {props && <SignScans {...props} />}
    </section>);
}

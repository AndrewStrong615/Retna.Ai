"use client";
// One line for the signing window: today's scans that nobody has read. Says it, never blocks signing (they stay on Tasks until read).
import { useEffect } from "react";
import { DEMO } from "@/lib/api";
import { SCANS_CHANGED, useScanWords } from "@/components/ScanReads";

export function ScanHint({ encounterId, onGo }: { encounterId: string; onGo?: () => void }) {
  const { w, load } = useScanWords(encounterId, !DEMO);
  useEffect(() => { const f = () => void load(); window.addEventListener(SCANS_CHANGED, f); return () => window.removeEventListener(SCANS_CHANGED, f); });
  const n = w?.studies.length ?? 0;
  if (!n) return null;
  return <p className="warn" data-testid="scan-hint">{n === 1 ? "1 scan of today is not read yet." : `${n} scans of today are not read yet.`} <button type="button" className="link" onClick={() => { onGo?.(); setTimeout(() => document.getElementById("scans")?.scrollIntoView({ block: "start" })); }}>Show {n === 1 ? "it" : "them"}</button></p>;
}

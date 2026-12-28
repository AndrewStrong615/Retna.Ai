"use client";
// "Write the prescription": a dictated drug whose words nobody can be sure of, laid out as name, eye and directions for the physician to correct. Nothing is prescribed
// before the last button, which says the whole line. The sentences around the words stand above it: what speaks against the drug is often said there.
import { Fragment, useEffect, useRef } from "react";
import { writeRx, type Item, type Note, type Write, type Writing } from "@/lib/encounter/model";

const EYES = [["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both eyes"], ["NA", "Not for the eye"]] as const;
/** The form for these words. A drop whose eye was not said waits for it. */
export const startWriting = (lines: Write[], item?: string): Writing => ({ item, rows: lines.map((x) => ({ ...x, pick: x.eye === "NA" && !x.oral })) });

export function WriteRx({ v, set, note, item, file, disabled }: { v: Writing; set: (v: Writing | null) => void; note: Note; item?: Item; file: (make: (n: Note) => Note | null) => void; disabled: boolean }) {
  const box = useRef<HTMLDivElement>(null), opened = useRef(Date.now());
  useEffect(() => { const t = setTimeout(() => { box.current?.scrollIntoView({ block: "center" }); box.current?.querySelector<HTMLElement>("[data-first]")?.focus(); }); return () => clearTimeout(t); }, []);      // later: a window that closes gives the cursor back first
  const { label, note: ready } = writeRx(note, v.rows, item);
  const edit = (k: number, x: Partial<Writing["rows"][number]>) => set({ ...v, rows: v.rows.map((r, j) => j === k ? { ...r, ...x } : r) });
  return (
    <div ref={box} className="writerx" role="group" aria-label="Write the prescription" data-testid="write-rx"
      onKeyDown={(e) => { if (/^[1-3]$/.test(e.key) && Date.now() - opened.current < 400) e.preventDefault(); }}>{/* the key that opened the form, pressed twice, is no direction */}
      {v.rows.map((r, k) => <Fragment key={k}>
        {r.said && r.said !== v.rows[k - 1]?.said && <p className="small">Said: “{r.said}”</p>}
        <label>Medicine<input value={r.name} maxLength={200} disabled={disabled} onChange={(e) => edit(k, { name: e.target.value })} /></label>
        <label>Eye<select value={r.pick ? "" : r.eye} data-first={k === 0 && r.pick || undefined} disabled={disabled} onChange={(e) => edit(k, e.target.value ? { eye: e.target.value, pick: false } : { eye: "NA", pick: true })}>
          {r.pick && <option value="" disabled>Choose…</option>}{EYES.map(([e, say]) => <option key={e} value={e}>{say}</option>)}</select></label>
        <label className="wide">Directions<textarea rows={2} value={r.sig} maxLength={500} data-first={k === 0 && !r.pick || undefined} disabled={disabled} onChange={(e) => edit(k, { sig: e.target.value })} /></label>
        {v.rows.length > 1 && <button onClick={() => set({ ...v, rows: v.rows.filter((_, j) => j !== k) })}>Not this one</button>}
      </Fragment>)}
      <div className="acts even"><button disabled={disabled || !ready} onClick={() => { file((n) => writeRx(n, v.rows, item).note); set(null); }} data-testid="write-rx-file">{label}</button><button onClick={() => set(null)}>Cancel</button></div>
    </div>);
}

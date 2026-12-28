"use client";
// What the patient really takes, compared with the medication list (backend/app/told_meds.py; components/encounter/Takes.tsx). A moment after the dictated text, the note or the list has changed the
// server reads the words again and answers one row per thing that is not so on the list. Nothing reaches or leaves the list without a press, and a press files exactly its row through the
// chart's own routes. A row nobody pressed holds nothing up: signing makes one technician task of all of them. "Not needed" is remembered here and goes with the signature.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { whenFree } from "@/lib/urgent";
import { EYES } from "@/lib/assistant/doing";
import { saidMeds, type TakesRow } from "./adapter";
import type { useEncounter } from "./useEncounter";

const SETTLE_MS = 1200, AGAIN_MS = [3000, 8000, 20000];      // a sentence is not read while its next words arrive; then what happens after no answer
export type Did = { row: TakesRow; visit: string; /** the words are not in the text or the note any more, the list was changed all the same */ gone?: boolean; /** what stands on the list now */ text: string; undo: (() => Promise<unknown>) | null; busy?: boolean; err?: string };
export type Press = "add" | "off" | "not using" | "differently" | "again";

export function useTakes(w: ReturnType<typeof useEncounter>) {
  const visit: string | undefined = w.enc?.encounter_id, on = w.open && w.provider && !w.fromRecording && !!visit;
  const [all, setAll] = useState<TakesRow[]>([]), [did, setDid] = useState<Did[]>([]), [left, setLeft] = useState<string[]>([]), [state, setState] = useState<Record<string, { busy?: boolean; err?: string }>>({});
  const n = w.note, body = on && (n || w.transcript.trim()) ? JSON.stringify({ transcript: n ? "" : w.transcript, note: !!n, told: n?.told ?? [], plan_text: n?.findings.plan_text || null, medications: (n?.medications ?? []).map((m) => m.name).filter(Boolean) }) : "";
  const list = JSON.stringify((w.enc?.context?.medications ?? []).map((m: any) => [m.med_id, m.sig, m.eye, m.use_words])), key = body && `${n?.draft_version ?? ""} ${list} ${body}`;
  const now = useRef({ key, body, visit, w, order: [] as string[] }); Object.assign(now.current, { key, body, visit, w });
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined), turn = useRef(0);
  const ask = useCallback(async (tries: number) => {
    const { key, body, visit } = now.current, mine = ++turn.current; if (!key || !visit) return;
    const rows = await saidMeds(visit, body).then((x) => x.lines, () => null);
    if (turn.current !== mine || now.current.key !== key) return;      // the words have changed meanwhile: they are asked about by themselves
    if (rows) whenFree(() => { if (turn.current === mine) setAll(rows); }); else if (AGAIN_MS[tries]) timer.current = setTimeout(() => ask(tries + 1), AGAIN_MS[tries]);
  }, []);
  // "Not needed" outlives a reload, or what was put away once would be the technician's task after all
  const KEPT = `takes-left ${visit}`;
  useEffect(() => { setAll([]); setDid([]); setState({}); now.current.order = []; try { setLeft(JSON.parse(sessionStorage.getItem(KEPT) ?? "[]")); } catch { setLeft([]); } }, [visit]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { turn.current++; if (!key) { setAll([]); return; } timer.current = setTimeout(() => ask(0), SETTLE_MS); return () => clearTimeout(timer.current); }, [key, ask]);

  // what this page itself has just written on a line, until the chart has been read again: "Undo" and at once the other button would else be refused as somebody else's change
  const wrote = useRef<Record<string, string | null>>({}); useEffect(() => { wrote.current = {}; }, [list, visit]);
  /** `seen`: what stands on the line at this moment, as far as this page knows; other words there are not written over. */
  const use = (r: TakesRow, kind: "not using" | "differently" | null, words: string | null, seen: string | null, day?: string | null) => api(`/medications/${r.med_id}/use`, { body: { kind, words, seen, encounter_id: visit, ...(day && { on: day }) } }).then((x) => { wrote.current[r.med_id!] = words; return x; });
  /** Exactly what the button says. `eye`: chosen on the row when nobody said one. */
  const press = async (r: TakesRow, what: Press, eye?: string) => {
    if (state[r.id]?.busy) return; const pid = w.enc.patient_id, set = (x: { busy?: boolean; err?: string }) => setState((s) => ({ ...s, [r.id]: x })); set({ busy: true });
    const known = (w.enc.context?.medications ?? []).find((m: any) => m.med_id === r.med_id), was = r.med_id && wrote.current[r.med_id] === null ? null : known, seen: string | null = was?.use_words ?? null, back = (now: string | null) => () => use(r, was?.use_kind ?? null, was?.use_words ?? null, now, was?.use_on); let done: Pick<Did, "text" | "undo">;
    try {
      if (what === "add") {
        const e = eye ?? r.eye ?? "NA", m = await api<{ med_id: string }>(`/patients/${pid}/medications`, { body: { name: r.name, eye: e, sig: r.sig, unless_listed: true } });
        done = { text: `On the list now: ${[r.name, EYES[e as keyof typeof EYES], r.sig].filter(Boolean).join(", ")}`, undo: () => api(`/medications/${m.med_id}/stop`, { body: { reason: "Entered by mistake at the visit", mistake: true } }) };
      } else if (what === "off") { await api(`/medications/${r.med_id}/stop`, { body: { reason: r.said.slice(0, 300) } }); done = { text: `Taken off the list: ${r.label}`, undo: null }; }
      else if (what === "again") { await use(r, null, null, seen); done = { text: `Used as the list says again: ${r.label}`, undo: back(null) }; }
      else { await use(r, what, r.said, seen); done = { text: `Stays on the list, with these words: ${r.label}`, undo: back(r.said) }; }
    } catch (x) { set({ err: `Not saved: ${errText(x)}` }); return; }
    set({}); if (now.current.visit !== visit) return;
    setDid((d) => [...d.filter((x) => x.row.id !== r.id), { row: r, visit: visit!, ...done }]); void now.current.w.refreshChart();
  };
  const undo = async (id: string) => {
    const d = did.find((x) => x.row.id === id); if (!d?.undo || d.busy) return; const set = (x: Partial<Did>) => setDid((all) => all.map((y) => (y.row.id === id ? { ...y, ...x } : y))); set({ busy: true, err: "" });
    try { await d.undo(); setDid((all) => all.filter((y) => y.row.id !== id)); setAll((a) => (a.some((x) => x.id === id) ? a : [...a, d.row])); } catch (x) { set({ busy: false, err: `Not taken back: ${errText(x)}` }); return; }
    if (now.current.visit === d.visit) void now.current.w.refreshChart();
  };
  // each row keeps its place: what is pressed turns into what was done where it stood
  const rows = on ? all.filter((r) => !left.includes(r.id) && !did.some((d) => d.row.id === r.id)) : [], flat = (s: string) => s.toLowerCase().replace(/\W+/g, " ").trim(), said = flat(`${n ? w.made : w.transcript} ${(n?.told ?? []).join(" ")} ${n?.findings.plan_text ?? ""}`), order = now.current.order; for (const r of rows) if (!order.includes(r.id)) order.push(r.id);
  const lines = [...rows.map((row) => ({ row, did: null as Did | null })), ...(on ? did.filter((d) => !left.includes(d.row.id)).map((d) => ({ row: d.row, did: { ...d, gone: !d.row.said.includes("[") && !said.includes(flat(d.row.said)) } as Did | null })) : [])].sort((a, b) => order.indexOf(a.row.id) - order.indexOf(b.row.id));
  return { lines, state, press, undo, /** "Not needed", or "Close" on a row that is done */ drop: (id: string, seen?: boolean) => { const l = [...left, id]; setLeft(l); if (!seen) try { sessionStorage.setItem(KEPT, JSON.stringify(l)); } catch { /* private window: until the page is loaded again */ } }, left, /** all that was said and is not so on the list */ heard: on ? all : [] };
}
export type Takes = ReturnType<typeof useTakes>;

"use client";
// The one card of the doctor's own plans in a visit (components/encounter/MyPlans.tsx): save this note's plan, use a saved one, or the small list. Its words come from ownPlans.ts, its
// rows from the server (backend/app/own_plans.py). Nothing is saved and nothing goes into the note without the press on the card.
import { useCallback, useEffect, useRef, useState } from "react";
import { errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import * as srv from "@/lib/encounter/adapter";
import { inNote } from "@/lib/encounter/model";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import type { Side } from "./doing";
import { named, type Own, type Plan } from "./ownPlans";

type Base = { n: number; busy?: boolean; err?: string; /** what became of the card before it, or of a second plan that was asked for */ note?: string; /** ticks the doctor changed, by row */ ticks: Record<string, boolean> };
export type Card =
  | Base & { kind: "list"; /** asked for, and there is none of this name */ missing?: string }
  | Base & { kind: "save"; name: string; also: string; v?: srv.KeepPlan; taken?: { plan_id: string; name: string } }
  | Base & { kind: "use"; plan: Plan; eye: Side | null; also: string; v?: srv.UsePlan; /** what the card shows is not what was shown a moment ago */ changed?: boolean };
/** A row by its words: the eye is chosen on the card and must not forget a tick. */
export const rowKey = (r: object) => { const { eye, ...rest } = r as { eye?: string }; void eye; return JSON.stringify(rest); };
/** A row as it is saved, without what only the card needs. */
export const kept = ({ label, tick, new: unknown, ...r }: srv.KeepPlan["rows"][number]) => { void label; void tick; void unknown; return r; };
/** What the card says, without the eye: an eye chosen a moment ago is no news. */
const noEye = (v: srv.UsePlan) => JSON.stringify([v.name, v.also, v.rows.map((r) => [rowKey(r.row), r.tick, r.said, r.tips]), v.out.map((o) => [o.label.replace(/, (?:right eye|left eye|both eyes)/, ""), o.why])]);
const short = (s: string) => (s.length > 28 ? `${s.slice(0, 26).trimEnd()}\u2026` : s);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

const filedLine = (name: string, rows: { label: string }[]) => `In the note now, from your plan “${name}”: ${rows.map((r) => r.label).join("; ")}.`;

export function useOwnPlans(w: ReturnType<typeof useEncounter>, on: boolean) {
  const [plans, setPlans] = useState<Plan[]>([]), [card, setCard] = useState<Card | null>(null), ids = useRef(0);
  const id: string | undefined = w.enc?.encounter_id, now = useRef({ w, card, id }); now.current = { w, card, id };
  const [filed, setFiled] = useState<{ name: string; rows: srv.UsePlan["rows"]; said: string } | null>(null);
  const load = useCallback(() => srv.ownPlans().then((p) => { setPlans(p); return p; }), []);
  useEffect(() => { if (on && id) load().catch(() => {}); }, [on, id, load]);      // could not be read: it is read again when one is asked for
  useEffect(() => { if (!on || !id) setCard(null); }, [on, id]);
  /** Changes the card that is open, never the one that came after it. */
  const patch = (n: number, x: object) => setCard((c) => (c?.n === n ? ({ ...c, ...x } as Card) : c));
  const aside = useRef(""), fresh = () => ({ n: ++ids.current, ticks: {}, note: aside.current });

  /** Opens the card, and says on it what it took the place of, if the doctor had begun with that. */
  const open = (own: Own, more = "") => {
    const was = now.current.card, gone = was && was.kind !== "list" && (Object.keys(was.ticks).length || (was.kind === "use" && was.eye)) ? (was.kind === "use" ? `Your plan \u201c${was.plan.name}\u201d was closed. Nothing of it went into the note.` : "The plan you wanted to keep was closed and not saved.") : "";
    aside.current = [gone, more].filter(Boolean).join(" "); show(own); aside.current = "";
  };
  const show = (own: Own) => {
    if (own.do === "save") return setCard({ ...fresh(), kind: "save", name: own.name, also: own.also });
    if (own.do === "list") { const c = fresh(); setCard({ ...c, kind: "list" }); load().catch((x) => patch(c.n, { err: errText(x) })); return; }
    if (own.plan) return setCard({ ...fresh(), kind: "use", plan: own.plan, eye: own.eye, also: own.also });
    const c = fresh(); setCard({ ...c, kind: "list", busy: true });      // saved in another window, or the plans could not be read before
    load().then((all) => { const p = named(own.name, all, true); setCard((x) => (x?.n !== c.n ? x : p ? { ...c, kind: "use", plan: p, eye: own.eye, also: own.also } : { ...c, kind: "list", missing: own.name })); }).catch((x) => patch(c.n, { busy: false, err: errText(x) }));
  };

  // what the card shows belongs to the note and the words as they stand now
  const basis = JSON.stringify([w.note && [w.note.medications, w.note.orders, w.note.follow_up, w.note.findings.plan_text, w.note.findings.assessment_text], w.transcript]), basisNow = useRef(basis); basisNow.current = basis;
  const look = (c: Card) => { const { w, id } = now.current; return c.kind === "use" ? srv.usePlan(id!, c.plan.plan_id, c.eye, w.note, w.transcript) : c.kind === "save" && w.note ? srv.keepPlan(id!, w.note) : null; };
  /** The plan was replaced or deleted in another window: the one of this name now, or the list. */
  const lost = (c: Card, x: any) => {
    if (c.kind !== "use" || x?.status !== 404) return patch(c.n, { busy: false, err: errText(x) });
    load().then((all) => { const p = named(c.plan.name, all); if (p && p.plan_id === c.plan.plan_id) return patch(c.n, { busy: false, err: errText(x) }); setCard((o) => (o?.n !== c.n ? o : p ? { ...c, ...fresh(), plan: p, v: undefined, err: "", changed: true } : { ...fresh(), kind: "list", missing: c.plan.name })); }).catch(() => patch(c.n, { busy: false, err: errText(x) }));
  };
  const [tries, setTries] = useState(0), eye = card?.kind === "use" ? card.eye : null, had = !!card && "v" in card && !!card.v;
  useEffect(() => {
    if (!card || card.kind === "list") return;
    const n = card.n, c = card; let over = false;
    const t = setTimeout(() => { look(c)?.then((v) => { if (!over) patch(n, { v, err: "" }); }).catch((x) => { if (!over && !now.current.card?.busy) lost(c, x); }); }, had ? 500 : 0);
    return () => { over = true; clearTimeout(t); };
  }, [card?.n, eye, basis, tries]);   // eslint-disable-line react-hooks/exhaustive-deps

  const ticked = (r: object, tick: boolean) => card?.ticks[rowKey(r)] ?? tick;
  const tick = (r: object, to: boolean) => { if (card) patch(card.n, { ticks: { ...card.ticks, [rowKey(r)]: to } }); };
  const close = () => setCard(null);
  /** The ticked rows go into the note. They are looked up once more first: if anything is different by now (an allergy, the note, the words), the card shows that instead. */
  const file = async () => {
    const c = now.current.card; if (c?.kind !== "use" || !c.v || c.busy || !w.note || (c.v.eyed && !c.eye)) return;
    patch(c.n, { busy: true, err: "", changed: false });
    try {
      const asked = basisNow.current, v = (await look(c)) as srv.UsePlan, still = now.current.card;
      if (still?.n !== c.n || still.kind !== "use") return;
      if (!(c.v.eye === c.eye ? same(v, c.v) : noEye(v) === noEye(c.v)) || still.eye !== c.eye || basisNow.current !== asked) return patch(c.n, { v, busy: false, changed: true });
      const rows = v.rows.filter((r) => still.ticks[rowKey(r.row)] ?? r.tick); if (!rows.length) return patch(c.n, { busy: false });
      now.current.w.fileOwn(rows); setCard(null);
      const said = filedLine(v.name, rows); setFiled({ name: v.name, rows, said }); now.current.w.setNotice(said);
    } catch (x) { lost(c, x); }
  };
  // what the line says must stay true: a row that was corrected or taken out, or that a new note does not hold, leaves it, and with the last one the line goes
  useEffect(() => {
    if (!filed) return;
    if (w.notice !== filed.said) { setFiled(null); return; }      // put away, or something else is said there by now
    const rows = w.note ? filed.rows.filter((r) => inNote(w.note!, r.row)) : []; if (rows.length === filed.rows.length) return;
    const said = rows.length ? filedLine(filed.name, rows) : ""; setFiled(rows.length ? { ...filed, rows, said } : null); w.setNotice(said);
  }, [filed, w.note, w.notice]);   // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (replaces?: string) => {
    const c = now.current.card, name = c?.kind === "save" ? c.name.trim() : ""; if (c?.kind !== "save" || !c.v || c.busy || !name) return;
    const rows = c.v.rows.filter((r) => c.ticks[rowKey(kept(r))] ?? r.tick).map(kept); if (!rows.length) return;
    patch(c.n, { busy: true, err: "", taken: undefined });
    try {
      const p = await srv.savePlan(id!, name, rows, replaces); load().catch(() => {}); setCard((x) => (x?.n === c.n ? null : x));
      now.current.w.setNotice(`Saved as your own plan “${p.name}”. At another visit say “Chart, my ${p.name} plan”, or type it.`);
    } catch (x: any) { patch(c.n, { busy: false, ...(x?.detail?.code === "name_taken" ? { taken: { plan_id: x.detail.plan_id, name } } : { err: errText(x) }) }); }
  };
  /** Rename or delete, from the small list. True: it is done. */
  const change = async (f: () => Promise<unknown>): Promise<boolean> => {
    const c = now.current.card; if (!c || c.busy) return false; patch(c.n, { busy: true, err: "" });
    try { await f(); await load(); patch(c.n, { busy: false }); return true; } catch (x) { patch(c.n, { busy: false, err: errText(x) }); return false; }
  };

  /** An open card needs a decision: it holds the signature and is asked about on the way out, like a ready line. */
  const waits = !card || card.kind === "list" ? "" : card.kind === "save" ? "The plan you wanted to keep is not saved yet: save it, or press Never mind." : w.note ? `Your plan “${short(card.plan.name)}” is open and not in the note yet.` : "";
  const waiting = useRef(waits); waiting.current = waits;
  useEffect(() => askBeforeLeaving(() => (waiting.current ? `${waiting.current} Leave this visit all the same?` : "")), []);
  return { plans, card, open, close, patch: (x: object) => { if (card) patch(card.n, x); }, ticked, tick, file, save, waits, again: () => setTries((t) => t + 1), load, rename: (p: Plan, name: string) => change(() => srv.renamePlan(p.plan_id, name)), remove: (p: Plan) => change(() => srv.removePlan(p.plan_id)), use: (p: Plan) => open({ do: "use", name: p.name, plan: p, eye: null, also: "" }) };
}

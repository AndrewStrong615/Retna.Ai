"use client";
// The one card of the doctor's own plans in a visit (components/encounter/MyPlans.tsx): save this note's plan, use a saved one, or the small list. Its words come from ownPlans.ts, its
// rows from the server (backend/app/own_plans.py). Nothing is saved and nothing goes into the note without the press on the card.
import { useCallback, useEffect, useRef, useState } from "react";
import { errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import * as srv from "@/lib/encounter/adapter";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import type { Side } from "./doing";
import { named, type Own, type Plan } from "./ownPlans";

type Base = { n: number; busy?: boolean; err?: string; /** ticks the doctor changed, by row */ ticks: Record<string, boolean> };
export type Card =
  | Base & { kind: "list"; /** asked for, and there is none of this name */ missing?: string }
  | Base & { kind: "save"; name: string; v?: srv.KeepPlan; taken?: { plan_id: string; name: string } }
  | Base & { kind: "use"; plan: Plan; eye: Side | null; also: string; v?: srv.UsePlan; /** what the card shows is not what was shown a moment ago */ changed?: boolean };
/** A row by its words: the eye is chosen on the card and must not forget a tick. */
export const rowKey = (r: object) => { const { eye, ...rest } = r as { eye?: string }; void eye; return JSON.stringify(rest); };
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export function useOwnPlans(w: ReturnType<typeof useEncounter>, on: boolean) {
  const [plans, setPlans] = useState<Plan[]>([]), [card, setCard] = useState<Card | null>(null), ids = useRef(0);
  const id: string | undefined = w.enc?.encounter_id, now = useRef({ w, card, id }); now.current = { w, card, id };
  const load = useCallback(() => srv.ownPlans().then((p) => { setPlans(p); return p; }), []);
  useEffect(() => { if (on && id) load().catch(() => {}); }, [on, id, load]);      // could not be read: it is read again when one is asked for
  useEffect(() => { if (!on || !id) setCard(null); }, [on, id]);
  /** Changes the card that is open, never the one that came after it. */
  const patch = (n: number, x: object) => setCard((c) => (c?.n === n ? ({ ...c, ...x } as Card) : c));
  const fresh = () => ({ n: ++ids.current, ticks: {} });

  const open = (own: Own) => {
    if (own.do === "save") return setCard({ ...fresh(), kind: "save", name: own.name });
    if (own.do === "list") { const c = fresh(); setCard({ ...c, kind: "list" }); load().catch((x) => patch(c.n, { err: errText(x) })); return; }
    if (own.plan) return setCard({ ...fresh(), kind: "use", plan: own.plan, eye: own.eye, also: own.also });
    const c = fresh(); setCard({ ...c, kind: "list", busy: true });      // saved in another window, or the plans could not be read before
    load().then((all) => { const p = named(own.name, all, true); setCard((x) => (x?.n !== c.n ? x : p ? { ...c, kind: "use", plan: p, eye: own.eye, also: own.also } : { ...c, kind: "list", missing: own.name })); }).catch((x) => patch(c.n, { busy: false, err: errText(x) }));
  };

  // what the card shows belongs to the note and the words as they stand now
  const basis = JSON.stringify([w.note && [w.note.medications, w.note.orders, w.note.follow_up, w.note.findings.plan_text, w.note.findings.assessment_text], w.transcript]), basisNow = useRef(basis); basisNow.current = basis;
  const look = (c: Card) => { const { w, id } = now.current; return c.kind === "use" ? srv.usePlan(id!, c.plan.plan_id, c.eye, w.note, w.transcript) : c.kind === "save" && w.note ? srv.keepPlan(id!, w.note) : null; };
  const [tries, setTries] = useState(0), eye = card?.kind === "use" ? card.eye : null, had = !!card && "v" in card && !!card.v;
  useEffect(() => {
    if (!card || card.kind === "list") return;
    const n = card.n, c = card; let over = false;
    const t = setTimeout(() => { look(c)?.then((v) => { if (!over) patch(n, { v, err: "" }); }).catch((x) => { if (!over) patch(n, { err: errText(x) }); }); }, had ? 500 : 0);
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
      if (!same(v, c.v) || still.eye !== c.eye || basisNow.current !== asked) return patch(c.n, { v, busy: false, changed: true });
      const rows = v.rows.filter((r) => still.ticks[rowKey(r.row)] ?? r.tick); if (!rows.length) return patch(c.n, { busy: false });
      now.current.w.fileOwn(rows); setCard(null);
      now.current.w.setNotice(`In the note now, from your plan “${v.name}”: ${rows.map((r) => r.label).join("; ")}.`);
    } catch (x) { patch(c.n, { busy: false, err: errText(x) }); }
  };
  const save = async (replaces?: string) => {
    const c = now.current.card, name = c?.kind === "save" ? c.name.trim() : ""; if (c?.kind !== "save" || !c.v || c.busy || !name) return;
    const rows = c.v.rows.filter((r) => c.ticks[rowKey(r)] ?? r.tick).map(({ label, tick, ...r }) => r); if (!rows.length) return;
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
  const waits = !card || card.kind === "list" ? "" : card.kind === "save" ? "The plan you wanted to keep is not saved yet: save it, or press Never mind." : w.note ? `Your plan “${card.plan.name}” is open and not in the note yet.` : "";
  const waiting = useRef(waits); waiting.current = waits;
  useEffect(() => askBeforeLeaving(() => (waiting.current ? `${waiting.current} Leave this visit all the same?` : "")), []);
  return { plans, card, open, close, patch: (x: object) => { if (card) patch(card.n, x); }, ticked, tick, file, save, waits, again: () => setTries((t) => t + 1), load, rename: (p: Plan, name: string) => change(() => srv.renamePlan(p.plan_id, name)), remove: (p: Plan) => change(() => srv.removePlan(p.plan_id)), use: (p: Plan) => open({ do: "use", name: p.name, plan: p, eye: null, also: "" }) };
}

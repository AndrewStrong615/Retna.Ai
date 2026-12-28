// The assistant beside the doctor, step 2: what was said, against this patient's chart, while the patient is still in the chair.
// A moment after the text or the note has changed the server compares it (backend/app/listen.py; it reads only, without any paid AI) and answers with facts,
// mostly none: what was said, what is on file, its day. They stand as quiet lines, hold nothing up, and go when the words are corrected or with "Seen" (kept for the visit, useKept.ts).
// A line must be true of what stands there now: when the comparison fails, the lines of older words go, and it is tried again.
// With a note there may be lines of another kind ("leaving"): what is still open while the patient is here. Those are never spoken about.
// Nobody hears what they say: the patient is in the room. Aloud there is only "please look at the screen", once, in a pause.
import { useCallback, useEffect, useRef, useState } from "react";
import { listen, type Fact, type SaidToday } from "@/lib/encounter/adapter";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { whenFree } from "@/lib/urgent";
import type { useKept } from "./useKept";

const SETTLE_MS = 1200;       // a sentence is not compared while its next words arrive
const PAUSE_MS = 2500;        // nobody has said anything for so long: then the voice may
const SLOW_MS = 4000;         // no answer yet: lines about older words do not stay longer
const AGAIN_MS = [3000, 6000, 12000, 30000];     // after no answer; then the next change asks
const KNOWN_MS = 250;         // so much longer than for its other lists the signing window waits when what differs is known already
const GIVE_UP_MS = 30000;     // no such pause: the line on the screen has to do

const put = (f: Fact, seen: Set<string>) => (f.parts ?? [f.id]).every((x) => seen.has(x));
/** `on`: chosen by this person. `quiet`: the microphone is on and nobody speaks. `look`: says "please look at the screen", where that is wanted.
 *  `kept`: the lines put away with "Seen", also at an earlier look at this visit: none is shown or spoken of before that is known. */
export function useListening(w: ReturnType<typeof useEncounter>, on: boolean, kept: ReturnType<typeof useKept>, quiet: () => boolean, look: () => void) {
  const [all, setAll] = useState<Fact[]>([]), { seen, ready } = kept;
  const said = useRef(new Set<string>()), busy = useRef(false), failed = useRef(0), timer = useRef<ReturnType<typeof setTimeout>>(undefined), done = useRef(""), stands = useRef<Fact[]>([]), away = useRef(kept), known = useRef<Fact[]>([]), today = useRef<SaidToday | null>(null), anew = useRef(false), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const { findings, billing, orders, medications, follow_up, treatments } = w.note ?? {}, id = w.enc?.encounter_id;
  const body = on && id && (w.note || w.transcript.trim()) ? JSON.stringify({ transcript: w.transcript, ...(w.note?.told?.length && { told: w.note.told }), ...(w.note && { findings, billing, orders, medications, follow_up, treatments: treatments?.map(({ code, eye, drug }) => ({ code, eye, drug })) }) }) : "";
  const now = useRef(body); now.current = body;
  const compare = useCallback(async () => {
    const mine = now.current;
    if (busy.current || !mine || (mine === done.current && !anew.current) || !id) return;
    busy.current = true; anew.current = false;
    const drop = () => whenFree(() => { if (done.current !== now.current) { setAll([]); done.current = ""; } }), slow = setTimeout(drop, SLOW_MS);
    const got = await listen(id, mine).catch(() => null), facts = got?.facts;
    busy.current = false; clearTimeout(slow); if (!alive.current) return;
    if (now.current !== mine) { clearTimeout(timer.current); if (now.current) timer.current = setTimeout(compare, SETTLE_MS); return; }      // compared with words that have changed meanwhile
    if (!facts) {
      if (mine === done.current) { anew.current = true; whenFree(() => setAll((l) => l.filter((f) => f.kind !== "leaving"))); }      // the words are the ones compared before: what differs from the chart still does
      else { done.current = ""; drop(); }
      const wait = AGAIN_MS[failed.current++]; if (wait) timer.current = setTimeout(compare, wait); return; }
    failed.current = 0; done.current = mine; known.current = facts; today.current = got?.said ?? null; whenFree(() => { if (now.current === mine) setAll(facts); });
    if (anew.current) timer.current = setTimeout(compare, 100);      // the chart was read again while this answer was on its way
  }, [id]);
  useEffect(() => { if (!body) { setAll([]); done.current = ""; return; } failed.current = 0; timer.current = setTimeout(compare, SETTLE_MS); return () => clearTimeout(timer.current); }, [body, compare]);
  // What is still open changes without a word: a scan is read, a visit is booked. So with a note the server is asked again whenever the page has read the chart again.
  const chart = w.note ? w.enc : null;
  useEffect(() => {
    if (!chart || !now.current) return;
    anew.current = true; failed.current = 0; clearTimeout(timer.current); timer.current = setTimeout(compare, now.current === done.current ? 100 : SETTLE_MS);      // never half a word
    return () => clearTimeout(timer.current);
  }, [chart, compare]);
  const facts = ready ? all.filter((f) => !put(f, seen)) : [];
  stands.current = facts; away.current = kept;
  const fresh = facts.filter((f) => f.kind !== "leaving" && !said.current.has(f.id)).map((f) => f.id).join(" ");
  useEffect(() => {
    if (!fresh) return;
    const start = performance.now(); let since = 0;
    const t = setInterval(() => {
      const at = performance.now();
      if (at - start > GIVE_UP_MS) { clearInterval(t); return; }
      if (!quiet()) { since = 0; return; }
      since ||= at;
      if (at - since < PAUSE_MS) return;
      clearInterval(t); for (const f of stands.current) said.current.add(f.id);
      look();
    }, 100);
    return () => clearInterval(t);
  }, [fresh]);   // eslint-disable-line react-hooks/exhaustive-deps
  // For the signing window: the lines of the words that stand there at this moment, or none when they are not known in time. The reminders are up to date then, too.
  const current = useCallback(async (ms: number, others: Promise<unknown>): Promise<Fact[]> => {
    const mine = now.current, again = Promise.race([away.current.fresh(ms), others.catch(() => {}).then(() => new Promise((ok) => { setTimeout(ok, KNOWN_MS); }))]);      // reminders, and what was put away in another window
    if (!mine || !id) { await again; return []; }
    const same = mine === done.current, old = same ? known.current.filter((f) => f.kind !== "leaving") : [];      // these follow from the words alone; what is still open may be done by now
    const got = await Promise.race([listen(id, mine).then((x) => x.facts, () => old), new Promise<Fact[]>((ok) => { setTimeout(ok, ms, old); if (same) others.catch(() => {}).then(() => setTimeout(ok, KNOWN_MS, old)); })]);
    await again; return got.filter((f) => !put(f, away.current.now().seen));
  }, [id]);
  /** allergies and diseases said today that no list holds; null: not known for the words as they stand now */
  const saidToday = () => (now.current && now.current === done.current ? today.current : null);
  return { facts, current, saidToday, dismiss: (f: Fact) => (f.parts ?? [f.id]).forEach(kept.see) };
}

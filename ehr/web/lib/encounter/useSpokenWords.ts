"use client";
// Dictated words that are in no note yet are kept on our server while they are spoken, a second or two behind the box (backend/app/spoken_words.py), so a
// reload, a crash or an empty battery loses none of them. Both visit screens use this. Opening the visit again brings them back into the box.
//  - One request at a time, each names the revision this window knows. A window with older words is refused and gets the newer ones; it never
//    overwrites them. They are offered with one button ("Bring them in"), and nothing of this window is lost by that.
//  - "" = nothing to keep: the note holds the words, or the physician cleared them.
//  - Never the words of a recorded conversation (`barred`): those have their own rules (consent, erasing). The server refuses them as well.
import { useCallback, useEffect, useRef, useState } from "react";
import { keepWords, keptWords, type Kept } from "./adapter";
import { carry, saidSince, stands } from "./model";

const BEHIND_MS = 1500, LOOK_MS = 15000, AGAIN_MS = [5000, 10000, 20000, 30000], FINAL = [403, 404, 409];
const flat = (s: string) => s.replace(/\s+/g, " ").trim();
/** "10:42 AM", with the day when it was not today. */
export const clock = (at: string | null) => {
  const d = new Date(at ?? Date.now()), t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${t}`;
};

export function useSpokenWords({ id, on, text, made, version, barred, notes, loaded, setText }: {
  id: string; on: boolean;                      // on: the physician's own open visit, and what the server had for it is on the screen
  text: string; made: string; version: number;  // the box, the dictation the note was made from, that note's version (0 = none)
  loaded?: number;                              // the encounter's words_revision
  barred: boolean; notes?: { kind: string; version: number; transcript?: string | null }[]; setText: (f: (t: string) => string) => void }) {
  const said = version ? (saidSince(text, made) ? text.trim() : "") : text.trim();
  const now = useRef({ id, on, said, made, version, barred, notes }); now.current = { id, on, said, made, version, barred, notes };   // (the id too: the old screen knows it only after its first render)
  const [held, setHeldS] = useState<string | null>(null);      // what the server keeps, as far as this window knows; null = not asked yet
  const [state, setState] = useState<"" | "failed" | "off">("");
  const [other, setOtherS] = useState<Kept | null>(null);      // newer words of another window
  const [back, setBack] = useState<{ at: string | null; text: string } | null>(null);
  const heldRef = useRef<string | null>(null), otherRef = useRef<Kept | null>(null), rev = useRef(0), knows = useRef<number | undefined>(undefined), sent = useRef<string[]>([]), refused = useRef(false);
  const running = useRef<Promise<void> | null>(null), timer = useRef<ReturnType<typeof setTimeout> | null>(null), misses = useRef(0), alive = useRef(true), offRef = useRef(false);
  const sure = useRef(true);                                   // false: a save went out and its answer was lost, so `held` may be wrong and the next save goes out in any case
  const bad = useRef<string | null>(null);                     // words the server cannot take as they are (an odd character): tried again once they change
  const moving = useRef(false);                                // the words are on their way to another visit, or nobody knows whether they arrived there: nothing is saved here meanwhile, else they could stand in both
  // knows: how old this page is: the revision of the kept words when the visit was loaded. It never rises, whatever is saved later: words that were moved to another patient's visit after it, in
  // another window, may still stand here or come back with Ctrl+Z (backend/app/wrong_chart.py, brought_back). A move made here loads a page anew.
  if (loaded !== undefined) knows.current ??= loaded;
  const setHeld = (w: string) => { heldRef.current = w; setHeldS(w); };
  const setOther = (k: Kept | null) => { otherRef.current = k; setOtherS(k); };
  const want = () => { const { said, barred } = now.current; return said && (barred || refused.current || said === bad.current) ? null : said; };   // null: may not, or cannot, be kept there
  const due = () => { const w = want(); return w !== null && (!sure.current || w !== heldRef.current); };
  // Words kept beside an older note, in a box that now begins with the newer note's dictation.
  const onto = (k: Kept) => {
    const n = now.current; if (k.draft_version >= n.version) return k.words;
    const w = carry(k.words, n.notes?.find((x) => x.kind === "ai_draft" && x.version === k.draft_version)?.transcript ?? "", n.made), made = n.made.trimEnd();
    if (!made || !w.startsWith(made)) return w;
    // The note's dictation may already end with the first sentences of these words (another window brought them in): those are not said twice.
    const more = w.slice(made.length), ends = [...more.matchAll(/[.!?](?=\s|$)/g)].map((x) => x.index! + 1).reverse();
    const twice = ends.find((e) => stands(made, more.slice(0, e), true)) ?? 0, rest = more.slice(twice).trim();
    return rest ? `${made}\n${rest}` : n.made;
  };

  const failed = (x: any) => {
    if (x?.detail?.code === "moved_away") { bad.current = now.current.said; setState("failed"); return; }      // they were moved to another visit in another window: not kept here again, unless the physician says that they belong here (`mine`)
    if (FINAL.includes(x?.status)) { offRef.current = true; setState("off"); return; }      // refused for good: closed meanwhile, not this physician's, an older server
    setState("failed");
    if (heldRef.current !== null && [400, 413, 422].includes(x?.status)) { bad.current = now.current.said; return; }
    plan(AGAIN_MS[Math.min(misses.current++, AGAIN_MS.length - 1)], true);
  };
  const look = async (background: boolean) => {
    const k = await keptWords(now.current.id, background);
    if (!alive.current) return;
    if (heldRef.current === null) {
      rev.current = k.revision; setHeld(k.words);
      if (k.words) { const w = onto(k), { made } = now.current; setText((t) => carry(t, made, w)); setBack({ at: k.saved_at, text: w }); }
    } else if (k.words === heldRef.current || !k.words || sent.current.includes(k.words)) { sure.current = true; rev.current = k.revision; setHeld(k.words); setOther(null); }
    else setOther(k);
  };
  const save = async (background: boolean) => {
    const w = want();
    if (w === null || !due() || otherRef.current) return;
    sent.current.push(w);
    try {
      const r = await keepWords(now.current.id, { words: w, draft_version: now.current.version, expected_revision: rev.current, known: knows.current }, background);
      rev.current = r.revision; sent.current = []; sure.current = true; if (alive.current) setHeld(w);
    } catch (x: any) {
      const k: Kept | undefined = x?.detail?.kept;
      if (x?.detail?.code === "from_recording") { refused.current = true; return; }
      if (x?.detail?.code !== "newer_words" || !k) { if (!x?.status || x.status >= 500) sure.current = false; throw x; }
      sure.current = true;
      // This window's own words, whose answer got lost, or the beginning of what stands here: nothing of another window would be overwritten.
      if (!k.words || sent.current.includes(k.words) || `${flat(w)} `.startsWith(`${flat(k.words)} `)) { rev.current = k.revision; if (alive.current) setHeld(k.words); }
      else if (alive.current) setOther(k);
    }
  };
  // One round: ask first what is kept, then keep what stands here. Two rounds never overlap.
  const round = useCallback((background = false): Promise<void> => running.current ??= (async () => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    if (!now.current.on || offRef.current || moving.current) return;
    try { if (heldRef.current === null) await look(background); else await save(background); misses.current = 0; if (alive.current) setState(""); } catch (x) { if (alive.current) failed(x); }
  })().finally(() => { running.current = null; if (alive.current && !timer.current) plan(); }), []);   // eslint-disable-line react-hooks/exhaustive-deps
  const plan = (ms?: number, background = false) => {
    if (timer.current || !now.current.on || offRef.current || moving.current || otherRef.current || (heldRef.current !== null && !due())) return;
    timer.current = setTimeout(() => { timer.current = null; void round(background); }, ms ?? (heldRef.current === null || !want() ? 0 : BEHIND_MS));
  };
  useEffect(() => { if (!running.current) plan(); }, [on, said, version, barred, other, held]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    alive.current = true;
    const hidden = () => { if (document.visibilityState === "hidden") void latest.current(); }, online = () => void latest.current();
    document.addEventListener("visibilitychange", hidden); window.addEventListener("online", online);
    return () => { alive.current = false; if (timer.current) clearTimeout(timer.current); document.removeEventListener("visibilitychange", hidden); window.removeEventListener("online", online); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  /** Now, not in a moment (the page is hidden, the note is about to be made or signed). Those wait no longer than `limit`: the server checks for itself. */
  const flush = useCallback((limit?: number): Promise<void> => Promise.race([send(), ...(limit ? [new Promise<void>((r) => setTimeout(r, limit))] : [])]), []);   // eslint-disable-line react-hooks/exhaustive-deps
  const send = async () => {
    for (let k = 0; k < 3 && now.current.on && !offRef.current && !moving.current && !otherRef.current && (heldRef.current === null || due()); k++) { await running.current; await round(); if (misses.current) return; }
  };
  const latest = useRef(flush); latest.current = flush;
  /** The server says that it keeps words no note holds: show them. When they are only this window's own, already left out here, they go now (false; undefined: no answer). */
  const check = useCallback(async (background = false) => {
    try { await running.current; await look(background); } catch (x: any) { if (alive.current && FINAL.includes(x?.status)) { offRef.current = true; setState("off"); } return undefined; }
    offRef.current = false; misses.current = 0; if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    if (alive.current) { setState(""); plan(0, background); }
    return !!otherRef.current;
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  /** A signature was refused because of words no note holds: what to tell the physician, now and once the server was asked again. */
  const refusedSign = (message: string, tell: (m: string) => void) => {
    tell(!otherRef.current && heldRef.current !== null && due() ? LEAVING : message);
    void check().then((o) => { if (alive.current && o !== undefined) tell(o ? message : LEAVING); });
  };
  // The other window may add to its words, leave them out or make its note: look again while they are offered.
  useEffect(() => { if (!other || !on || state === "off") return; const t = setInterval(() => void check(true), LOOK_MS); return () => clearInterval(t); }, [!!other, on, state === "off"]);   // eslint-disable-line react-hooks/exhaustive-deps
  /** The other window's words come into the box, and what was said only here stands behind them. */
  const bring = async () => {
    await check(); if (!alive.current) return;      // as they are now, not as they were when this line appeared
    const k = otherRef.current; if (!k) return;
    const base = heldRef.current || now.current.made, w = onto(k);
    rev.current = k.revision; setHeld(k.words); setOther(null); setText((t) => carry(t, base, w)); setBack({ at: k.saved_at, text: w });
  };
  /** For a move to another visit (useWrongChart.ts): saves what stands here, then holds still until `go`. Gives the revision this window knows, or null: another window has newer words, which are offered. */
  const still = async (): Promise<number | null> => { await flush(3000); await running.current; if (otherRef.current) return null; moving.current = true; return rev.current; };
  const goOn = (newer?: Kept) => { moving.current = false; if (newer) setOther(newer); else plan(0); };
  /** The physician said that the words belong to this patient after all. */
  const mine = () => { if (bad.current !== null) { bad.current = null; setState(""); plan(0); } };
  return { still, goOn, mine, /** goes with every request that sends the text */ known: () => knows.current, saved: on && held !== null && state === "" && !other && held === said, trouble: !on || state !== "" || !!other || ((barred || refused.current || said === bad.current) && !!said), other,
    back: back && said && text.startsWith(back.text) ? back.at : undefined, flush, refusedSign, bring };
}
const LEAVING = "The words you left out were not off the server yet, so nothing was signed. Please sign again.";
export type SpokenWords = ReturnType<typeof useSpokenWords>;

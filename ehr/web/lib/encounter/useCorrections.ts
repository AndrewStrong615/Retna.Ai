"use client";
// A correction said about the finished note ("Take out the timolol.", "Return in 3 months instead."): one row with before and after, worked out by the server
// (backend/app/corrections.py), and one press that makes exactly that change. It comes from two places: words dictated after the note was made, and
// sentences typed or asked by a press at the visit assistant. A row nobody pressed changes nothing and holds nothing back. What the server does not know as a
// whole known correction has no row: dictated words are then added to the note as before.
import { useEffect, useRef, useState } from "react";
import { correct, type Correction, type Fix } from "./adapter";
import * as dr from "./drafts";
import type { Note } from "./model";
import type { Decision } from "./useEncounter";

export type Row = { say: string; typed: boolean; fixes: Fix[] };
type Hands = {
  id: string; note: Note | null; /** the dictated words that are in no note yet ("" = none) */ since: string; transcript: string; made: string; setText: (t: string) => void; can: boolean;
  /** a return visit was dictated that the note does not hold: then nobody can say which one a new interval is about */ visits: boolean;
  /** makes the change if the note is still `seen`, and answers the questions that the change itself raises. False: the note is another one by now. */
  apply: (f: Fix, seen: string) => Promise<false | Undo>; revert: (u: Undo) => boolean;
};
export type Undo = { before: Note; after: string; mine: Decision[]; gone: Decision[] };      // the answers the press gave, and those they replaced
export const contentKey = (n: Note) => JSON.stringify(dr.contentOf(n, []));
/** `say` as it stands in the text (line breaks and double spaces as they are), behind `from`. */
const where = (text: string, say: string, from: number) => {
  const rx = new RegExp(say.trim().split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"), "g"); rx.lastIndex = from;
  return rx.exec(text);
};

export function useCorrections(h: Hands) {
  const [typed, setTyped] = useState<string[]>([]), [found, setFound] = useState<{ key: string; since: string; rows: Row[] }>({ key: "", since: "", rows: [] });
  const [done, setDone] = useState<(Undo & { f: Fix; say: string; typed: boolean }) | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const now = useRef(h); now.current = h;
  const key = h.note && h.can ? contentKey(h.note) : "", want = key && JSON.stringify([typed, h.since, key]);
  // asked again whenever the note or the words change: a row always speaks of the note on the screen
  useEffect(() => {
    if (!want || (!typed.length && !h.since)) { setFound({ key: "", since: "", rows: [] }); return; }
    let live = true; const { id, note, since } = h;
    const t = setTimeout(() => {
      const ask = (words: string) => (words ? correct(id, words, note!).then((r) => r.found, () => [] as Correction[]) : Promise.resolve([]));
      void Promise.all([ask(since), ...typed.map(ask)]).then(([said, ...own]) => {
        if (live) setFound({ key: want, since, rows: [...said.map((x) => ({ say: x.say, typed: false, fixes: x.rows })), ...own.flatMap((f, i) => (f.length ? [{ say: typed[i], typed: true, fixes: f.flatMap((x) => x.rows) }] : []))] });
      });
    }, 300);
    return () => { live = false; clearTimeout(t); };
  }, [want]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Undo stands until the next change of the note, whoever makes it
  useEffect(() => { if (done && key && key !== done.after) setDone(null); }, [key, done]);   // eslint-disable-line react-hooks/exhaustive-deps

  const clear = (f: Fix) => f.what !== "Follow-up" || !now.current.visits;
  /** A typed sentence. True: it is a correction of this note, and its row stands on the page. */
  const ask = async (words: string): Promise<boolean> => {
    const { id, note, can } = now.current, t = words.trim(); if (!note || !can || !t) return false;
    const r = await correct(id, t, note).catch(() => null); if (!r?.found.some((x) => x.rows.some(clear)) || now.current.id !== id) return false;
    setTyped((all) => (all.some((x) => x.toLowerCase() === t.toLowerCase()) ? all : [...all, t])); setError(""); return true;
  };
  const away = (say: string) => setTyped((all) => all.filter((x) => x !== say));
  const press = async (row: Row, f: Fix) => {
    const { note, can } = now.current; if (busy || !can || !note || found.key !== want) return;
    setBusy(true); setError("");
    try {
      const u = await now.current.apply(f, contentKey(note));
      if (!u) { setError("The note was changed meanwhile, so nothing was done. Look at it again."); return; }
      setDone({ ...u, f, say: row.say, typed: row.typed });
      if (row.typed) away(row.say);
      else {      // its words are carried out: they leave the box, so that nobody adds them to the note as well
        const { transcript: t, made } = now.current, at = where(t, row.say, t.startsWith(made) ? made.length : 0);
        if (at) now.current.setText((t.slice(0, at.index).trimEnd() + " " + t.slice(at.index + at[0].length).trimStart()).trim());
      }
    } catch (x: any) { setError(x?.message ?? "Nothing was changed. Press again in a moment."); } finally { setBusy(false); }
  };
  /** The note as it was before the press; the words come back too, so that nothing said is lost. */
  const undo = (): boolean => {
    if (!done || busy || !now.current.revert(done)) return false;
    if (done.typed) setTyped((all) => [...all, done.say]); else now.current.setText(`${now.current.transcript.trimEnd()} ${done.say}`.trim());
    setDone(null); return true;
  };
  return { rows: h.visits ? found.rows.map((r) => ({ ...r, fixes: r.fixes.filter(clear) })).filter((r) => r.fixes.length) : found.rows, current: found.key === want, ask, away, press, undo, done, busy, error };
}

"use client";
// Dictated into the wrong chart (backend/app/wrong_chart.py). While the words grow, and before a note is made of them, the server compares what was SAID about the person with the
// chart that is open: a name, an age, a birthday. Nearly always it finds nothing, and nothing is shown. Otherwise one question stands over the words, and no note is made before it is answered.
//  - "Yes, this is Otto" is remembered for this visit, for exactly what was said.
//  - "Move the words" lists the physician's own open visits. One press puts them there and takes them out here, in one step on the server: never in both, never in neither. When the
//    answer to that gets lost, nothing is saved here any more until it is known what became of them.
import { useEffect, useRef, useState } from "react";
import { errText, leaveTo, noteArrived } from "@/lib/api";
import { keepThing, moveWords, takeOff, whereTo, whose, type Entered, type Mark, type Whither } from "./adapter";
import type { SpokenWords } from "./useSpokenWords";

const WAIT_MS = 900;
/** What waits for the answer: the note that would be made now, or the words that would be added to it. */
export type Wanted = "make" | "auto" | "add" | "";
type List = { text: string; v?: Whither; err?: string };
const sameMarks = (a: Mark[], b: Mark[]) => a.length === b.length && a.every((m, i) => m.id === b[i].id && m.at === b[i].at);

export function useWrongChart({ id, on, text, words, version, chart }: { /** the note on the screen, 0 = none */ version: number; id: string; on: boolean; /** the dictation box */ text: string; words: SpokenWords; /** something was taken off the chart */ chart: () => unknown }) {
  const [marks, setMarks] = useState<Mark[]>([]), [list, setList] = useState<List | null>(null), [busy, setBusy] = useState(""), [err, setErr] = useState("");
  const [gone, setGone] = useState<{ to: string; name: string } | null>(null), [unsure, setUnsure] = useState(false);
  const yes = useRef(new Set<string>()), wanted = useRef<Wanted>(""), looked = useRef(""), alive = useRef(true), turn = useRef(0), sentTo = useRef<{ to: string; name: string } | null>(null), named = useRef("");
  const now = useRef({ id, on, text, words, version }); now.current = { id, on, text, words, version };
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const found = (all: Mark[]) => { const left = all.filter((m) => !yes.current.has(m.id)); setMarks((old) => (sameMarks(old, left) ? old : left)); };

  // Asked again a moment after the words have changed. No answer = nothing is shown: the server asks for itself before it makes a note.
  useEffect(() => {
    if (!on || gone || unsure) return;
    if (!text.trim()) { looked.current = ""; found([]); return; }
    if (text === looked.current) return;
    const t = setTimeout(() => { void whose(id, text, words.known()).then((r) => { if (!alive.current || now.current.text !== text) return; looked.current = text; found(r.marks); }, () => {}); }, WAIT_MS);
    return () => clearTimeout(t);
  }, [id, on, text, !!gone, unsure]);   // eslint-disable-line react-hooks/exhaustive-deps

  const look = async () => {
    const mine = ++turn.current, { id, text } = now.current; setErr(""); setList((l) => ({ text, v: l?.text === text ? l.v : undefined }));
    try { const v = await whereTo(id, text, named.current, now.current.words.known()); if (alive.current && mine === turn.current) setList({ text, v }); }
    catch (x) { if (alive.current && mine === turn.current) setList({ text, err: errText(x) }); }
  };
  const open = !!list;
  useEffect(() => { if (list && list.text !== text && !busy && !unsure && !gone) { const t = setTimeout(() => void look(), 300); return () => clearTimeout(t); } }, [open, text, busy]);   // eslint-disable-line react-hooks/exhaustive-deps

  const arrived = (at: { to: string; name: string }) => { setUnsure(false); setList(null); setGone(at); };
  const move = async (to: string, name: string, start: number, note: "stays" | "goes" | null = null, leave_out = false) => {
    if (busy || !list?.v || list.text !== now.current.text) return;
    const mine = list.text; setBusy(to); setErr("");
    const rev = await now.current.words.still();
    if (!alive.current) return;
    if (rev === null || now.current.text !== mine) { if (rev !== null) now.current.words.goOn(); setErr(rev === null ? "Newer words of this visit stand in another window. Bring them in first." : ""); return setBusy(""); }
    const before = sentTo.current; sentTo.current = { to, name };
    try { await moveWords(id, { text: mine, start, to, expected_revision: rev, draft_version: now.current.version, known: now.current.words.known(), note, leave_out }); if (alive.current) arrived({ to, name }); }
    catch (x: any) {
      if (!alive.current) return;
      const d = x?.detail;
      if (x?.status === 409 && !d) return arrived(before ?? { to, name });      // an earlier press did arrive (lib/api.ts), wherever it went
      if (!x?.status || x.status >= 500) { setUnsure(true); setErr("No answer from the server, so it is not known yet whether the words were moved. Press again: they are never moved twice."); }
      else { setUnsure(false); now.current.words.goOn(d?.code === "newer_words" ? d.kept : undefined); setErr(errText(x)); }
    } finally { if (alive.current) setBusy(""); }
  };
  /** Closes the list. When nobody knows yet what became of a move, that is found out first. */
  const close = async () => {
    if (busy) return;
    if (unsure) {
      setBusy("close");
      try { if (await noteArrived(id, "move")) { if (alive.current) arrived(sentTo.current!); return; } if (!alive.current) return; setUnsure(false); now.current.words.goOn(); }
      catch { if (alive.current) setErr("Still no answer from the server. The words stay here as they are until it is known whether they were moved."); return; }
      finally { if (alive.current) setBusy(""); }
    }
    turn.current++; setErr(""); setList(null);
  };
  return { marks, list, busy, err, gone, unsure, move, close, again: look,
    /** No note is made, and nothing is signed, while this is open. */
    holds: marks.length > 0 || open || !!busy || unsure || !!gone,
    ok: () => [...yes.current],
    /** The server refused to make a note: these words speak of somebody else. */
    refused: (all: Mark[], want: Wanted) => { wanted.current = want; looked.current = now.current.text; found(all); },
    want: (what: Wanted) => { wanted.current = what; },
    /** This is the right chart. Gives what had to wait for this answer. */
    yes: (): Wanted => {
      for (const m of [...marks, ...(list?.v?.marks ?? [])]) if (!yes.current.has(m.id)) { yes.current.add(m.id); keepThing(id, { kind: "seen", item: m.id }).then(() => { if (alive.current) now.current.words.mine(); }, () => {}); }      // (this page sends them with the note as well)
      const w = wanted.current; wanted.current = ""; setMarks([]); turn.current++; setList(null); setErr(""); return w;
    },
    /** Opens the list. name: whose words they are, when that was told to the assistant. */
    ask: (name = "") => { if (busy || unsure || gone) return; wanted.current = ""; named.current = name; void look(); },
    remove: async (x: Entered) => { if (busy) return; setBusy(x.id); setErr(""); try { await takeOff(x, id); if (alive.current) setList((l) => l && { ...l, v: l.v && { ...l.v, entered: l.v.entered.filter((e) => e.id !== x.id || e.kind !== x.kind) } }); void chart(); } catch (e) { if (alive.current) setErr(errText(e)); } finally { if (alive.current) setBusy(""); } },
    go: () => gone && leaveTo(`/visit?id=${gone.to}`) };
}
export type WrongChart = ReturnType<typeof useWrongChart>;

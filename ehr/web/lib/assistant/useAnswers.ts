"use client";
// The question of the note that is asked right now, and its answer in words (answers.ts says which words count). An answer presses the very buttons that stand on the page: there is no
// second way to file anything, and what a button refuses is refused here as well. One question is asked at a time; what was done stands on the page with "Undo".
import { useEffect, useRef, useState } from "react";
import { contentKey, type Undo } from "@/lib/encounter/useCorrections";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { find, nextQuestion, parse, step, type Card, type Found, type Side } from "./answers";
import { WAKE } from "./ask";

const EYES = { Right: "OD", Left: "OS", Both: "OU" } as const, SAY = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const OPEN = "[data-testid=review] .rv[data-open=true], [data-testid=review] .rv.req:has(.which .eyes)";
const text = (el?: Element | null) => (el?.textContent ?? "").replace(/\s+/g, " ").trim();
const nodes = () => [...document.querySelectorAll<HTMLElement>(OPEN)], node = (id: string) => nodes().find((el) => el.dataset.item === id);
const buttons = (el: HTMLElement) => [...el.querySelectorAll<HTMLButtonElement>(".acts button")], selects = (el: HTMLElement) => [...el.querySelectorAll<HTMLSelectElement>("[data-testid=write-rx] select")], eyes = (el: HTMLElement) => [...el.querySelectorAll<HTMLElement>(".eyes[role=group]")];
/** A question as it stands on the page. */
function read(el: HTMLElement): Card {
  const own = (x: Element | null) => (x?.firstChild?.textContent ?? "").replace(/\s+/g, " ").trim(), line = (li: Element) => `${li.closest("[data-testid=exam-lines]") ? own(li.querySelector(".where")) + " " : ""}${own(li.querySelector(".what"))}`, form = selects(el);
  return {
    id: el.dataset.item!, kind: el.dataset.kind ?? "", title: text(el.querySelector(".msg")), buttons: buttons(el).map((b) => ({ id: b.dataset.testid ?? "", label: text(b), off: b.disabled })), parts: [...el.querySelectorAll(".xlines li")].map(line), rest: !!el.querySelector("[data-testid=exam-rest]"), doubt: !!el.querySelector(".acts.even"),
    groups: form.length ? form.map((s) => ({ name: "", on: ["OD", "OS", "OU"].includes(s.value) ? (s.value as Side) : null, can: ["OD", "OS", "OU"] }))
      : eyes(el).map((g) => { const b = [...g.querySelectorAll("button")], li = g.closest("li"), of = (x?: Element) => (x ? EYES[text(x) as "Right"] : null); return { name: li ? line(li) : "", on: of(b.find((x) => x.getAttribute("aria-pressed") === "true")) ?? null, can: b.map(of) as Side[] }; }),
    ...(form.length && { form: form.length }),
  };
}
const cards = () => nodes().map(read), pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
type Done = { label: string; undo: Undo; id: string; words?: string };
type Pin = { id: string; at: number; /** asked in answer to words, so the next passage of a dictation may be its answer */ spoken: boolean; draft: unknown } | null;

export function useAnswers(w: ReturnType<typeof useEncounter>, on: boolean, look: () => void) {
  const [pin, setPin] = useState<Pin>(null), [done, setDone] = useState<Done | null>(null), [say, setSay] = useState("");
  const now = useRef({ w, on, look, pin }); now.current = { w, on, look, pin };
  const busy = useRef(false), seen = useRef({ text: "", at: 0 }), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const usable = () => { const { w, on } = now.current; return on && w.open && !!w.note; }, draft = () => now.current.w.note?.draft_version;
  const ask = (id: string, spoken: boolean, scroll = true) => {
    const p = { id, at: Date.now(), spoken, draft: draft() }; seen.current = { text: "", at: 0 }; now.current.pin = p; setPin(p);
    if (scroll) requestAnimationFrame(() => node(id)?.scrollIntoView({ block: "center" }));
  };
  const drop = () => { if (busy.current) return; now.current.pin = null; setPin(null); setSay(""); };
  /** The next open question behind this one, the first again after the last. */
  const after = (id: string): string | null => {
    const all = [...document.querySelectorAll<HTMLElement>("[data-testid=review] .rv[data-item]")].map((e) => e.dataset.item!), open = nodes().map((e) => e.dataset.item!), at = all.indexOf(id);
    return [...all.slice(at + 1), ...all.slice(0, at + 1)].find((x) => open.includes(x)) ?? null;
  };
  /** Asks the first open question of the note, or the one behind the question that is asked. False: none is open. */
  const start = (next: boolean, spoken = true): boolean => {
    const all = usable() ? cards() : []; if (!all.length) return false; if (busy.current) return true;
    const here = next && now.current.pin && all.some((c) => c.id === now.current.pin!.id) ? now.current.pin.id : null;
    setSay(""); ask(here ? after(here)! : all[0].id, spoken); return true;
  };
  // the question that is asked was answered by hand, or is gone: the next one is asked, and the page stays where it is
  useEffect(() => {
    if (!pin || busy.current) return;
    if (!usable() || pin.draft !== draft()) { drop(); return; }
    const el = node(pin.id); if (el) { const t = text(el.querySelector(".rvbody")) + buttons(el).map(text).join("|"); if (t !== seen.current.text) seen.current = { text: t, at: seen.current.text ? Date.now() : 0 }; return; }
    if (w.mode === "on" && !w.inSync) return;
    const id = after(pin.id); if (id) { setSay(""); ask(id, false, false); } else drop();
  });
  /** Carries the answer out. False: it did not happen. */
  const run = async (f: Found, words?: string): Promise<boolean> => {
    const { w: w0 } = now.current, before = w0.note!, had = w0.decided(), id = f.card.id, made = draft(), t0 = Date.now(), did: string[] = []; let got = false, pressed = false, eye = false;
    busy.current = true; setSay(""); setDone(null);
    try {
      while (alive.current && usable() && draft() === made) {
        const el = node(id); if (!el) break; const c = read(el);
        const s = f.press ? { press: c.buttons.findIndex((b) => b.label === f.press) } : step(c, f.said, f.line, got);
        if (s === "eye") { eye = true; break; } if (!s || ("press" in Object(s) && (s as { press: number }).press < 0)) break;
        const hit = s === "wait" ? null : "pick" in s ? selects(el)[s.pick] ?? [...eyes(el)[s.pick].querySelectorAll("button")].find((b) => EYES[text(b) as "Right"] === s.eye) : buttons(el)[s.press];
        if (!hit || hit.disabled) { if (Date.now() - t0 > 8000) break; await pause(80); continue; }      // the server still reads the note
        if (s !== "wait" && "pick" in s) {
          if (hit instanceof HTMLSelectElement) { Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(hit, s.eye); hit.dispatchEvent(new Event("change", { bubbles: true })); } else hit.click();
          got = true; did.push(`${c.groups[s.pick].name || c.title}: ${SAY[s.eye]}`); await pause(60); continue;
        }
        const opens = hit.dataset.testid === "write-it", box = document.activeElement as HTMLElement | null, name = text(hit); hit.click();
        if (opens) { await pause(120); if (box?.id === "ask") box.focus(); continue; }      // the form takes the cursor: whoever types answers goes on typing
        pressed = true; if (!c.parts.length) did.length = 0;      // "Prescribe timolol, both eyes: ..." says the eye itself
        did.push(did.length || !c.title || name.toLowerCase().includes(c.title.toLowerCase()) ? name : `${c.title.replace(/: said, not in the note yet$/, "")}: ${name}`); break;
      }
      const key = contentKey(before), changed = () => { const { w } = now.current; return !!w.note && (contentKey(w.note) !== key || JSON.stringify(w.decided()) !== JSON.stringify(had)); }, quiet = () => now.current.w.mode !== "on" || now.current.w.inSync;
      if (pressed || did.length) await pause(250); for (let i = 0; i < 80 && alive.current && (changed() ? !quiet() : pressed); i++) await pause(100);
      if (!alive.current) return true; const note = now.current.w.note;
      if (note && changed()) {
        const all = now.current.w.decided(), mine = all.filter((d) => !had.includes(d)), gone = had.filter((d) => !all.includes(d));
        setDone({ label: did.join(". "), undo: { before, after: contentKey(note), mine, gone }, id, ...(words && { words }) });
      }
      if (note && changed() && (pressed || !node(id))) { busy.current = false; const next = node(id) ? id : after(id); if (next)      /* what is left of the same question first */
         ask(next, true); else drop(); return true; }
      const el = node(id), form = el && text(el.querySelector("[data-testid=write-rx-file]:not(:disabled)"));
      busy.current = false; ask(id, true);
      if (did.length || eye || form) { setSay(form ? `${did.length ? `${did.join(". ")}. ` : ""}Say “prescribe it”, or press.` : did.length && !eye ? `${did.join(". ")}. Now one of the buttons, in words or by a press.` : "Which eye?"); now.current.look(); return did.length > 0 || eye || !!form; }
      setSay("That could not be pressed just now. Please press it by hand."); return false;
    } finally { busy.current = false; }
  };
  /** Is this an answer to the note's questions? True: it was taken, or the page says why nothing was done, and the words go nowhere else. said: a passage of the dictation, begun at
   *  `began`; it counts only right behind a question that was asked in answer to words, and otherwise stays in the text. */
  const hear = (words: string, how: "typed" | "said" | "pressed", began = 0): boolean => {
    if (!usable() || /[\ue000-\uf8ff]/.test(words)) return false; const said = how === "said", p = now.current.pin, el = p && node(p.id), called = said ? new RegExp(`^\\s*${WAKE}[,.:]? `, "i").exec(words) : null;
    if (called && nextQuestion(words.slice(called[0].length))) return hear(words.slice(called[0].length), "pressed");
    if (said && (!p?.spoken || began < p.at || began - p.at > 15000)) return false;
    const asks = nextQuestion(words); if (asks) return start(asks === "next") || (asks === "next" && (setSay(`No question of this note waits for an answer. ${now.current.w.readiness.headline}`), true));
    const it = parse(words), tell = (s: string) => { setSay(said ? `${s} The words are in your text.` : s); return !said; };
    if (busy.current) return it ? tell(`The last answer is still being written down, so nothing was done with “${words.trim()}”.`) : false;
    if (!p || !el) { if (how !== "typed" || !it?.act || nodes().length < 1 || !start(false)) return false; return tell("Nothing was answered yet: this is the first open question."); }
    const f = find(cards(), words, p.id, !said); if (!f) return false;
    if (Date.now() - Math.max(p.at, seen.current.at) < 700) return tell(`The question changed just now, so nothing was done with “${words.trim()}”.`);
    if (typeof f === "string") return tell(["alert", "allergy"].includes(el.dataset.kind ?? "") ? "A warning is answered by a press only." : f === "two" ? "That fits more than one question. Please press one." : `Please press one: no button here surely means “${words.trim()}”.`);
    void run(f, said ? words : undefined).then((ok) => { if (!ok && said) { now.current.w.onCommit(words); } });
    return true;
  };
  /** Takes the last answer back. words: what was dictated was no answer, and goes back into the text. */
  const undo = (words = false) => {
    if (!done || busy.current) return; if (!now.current.w.revert(done.undo)) { setDone(null); setSay("The note was changed since, so nothing was taken back."); return; }
    if (words && done.words) now.current.w.onCommit(done.words); setDone(null); setSay(""); ask(done.id, false);
  };
  const fresh = done && w.note && contentKey(w.note) === done.undo.after ? done : null;
  return { at: pin?.at ?? 0, asked: on && w.open && w.note ? pin?.id ?? null : null, done: on ? fresh : null, say: on ? say : "", start, hear, undo, drop };
}

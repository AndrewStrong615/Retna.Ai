"use client";
// The question of the note that is asked right now, and its answer in words (answers.ts says which words count). An answer presses the very buttons that stand on the page: there is no
// second way to file anything, and what a button refuses is refused here as well. One question is asked at a time; what was done stands on the page with "Undo".
import { useEffect, useRef, useState } from "react";
import { contentKey, type Undo } from "@/lib/encounter/useCorrections";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { find, nextQuestion, parse, step, takesBack, type Card, type Found, type Side } from "./answers";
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
    ...(form.length && { form: form.length }), order: /\b(?:an order|a referral)\b[^"]* was dictated\b/i.test(text(el.querySelector(".rvbody"))),
  };
}
const filled = (el: HTMLElement) => [...el.querySelectorAll<HTMLInputElement>("[data-testid=write-rx] input, [data-testid=write-rx] textarea")].map((x) => x.value).join("\n");
const choose = (s: HTMLSelectElement, eye: Side | "") => { Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(s, eye); s.dispatchEvent(new Event("change", { bubbles: true })); };
const cards = () => nodes().map(read), pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
/** An answer that was dictated: its words, the text it was said behind, whether it only named an eye. */ type Heard = { words: string; behind: string; at: number; eye: boolean; id: string;
  /** what it chose, with what stood there before, and the form it opened, as it was then */ chose: { k: number; was: Side | null }[]; form?: string };
type Done = { label: string; undo: Undo; id: string; heard?: Heard };
type Pin = { id: string; at: number; /** asked in answer to words, so the next passage of a dictation, and only that one, may be its answer */ spoken: boolean; draft: unknown } | null;

const WAITS = 15000;      // so long after a question a dictated answer counts, and the page says so

export function useAnswers(w: ReturnType<typeof useEncounter>, on: boolean, look: () => void) {
  const [pin, setPin] = useState<Pin>(null), [done, setDoneS] = useState<Done | null>(null), [say, setSayS] = useState(""), [half, setHalf] = useState<Heard | null>(null);      // half: a dictated answer that has only filled something in
  const setSay = (s: string) => { setSayS(s); setHalf(null); }, latest = useRef<Done | null>(null), setDone = (d: Done | null) => { latest.current = d; setDoneS(d); };
  const now = useRef({ w, on, look, pin }); now.current = { w, on, look, pin };
  const last = useRef<Heard | null>(null), wentOn = useRef(false);      // the last dictated answer, and that somebody went on speaking while it was carried out
  const busy = useRef(false), stop = useRef<"" | "undo" | "text">(""), seen = useRef({ text: "", at: 0 }), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const usable = () => { const { w, on } = now.current; return on && w.open && !!w.note; }, draft = () => now.current.w.note?.draft_version;
  const ask = (id: string, spoken: boolean, scroll = true) => {
    const p = { id, at: Date.now(), spoken, draft: draft() }; if (spoken) setTimeout(() => { const q = now.current.pin; if (alive.current && q?.at === p.at && q.spoken) setPin(now.current.pin = { ...q, spoken: false }); }, WAITS); seen.current = { text: "", at: 0 }; now.current.pin = p; setPin(p);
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
  /** The words of a dictated answer go into the text after all, where they were said. */
  const intoText = (h: Heard) => { const { w } = now.current, t = w.transcript; w.setText((t.startsWith(h.behind) ? [h.behind, h.words.trim(), t.slice(h.behind.length).trim()] : [t, h.words.trim()]).filter(Boolean).join(" "), false); };
  /** What a dictated answer has only filled in is as it was before: its own choice alone. A form it opened is closed, unless something was typed into it since. */
  const empty = (h: Heard) => {
    const el = node(h.id); if (!el) return; const form = selects(el);
    if (form.length && h.form === filled(el)) { buttons(el).find((b) => text(b) === "Cancel")?.click(); return; }
    for (const { k, was } of h.chose) { if (form.length) { if (form[k]) choose(form[k], was ?? ""); } else eyes(el)[k]?.querySelectorAll("button").forEach((b) => { if (was ? EYES[text(b) as "Right"] === was : b.getAttribute("aria-pressed") === "true") b.click(); }); }
  };
  /** Takes back what a dictated answer did. True: nothing of it is left. */
  const unsay = (h: Heard): boolean => {
    const d = latest.current; if (d?.heard !== h) { empty(h); return true; }
    if (!now.current.w.revert(d.undo)) return false; setDone(null); return true;
  };
  /** Carries the answer out. False: it did not happen. */
  const run = async (f: Found, h?: Heard): Promise<boolean> => {
    const id = f.card.id, made = draft(), t0 = Date.now(), did: string[] = []; let before = now.current.w.note!, had = now.current.w.decided(), got = false, pressed = false, eye = false, ours = false;
    const key = () => (now.current.w.note ? contentKey(now.current.w.note) : ""), changed = () => !!now.current.w.note && (key() !== contentKey(before) || JSON.stringify(now.current.w.decided()) !== JSON.stringify(had));
    busy.current = true; wentOn.current = false; stop.current = ""; setSay(""); setDone(null);
    try {
      while (alive.current && usable() && draft() === made && !wentOn.current) {
        const el = node(id); if (!el) break; const c = read(el);
        const s = f.press ? { press: c.buttons.findIndex((b) => b.label === f.press) } : step(c, f.said, f.line, got);
        if (s === "eye" || s === "ask") { eye = s === "eye"; break; } if (!s || (s !== "wait" && "press" in s && s.press < 0)) break;
        const hit = s === "wait" ? null : "pick" in s ? selects(el)[s.pick] ?? [...eyes(el)[s.pick].querySelectorAll("button")].find((b) => EYES[text(b) as "Right"] === s.eye) : buttons(el)[s.press];
        if (!hit || hit.disabled) { if (Date.now() - t0 > 8000) break; await pause(80); continue; }      // the server still reads the note
        if (!ours) { before = now.current.w.note!; had = now.current.w.decided(); }      // what was typed by hand until now is no part of the answer: "Undo" leaves it alone
        if (s !== "wait" && "pick" in s) {
          h?.chose.push({ k: s.pick, was: c.groups[s.pick].on }); if (hit instanceof HTMLSelectElement) choose(hit, s.eye); else hit.click();
          got = true; did.push(`${c.groups[s.pick].name || c.title}: ${SAY[s.eye]}`); await pause(60); ours ||= changed(); continue;
        }
        const opens = hit.dataset.testid === "write-it", box = document.activeElement as HTMLElement | null, name = text(hit); hit.click();
        if (opens) { await pause(120); const now1 = node(id); if (h && now1) h.form = filled(now1); if (box?.id === "ask") box.focus(); continue; }      // the form takes the cursor: whoever types answers goes on typing
        pressed = true; if (!c.parts.length) did.length = 0;      // "Prescribe timolol, both eyes: ..." says the eye itself
        did.push(did.length || !c.title || name.toLowerCase().includes(c.title.toLowerCase()) ? name : `${c.title.replace(/: said, not in the note yet$/, "")}: ${name}`); break;
      }
      // what the press did is looked at right behind it: anything typed later belongs to the doctor, and then there is nothing to undo any more
      for (let i = 0; i < 20 && pressed && !changed() && alive.current; i++) await pause(15);
      if (changed()) await pause(30); if (!alive.current) return true;
      const undo = now.current.w.note && (ours || pressed) && changed() ? { before, after: key(), mine: now.current.w.decided().filter((d) => !had.includes(d)), gone: had.filter((d) => !now.current.w.decided().includes(d)) } : null;
      const quiet = () => now.current.w.mode !== "on" || now.current.w.inSync;
      if (undo) { setDone({ label: did.join(". "), undo, id, ...(h && { heard: h }) }); await pause(200); for (let i = 0; i < 80 && alive.current && !quiet() && !wentOn.current && !stop.current; i++) await pause(100); }
      if (!alive.current) return true;
      if (wentOn.current && h) { busy.current = false; backInText(h); return true; }
      if (undo && stop.current) { busy.current = false; takeBack(stop.current === "text"); return true; }      // "Undo" was pressed while it was still being saved
      if (undo && (pressed || !node(id))) { busy.current = false; const next = node(id) ? id : after(id); if (next)      /* what is left of the same question first */
         ask(next, true); else drop(); return true; }
      const el = node(id), form = el && text(el.querySelector("[data-testid=write-rx-file]:not(:disabled)"));
      busy.current = false; ask(id, true);
      const lacks = /: (write .+?) first/.exec(text(el?.querySelector("[data-testid=write-rx-file]:disabled")))?.[1];      // the form still needs its directions
      const drug = !form && el ? buttons(el).find((b) => !b.disabled && b.dataset.testid === "add-dictated" && /^Prescribe /.test(text(b))) : null;
      if (did.length || eye || form || lacks) { setSay(form || drug ? `${did.length ? `${did.join(". ")}. ` : ""}Say “prescribe it”, or press.` : lacks ? `${did.length ? `${did.join(". ")}. ` : ""}Now ${lacks}.` : did.length && !eye ? `${did.join(". ")}. Now one of the buttons, in words or by a press.` : "Which eye?"); if (h && did.length) setHalf(h); now.current.look(); return true; }
      setSay("That could not be pressed just now. Please press it by hand."); return false;
    } finally { busy.current = false; }
  };
  /** A dictated eye was no answer: somebody went on dictating right behind it ("Right eye." "Lids clear ..."). Its words stand in the text already. */
  const backInText = (h: Heard) => { const ok = unsay(h); ask(h.id, false, false); setSay(ok ? `“${h.words.trim()}” is in your text: you went on dictating. This question is still open.` : `“${h.words.trim()}” is in your text as well. It was also taken as an answer, and the note was changed since: please look at it.`); };
  /** A passage of the dictation that is no answer. Only the first one behind a question may answer it. Gives back the words of an eye that was taken for an answer and was the beginning of this passage. */
  const passed = (began: number): string => {
    const p = now.current.pin, h = last.current; last.current = null; if (p?.spoken && began >= p.at) { now.current.pin = { ...p, spoken: false }; setPin(now.current.pin); }
    if (!h?.eye || began > h.at + 6000) return "";
    if (busy.current) wentOn.current = true; else backInText(h); return h.words.trim();
  };
  /** Is this an answer to the note's questions? True: it was taken, or the page says why nothing was done, and the words go nowhere else. said: a passage of the dictation, begun at
   *  `began`; it counts only right behind a question that was asked in answer to words, and otherwise stays in the text. */
  const hear = (words: string, how: "typed" | "said" | "pressed", began = 0): boolean => {
    if (!usable() || /[\ue000-\uf8ff]/.test(words)) return false; const said = how === "said", p = now.current.pin, el = p && node(p.id), called = said ? new RegExp(`^\\s*${WAKE}[,.:]? `, "i").exec(words) : null;
    if (called && nextQuestion(words.slice(called[0].length))) return hear(words.slice(called[0].length), "pressed");
    if (said && (!p?.spoken || began < p.at || began - p.at > WAITS)) return false;
    const asks = nextQuestion(words); if (asks) return start(asks === "next") || (asks === "next" && (setSay(`No question of this note waits for an answer. ${now.current.w.readiness.headline}`), true));
    if (takesBack(words) && latest.current && now.current.w.note && contentKey(now.current.w.note) === latest.current.undo.after) { takeBack(); return true; }      // always the newest change: any other one has changed the note since
    if (p && !said && /^\s*next(?: one)?[\s.!]*$/i.test(words)) return start(true);
    const it = parse(words, said), tell = (s: string) => { setSay(said ? `${s} The words are in your text.` : s); return !said; };
    if (busy.current) return it ? tell(`The last answer is still being written down, so nothing was done with “${words.trim()}”.`) : false;
    if (!p || !el) { if (how !== "typed" || !it?.act || nodes().length < 1 || !start(false)) return false; return tell("Nothing was answered yet: this is the first open question."); }
    const f = find(cards(), words, p.id, said); if (!f) return false;
    if (Date.now() - Math.max(p.at, seen.current.at) < 700) return tell(`The question changed just now, so nothing was done with “${words.trim()}”.`);
    if (typeof f === "string") return tell(["alert", "allergy"].includes(el.dataset.kind ?? "") ? "A warning is answered by a press only." : f === "two" ? "That fits more than one question. Please press one." : `Please press one: no button here surely means “${words.trim()}”.`);
    const h: Heard | undefined = said ? { words, behind: now.current.w.transcript, at: Date.now(), eye: !!f.said.eye && !f.said.act, id: f.card.id, chose: [] } : undefined; last.current = h ?? null;
    void run(f, h).then((ok) => { if (!ok && h) { last.current = null; intoText(h); } });
    return true;
  };
  /** Takes the last answer back. words: what was dictated was no answer, and goes into the text. */
  const takeBack = (words = false) => {
    const d = latest.current; if (busy.current) { if (d) stop.current = words ? "text" : "undo"; return; } last.current = null;
    if (words && half) { const h = half; empty(h); intoText(h); setSay(""); return; } if (!d) return;
    if (!now.current.w.revert(d.undo)) { setDone(null); setSay("The note was changed since, so nothing was taken back."); return; }
    if (words && d.heard) intoText(d.heard); setDone(null); setSay(""); ask(d.id, false);
  };
  /** Would these words, dictated now, be heard as an answer or as a question to the note? Then nobody waits for a longer pause. */
  const awaits = (words: string): boolean => {
    if (!usable() || busy.current) return false; const p = now.current.pin, called = new RegExp(`^\\s*${WAKE}[,.:]? `, "i").exec(words); if (called) return !!nextQuestion(words.slice(called[0].length));
    return !!p?.spoken && !!node(p.id) && (!!nextQuestion(words) || takesBack(words) || typeof (find(cards(), words, p.id, true) ?? "") === "object");
  };
  const fresh = done && w.note && contentKey(w.note) === done.undo.after ? done : null;
  return { at: pin?.at ?? 0, asked: on && w.open && w.note ? pin?.id ?? null : null, /** its answer may be dictated now */ spoken: !!pin?.spoken, done: on ? fresh : null, say: on ? say : "", half: on ? half : null, start, hear, awaits, passed, undo: takeBack, drop };
}

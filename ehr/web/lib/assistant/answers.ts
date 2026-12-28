// "Which eye?" "Both eyes.": an open question of the note answered in words. One question is asked at a time, marked on the page, and an answer counts only when, as a
// whole, it says one of the buttons of that question, or first names what another question is about ("timolol is for both eyes"). It then does what that press does and
// nothing else. A word that is not in these lists is no answer: nothing is pressed. Never by words: a warning about a drug or an allergy, a choice the button would have to
// make itself (which diagnosis, which correction), and the signature. Pure (e2e/assistant_unit.mjs); lib/assistant/useAnswers.ts reads the questions off the page and presses.
export type Side = "OD" | "OS" | "OU";
export type Button = { /** its data-testid */ id: string; label: string; off: boolean };
/** Right / Left / Both of one line of the question. name: the words of that line, "" when the whole question is about one thing. */
export type Group = { name: string; on: Side | null; can: Side[] };
export type Card = {
  id: string; kind: string; /** "Timolol" */ title: string; buttons: Button[]; groups: Group[];
  /** the lines of the question, each in its words; rest: something else stands there as well that none of the lines hold */ parts: string[]; rest: boolean;
  /** something said may speak against it: it is read first, so "yes" is no answer */ doubt: boolean;
  /** the open prescription form: how many drugs are in it */ form?: number; /** an order or a referral was dictated */ order?: boolean;
};
type Act = "leave" | "done" | "todo" | "prescribe" | "write" | "add" | "put" | "new" | "both" | "addnew" | "plan" | "keep" | "nobody" | "task" | "tasks" | "bill" | "nobill" | "remove" | "confirm" | "yes";
export type Said = { eye?: Side; act?: Act; /** "both", by itself: both eyes or both drugs */ both?: boolean; /** dictated */ said?: boolean };
export type Step = { pick: number; eye: Side } | { press: number } | /** the button is there and cannot be pressed yet */ "wait" | /** an eye first */ "eye" | /** everything is chosen: only "prescribe it" is missing */ "ask" | null;

const NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
const flat = (s: string) => ` ${s.toLowerCase().replace(/[’`]/g, "'").replace(/\bo\. ?([dsu])\.?(?= |$|[,.;])/g, "o$1").replace(/\bcan't\b/g, "can not").replace(/n't\b/g, " not").replace(/'(?:s|re)\b/g, " is").replace(/[^a-z0-9.%/+?]+/g, " ").replace(/\.(?!\d)/g, " ")} `.replace(/\s+/g, " ").trim().split(" ").map((x) => (NUMBERS.includes(x) ? String(NUMBERS.indexOf(x)) : x)).join(" ");
const trim = (t: string) => t.replace(/^(?:(?:um|uh|er|please|okay|ok|well)(?: |$))+/, "").replace(/(?:(?:^| )(?:please|thanks|thank you))+$/, "").trim();

const TEXT = "(?: only)?", IT = "(?:it|that|this|them|those|these)";
const ACTS: [Act, string][] = [
  ["leave", `leave (?:${IT} )?out|leave out ${IT}|skip ${IT}|(?:do not|not) add ${IT}`],
  ["done", `(?:it |that )?(?:is |was |has been |is been |were )?(?:already )?(?:done|given|performed) today|(?:it|that) (?:is|was|has been|is been) (?:done|given|performed)|i (?:did|gave|performed) ${IT} today`],
  ["todo", `(?:it |that )?(?:is |has )?(?:still )?to be done|order ${IT}|make ${IT} an order|(?:it|that) is an order`],
  ["prescribe", `prescribe(?: ${IT})?`],
  ["write", "write (?:the|a) prescription"],
  ["add", `add ${IT}`], ["put", `(?:put|file) ${IT}|(?:put|add|file) ${IT} (?:in|into|to|in to)(?: (?:the|my))? (?:note|exam)|(?:put|add) (?:the |both )?lines? (?:in|into|to|in to)(?: (?:the|my))? (?:note|exam)`],
  ["new", "(?:use |take )?the (?:new|last) (?:1|value)"], ["both", "keep both|keep them both"], ["addnew", "add the new 1"],
  ["plan", `(?:keep |leave |add |put |file )(?:${IT} )?(?:as |in |to |into |in to )(?:the )?plan(?: text)?${TEXT}|(?:just |only )?(?:as )?(?:the )?plan text${TEXT}|(?:just|only) (?:in |as )?the plan`],
  ["keep", `(?:the )?note is right|keep ${IT}(?: as ${IT} is)?|leave ${IT} as ${IT} is|(?:keep|leave) the note(?: as it is)?|keep what (?:is there|the note says)`],
  ["nobody", "(?:nobody|no 1) (?:needs|has) to (?:be told|know)|(?:make )?no task(?: is)?(?: needed)?"],
  ["task", `make (?:${IT} )?(?:a|the) task|a task`], ["tasks", `make (?:all |the |all the )?(?:\\d+ )?tasks|make (?:them|those|these) tasks`],
  ["bill", `bill (?:for )?${IT}|(?:add|put) ${IT} (?:to|on|onto) the claim`], ["nobill", `not on the claim|do not bill (?:for )?${IT}|(?:do not|not) (?:add|put) ${IT} (?:to|on|onto) the claim`],
  ["remove", `remove ${IT}|(?:remove|delete) the (?:code|diagnosis)|take (?:${IT}|the code|the diagnosis) off`],
  ["confirm", `confirm(?: ${IT})?|(?:confirm )?(?:${IT} )?as dictated|(?:that|it) is (?:correct|right)`],
  ["yes", `(?:yes|yeah|yep|yup|sure)(?: (?:do ${IT}|go ahead))?|do ${IT}|go ahead`]];
const ACT = ACTS.map(([a, s]) => [a, new RegExp(`^(?:${s})$`)] as const);
const EYE: [Side, string][] = [["OD", "(?:just |only )?(?:the )?right (?:eye|side)(?: only)?|od(?: only)?"], ["OS", "(?:just |only )?(?:the )?left (?:eye|side)(?: only)?|os(?: only)?"], ["OU", "(?:the )?both (?:eyes|sides)|bilateral(?:ly)?|ou"]];
const LEAD = "(?:(?:it |that |this |they )?(?:is |are |was |were |should be |goes |go )?(?:for |in |on )?|make it |make that |choose |use it in |use it on |it )";
const EYES = EYE.map(([e, s]) => [e, new RegExp(`^${LEAD}(?:${s})$`)] as const);
/** "right" and "left" by themselves name an eye only when nothing stands before them: "that is right" is a yes, "one is left" is a rest. */
const eyeOf = (t: string): Side | undefined => { const bare = /^(?:(?:the )?(right|left)(?: 1)?|(?:it is )?(?:on|in) the (right|left))$/.exec(t); return bare ? ((bare[1] ?? bare[2]) === "right" ? "OD" : "OS") : EYES.find(([, rx]) => rx.test(t))?.[0]; };
const actOf = (t: string): Act | undefined => ACT.find(([, rx]) => rx.test(t))?.[0];
const NOT: Act[] = ["leave", "plan", "keep", "nobody", "nobill"], AT_END = new RegExp(`^(.+?) ((?:for |in |on )?(?:${EYE.map(([, s]) => s).join("|")}))$`), AT_START = new RegExp(`^(${LEAD}(?:${EYE.map(([, s]) => s).join("|")})) (?:and )?(.+)$`);

/** The words as an answer, whatever the question is; null: they are none. A question mark is a question.
 *  said: dictated. Then half a sentence or a heading ("Right eye:") is none, nor "right" without "eye", nor what one says to the patient ("yes", "go ahead"). */
export function parse(words: string, said = false): Said | null {
  if (/\?\s*$/.test(words) || (said && HALF.test(words))) return null;
  const all = flat(words), t = trim(all); if (!t || t.split(" ").length > 14) return null;
  const it = read(t); if (!it) return null;
  if (it.eye && /\b(?:okay|ok|well|yes|yeah|yep|yup|sure)\b/.test(all) && (said || !/\beyes?\b|\bo[dsu]\b/.test(t))) return null;      // "okay, right" is a yes
  return said ? dictated(t, it) : it;
}
const HALF = /(?:[:,;…-]|\.\.)\s*$/, dictated = (t: string, it: Said): Said | null => (it.act === "yes" || it.act === "confirm" || it.both || /\b(?:right|left)\b(?! eye)|\bbilateral/.test(t) ? null : { ...it, said: true });
function read(t: string): Said | null {
  if (/^(?:(?:it is )?(?:for|in|on) )?both$/.test(t)) return { eye: "OU", both: true };
  const eye = eyeOf(t); if (eye) return { eye };
  const act = actOf(t); if (act) return { act };
  const yes = /^(?:yes|yeah|yep) (.+)$/.exec(t), no = /^no (.+)$/.exec(t);
  if (yes) { const x = read(yes[1]); return x && (!x.act || (!NOT.includes(x.act) && x.act !== "yes")) ? x : null; }
  if (no) { const x = read(no[1]); return x?.act && !x.eye && NOT.includes(x.act) ? x : null; }
  for (const [rx, e, a] of [[AT_END, 2, 1], [AT_START, 1, 2]] as const) { const m = rx.exec(t), side = m && eyeOf(m[e]), what = m && actOf(m[a]); if (side && what && !["yes", "leave", "nobody", "nobill", "keep"].includes(what)) return { eye: side, act: what }; }
  return null;
}

const label = (b: Button) => b.label.toLowerCase(), ways = (b: Button) => label(b).split(" · ");
const HAS: Record<Exclude<Act, "yes">, (b: Button, c: Card) => boolean> = {
  leave: (b) => b.id === "confirm-item" && label(b) === "leave it out",
  done: (b) => b.id === "add-dictated" && ways(b).some((x) => /\bdone today\b/.test(x)) && !ways(b).some((x) => x.startsWith("to be done")),
  todo: (b, c) => b.id === "add-dictated" && ((!!c.order && label(b) === "add to note") || ways(b).some((x) => x.startsWith("to be done"))) && !ways(b).some((x) => /\bdone today\b/.test(x)),
  prescribe: (b) => (b.id === "add-dictated" || b.id === "write-rx-file") && label(b).startsWith("prescribe "),
  write: (b) => b.id === "write-it",
  add: (b, c) => HAS.put(b, c) || b.id === "bill-test",
  put: (b) => b.id === "file-lines" || b.id === "file-again" || (b.id === "add-dictated" && label(b).startsWith("add to note")),
  new: (b) => b.id === "use-new", both: (b) => b.id === "keep-both" && label(b) === "keep both", addnew: (b) => b.id === "keep-both" && label(b) === "add the new one",
  plan: (b) => ["confirm-item", "add-dictated", "into-plan", "words-into-plan"].includes(b.id) && /\bplan text only\b/.test(label(b)) && !/\bdone today:/.test(label(b)),
  keep: (b) => b.id === "confirm-item" && /^(?:the note is right|keep )/.test(label(b)) && !label(b).includes("plan text"),
  nobody: (b) => b.id === "confirm-item" && label(b) === "nobody needs to be told",
  task: (b) => b.id === "make-tasks" && label(b).startsWith("make a task"), tasks: (b) => b.id === "make-tasks" && label(b).startsWith("make all"),
  bill: (b) => b.id === "bill-test", nobill: (b) => b.id === "confirm-item" && label(b) === "not on the claim",
  remove: (b) => b.id === "drop-dx" || b.id === "remove-item",
  confirm: () => false,      // "that is right" may be meant for the patient, or for the other eye: only the button's own words, "confirm as dictated"
};
const PLUS = ["file-lines", "file-again", "make-tasks", "bill-test", "write-rx-file"], RIVALS = ["use-new", "keep-both", "drop-dx", "into-plan", "words-into-plan", "add-dictated"];
const CHOOSE = /choose the eye first/i;
/** "yes" where one button, and only one, means yes. */
const yes = (c: Card): Button[] => { const plus = c.buttons.filter((b) => PLUS.includes(b.id)), made = c.buttons.filter((b) => b.id === "add-dictated"); return c.doubt && !c.form ? [] : plus.length === 1 && !c.buttons.some((b) => RIVALS.includes(b.id)) ? plus : !plus.length && made.length === 1 && label(made[0]) === "add to note" && !c.buttons.some((b) => RIVALS.includes(b.id) && b !== made[0]) ? made : []; };
const eyesIn = (s: string): Side[] => [...new Set([...s.toLowerCase().matchAll(/\b(right|left|both) eyes?\b/g)].map((m) => ({ right: "OD", left: "OS", both: "OU" } as const)[m[1] as "right"]))];
/** A button that says a value ("Use “4 weeks”") is also pressed by the value, typed: "3 months" or "clear" in a dictation is a finding like any other. */
const says = (b: Button, said: boolean): string[] => { const v = /“([^”…]+)”/.exec(b.label)?.[1]; return !said && ["use-new", "confirm-item"].includes(b.id) && v ? [flat(b.label), flat(v), flat(v).replace(/^return in /, "")] : [flat(b.label)]; };
const BY_HAND = ["edit-item", "edit-plan", "open-codes", "open-lists", "restore-item", "undo-confirm", ""];
const may = (c: Card) => c.kind !== "alert" && c.kind !== "allergy";

/** What to do next on this question for this answer. The caller does it, reads the question anew and asks again, until nothing is left or it has to wait.
 *  line: the one line that was named; got: the eye was chosen already (the page may have moved on since). */
export function step(c: Card, said: Said, line = -1, got = false): Step {
  if (!may(c) || (c.form ?? 0) > 1) return null;      // two drugs in one form: which of them has this eye?
  const { eye, act } = said, can = (a: Act) => (a === "yes" ? yes(c).length === 1 : c.buttons.some((b) => HAS[a](b, c)) || (a === "prescribe" && c.buttons.some((b) => b.id === (c.form ? "write-rx-file" : "write-it")))); let chosen = got;
  if (act && !can(act)) return null;      // no such button: then no eye is chosen either
  if (eye && !got) {
    if (c.groups.length) {
      const open = c.groups.flatMap((g, i) => (g.on ? [] : [i])), at = line >= 0 ? c.groups.findIndex((g) => g.name === c.parts[line]) : c.groups.length === 1 ? 0 : open.length === 1 ? open[0] : -1;
      if (at < 0 || !c.groups[at].can.includes(eye)) return null;
      if (c.groups[at].on !== eye) return { pick: at, eye };
      chosen = true;
    } else if (!act) return !c.form && c.buttons.some((b) => b.id === "write-it") ? { press: c.buttons.findIndex((b) => b.id === "write-it") } : null;      // the form asks for the eye
  }
  if (!act) {      // only the eye was missing: the button it was missing for. The open form is pressed by a yes: what the drug needs was not surely understood
    if (c.form && c.groups.length === 1 && c.groups[0].on === eye && c.buttons.some((b) => b.id === "write-rx-file" && !b.off)) return "ask";
    if (!chosen || c.form || (c.doubt && c.parts.length) || c.groups.some((g) => !g.on)) return null;
    const on = c.buttons.filter((b) => b.id === "file-lines" || HAS.prescribe(b, c)); return on.length === 1 && said.said && HAS.prescribe(on[0], c) ? "ask" : on.length === 1 ? push(c, on, eye) : null;
  }
  if (act === "yes") return push(c, yes(c), eye);
  if (act === "prescribe" && !c.form && c.buttons.some((b) => b.id === "write-it")) return { press: c.buttons.findIndex((b) => b.id === "write-it") };
  if (act === "prescribe" && c.form && c.groups.some((g) => !g.on)) return "eye";
  if (line >= 0 && (c.parts.length > 1 || (!["add", "put"].includes(act) && c.rest))) return null;      // that button is about all the lines, not about the one that was named
  return push(c, c.buttons.filter((b) => HAS[act](b, c)), eye);
}
const push = (c: Card, on: Button[], eye?: Side): Step => {
  if (on.length !== 1) return null; const [b] = on, sides = eyesIn(b.label);
  if (CHOOSE.test(b.label) || (b.id === "write-rx-file" && b.off && c.groups.some((g) => !g.on))) return "eye";
  if (eye && b.id !== "file-lines" && (sides.length !== 1 || sides[0] !== eye)) return null;      // the button is about another eye than the one that was said
  return b.off ? "wait" : { press: c.buttons.indexOf(b) };
};

// words that name nothing by themselves
const SMALL = new Set("the a an of and in on for to it is was be not eye eyes right left both od os ou exam said note yet draft today done plan add keep use order leave out task claim code prescription prescribe write text result test new no yes".split(" "));
const tokens = (s: string) => flat(s).split(" ").filter(Boolean);
/** Takes the name out of the words: "leave out the timolol" -> "leave out it". Null: they do not name it. */
function unnamed(t: string, name: string): Said | null {
  const has = new Set(tokens(name)), w = t.split(" "); let best: [number, number] | null = null;
  for (let i = 0; i < w.length; i++) for (let j = i; j < w.length && (has.has(w[j]) && !SMALL.has(w[j]) || ["the", "of", "and"].includes(w[j])); j++) if (w.slice(i, j + 1).some((x) => !SMALL.has(x) && /[a-z]{2}/.test(x)) && (!best || j - i > best[1] - best[0])) best = [i, j];
  if (!best) return null;
  const said = w.slice(best[0], best[1] + 1);      // "timolol" is not "Dorzolamide-timolol"
  if ((name.toLowerCase().match(/[a-z]{3,}(?:[-/][a-z]{3,})+/g) ?? []).some((x) => { const all = x.split(/[-/]/); return all.some((y) => said.includes(y)) && !all.every((y) => said.includes(y)); })) return null;
  const put = (x: string[]) => read(trim([...w.slice(0, best![0]), ...x, ...w.slice(best![1] + 1)].join(" ")));
  return put(["it"]) ?? put([]);
}
export type Found = { card: Card; said: Said; line: number; /** "Use “4 weeks”" said by its value */ press?: string };
const takes = (c: Card) => c.groups.length > 0 || c.buttons.some((b) => b.id === "write-it");
/** Which open question these words answer, and how. "two": more than one. "none": they are an answer, but the question asked has no such button. null: no answer at all.
 *  said: dictated. Then only the question that is asked can be meant. */
export function find(cards: Card[], words: string, asked: string | null, said = false): Found | "two" | "none" | null {
  if (/\?\s*$/.test(words)) return null;
  const t = trim(flat(words)), here = cards.find((c) => c.id === asked), fits: Found[] = []; if (!t || t.split(" ").length > 16) return null;
  if (here && !said && /^(?:no|nope)$/.test(t)) return "none";
  if (here && !may(here) && here.buttons.some((b) => flat(b.label) === t)) return "none";
  if (here && may(here)) { const by = here.buttons.filter((b) => !BY_HAND.includes(b.id) && says(b, said).includes(t)); if (by.length === 1 && !(said && HALF.test(words))) return { card: here, said: {}, line: -1, press: by[0].label }; if (by.length) return "none"; }
  const plain = parse(words, said);
  if (plain?.both && here && (here.groups.length > 1 || here.parts.length > 1 || cards.filter(takes).length > 1)) return "two";      // both eyes, or both drugs?
  if (plain) return here && step(here, plain) !== null ? { card: here, said: plain, line: -1 } : "none";
  if (said && HALF.test(words)) return null;
  if (here && !said && /^(?:prescribe|order|add|do|file|put|bill|make|leave out|skip|remove) (?:them )?both(?: of (?:them|those|these))?$/.test(t)) return "two";
  let any = false;
  for (const c of said ? (here ? [here] : []) : cards) for (const [name, line] of [[c.title, -1] as const, ...c.parts.map((p, i) => [p, i] as const)]) {
    const as = unnamed(t, name), it = as && said ? dictated(t, as) : as; if (!it) continue; any ||= !!it.act && NOT.includes(it.act);
    if (step(c, it, line) !== null && !fits.some((f) => f.card === c && f.line === line)) fits.push({ card: c, said: it, line });
  }
  return fits.length === 1 ? fits[0] : fits.length ? "two" : any ? "none" : null;      // "prescribe timolol, left eye" where the button says the right one: an instruction like any other
}
/** "Undo that.", right behind an answer. */
export const takesBack = (words: string) => /^(?:(?:undo|revert)(?: (?:it|that|this|(?:the|my) last (?:1|answer|change)))?|take (?:it|that|this) back)$/.test(trim(flat(words)));
const ASKS = /^(?:(?:go to|show me|read me|ask me|what is) )?(?:the |my )?(next|first) (?:open )?question(?: in the note)?$|^what are (?:the|my) (?:open )?questions$/;
const STILL = /^(?:what is|is anything|is there anything) (?:still )?open(?: in (?:the|this|my) note)?$|^(?:what|which) questions are (?:still )?open$|^what do i (?:still )?(?:have|need) to answer$/;
/** "Next question.", "What is still open?": asks the note's questions. About "her", or what is due or overdue, it is her record that is asked. */
export const nextQuestion = (words: string): "next" | "open" | null => { const t = trim(flat(words).replace(/\?/g, " ").replace(/ +/g, " ").trim()); return ASKS.test(t) ? "next" : STILL.test(t) ? "open" : null; };

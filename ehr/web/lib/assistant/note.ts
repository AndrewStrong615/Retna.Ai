// Questions about today's note ("What did I order today?", "What is left before I can sign?"), answered from the note on the screen: its own boxes, word for word.
// It counts and quotes, and never says that something was not SAID: only what stands in the note, and what of the dictated words does not. What the record
// says of earlier visits stands below it, as for every question. Whole known wordings only; anything else is looked up in the record alone.
// Pure (e2e/assistant_unit.mjs).
import { claimCodes, EXAM, TESTS, type Note } from "../encounter/model.ts";
import { bare } from "./ask.ts";

type Kind = "orders" | "medications" | "follow_up" | "assessment_text" | "plan_text" | "codes" | "open" | "note" | "words" | "next";
export type OfNote = { kind: Kind } | { kind: "about"; topic: string; fields: string[]; eyes: ("od" | "os")[] };
/** What the page knows of the visit. `open`: what holds the signature, the very list the bar counts (readiness.ts). */
export type Today = { note: Note | null; transcript: string; open: { message: string; field?: string | null }[]; headline: string; ready: boolean; /** what is kept for the next visit, open ones only; now: noted earlier, for this visit */ next?: { words: string; now: boolean }[] };
/** only: the record holds nothing about it, so it is not searched. */
export type FromNote = { lines: string[]; only: boolean };

const flat = (s: string) => ` ${s.toLowerCase().replace(/[’']/g, " ").replace(/[^a-z0-9/.]+/g, " ").replace(/\.(?!\d)/g, " ").trim()} `.replace(/ +/g, " ").trim();
const I = "(?:i|we)", TODAY = "(?: (?:today|now|so far|this time|this visit|for today|at this visit|on this visit|in this note|in the note|in my note|in today s note))?", MY = "(?:my|the|today s|this)";
const ALL: [Kind, string][] = [
  ["orders", `what (?:tests? |orders? |all |else )?(?:did|have|has been|was|is|are|had) ?(?:${I} )?(?:order|ordered)|what (?:orders|tests) (?:are|did ${I}|have ${I}) (?:there|placed|place|ordered|order|in)|what are (?:my|the|today s) orders|(?:show me |read me |list )?(?:my|today s) orders|did ${I} (?:already )?order .{2,60}|have ${I} ordered (?:anything|something|any tests?)`],
  ["medications", `what (?:drops? |drugs? |meds? |medicines? |all |else )?(?:did|have|was|is|are) ?(?:${I} )?(?:prescribe|prescribed|refill|refilled)|what (?:did|have) ${I} (?:start|started|give|given) (?:her|him|them) (?:on )?|(?:show me |read me |list )?(?:my|today s) prescriptions|what are (?:my|today s) prescriptions|did ${I} (?:already )?(?:prescribe|refill) .{2,60}|have ${I} prescribed (?:anything|something)`],
  ["follow_up", `(?:what|when) (?:is|was|s) ${MY} (?:follow ?up|return visit|return|recall)(?: interval)?|when (?:do|did) ${I} (?:want|say to see|tell|ask) (?:(?:her|him|them) )?(?:to (?:come )?|come )?(?:back|return)|when (?:is|are|should) (?:she|he|they|the patient) (?:to )?(?:coming|come|return|returning)(?: back)?|what follow ?up did ${I} (?:say|put|write|dictate)`],
  ["assessment_text", `(?:read|show|give|tell) me (?:my|today s|the) (?:assessment|impression)|what (?:is|s) (?:my|today s|the) (?:assessment|impression)|what was my (?:assessment|impression)|what did ${I} (?:say|write|put|dictate) (?:for|in|as) (?:the|my) (?:assessment|impression)|read (?:the|my) (?:assessment|impression)(?: back)?(?: to me)?`],
  ["plan_text", `(?:read|show|give|tell) me (?:my|today s|the) plan|what (?:is|s) (?:my|today s|the) plan|what was my plan|what did ${I} (?:plan|say for the plan|write for the plan|put in the plan)|read (?:the|my) plan(?: back)?(?: to me)?`],
  ["codes", `what (?:will|would|is|am ${I}|are ${I}) (?:be |being |going to be )?(?:billed|billing|charged)|what (?:codes?|diagnos[ei]s(?: codes?)?|billing codes?|visit code) (?:are|is|do ${I} have|did ${I} (?:use|bill|code))(?: (?:on|in|for) (?:this|the|today s|my) (?:visit|note|claim))?|what are (?:the|my|today s) (?:billing )?codes|(?:show|read) me (?:the|my|today s) (?:billing )?codes|what did ${I} (?:bill|code)`],
  ["open", `what (?:is |s )?(?:still )?(?:left|missing|open|needed|holding (?:it|me|the note) up|blocking (?:it|me|the note))(?: to do)? (?:before|until|for|so|to) (?:${I} can |me to |${I} )?sign(?:ing)?(?: (?:it|this|the note|the visit))?|what do you (?:still )?need(?: from me)?|what else do you need(?: from me)?|(?:is|s) (?:the|my|this) note (?:ready|done|finished|complete)(?: to sign| to be signed)?|(?:is|are) (?:it|this|we) ready to sign|am ${I} ready to sign|can ${I} sign(?: (?:it|this|the note|now|this note))?|why can(?: ?t|not| not| ${I} not) ${I}? ?sign(?: (?:it|this|the note))?|why can ?t ${I} sign(?: (?:it|this|the note))?|what (?:questions )?(?:are|is) (?:still )?(?:left|open) (?:in|on) (?:the|my|this) note`],
  ["note", `(?:read|show) (?:me )?(?:my|the|today s) note(?: back)?(?: to me)?|(?:read|say) (?:it|that|everything) back(?: to me)?|what (?:is|s|does) (?:in )?(?:my|the|today s) note(?: say)?|what did ${I} write`],
  ["words", `what (?:have|did) ${I} (?:dictated?|said|say)|(?:read|show) (?:me )?(?:back )?(?:my|the) (?:dictation|words)(?: back)?|what did you hear`]];
// "What did I note for the next visit?": the words that are kept on the patient, not the note of today
const NEXT = new RegExp(`^(?:please |and |so |ok |okay )?(?:what (?:did|have|had) ${I} (?:note|noted|keep|kept|write|written|put|leave|left)(?: down)?(?: to do| to check)? (?:for|at|on|about) |(?:(?:show|read) me |what (?:is|are|s) )?(?:${MY} |there |our )?(?:notes?|reminders?|kept)(?: (?:kept|there|open))? (?:for|about) |what (?:is|s) (?:kept|noted) for )(?:the |her |his |their )?next (?:visit|time|appointment)(?: please)?$`);
const WHOLE = ALL.map(([k, r]) => [k, new RegExp(`^(?:please |and |so |ok |okay )?(?:${r})${TODAY}(?: please)?$`)] as const);

// "Did I say anything about the left macula?": the boxes of the exam, or any other word in today's text. It must speak of the doctor's own words of today.
const ABOUT = new RegExp(`^(?:please )?(?:(?:did|have) ${I} (?:say|said|mention|mentioned|note|noted|write|written|dictate|dictated|document|documented|put|describe|described|comment|commented)(?: down)?(?: (?:anything|something))?(?: (?:about|on|for|regarding|in))?|what (?:did|have) ${I} (?:say|said|write|written|put|note|noted|dictate|dictated|find|found|document|documented)(?: down)? (?:about|on|for|regarding|in)|what does (?:my|the|today s) note say (?:about|on|for)|is there anything (?:about|on)|is) (.+?)( today| in today s note| in my note| in the note| in this note| so far)?$`);
const PARTS: [string[], string][] = [[["lids"], "(?:eye ?)?lids?"], [["conjunctiva"], "conjunctivas?|conjunctivae"], [["cornea"], "corneas?"], [["anterior_chamber"], "anterior chambers?|chambers?|a/?c"], [["iris"], "iris(?:es)?|irides"], [["lens"], "lens(?:es)?"],
  [["vitreous"], "vitreous"], [["macula"], "maculas?|maculae"], [["optic_nerve"], "(?:optic )?(?:nerves?|discs?|disks?)|nerve heads?"], [["vessels"], "(?:retinal )?vessels?"], [["periphery"], "(?:retinal )?periphery"], [["pupils"], "pupils?"], [["visual_fields"], "(?:visual )?fields?"],
  [["vitreous", "macula", "optic_nerve", "vessels", "periphery"], "retinas?|fundus|dilated exam|posterior (?:segment|pole)"], [["lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens"], "anterior segment|slit ?lamp(?: exam)?|front of the eye"]];

// Words of another day: then the question is about the record alone
const EARLIER = new RegExp(`\\b(?:last|previous(?:ly)?|prior|earlier|before that|before (?:the|her|his|their|she|he|they|we|surgery|today)|ago|yesterday|ever|history|years?|months?|weeks?|days?|since|first|initial(?:ly)?|original(?:ly)?|back then|then|(?:visits?|exams?) back|(?:in the|over the) past|other (?:day|visit|time)|a while back|recently|lately|before$|the time before|(?:after|since|at) (?:the|her|his|their) (?:injections?|shots?|laser|surger(?:y|ies)|operation|procedure|cataract surgery)|(?:at|in) the (?:hospital|er|emergency room)|(?:in|over|during|this past|around) (?:the )?(?:spring|summer|fall|autumn|winter|holidays?)|(?:at|around|over|before|after|since) (?:christmas|thanksgiving|easter|new years?)|(?:on|from|of) \\d{1,2}/\\d{1,2}(?:/\\d+)?|(?:19|20)\\d\\d|when (?:i|we|she|he|they) (?:last )?(?:saw|was|were|came|had|did)|(?:in|on|since|from|of|around|until) (?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|nov|dec|spring|summer|fall|autumn|winter)|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\\b`);
/** The question as one about today's note, or null. Words of another day are about the record alone. */
export function ofNote(words: string): OfNote | null {
  const t = flat(bare(words)); if (NEXT.test(t)) return { kind: "next" };
  if (EARLIER.test(t.replace(/ (?:today|this) then$/, ""))) return null;
  for (const [kind, re] of WHOLE) if (re.test(t)) return { kind };
  const m = ABOUT.exec(t); if (!m || (/^(?:please )?is /.test(t) && !m[2])) return null;
  let topic = ` ${m[1]} `; const has = (re: RegExp) => { const yes = re.test(topic); topic = topic.replace(re, " "); return yes; };
  const both = has(/ (?:in |of |for )?(?:the |her |his )?(?:both eyes|ou|both) /), od = has(/ (?:in |of |for )?(?:the |her |his )?(?:right eye|right|od) /), os = has(/ (?:in |of |for )?(?:the |her |his )?(?:left eye|left|os) /);
  topic = topic.replace(/ (?:the|her|his|their|a|an|any|my) /g, " ").replace(/ s /g, " ").replace(/ +/g, " ").trim(); if (!topic) return null;
  const part = PARTS.find(([, w]) => new RegExp(`^(?:${w})(?: .*)?$`).test(topic));      // "is the cornea clear": the box of the cornea answers it
  return { kind: "about", topic, fields: part?.[0] ?? [], eyes: both || od === os ? ["od", "os"] : od ? ["od"] : ["os"] };
}

const EYES: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" }, blank = (v: unknown) => v == null || String(v).trim() === "";
const eye = (e: string, none = ", no eye chosen") => (EYES[e] ? `, ${EYES[e]}` : none);
const sentences = (s: string) => s.match(/[^.!?\n]+(?:\.(?=\d)[^.!?\n]+)*[.!?]?/g)?.map((x) => x.trim()).filter(Boolean) ?? [];
const all = (f: Record<string, any>, k: string) => String(f[k] ?? "").trim();
/** Every box of the note with a name, as it stands there. */
function boxes(n: Note): { name: string; text: string }[] {
  const f = n.findings as Record<string, any>, out: { name: string; text: string }[] = [], add = (name: string, v: unknown) => { if (!blank(v)) out.push({ name, text: String(v).trim() }); };
  for (const [k, label] of EXAM) for (const [e, side] of [["od", "right eye"], ["os", "left eye"]] as const) add(`${label}, ${side}`, f[`${k}_${e}`]);
  add("Eye movements", f.eom); add("Tests", f[TESTS]); add("Assessment", f.assessment_text); add("Plan", f.plan_text); add("Return visit", n.follow_up);
  for (const m of n.medications) add("Prescription", `${m.name}${eye(m.eye, "")}: ${m.sig}`);
  for (const o of n.orders) add(o.kind === "referral" ? "Referral" : "Order", o.title + eye(o.eye, ""));
  for (const d of n.billing.icd10_codes) add("Diagnosis", `${d.code} ${d.description}`);
  for (const c of [...n.billing.procedures, ...n.billing.diagnostics]) add("Done today, on the claim", `${c.code} ${c.description}${c.modifiers.includes("50") ? ", both eyes" : c.modifiers.includes("RT") ? ", right eye" : c.modifiers.includes("LT") ? ", left eye" : ""}`);
  return out;
}
const spoken = (word: string) => new RegExp(`(?:^|[^a-z0-9])${word.toLowerCase().split(/[^a-z0-9./]+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")).join("[^a-z0-9]+")}(?:e?s)?(?![a-z0-9])`, "i");

// The same thing said another way, for the question only
const ALIKE = ["iop|pressures?|tension", "amd|armd|macular degeneration", "poag|open angle glaucoma", "vision|visual acuity|va", "cme|dme|csme|macular edema", "pvd|posterior vitreous detachment|vitreous detachment", "injections?|injected|intravitreal|shot|eylea|avastin|lucentis|vabysmo|beovu", "erm|epiretinal membrane", "photos?|photography|pictures?"];
const alike = (w: string) => { const a = ALIKE.find((x) => new RegExp(`^(?:${x})$`, "i").test(w.trim())); return a ? a.split("|").map((x) => new RegExp(`(?:^|[^a-z0-9])(?:${x})(?![a-z0-9])`, "i")) : [spoken(w)]; };
const asSaid = (s: string) => s.trim().toLowerCase().replace(/[.!?]$/, "").replace(/^(?:assessment|plan|impression)\s*:\s*/, "");
const EYE_WORD = /^(?:right|left|both|eyes?|od|os|ou|bilateral)$/, SMALL_WORD = new Set("a an the and of in on is are at with for to plan assessment impression order orders please return".split(" "));
const AGAINST_IT = /^(?:no|not|never|without|don|dont|stop|hold|avoid|denies|cancel)$/;
/** Does one box hold what this part of a sentence says, for each eye that it names? "Optic nerve right eye 0.7": the box "Optic nerve, right eye" with 0.7. */
const holds = (own: ReturnType<typeof boxes>, part: string, eyes: Set<string>) => {
  const of = (s: string) => flat(s.replace(/\+/g, " plus ")).split(" "), w = of(part).filter((x) => x && !EYE_WORD.test(x) && !SMALL_WORD.has(x)); if (!w.length) return true;
  const fit = own.filter((b) => { const has = new Set(of(`${b.name} ${b.text}`)); return w.every((x) => has.has(x)) && [...has].every((x) => !AGAINST_IT.test(x) || w.includes(x)); }), sides = fit.map((b) => sidesOf(`${b.name} ${b.text}`));
  return fit.length > 0 && (eyes.size ? [...eyes].every((e) => sides.some((x) => x.has(e))) : sides.some((x) => x.size !== 1) || new Set(sides.flatMap((x) => [...x])).size > 1);      // no eye said, and only one eye's box: it is shown
};
const sidesOf = (s: string) => { const t = ` ${flat(s)} `, both = / (?:both|ou|bilateral) /.test(t); return new Set([...(both || / (?:right|od) /.test(t) ? ["od"] : []), ...(both || / (?:left|os) /.test(t) ? ["os"] : [])]); };
/** Every part of the sentence stands in a box. A part without an eye of its own ("0.7" behind "optic nerve right eye") is read with the whole, so when in doubt the sentence is shown. */
const stands = (own: ReturnType<typeof boxes>, s: string) => holds(own, s, sidesOf(s)) || (/[,;]/.test(s) && s.split(/[,;]/).every((p) => holds(own, p, sidesOf(p).size ? sidesOf(p) : sidesOf(s))));
/** Where today's text holds one of these words: the boxes of the note, and the dictated sentences that no box holds. [] = nowhere. */
export function todayHolds(words: string[], t: Pick<Today, "note" | "transcript">): string[] {
  const res = words.filter((w) => /[a-z]{2}/i.test(w)).flatMap(alike); if (!res.length) return [];
  const own = t.note ? boxes(t.note) : [], hit = own.filter((b) => res.some((r) => r.test(b.text) || r.test(b.name))), joined = own.flatMap((b) => sentences(b.text)).map(asSaid);
  const each = own.flatMap((b) => (/^(?:Assessment|Plan|Tests)$/.test(b.name) ? sentences(b.text).map((text) => ({ name: b.name, text })) : [b]));      // "latanoprost at bedtime right eye. Timolol left eye." does not hold "timolol right eye"
  const said = sentences(t.transcript).filter((s) => res.some((r) => r.test(s)) && !joined.includes(asSaid(s)) && !stands(each, s));
  return [...hit.map((b) => `In today’s note, ${b.name[0].toLowerCase()}${b.name.slice(1)}: ${b.text}`), ...said.map((s) => `${t.note ? "Said today, not in the note" : "Said today"}: “${s}”`)].filter((x, i, all) => all.indexOf(x) === i);
}

/** The eye an order's own title names. */
const titled = (t: string) => { const both = /\b(?:both|OU)\b/i.test(t), od = both || /\b(?:right|OD)\b/i.test(t), os = both || /\b(?:left|OS)\b/i.test(t); return od && os ? "OU" : od ? "OD" : os ? "OS" : ""; };
const list = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** The answer from today's note. Null: there is no note yet and no word that answers. */
export function fromNote(q: OfNote, t: Today): FromNote | null {
  const n = t.note; if (q.kind === "words") return { only: true, lines: [t.transcript.trim() ? `Your words so far: “${t.transcript.trim()}”` : "Nothing is dictated yet."] };
  if (q.kind === "next") return !t.next ? null : { only: true, lines: t.next.length ? t.next.map((x) => `${x.now ? "Noted earlier, for this visit" : "Kept for the next visit"}: “${x.words}”`) : ["No note for the next visit is kept for this patient."] };
  if (q.kind === "about" && q.fields.length && n) {
    const f = n.findings as Record<string, any>, lines: string[] = [], re = new RegExp(`\\b(?:${PARTS.filter(([k]) => k.length === 1 && q.fields.includes(k[0])).map(([, w]) => w).join("|")})\\b`, "i");
    for (const [k, label] of EXAM.filter(([k]) => q.fields.includes(k))) for (const e of q.eyes) if (!blank(f[`${k}_${e}`])) lines.push(`${label}, ${EYES[e === "od" ? "OD" : "OS"]}: ${all(f, `${k}_${e}`)}`);
    // "disc hemorrhage": the box says 0.4, the hemorrhage may stand in the plan or only in the dictated words
    const extra = q.topic.split(" ").filter((w) => w.length > 2 && !re.test(w) && !/^(?:optic|head|anterior|posterior|dilated|slit|lamp|exam|segment|chamber|pole|visual|retinal|eye|eyes|clear|normal|flat|fine|quiet|okay|abnormal|with|and|being|having|looking)$/.test(w));
    const beside = extra.length ? todayHolds(extra, t).filter((l) => !lines.some((x) => l.toLowerCase().endsWith(x.toLowerCase()))) : [];
    const empty = EXAM.filter(([k]) => q.fields.includes(k)).flatMap(([k, label]) => q.eyes.filter((e) => blank(f[`${k}_${e}`])).map((e) => `${label.toLowerCase()}, ${EYES[e === "od" ? "OD" : "OS"]}`));
    if (empty.length) lines.push(`Empty in today’s note: ${empty.join("; ")}.`);
    // what else speaks of it, whole: an empty box is not "nothing was said"
    const more = empty.length ? sentences([all(f, "assessment_text"), all(f, "plan_text"), all(f, TESTS)].join("\n")).filter((s) => re.test(s)).map((s) => `Elsewhere in the note: “${s}”`) : [], said = empty.length ? sentences(t.transcript).filter((s) => re.test(s)).map((s) => `Said today: “${s}”`) : [];
    const quoted = (a: string, b: string) => a.slice(a.indexOf("“")) === b.slice(b.indexOf("“")), rest = [...more, ...said.filter((s) => !more.some((m) => quoted(m, s)))];
    return { only: false, lines: [...lines, ...rest, ...beside.filter((b) => !b.includes("“") || !rest.some((m) => quoted(m, b)))] };
  }
  if (q.kind === "about") { let lines = todayHolds([q.topic], t); if (!lines.length) lines = todayHolds(q.topic.split(" ").filter((w) => w.length > 3), t); return lines.length ? { only: false, lines } : { only: false, lines: [`These words stand nowhere in today’s ${n ? "note" : "dictation"}: “${q.topic}”. It may be said there in other words.`] }; }
  if (!n) return t.transcript.trim() && q.kind !== "codes" ? { only: false, lines: [`There is no note yet. Your words so far: “${t.transcript.trim()}”`] } : null;
  const f = n.findings as Record<string, any>, plan = all(f, "plan_text");
  // what of the plan is on none of the note's lists: an unfiled drug or a second visit must not hide behind the ones that are filed
  const rows = [...n.orders.map((o) => [o.title, EYES[o.eye] ? o.eye : titled(o.title)]), ...n.medications.map((m) => [`${m.name} ${m.sig}`, m.eye]), [n.follow_up ?? "", ""]].map(([r, e]) => ({ words: new Set(flat(r).split(" ")), eye: e })), SMALL = new Set("a an the and then with for of in to her his their she he please order get start begin use continue schedule refer return come back see follow up eye eyes od os ou both right left patient at on".split(" "));
  const loose = sentences(plan).filter((s) => s.split(/[,;]|\bthen\b|\band\b/i).some((c) => { const w = flat(c).split(" ").filter((x) => x && !SMALL.has(x)); const e = titled(c); return w.length > 0 && !rows.some((r) => w.every((x) => r.words.has(x)) && (!e || e === r.eye)); }));      // the other eye than the one that is filed: shown
  // a sentence that plainly belongs to another list is left out; when in doubt it is shown
  const RETURNS = /\b(?:return|follow[ -]?up|come back|rtc|recheck|see (?:her|him|them))\b/i, DOSED = /\b(?:(?:times?|once|twice) (?:a|per) day|daily|nightly|bedtime|hourly|every \w+ hours?|[btq]id|qhs|start|continue|prescribe|refill|taper)\b/i, ASKS = /^\W*(?:plan\s*:\s*)?(?:order|refer|schedule|obtain|repeat|get)\b/i;
  const planSays = (k: "orders" | "medications" | "follow_up", any: boolean) => {
    if (!any) return plan ? [`The plan says: “${plan}”`] : [];
    const own = loose.filter((s) => (k === "orders" ? ASKS.test(s) || !(DOSED.test(s) || RETURNS.test(s)) : k === "medications" ? DOSED.test(s) || !(ASKS.test(s) || RETURNS.test(s)) : RETURNS.test(s) || (/\b(?:days?|weeks?|months?|years?)\b/i.test(s) && !DOSED.test(s))));
    return own.length ? [`Also in the plan, on none of these lists: ${own.map((s) => `“${s}”`).join(" ")}`] : [];
  };
  const asked = (re: RegExp) => t.open.filter((o) => re.test(o.field ?? "")).map((o) => `Still a question: ${o.message}`);
  if (q.kind === "orders") return { only: false, lines: [n.orders.length ? `Ordered today, ${list(n.orders.length, "line")} in the note: ${n.orders.map((o) => `${o.kind === "referral" ? "referral, " : ""}${o.title}${o.eye === titled(o.title) || (!EYES[o.eye] && titled(o.title)) ? "" : titled(o.title) ? ` (filed for the ${EYES[o.eye]})` : eye(o.eye)}`).join("; ")}.` : "No order stands in today’s note.", ...planSays("orders", !!n.orders.length), ...asked(/^orders|^plan\[tasks/)] };
  if (q.kind === "medications") return { only: false, lines: [n.medications.length ? `Prescribed today: ${n.medications.map((m) => `${m.name}${eye(m.eye)}: ${m.sig}${m.refill ? " (refill)" : ""}`).join("; ")}.` : "No prescription stands in today’s note.", ...planSays("medications", !!n.medications.length), ...asked(/^medications/)] };
  if (q.kind === "follow_up") return { only: false, lines: [n.follow_up?.trim() ? `Today’s follow-up: ${n.follow_up.trim()}` : "No return visit stands in today’s note.", ...planSays("follow_up", !!n.follow_up?.trim()), ...asked(/^follow_up/)] };
  if (q.kind === "assessment_text") return { only: false, lines: [all(f, "assessment_text") ? `Today’s assessment: ${all(f, "assessment_text")}` : "The assessment is empty in today’s note.", ...asked(/^assessment/)] };
  if (q.kind === "plan_text") return { only: false, lines: [plan ? `Today’s plan: ${plan}` : "The plan is empty in today’s note.", ...(n.follow_up?.trim() && !plan.includes(n.follow_up.trim()) ? [`Follow-up: ${n.follow_up.trim()}`] : [])] };
  const icd = n.billing.icd10_codes.map((d) => `${d.code} ${d.description}`), codes = [`Codes on this visit: ${claimCodes(n.billing).join(", ") || "none yet"}.`, `Diagnoses: ${icd.join("; ") || "none yet"}.`];
  if (q.kind === "codes") return { only: true, lines: codes };
  const open = t.ready ? ["Nothing known holds the signature. The signing window shows once more what is signed."] : [`${t.headline}`, ...t.open.map((o) => o.message)];
  if (q.kind === "open") return { only: true, lines: [...new Set(open)] };
  return { only: true, lines: [...boxes(n).filter((b) => b.name !== "Diagnosis").map((b) => `${b.name}: ${b.text}`), ...codes, ...(t.ready ? [] : [t.headline])] };
}

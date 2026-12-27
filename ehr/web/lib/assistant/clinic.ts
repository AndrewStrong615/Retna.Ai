// "Who is next?", "Which patients missed their injection?": a question about the doctor's own day, answered from the lists the EHR already has (Today, Tasks, the schedule, the calls),
// never from the record of the patient on the screen. Pure: no page, no server of its own (`get` is api() on the page and a made-up clinic in e2e/ask_clinic_unit.mjs).
//   clinicAsk(words)  = which list is meant. Whole known wordings only; null = this is about one patient, and is answered as before.
//   askClinic(ask, …) = the answer: `line` counts and names nobody, because the patient in the chair can see the screen; the names stand in `rows`, which the page shows after a press.
// It counts and lists rows. It never says who is worst, what a doctor should do first, or that something is due by a rule of its own.
import { closedDay, GONE, notFilled, places, plusDays, taken, visitMinutes, type Hours } from "../hours.ts";
import { byPatient } from "../late.ts";
import { clock, dateWords, span } from "../time.ts";
import { nextUrgent, say, waitsFirst } from "../urgent.ts";

export type Kind = "next" | "waiting" | "dilated" | "today" | "urgent" | "unsigned" | "calls" | "unread" | "overdue" | "returns" | "injections" | "missed" | "tasks" | "free" | "day" | "seen" | "page" | "none";
export type ClinicAsk = { kind: Kind; day?: string; edge?: "first" | "last"; go?: boolean; page?: string };
export type Row = { key: string; when?: string; name?: string; text: string; tag?: string; href: string; urgent?: boolean };
/** go: where "next patient" leads; by: a typed "next patient" goes there at once (never to another doctor's patient). to: the page this list stands on. */
export type Clinic = { kind: Kind; line: string; notes: string[]; rows: Row[]; at: number; go?: string; by?: boolean; to?: [string, string] };
/** here: the visit on the screen, which is no answer to "who is next". page: asked on Today itself. demo: the public demo keeps no phone calls. */
export type Where = { me: string; here?: string | null; page?: boolean; demo?: boolean; now?: number };

// ---------- which list is meant ----------

const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"], MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];
const COUNT: Record<string, number> = { a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12 };
const D = `(?:today|tomorrow|(?:(?:this|next|coming) )?(?:${WEEKDAYS.join("|")})|(?:this|next) week|in (?:${Object.keys(COUNT).join("|")}|\\d{1,2}) (?:days?|weeks?|months?)|(?:${MONTHS.join("|")}) \\d{1,2}(?:st|nd|rd|th)?|\\d{1,2}/\\d{1,2})`;
const DAY = `(?:(?:on|for) )?(?<day>${D})`, DAY_OF = `(?<day>today|tomorrow|${WEEKDAYS.join("|")}|next week)s`;
const WHO = "(?:who(?: all| else)?|any(?:body|one)(?: else)?|(?:which|what|how many|any)(?: of)?(?: my| the)?(?: other)? patients|how many|(?:is|are) (?:there )?(?:any(?:body|one)|some(?:body|one)|any(?: of my| other)? patients?|my patients|patients))(?: is| are)?(?: still| already| here)?";
const NOW = "(?: (?:today|now|yet|already|right now|here|this morning|this afternoon))?";
const OPEN = "(?:open|bring up|pull up|show|go to|go back to|back to|take me to|switch to)", PATIENTS = "(?:which|what|how many|any)(?: of my| other)? patients";
const DRUG = "(?:injections?|shots?|eylea|avastin|lucentis|vabysmo|syfovre|izervay|aflibercept|bevacizumab|faricimab|ranibizumab)";
const FREE = "(?:openings?|(?:free|open|available) (?:appointment )?(?:slots?|spots?|times?|places?|appointments?)|(?:slots?|spots?|places?|appointment times?) (?:free|open|available))";
const NOTES = "(?:visits|notes|charts|encounters)", SCANS = "(?:scans?|images|imaging|octs?|photos|pictures|(?:outside )?reports?|visual fields)(?: (?:and|or) (?:scans|images|photos|(?:outside )?reports?))?";
const f = (kind: Kind, ...forms: string[]): [RegExp, Omit<ClinicAsk, "day" | "edge">] => [new RegExp(`^(?:${forms.join("|")})$`), { kind }];
const page = (path: string, ...forms: string[]): [RegExp, Omit<ClinicAsk, "day" | "edge">] => [new RegExp(`^(?:${forms.join("|")})$`), { kind: "page", page: path }];

const FORMS: [RegExp, Omit<ClinicAsk, "day" | "edge">][] = [
  [new RegExp(`^(?:(?:${OPEN}|see|start|on to) )?(?:the |my )?next (?:patient|patients chart)$|^${OPEN} (?:the |my )?next (?:one|chart)$`), { kind: "next", go: true }],
  f("next", "who (?:is |comes )?(?:up |my |the )?next(?: patient)?(?: up| in line| for me| today)?", "who (?:do|should|can|will) i (?:see|have|get|take) (?:next|first|now)", "which patient (?:is|comes) next", "(?:is )?(?:my |the )?next patient (?:is )?(?:ready|here|in the room|dilated)(?: yet)?", "who is after (?:this|this one|this patient|her|him|them)", "who comes after (?:this|this one|this patient|her|him|them)"),
  page("/schedule", `(?:${OPEN} )(?:the |my )?(?:schedule|calendar|appointment book)`, "the (?:schedule|calendar)"), page("/tasks", `${OPEN} (?:the |my )?(?:tasks?|task list|tasks page|to do list)`),
  page("/worklist", `${OPEN} (?:the |my )?(?:worklist|list|day|today page|todays? list|today)`), page("/patients", `${OPEN} (?:the )?(?:patients page|patient list|patient search|list of patients)`),
  f("dilated", `${WHO} (?:been )?dilat(?:ed|ing)${NOW}`, `(?:who|${PATIENTS}) (?:has|have) (?:already )?(?:been dilated|had (?:the |their )?(?:dilating )?drops)${NOW}`, "(?:my |the )?dilated patients"),
  f("waiting", `${WHO} (?:waiting|ready|here|in the waiting room|with the tech(?:nician)?|in intake|being worked up)(?: for (?:me|the doctor|us)| to (?:be seen|see me))?${NOW}`, "who (?:has been|is|has) wait(?:ing|ed) (?:the )?longest", "how long (?:are|have) (?:my |the )?patients (?:been )?wait(?:ing|ed)?", "how long (?:is|are) (?:the|they|people) wait(?:ing)?",
    "am i (?:running )?(?:late|behind)(?: schedule)?(?: today)?", "how (?:far|much) (?:behind|late) am i", "(?:my |the )?(?:waiting patients|patients waiting)(?: for me)?", "(?:who|what) is in the waiting room", "is the waiting room full"),
  f("urgent", `(?:is|are) (?:there )?(?:any(?:body|one)(?: else)?|some(?:body|one)|any(?: of my)? patients?)(?: here| waiting)? (?:who is |that is )?(?:urgent|an emergency)${NOW}`, `who (?:else )?is (?:the most )?urgent${NOW}`, `(?:is there |are there )?(?:any |an |my |the )?(?:other )?urgent (?:patients?|visits?)${NOW}`, `${PATIENTS} are urgent${NOW}`, "(?:any|are there any) emergencies(?: today| waiting| here)?"),
  f("unsigned", `(?:which|what|how many|any)(?: of my| other)? ${NOTES} (?:have i not signed|havent i signed|did i not sign|i have not signed|(?:are |is )?(?:still )?(?:not signed|unsigned|to sign|left to sign)|do i (?:still )?(?:have|need) to sign|have i (?:still )?(?:got )?to sign|i (?:still )?(?:have|need) to sign)(?: yet)?(?: today)?`,
    `(?:do i have |are there |have i got |how many |which |show )?(?:any |my |all |all my )?(?:unsigned|open) ${NOTES}(?: do i have| are there| have i)?(?: today| left| of mine)?`.replace("(?:unsigned|open)", "unsigned"), "what (?:do i|have i) (?:still )?(?:have |need |got |left )?to sign(?: today)?", "what have i not signed(?: yet)?(?: today)?", "anything unsigned(?: today)?", `(?:which|what|how many|any) ${NOTES} (?:are (?:still )?open|do i (?:still )?have (?:left )?to sign|(?:are )?left(?: to sign)?)(?: today)?`, "what (?:is|are) (?:still )?(?:not signed|unsigned)(?: yet)?", `(?:have i signed|did i sign) (?:everything|every (?:note|visit)|all(?: of)?(?: my| the)? ${NOTES})(?: today)?`),
  f("calls", "who (?:has |have )?called(?: me| us| in| the (?:clinic|office))?(?: today| this morning| this afternoon)?", "who (?:do i (?:still )?(?:have|need) to call|should i call|is waiting for (?:a|my) call|(?:still )?needs a call|wants a call)(?: back)?(?: today)?", "did (?:any(?:body|one)|some(?:body|one)|any patients?) call(?: me| in)?(?: today| this morning)?", `${PATIENTS} (?:have )?called(?: me| in)?(?: today)?`,
    "how many people (?:have )?called(?: today)?", "(?:which|what|how many|any|are there any|do i have any|do i have|my|the|all) (?:other )?(?:patient |patients |phone |open |unanswered |waiting )*calls (?:are (?:still )?(?:waiting|open|unanswered|not answered)|are there for me|do i have|have i not answered|i have not answered|(?:left )?to (?:answer|return|make)|waiting(?: for me)?|for me|from patients|not answered(?: yet)?)(?: today)?",
    "(?:are there |do i have |any |my |all |all the )+(?:unanswered|waiting|patients?)(?: phone)? calls(?: today)?"),
  f("unread", `(?:which|how many) patients have (?:an )?(?:unread|new) ${SCANS}(?: to read)?`, `whose ${SCANS} (?:have i not read|(?:are|is) (?:not read|unread|new)|do i (?:still )?(?:have|need) to read)(?: yet)?`, `(?:all|all my|my) unread ${SCANS}`, `how many ${SCANS} (?:do i (?:still )?(?:have|need) to read|have i not read|are (?:there )?(?:still )?(?:to read|unread|not read))(?: yet)?`, `(?:what|which|any) (?:unread )?${SCANS} (?:are )?(?:unread |not read )?in the clinic`),
  f("injections", `(?:${PATIENTS}|who(?: all| else)?)(?: have| has| is| are)? (?:miss(?:ed|ing)|skipped|(?:over)?due for|late for|behind (?:on|with)|not (?:come|been) back for|did not (?:come|show)(?: up)?(?: back)? for|not booked for) (?:their |an |a |the |another )?(?:next |last )?(?:eye )?${DRUG}(?: visits?| appointments?)?`, `(?:any |all |the )?(?:missed|overdue|late) ${DRUG} (?:in the clinic|of (?:all )?my patients)`, `(?:patients|people) (?:who|that) (?:have )?missed (?:their |an )?(?:eye )?${DRUG}`, `${DRUG} patients (?:who are |that are )?(?:not booked|overdue|late|lost)`),
  f("returns", `(?:${PATIENTS}|who) (?:is |are )?(?:still )?(?:not booked|(?:need|needs) (?:to be booked|a return(?: visit)?|a follow up|to come back|an appointment)|due (?:back|for (?:a |their )?(?:follow up|return(?: visit)?|visit|recheck)))`, "(?:which|what|how many) (?:return visits?|returns|follow ups|recalls) are (?:still )?(?:not booked|unbooked|to book|open|due)", "(?:all )?(?:unbooked|open) (?:return visits|returns|follow ups|recalls)", "(?:return visits|returns|follow ups|recalls) (?:that are )?not booked"),
  f("overdue", `(?:${PATIENTS}|who(?: else)?) (?:is |are )?(?:over|past )due(?: for (?:something|anything))?`, "(?:what|anything|what else|is anything|is there anything) (?:is )?(?:overdue|late|past due) (?:in the clinic|for (?:all )?my patients|with my patients)", "(?:which|what|how many|any|all) (?:orders|referrals|tests|orders and (?:returns|referrals)) (?:are )?(?:overdue|late|past due|still open) (?:in the clinic|for (?:all )?my patients)", "(?:my |the |all )?overdue patients", "all overdue (?:orders|referrals|tests|returns)(?: and (?:orders|referrals|tests|returns))?"),
  f("missed", "who (?:did not (?:come|show)(?: up| in)?|has not (?:come|shown up)|no showed|cancelled|missed (?:their|an|the) (?:appointment|visit)|is a no show|is late)(?: yet)?(?: today| this morning| this afternoon)?", "(?:any |how many |todays |the |were there any |do we have any )?no shows (?:today|this morning|this afternoon|in the clinic)", "todays no shows", `${PATIENTS} (?:did not (?:come|show)(?: up| in)?|no showed|cancelled|missed their (?:appointments?|visits?)|are late)(?: today)?`, "did any(?:body|one)(?: else)? (?:cancel|no show|not (?:come|show up))(?: today)?"),
  f("tasks", "(?:what (?:is|are) )?my (?:open )?(?:tasks|to do list|task list)(?: today)?", "(?:do i have|are there|have i got) (?:any )?(?:open )?tasks(?: for me)?(?: today| left)?", "(?:how many|which|what) (?:open )?tasks (?:do i have|are (?:open|left|there)|have i got)(?: for me)?(?: today| left)?", "what is on my (?:task|to do) list(?: today)?"),
  f("free", `(?:(?:when|what) (?:is|are) |(?:is|are) there |do (?:i|we) (?:still )?have |have (?:i|we) got |find |)(?:an? |any |the |my |our |me )?(?:next |first |earliest |soonest )*${FREE}(?: (?:do (?:i|we) have|left|with me|for me|for (?:her|him|them)|in my schedule))*(?: ${DAY})?`, `when am i (?:next )?free(?: again| next)?(?: ${DAY})?`.replace("(?<day>", "(?<day2>"), `am i free ${DAY}`.replace("(?<day>", "(?<day3>"), `(?:is there|do (?:i|we) (?:still )?have) (?:any )?(?:room|space|time) (?:for (?:her|him|them|another patient|one more|somebody|someone) )?${DAY}(?: for (?:another patient|one more|somebody|someone))?`.replace("(?<day>", "(?<day4>"), "(?:what is )?(?:the |my )?(?:next|first|earliest) available(?: appointment| time| slot)?", `(?:is )?(?:there )?anything (?:open|free|available) ${DAY}`.replace("(?<day>", "(?<day5>")),
  f("seen", "(?:how many (?:patients |visits )?|who |which patients )(?:have i|did i) (?:seen?|sign(?:ed)?|done|do|finish(?:ed)?)(?: already| so far)?(?: (?<day>today|yesterday))?", "how many (?:patients |visits )?(?:are|were) signed(?: so far)?(?: (?<day2>today|yesterday))?"),
  [new RegExp(`^(?:when|what time|who) is my (?<edge>first|last) (?:patient|appointment|visit)(?: of the day)?(?: ${DAY})?$|^(?:when|what time|who) is the (?<edge2>first|last) patient(?: of the day)?(?: ${DAY})?$`.replace(/\(\?<day>(?=[^]*\(\?<day>)/, "(?<day2>")), { kind: "day" }],
  [new RegExp(`^(?:when|what time) (?:am i|do i get|will i be) (?:done|finished|out of here)(?: ${DAY})?$|^when do i finish(?: today)?$|^my last patient(?: today)?$`), { kind: "day", page: "last" }],
  f("day", `(?:what|who) (?:is|do i have|do i see|am i seeing|have i got|else is)(?: booked| scheduled| coming(?: in)?)?(?: on)?(?: my| the)?(?: list| schedule| clinic| calendar| books?)? ${DAY}`, `how many (?:patients|visits|people|appointments) (?:do i have |are (?:there |booked |scheduled |coming |on my (?:list |schedule )?)|have i got |am i seeing )?${DAY}`.replace("(?<day>", "(?<day2>"),
    `(?:my|the) (?:list|schedule|clinic|patients|calendar|day) ${DAY}`.replace("(?<day>", "(?<day3>"), `(?:what is |who is on )?${DAY_OF} (?:list|schedule|clinic|patients|appointments)`.replace("(?<day>", "(?<day4>"), `(?:what|how) (?:does|is|will) (?:my |the )?(?:schedule |clinic |day |list |week )?${DAY} (?:look(?:ing)?(?: like)?|(?:be )?like)`.replace("(?<day>", "(?<day5>"),
    `(?:what|how) (?:does|is) my (?:schedule|clinic|day|list|week) (?:look(?:ing)?(?: like)?|be like) ${DAY}`.replace("(?<day>", "(?<day6>"), `how (?:busy|full) (?:am i|is it|is the clinic|is my schedule|is) ${DAY}`.replace("(?<day>", "(?<day7>")),
  f("today", "how many (?:more )?(?:patients |people |visits )?(?:are |do i (?:still )?have |have i got |have i )?(?:there )?(?:still )?(?:left|to go|to see|remaining|to be seen|to come)(?: to (?:see|go))?(?: for me)?(?: today| this morning| this afternoon)?", "how many (?:more )?patients (?:do i (?:still )?have|are there|are on my (?:list|schedule)|have i got|today)(?: left)?(?: to see)?(?: today)?", "who (?:else )?(?:is (?:still )?(?:left|to come|coming|missing|not here)|do i still (?:have|need) to see|have i not seen)(?: to see)?(?: yet)?(?: today)?",
    "my (?:day|list|schedule|patients)(?: today)?", "todays (?:list|patients|schedule|visits|appointments)", "the patients left(?: today)?", "patients left(?: today)?", "(?:what|who) (?:is|else is) on my (?:list|schedule|calendar)(?: today)?", "(?:what|how) (?:does|is) my (?:day|schedule|list)(?: look(?:ing)?(?: like)?| like| going)?(?: today)?", "(?:who|what) (?:am i seeing|do i have|do i see|have i got)(?: left)? today", `${PATIENTS} (?:are|do i have) (?:still )?left(?: today)?`),
];
// On Today nobody's record is open, so these, too, can only mean the clinic
const ALONE: [RegExp, Omit<ClinicAsk, "day" | "edge">][] = [
  f("unread", `(?:do i have |are there |is there |have i got )?(?:any |an |the |my |new |which |what |how many )*(?:unread |new )*${SCANS}(?: (?:i have not read|have i not read|(?:are |is )?(?:not read|unread)|to (?:read|review)|do i have to read))?(?: yet)?`, "(?:is there |do i have )?anything (?:left )?to (?:read|review)", "what (?:do i|have i) (?:still )?(?:have |need |got |left )?to (?:read|review)", "what have i not read(?: yet)?"),
  f("calls", "(?:do i have |are there |have i got |were there )?(?:any |the |my |open |missed |new )*(?:phone )?calls(?: today)?"), f("unsigned", "(?:is there |do i have )?anything (?:left )?to sign", "(?:any |my |the )?open (?:visits|notes)"),
  f("overdue", "(?:what|is anything|anything|who) (?:is )?(?:still )?(?:overdue|late|past due)", "(?:any |the |all |which |what |how many )*(?:overdue |open |late )*(?:orders|referrals|orders and (?:returns|referrals))(?: (?:are )?(?:overdue|late|open|still open|past due))?"),
  f("injections", `(?:any |the |all )*(?:missed|overdue|late) ${DRUG}`), f("missed", "(?:any |the |how many )?no shows", "(?:any )?missed (?:appointments|visits)"), f("tasks", "what do i (?:still )?(?:have|need) to do(?: today)?", "what is (?:still )?(?:open|left to do)(?: today)?", "(?:open |any )?tasks"),
  f("urgent", "(?:is )?anything urgent(?: today)?", "urgent"), f("waiting", "waiting"), f("dilated", "dilated"), f("today", "how many left", "what is left"), f("next", "next"),
];

// Said of the clinic or of more than one patient, but no list of ours: said so in one line, because one patient's record would give an answer about the wrong thing.
const ONE = /\b(?:she|he|her|him|his|hers|they|their|them|family|mother|father|mom|dad|brother|sister|daughter|son|wife|husband|relatives?|parents?|aunt|uncle|grand\w+|(?:this|the) patient(?!s? (?:who|with|that|i|from|before|after)\b))\b/;
const MANY = [
  /\b(?:which|what|how many|any|all|all of|of|my|other|more|todays|those|many) (?:my |the |of |other |of my )?patients\b(?! (?:chart|record|name|age|chief|plan|exam|history|eyes?|vision|pressure|last|next|allerg\w+|med\w+)\b)/, /^(?:who|which) (?:was|is|were|had) (?:the|that|my) (?:\w+ )?patient\b/, /^(?:who|which|what) (?:was|is) (?:the|that) (?:one|lady|man|woman|guy|person) (?:with|who|from|that)\b/, /\b(?:the|that|a|another) patient (?:who|with|that|from|i saw|before|after|last week|yesterday)\b/,
  /\b(?:my|todays|tomorrows) (?:list|schedule|clinic|calendar|worklist|waiting room|patients|inbox|tasks|day)\b/, /\bin the (?:clinic|waiting room)\b/, /^(?:how many|which|what|all(?: of)? my|my|list my|any) (?!(?:other|more|is|are|was|were|do|does|did|has|have|can|the|this|my) )\w+(?: (?!the |this )\w+)? patients\b/, /^which (?:patient|one of my patients)\b/, /^who (?:is|else is) (?:next|waiting|dilated|here|urgent|ready|first|left|in|on|late|overdue|due|booked|scheduled|sick|coming|the (?:next|first|last|sickest))\b/, /^who (?:called|cancelled|missed|no showed|needs?|has|have|had|gets?|got|did not|am i|do i|did i|have i|should i|can i|comes|came|will)\b/,
  /\b(?:any(?:body|one)|some(?:body|one)|every(?:body|one)) (?:else )?(?:is |has |have )?(?:waiting|urgent|dilated|next|ready|late|overdue|call(?:ed)?|cancel(?:led)?|no show(?:ed)?|booked)\b/, /^(?:how many|which|what) (?:injections?|lasers?|surger(?:y|ies)|operations?|visits?|procedures?|patients?|appointments?|people) (?:do i have|have i|did i|am i|do we have|did we (?:do|have)|are there|are booked|are scheduled)\b.*\b(?:today|tomorrow|yesterday|week|month|year)\b/,
  /^(?:is|are) there (?:an? |any )?openings?\b(?! (?:pressure|of|in)\b)/, /\b(?:next|first|earliest|any) (?:free|available|open) (?:slot|spot|time|place|appointment)\b/,
];

/** The words of a question as they are compared: no case, no punctuation, no "please", no "show me". */
export const flat = (words: string) => {
  let s = ` ${words.toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/\b(who|what|when|where|how|that|there|it)'s\b/g, "$1 is").replace(/n't\b/g, " not").replace(/\b(ca|wo) not\b/g, "$1n not").replace(/'(?=s\b)/g, "").replace(/-/g, " ").replace(/[^a-z0-9/ ]+/g, " ").replace(/\s+/g, " ").trim()} `.replace(/ whos /, " who is ").replace(/ have not i /, " have i not ").replace(/ did not i /, " did i not ").trim();
  for (let was = ""; was !== s;) { was = s; s = s.replace(/^(?:hey|ok|okay|so|and|now|chart|please|(?:can|could|would|will) you(?: please)?|tell me|give me|show me|do you know|i want to (?:know|see)|let me see)(?: (?=\S))/, "").replace(/ (?:please|thanks|thank you)$/, ""); }
  return s;
};
/** Null: about one patient. alone: no patient's record is open (the Today page). */
export function clinicAsk(words: string, alone = false): ClinicAsk | null {
  const s = flat(words); if (!s || s.length > 160) return null;
  const whole = flat(words.replace(/\bshow me\b/i, "show")), all = alone ? [...FORMS, ...ALONE] : FORMS;
  for (const t of whole === s ? [s] : [s, whole]) for (const [form, is] of all) {
    const m = form.exec(t); if (!m) continue;
    const g = m.groups ?? {}, day = Object.entries(g).find(([k, v]) => v && k.startsWith("day"))?.[1], edge = is.page === "last" ? "last" : ((g.edge ?? g.edge2) as "first" | "last" | undefined);
    if (is.kind === "day" && day === "today" && !edge) return { kind: "today" };      // the day that has begun: who is here, who is still to come
    return { ...is, ...(is.page === "last" && { page: undefined }), ...(day && { day }), ...(edge && { edge }) };
  }
  return !ONE.test(s) && MANY.some((x) => x.test(s)) ? { kind: "none" } : null;
}

// ---------- the answer ----------

const n = (k: number, one: string, more = `${one}s`) => `${k} ${k === 1 ? one : more}`;
const ymd = (d: Date) => d.toLocaleDateString("en-CA");      // as components/BookingTime.tsx: the day of this computer's clock
const weekday = (day: string) => new Date(`${day}T12:00:00Z`).getUTCDay();
export const longDay = (day: string) => new Date(`${day}T12:00:00Z`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", timeZone: "UTC", ...(day.slice(0, 4) !== String(new Date().getFullYear()) && { year: "numeric" as const }) });
/** The days that are meant. "Next Tuesday", said on a Monday, may be tomorrow or the week after: both. */
export function daysOf(said: string, today: string): string[] {
  const s = said.toLowerCase(), wd = WEEKDAYS.findIndex((w) => s.endsWith(w)), now = weekday(today);
  if (s === "today") return [today]; if (s === "tomorrow") return [plusDays(today, 1)]; if (s === "yesterday") return [plusDays(today, -1)];
  if (s === "this week") return Array.from({ length: 7 - now }, (_, i) => plusDays(today, i));
  if (s === "next week") return Array.from({ length: 7 }, (_, i) => plusDays(today, 7 - now + i));
  if (wd >= 0) { const c = s.startsWith("this") && wd === now ? today : plusDays(today, (wd - now + 7) % 7 || 7); return s.startsWith("next") && weekday(c) > now ? [c, plusDays(c, 7)] : [c]; }
  const after = /^in (\w+) (day|week|month)s?$/.exec(s);
  if (after) { const k = COUNT[after[1]] ?? Number(after[1]); if (after[2] !== "month") return [plusDays(today, k * (after[2] === "week" ? 7 : 1))]; const d = new Date(`${today}T12:00:00Z`), at = d.getUTCDate(); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + k + 1, 0); d.setUTCDate(Math.min(at, d.getUTCDate())); return [d.toISOString().slice(0, 10)]; }
  const name = /^([a-z]+) (\d{1,2})/.exec(s), slash = /^(\d{1,2})\/(\d{1,2})$/.exec(s), month = name ? MONTHS.indexOf(name[1]) + 1 : slash ? Number(slash[1]) : 0, date = Number(name?.[2] ?? slash?.[2] ?? 0);
  for (const y of [Number(today.slice(0, 4)), Number(today.slice(0, 4)) + 1]) { const day = `${y}-${String(month).padStart(2, "0")}-${String(date).padStart(2, "0")}`, d = new Date(`${day}T12:00:00Z`); if (!isNaN(+d) && d.toISOString().slice(0, 10) === day && day >= today) return [day]; }
  return [];
}

export const CAN = "who is next, waiting or dilated, how many are left, what is not signed, not read or overdue, who called, missed injections, free times, or the list of another day";
const NAME = (x: any) => `${x.last_name}, ${x.first_name}`;
const signed = (e: any) => e.status === "signed" || e.status === "billed", open = (e: any) => !signed(e) && !e.left_unseen;
/** Next as the page beside it says: on Today by how long they are ready, everywhere else by check-in, as the sidebar and the button after signing do. */
export function nextOf(rows: any[], me: string, page = false): any | null {
  const since = (e: any) => String((page && e.intake_done_at) || e.created_at), stage = (e: any) => (page && !e.intake_done_at ? 1 : 0);
  const all = rows.filter(open).sort((a, b) => stage(a) - stage(b) || since(a).localeCompare(since(b))), ready = all.filter((e) => e.intake_done_at);
  return nextUrgent(all, me) ?? ready.find((e) => !waitsFirst(e)) ?? ready[0] ?? null;
}
const SHOT = new RegExp(`\\b(?:intravitreal|anti[- ]?vegf|${DRUG.slice(3, -1).replace("injections?|shots?", "injections?|eye shots?")}|beovu|brolucizumab|susvimo|byooviz|cimerli|pavblu|ahzantive|opuviz|pegcetacoplan|avacincaptad|ozurdex|iluvien|yutiq|triesence)\\b`, "i");
/** Words that name an injection into the eye, not a red eye. */
export const namesShot = (words?: string | null) => SHOT.test((words ?? "").replace(/\b(?:conj\w*|ciliary|scleral|episcleral|limbal|perilimbal|diffuse|mild|moderate|severe|trace|sectoral|bulbar|\d ?\+|\dplus)(?: \w+)? injections?\b/gi, " "));

type Get = (path: string) => Promise<any>;
export async function askClinic(ask: ClinicAsk, get: Get, where: Where): Promise<Clinic> {
  const now = where.now ?? Date.now(), today = ymd(new Date(now)), me = where.me, at = now, kind = ask.kind;
  const mins = (s?: string | null) => (s ? Math.max(0, Math.round((now - new Date(s).getTime()) / 6e4)) : 0), mine = (x: any) => x.provider_id === me;
  const out = (line: string, rows: Row[] = [], notes: (string | false | null | undefined | 0)[] = [], more: Partial<Clinic> = {}): Clinic => ({ kind, line, rows, notes: notes.filter((x): x is string => !!x), at, ...more });
  const whose = (x: any) => (mine(x) ? undefined : x.provider ?? "another doctor");
  // the doctor's own first; the rest of the clinic behind them, named as such
  const own = <T>(rows: T[]) => [...rows.filter(mine), ...rows.filter((x) => !mine(x))], split = (rows: any[]) => ({ my: rows.filter(mine).length, others: rows.filter((x) => !mine(x)).length });
  const theirs = (k: number) => k > 0 && `${n(k, "more is", "more are")} of other doctors.`;
  const visit = (e: any, text: string, when?: string): Row => ({ key: e.encounter_id, when, name: NAME(e), text, tag: [whose(e), e.note_started && !signed(e) && "note begun"].filter(Boolean).join(" · ") || undefined, href: `/visit?id=${e.encounter_id}`, urgent: waitsFirst(e) });
  const why = (e: any) => [say(e.urgent), kind !== "dilated" && e.dilation_time && open(e) && `dilating drops ${span(mins(e.dilation_time))} ago`, e.chief_complaint || "no reason given"].filter(Boolean).join(" · ");
  const encounters = async () => { const all: any[] = await get("/encounters"), here = all.find((e) => e.encounter_id === where.here); return { all: all.filter((e) => e !== here), here }; };
  const NOT_HERE = "The patient on the screen is not counted.";

  if (kind === "none") return out(`None of the clinic’s lists answers this. Ask ${CAN}.`);
  if (kind === "page") return out(`${{ "/schedule": "The schedule", "/tasks": "Your tasks", "/worklist": "Today’s list", "/patients": "The patient search" }[ask.page!]} is a page of its own.`, [], [], { go: ask.page, by: true });

  if (kind === "next" || kind === "waiting") {
    const { all, here } = await encounters(), rows = all.filter(open), ready = rows.filter((e) => e.intake_done_at), intake = rows.filter((e) => !e.intake_done_at), at = (e: any) => e.intake_done_at ?? e.created_at;
    const list = own([...ready].sort((a, b) => Number(waitsFirst(b)) - Number(waitsFirst(a)) || String(at(a)).localeCompare(String(at(b))))), text = (e: any) => `${e.intake_done_at ? `ready for ${span(mins(e.intake_done_at))}` : `with the technician, here for ${span(mins(e.created_at))}`} · ${why(e)}`;
    if (kind === "next") {
      const e = nextOf(all, me, where.page); if (!e) return out(`Nobody is ready.${intake.length ? ` ${n(intake.length, "patient is", "patients are")} with the technician.` : ""}`, [], [here && NOT_HERE], { to: ["Open Today", "/worklist"] });
      return out(`The next patient ${waitsFirst(e) ? "is marked urgent and " : ""}${e.intake_done_at ? `has been ready for ${span(mins(e.intake_done_at))}` : `is still with the technician, here for ${span(mins(e.created_at))}`}.`, [visit(e, text(e), clock(e.created_at))],
        [!mine(e) && "This is another doctor’s patient.", ready.length > 1 && `${n(ready.filter((x) => x !== e).length, "more is", "more are")} ready.`], { go: `/visit?id=${e.encounter_id}`, by: mine(e) });
    }
    const { my } = split(ready), techs = intake.filter(mine).length, longest = Math.max(0, ...ready.filter(mine).map((e) => mins(e.intake_done_at)));
    return out(`${my ? `${n(my, "patient is", "patients are")} ready for you${my > 1 ? `, the longest for ${span(longest)}` : `, for ${span(longest)}`}` : "Nobody is ready for you"}.${techs ? ` ${n(techs, "is", "are")} still with the technician.` : ""}`, [...list.filter(mine), ...intake.filter(mine), ...list.filter((e) => !mine(e)), ...intake.filter((e) => !mine(e))].map((e) => visit(e, text(e), clock(e.created_at))), [theirs(rows.length - my - techs), here && NOT_HERE], { to: ["Open Today", "/worklist"] });
  }
  if (kind === "dilated") {
    const { all, here } = await encounters(), rows = own(all.filter((e) => open(e) && e.dilation_time).sort((a, b) => String(a.dilation_time).localeCompare(String(b.dilation_time)))), { my, others } = split(rows);
    return out(`${my ? `${n(my, "patient of yours has", "patients of yours have")} had the dilating drops, the first ${span(mins(rows[0].dilation_time))} ago` : "None of your patients here has had the dilating drops"}.`, rows.map((e) => visit(e, `drops ${span(mins(e.dilation_time))} ago · ${e.intake_done_at ? "ready" : "with the technician"} · ${why(e)}`, clock(e.dilation_time))),
      [theirs(others), "Counted: visits of today, not signed, with a time for the drops.", here && (here.dilation_time && open(here) ? `The patient on the screen had them ${span(mins(here.dilation_time))} ago and is not counted.` : NOT_HERE)], { to: ["Open Today", "/worklist"] });
  }
  if (kind === "today" || kind === "seen") {
    if (kind === "seen") {
      const day = ask.day === "yesterday" ? daysOf("yesterday", today)[0] : null, all: any[] = await get(day ? `/encounters?day=${day}` : "/encounters"), rows = own(all.filter(signed)), { my, others } = split(rows);
      return out(`${my ? `You have signed ${n(my, "visit")}` : "You have signed no visit"} of ${day ? `yesterday, ${longDay(day)}` : "today"}.`, rows.map((e) => visit(e, e.chief_complaint || "no reason given", clock(e.created_at))), [theirs(others), all.some((e) => open(e) && mine(e)) && `${n(all.filter((e) => open(e) && mine(e)).length, "visit of yours is", "visits of yours are")} not signed.`]);
    }
    const [{ all, here }, booked] = await Promise.all([encounters(), get("/appointments")]), rows = all.filter(open), coming = (booked as any[]).filter((a) => a.status === "scheduled"), my = rows.filter(mine), soon = coming.filter(mine), ready = my.filter((e) => e.intake_done_at).length, late = soon.filter((a) => new Date(a.starts_at).getTime() < now).length;
    const parts = [ready && `${ready} ready`, my.length - ready && `${my.length - ready} with the technician`, soon.length && `${soon.length} not here yet`].filter(Boolean).join(", "), done = all.filter((e) => signed(e) && mine(e)).length;
    return out(`${my.length + soon.length ? `${n(my.length + soon.length, "patient")} left for you today: ${parts}` : "No patient left for you today"}. ${done} signed.`, [...own(rows).map((e) => visit(e, `${e.intake_done_at ? "ready" : "with the technician"} · ${why(e)}`, clock(e.created_at))),
      ...own(coming).map((a): Row => ({ key: a.appointment_id, when: clock(a.starts_at), name: NAME(a), text: `not here yet · ${a.reason || "no reason given"}`, tag: whose(a), href: `/patient?id=${a.patient_id}` }))],
      [theirs(rows.length + coming.length - my.length - soon.length), late > 0 && `${n(late, "booking is", "bookings are")} past the time and not checked in.`, here && NOT_HERE], { to: ["Open Today", "/worklist"] });
  }
  if (kind === "urgent") {
    const [{ all, here }, rung] = await Promise.all([encounters(), where.demo ? [] : get("/calls?brief=true")]), rows = all.filter((e) => open(e) && e.urgent?.reasons.length), first = rows.filter((e) => waitsFirst(e)), noted = rows.filter((e) => !waitsFirst(e)), calls = (rung as any[]).filter((c) => c.first), worry = all.filter((e) => open(e) && !e.urgent?.reasons.length && e.worry?.length);
    return out(`${first.length ? `${n(first.length, "patient is", "patients are")} marked urgent` : "Nobody here is marked urgent"}.${calls.length ? ` ${n(calls.length, "phone call is", "phone calls are")} marked urgent, too.` : ""}`, [...own(first), ...own(noted)].map((e) => visit(e, `${why(e)}${e.urgent.noted_by ? ` · noted by ${e.urgent.noted_by}` : ""}`, clock(e.created_at))).concat(calls.map(callRow)).concat(own(worry).map((e) => visit(e, why(e), clock(e.created_at)))),
      [split(first).others > 0 && `${n(split(first).others, "of them is", "of them are")} of other doctors.`, noted.length > 0 && `${n(noted.length, "more was", "more were")} urgent and a doctor has noted it.`, worry.length > 0 && `${n(worry.length, "more came", "more came")} with words that stand in colour on Today.`, here && (waitsFirst(here) ? "The patient on the screen is marked urgent, too, and is not counted." : NOT_HERE), where.demo && "The demo has no phone calls."], { to: ["Open Today", "/worklist"] });
  }
  if (kind === "calls") {
    if (where.demo) return out("The demo has no patients’ phone calls.");
    const rows: any[] = await get("/calls?brief=true"), waits = rows.filter((c) => c.state !== "told"), told = rows.length - waits.length, fresh = waits.filter((c) => ymd(new Date(c.taken_at)) === today).length, others = waits.filter((c) => !c.mine).length;
    return out(`${waits.length ? `${n(waits.length, "call waits", "calls wait")} for a doctor, ${fresh === waits.length ? (fresh === 1 ? "from today" : "all from today") : `${fresh || "none"} of them from today`}` : "No call waits for a doctor"}.`, rows.map(callRow), [others > 0 && `${n(others, "is", "are")} of other doctors’ patients.`, told > 0 && `${n(told, "more is", "more are")} answered, and the patient has not been told yet.`, "Calls that are answered and done are not on this list."], { to: ["Open Tasks", "/tasks"] });
  }
  if (kind === "unsigned") {
    const [earlier, { all, here }] = await Promise.all([get("/encounters/unsigned") as Promise<any[]>, encounters()]), old = earlier.filter((e) => e.encounter_id !== where.here), gone = old.filter((e) => e.physician_gone), begun = all.filter((e) => open(e) && mine(e) && e.note_started), left = old.length - gone.length;
    const row = (e: any): Row => ({ ...visit(e, `${e.note_started ? "note not signed" : "no note yet"} · ${e.chief_complaint || "no reason given"}`, e.date_of_service === today || begun.includes(e) ? "today" : dateWords(e.date_of_service)), tag: e.physician_gone ? `${e.physician_gone} can no longer sign` : undefined });
    return out(left + begun.length ? `Not signed: ${[left && `${n(left, "visit")} of earlier days`, begun.length && `${n(begun.length, "visit")} of today with a note begun`].filter(Boolean).join(", ")}.` : "No visit of yours waits for a signature.", [...old.filter((e) => !e.physician_gone), ...begun, ...gone].map(row),
      [gone.length > 0 && `${n(gone.length, "more is", "more are")} of a physician who can no longer sign: you can only cancel ${gone.length === 1 ? "it" : "them"}.`, "Visits of today without a note are not counted.", here && open(here) && "Neither is the visit on the screen."], { to: ["Open Today", "/worklist"] });
  }
  if (kind === "unread") {
    const rows: any[] = await get("/imaging/unread"), groups = new Map<string, any[]>(); for (const s of rows) { const k = s.signed_visit && !s.read_outdated_at ? s.encounter_id : s.study_id; groups.set(k, [...(groups.get(k) ?? []), s]); }
    const people = new Set(rows.map((s) => s.patient_id)).size, KIND: Record<string, string> = { fundus_photo: "fundus photo", oct_macula: "OCT macula", oct_nerve: "OCT nerve", visual_field: "visual field", outside_report: "outside report" };
    return out(rows.length ? `${n(rows.length, "scan or report", "scans or reports")} of ${n(people, "patient")} ${rows.length === 1 ? "is" : "are"} not read.` : "Every scan and report outside an open visit is read.", [...groups].map(([k, g]): Row => ({ key: k, name: NAME(g[0]), when: dateWords(g[0].signed_visit ?? ymd(new Date(g[0].created_at))), text: g.map((s) => `${KIND[s.kind] ?? s.kind} ${s.eye === "unknown" ? "eye unknown" : s.eye}${s.read_outdated_at ? " (images changed after the read)" : ""}`).join(", "), urgent: g.some((s) => s.urgent), href: g[0].signed_visit && !g[0].read_outdated_at ? `/imaging?visit=${k}` : `/imaging?id=${k}` })),
      ["Scans of a visit that is still open are read there and are not counted.", where.demo && "The demo has no scans."], { to: ["Open Tasks", "/tasks"] });
  }
  if (kind === "overdue") {
    const rows: any[] = await get("/tasks/overlooked"), backs = rows.filter((t) => t.kind === "recall").length, orders = rows.length - backs, people = byPatient(rows);
    return out(rows.length ? `Overdue for ${n(people.length, "patient")}: ${[orders && n(orders, "order, referral or prescription", "orders, referrals or prescriptions"), backs && `${n(backs, "return visit")} not booked`].filter(Boolean).join(", ")}.` : "No order, referral, prescription or return visit is overdue.", people.map((g): Row => ({ key: g[0].patient_id, name: NAME(g[0]), when: dateWords(g.map((t) => String(t.due_on ?? ymd(new Date(t.created_at)))).sort()[0]), text: g.map((t) => `${t.title}${t.eye && t.eye !== "NA" ? ` ${t.eye}` : ""}`).join(" · "), urgent: g.some((t) => t.urgent), href: `/patient?id=${g[0].patient_id}` })),
      [rows.length > 0 && "The day shown is the day it was wanted, or the day it was ordered."], { to: ["Open Tasks", "/tasks"] });
  }
  if (kind === "tasks") {
    const rows: any[] = await get("/tasks"), urgent = rows.filter((t) => t.urgent).length;
    return out(rows.length ? `${n(rows.length, "task is", "tasks are")} open for you${urgent ? `, ${urgent} urgent` : ""}.` : "No task is open for you.", rows.map((t): Row => ({ key: t.task_id, name: NAME(t), text: t.title, when: dateWords(t.due_on ?? ymd(new Date(t.created_at))), urgent: t.urgent, href: `/patient?id=${t.patient_id}` })), ["Scans to read, calls and overdue orders are lists of their own."], { to: ["Open Tasks", "/tasks"] });
  }
  if (kind === "injections" || kind === "returns") {
    // a return visit that is not booked, and a booking that is over without an outcome. An injection: the visit it comes from gave one, or its words name one.
    const [due, over] = await Promise.all([get("/recalls?status=due"), get("/appointments?unresolved=true")]) as [any[], any[]], shot = (r: any) => kind === "returns" || !!r.injected || namesShot(r.reason), what = kind === "returns" ? "return visit" : "return visit after an injection", whats = kind === "returns" ? "return visits" : "return visits after an injection";
    const missed = (r: any) => ["no-show", "cancelled", "left"].includes(r.last_status), all = due.filter(shot), late = all.filter((r) => r.due_on < today || missed(r)), later = all.length - late.length, silent = over.filter((a) => a.status === "scheduled" && shot(a)), LAST: Record<string, string> = { "no-show": "did not come", cancelled: "cancelled", left: "left before being seen" };
    return out(late.length || silent.length ? `${[late.length && `${n(late.length, what, whats)} ${late.length === 1 ? "is" : "are"} missed or past due and not booked`, silent.length && `${n(silent.length, "booking", "bookings")}${kind === "returns" ? "" : " for an injection"} ${silent.length === 1 ? "is" : "are"} over and nobody checked in`].filter(Boolean).join("; ")}.` : `No ${what} is missed or past due without a booking.`,
      [...late.map((r): Row => ({ key: r.recall_id, name: NAME(r), when: `due ${dateWords(r.due_on)}`, text: [r.reason || "follow-up", missed(r) && `${LAST[r.last_status]} ${dateWords(ymd(new Date(r.last_starts_at)))}`, r.other_starts_at && `has a booking on ${dateWords(ymd(new Date(r.other_starts_at)))} for ${r.other_reason || "something else"}`].filter(Boolean).join(" · "), href: `/patient?id=${r.patient_id}` })),
        ...silent.map((a): Row => ({ key: a.appointment_id, name: NAME(a), when: dateWords(ymd(new Date(a.starts_at))), text: `${a.reason || "no reason given"} · booked, not checked in`, tag: whose(a), href: `/patient?id=${a.patient_id}` }))],
      [later > 0 && `${n(later, "more is", "more are")} due later and not booked yet.`, kind === "injections" && "Counted: the visit that ordered the return gave an injection into the eye, or its words name one. All doctors of the clinic."], { to: ["Open Tasks", "/tasks"] });
  }
  if (kind === "missed") {
    const rows: any[] = await get("/appointments"), not = own(rows.filter((a) => a.status === "no-show")), off = own(rows.filter((a) => a.status === "cancelled")), late = own(rows.filter((a) => a.status === "scheduled" && new Date(a.starts_at).getTime() < now)), row = (text: string) => (a: any): Row => ({ key: a.appointment_id, when: clock(a.starts_at), name: NAME(a), text: `${text} · ${a.reason || "no reason given"}`, tag: whose(a), href: `/patient?id=${a.patient_id}` });
    return out(`Today: ${not.length} did not come, ${off.length} cancelled, ${late.length} past the time and not checked in.`, [...not.map(row("did not come")), ...off.map(row("cancelled")), ...late.map(row("not checked in yet"))], ["“Did not come” is what the front desk has marked. All doctors of the clinic."], { to: ["Open the schedule", "/schedule"] });
  }
  if (kind === "free") {
    const h: Hours = { ...(await get("/clinic/hours")), now: `${today}T${new Date(now).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}` }, asked = ask.day ? daysOf(ask.day, today) : [], of = async (day: string) => { const rows = await get(`/appointments?day=${day}`); return places(h, day, me).filter((t) => !taken(h, rows, t, me).length); };
    if (ask.day && !asked.length) return out(`“${ask.day}” is no day of the calendar.`);
    const rows: Row[] = [], notes: string[] = [], times = (l: string[]) => l.map((t) => clock(t)).join(", "), put = (day: string, l: string[]) => rows.push({ key: day, when: longDay(day), text: `${n(l.length, "free time")}: ${times(l)}`, href: "/schedule" });
    const lists = await Promise.all(asked.map((d) => (closedDay(h, d, me) ? [] : of(d))));
    asked.forEach((d, i) => { if (lists[i].length) put(d, lists[i]); else if (asked.length < 3 || d >= today) notes.push(`${longDay(d)}: ${notFilled(h, d, me) || (d === today ? "nothing free any more." : "nothing free.")}`); });
    if (!rows.length) { let d = asked[0] ?? plusDays(today, -1); for (let k = 0, seen = 0; k < 120 && seen < 15 && !rows.length; k++) { d = plusDays(d, 1); if (asked.includes(d) || notFilled(h, d, me)) continue; seen++; const l = await of(d); if (l.length) put(d, l); } }
    const first = rows[0], got = first && `${first.when} at ${/: ([^,]+)/.exec(first.text)![1]}`;
    return out(!first ? "No free time was found with you: 15 working days were looked at." : ask.day && !notes.length ? `Yes, with you: ${rows.map((r) => `${r.when}, ${r.text.split(":")[0]}`).join("; ")}.` : ask.day && !rows.some((r) => asked.includes(r.key)) ? `Nothing free with you ${asked.length > 2 ? ask.day : `on ${asked.map(longDay).join(" or ")}`}. The next one after that is ${got}.` : ask.day ? `With you: ${rows.map((r) => `${r.when}, ${r.text.split(":")[0]}`).join("; ")}.` : `Your next free time is ${got}.`,
      rows, [...(asked.length > 2 ? notes.filter((x) => !/nothing free\.|closed on|outside Monday/.test(x)) : notes), `A visit takes ${visitMinutes(h, me)} minutes${h.hours ? "" : "; no opening hours are entered yet, so Monday to Friday, 9 to 5 is assumed"}.`], { to: ["Open the schedule", "/schedule"] });
  }
  // another day, or the first or last patient of one
  const asked = daysOf(ask.day ?? "today", today); if (!asked.length) return out(`“${ask.day}” is no day of the calendar.`);
  const lists: any[][] = await Promise.all(asked.map((d) => get(d === today ? "/appointments" : `/appointments?day=${d}`))), there = lists.map((l) => l.filter((a) => !GONE.includes(a.status))), my = there.map((l) => l.filter(mine)), STATE = (a: any) => (["signed", "billed"].includes(a.visit_status) ? "signed" : a.status === "checked-in" ? "here" : "");
  const row = (d: string) => (a: any): Row => ({ key: a.appointment_id, when: asked.length > 1 ? `${longDay(d)}, ${clock(a.starts_at)}` : clock(a.starts_at), name: NAME(a), text: [STATE(a), a.reason || "no reason given"].filter(Boolean).join(" · "), tag: whose(a), href: a.encounter_id && a.status === "checked-in" ? `/visit?id=${a.encounter_id}` : `/patient?id=${a.patient_id}` });
  const others = there.flat().length - my.flat().length, off = lists.flat().filter((a) => mine(a) && a.status === "cancelled").length, notes = [theirs(others), off > 0 && `${n(off, "booking was", "bookings were")} cancelled.`];
  if (ask.edge) {
    const i = asked.findIndex((_, k) => my[k].length), a = i >= 0 ? my[i].at(ask.edge === "last" ? -1 : 0) : null, day = asked[Math.max(0, i)];
    return a ? out(`Your ${ask.edge} booking ${day === today ? "today" : `on ${longDay(day)}`} is at ${clock(a.starts_at)}${STATE(a) ? ` (${STATE(a) === "here" ? "already here" : "already signed"})` : ""}.`, [row(day)(a)], [asked.length === 2 && i === 0 && `${longDay(asked[1])}: ${my[1].length ? `at ${clock(my[1].at(ask.edge === "last" ? -1 : 0).starts_at)}` : "nobody is booked with you"}.`, day === today && "Patients who came without a booking are not in this."], { to: ["Open the schedule", "/schedule"] })
      : out(`Nobody is booked with you ${day === today ? "today" : `on ${asked.map(longDay).join(" or ")}`}.`, [], [...notes, asked[0] === today && "Patients who came without a booking are not in this."], { to: ["Open the schedule", "/schedule"] });
  }
  const say1 = (d: string, l: any[]) => `${longDay(d)}: ${l.length ? `${n(l.length, "patient")}, ${clock(l[0].starts_at)}${l.length > 1 ? ` to ${clock(l.at(-1).starts_at)}` : ""}` : "nobody booked with you"}`;
  return out(asked.length < 3 ? `${asked.map((d, i) => say1(d, my[i])).join(". ")}.` : `${n(my.flat().length, "patient")} booked with you ${ask.day}.`, asked.flatMap((d, i) => [...my[i].map(row(d)), ...there[i].filter((a) => !mine(a)).map(row(d))]), [...(asked.length < 3 ? [] : asked.map((d, i) => my[i].length > 0 && `${say1(d, my[i])}.`)), ...notes], { to: ["Open the schedule", "/schedule"] });

  function callRow(c: any): Row {
    return { key: c.call_id, when: ymd(new Date(c.taken_at)) === today ? clock(c.taken_at) : dateWords(ymd(new Date(c.taken_at))), name: NAME(c), text: `“${c.said}”`, tag: [!c.mine && c.whose, c.state === "callback" && `${c.doctor} will call`, c.state === "told" && "answered, not told yet"].filter(Boolean).join(" · ") || undefined, urgent: c.first, href: "/tasks" };
  }
}

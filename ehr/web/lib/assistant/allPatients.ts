// "Which of my glaucoma patients are above their target?", "Who got Eylea this month?": a question about ALL patients, turned into the closed set of things that the server can count
// (backend/app/ask_all.py). Pure, words only. A question is a subject ("which patients", "who", "my diabetics") and one or more conditions behind it, and EVERY word must belong to a form
// below: "who is not on latanoprost" or "who had a high pressure" is no such question, and clinic.ts says so instead of answering something else.
import { PARTS } from "../speech/names.ts";

/** What must hold for a patient to be in the answer: the parameters of GET /ask-all. */
export type AllAsk = { problem?: string; drug?: string; allergy?: string; target?: true; above?: number; given?: string; of?: string; seen?: true; untested?: string; away?: true; unbooked?: true; referrals?: true; planned?: string; when?: string; count?: true };

const NUM: Record<string, number> = { a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, eighteen: 18 };
const K = `(?:${Object.keys(NUM).join("|")}|[1-9]\\d?)`, UNIT = "(?:day|week|month|year)";
// a stretch of time something happened in, and a stretch it did not happen in ("last year" alone is the calendar's, and is no stretch up to today)
const WHEN = `(?:today|yesterday|(?:this|last) (?:week|month|year)|(?:(?:in|over|during|within|for) )?(?:the )?(?:last|past) (?:${K} )?${UNIT}s?)`;
const SINCE = `(?:this (?:year|month)|(?:(?:in|for|within|over|during) )?(?:(?:over|more than|at least|about) )?(?:(?:the )?(?:last|past) )?${K} ${UNIT}s?|(?:in|for|within|over|during) (?:the )?(?:last|past) ${UNIT})`;
function when(s: string): string {
  if (/^(?:today|yesterday|(?:this|last) (?:week|month|year))$/.test(s)) return s;
  const m = new RegExp(`(?:\\b(${K}) )?(${UNIT})s?$`).exec(s)!, k = m[1] ? (NUM[m[1]] ?? Number(m[1])) : 1;
  return `${k} ${m[2]}${k === 1 ? "" : "s"}`;
}

// words for a disease: [key, how it stands in front of "patients" or behind "with"]
const MACULAR = "(?:amd|armd|macular degeneration|age related macular degeneration)";
const PROBLEMS: [string, string][] = [["suspect", "glaucoma suspects?"], ["glaucoma", "glaucoma"], ["retinopathy", "diabetic retinopathy"], ["edema", "(?:diabetic macular edema|dme)"], ["diabetes", "(?:diabetes|diabetic)"], ["hypertension", "(?:ocular hypertension|oht)"],
  ["responder", "steroid (?:responders?|response)"], ["wet amd", `(?:(?:wet|neovascular|exudative) ${MACULAR})`], ["dry amd", `(?:(?:dry|non ?exudative) ${MACULAR})`], ["amd", MACULAR], ["occlusion", "(?:(?:retinal )?vein occlusions?|rvo)"], ["cataract", "cataracts?"], ["dry eye", "dry eyes?"],
  ["uveitis", "uveitis"], ["membrane", "(?:epiretinal membranes?|erm|macular puckers?)"], ["keratoconus", "keratoconus"]];
const PERSONS: [string, string][] = [["diabetes", "diabetics"], ["suspect", "glaucoma suspects"], ["responder", "steroid responders"], ["hypertension", "ocular hypertensives"]];
const DISEASE = `(?:${PROBLEMS.map((p) => p[1]).join("|")})`, PERSON = `(?:${PERSONS.map((p) => p[1]).join("|")})`;
const whole = (list: [string, string][], s: string) => list.find(([, form]) => new RegExp(`^${form}$`).test(s))?.[0];

// a treatment: [key, one or several of it]
const DONE: [string, string][] = [["cataract", "cataract (?:surger(?:y|ies)|operations?|extractions?)"], ["slt", "(?:slts?|laser trabeculoplast(?:y|ies))"], ["yag", "(?:yags?(?: (?:capsulotom(?:y|ies)|lasers?))?|capsulotom(?:y|ies))"], ["prp", "(?:prps?|panretinal (?:lasers?|photocoagulations?))"],
  ["lpi", "(?:lpis?|(?:laser )?iridotom(?:y|ies))"], ["injection", "(?:(?:intravitreal |eye )?injections?|shots?)"], ["laser", "lasers?(?: treatments?| procedures?)?"], ["surgery", "(?:eye )?(?:surger(?:y|ies)|operations?)"]];
const THING = `(?:${DONE.map((p) => p[1]).join("|")})`, SHOTS = "(?:eylea(?: hd)?|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab|beovu|brolucizumab|syfovre|pegcetacoplan|izervay|triamcinolone|triesence|kenalog|ozurdex|iluvien|yutiq)";
const GIVEN = `(?:(?:an? |their |the )?(?:${THING}|${SHOTS}(?: (?:injections?|shots?|implants?))?))`, PLAN = `(?:an? |their |the )?(?:${DONE.filter(([k]) => k !== "injection").map((p) => p[1]).join("|")})`;
function given(s: string): AllAsk { const t = s.replace(/^(?:an?|their|the) /, ""), drug = new RegExp(`^${SHOTS}`).exec(t)?.[0]; return drug ? { given: "injection", of: drug } : { given: whole(DONE, t)! }; }

const TESTS: [string, string][] = [["dilated", "(?:(?:been )?dilated|(?:(?:had|with) )?(?:an? |any |the )?(?:dilated (?:eye |fundus |retina(?:l)? )?exams?|dilation|dilating drops))"], ["oct", "(?:had )?(?:an? |any |their )?octs?(?: scans?)?"], ["field", "(?:had )?(?:an? |any |their )?(?:visual )?fields?(?: tests?)?"],
  ["photo", "(?:had )?(?:an? |any |their )?(?:fundus|retina(?:l)?) (?:photos?|pictures?)"], ["retina", "(?:had )?(?:an? |any |their )?(?:(?:fundus|retina(?:l)?) exams?|exams? of the retina|retinas? (?:examined|checked|looked at))"]];
const TEST = `(?:${TESTS.map((p) => p[1]).join("|")})`;

// names of drugs: every word is one of a drug we know. A few kinds, too, that the server can look for.
const SORT = "(?:steroids?|steroid|prostaglandins?|beta blockers?|sulfa)", BASE = "(?: (?:maleate|tartrate|tromethamine|hydrochloride|hcl|sodium|sulfate|acetate|ophthalmic|hd|pf|xe))?", ALLERGEN = "(?:latex|sulfa|sulfa drugs|sulfonamides?|penicillins?|cephalosporins?|nsaids?|iodine|betadine|adhesives?|tape|shellfish|eggs?)";
const NAME = "[a-z][a-z0-9]{2,}(?: [a-z][a-z0-9]+)?", ONE_WORD = "[a-z][a-z0-9]{2,}";      // "Plaquenil have": the second word is no part of the name
// two names are two drugs ("timolol latanoprost"), unless one bottle holds both
const BOTH = /^(?:pred forte|dorzolamide timolol|brimonidine timolol|brinzolamide brimonidine|(?:netarsudil latanoprost|latanoprost netarsudil)|tobramycin dexamethasone|loteprednol tobramycin|neomycin polymyxin)$/;
const isDrug = (s: string) => { const name = s.replace(new RegExp(`${BASE}$`), ""); return new RegExp(`^${SORT}$`).test(s) || (s.length > 3 && (BOTH.test(name) || (!name.includes(" ") && PARTS.has(name))) && !/^(?:egg|soy|bee)/.test(s)); };

type Made = AllAsk | null;
/** "Whose last pressure was over 25 last month?" may mean two things: no answer. */
const lastThen = (m: string[]) => /\b(?:last|latest|current) (?:pressures?|iops?) /.test(m[0]) && (!!m[3] || /\b(?:had|was|were)\b/.test(m[0]));
const NOW = "(?:(?:is|are|has|have|still|currently|now|already) )*", HAD = "(?:(?:has|have|had|been|was|were|got) )*", VISIT = "(?:appointments?|visits?|bookings?|return visits?|follow ups?|returns?)", GOAL = "(?:(?:the|their|his|her|its) )?(?:own )?(?:target|goal)(?: (?:pressures?|iops?))?s?";
const PRESSURE = "(?:(?:an? |the |their )?(?:last |latest |current |eye )?(?:pressures?|iops?) )", OVER = "(?:above|over|higher than|greater than|more than|exceeding|beyond)", NO_VISIT = `(?:no|not any|not an?|not have an?|not have any|not got an?|not got any|without an?|without any|without) (?:(?:future|next|return|new|upcoming|follow up|further) )*${VISIT}(?: (?:booked|scheduled|ahead|coming up|yet))*`;
const FORMS: [string, (m: string[]) => Made][] = [
  // the last signed pressure
  [`${NOW}(?:with )?${PRESSURE}?(?:is |are |that is )?(?:still )?(?:${OVER}|not at) ${GOAL}(?: right now| now| on file)?`, () => ({ target: true })],
  [`(${HAD})(?:with )?${PRESSURE}(?:is |are |was |were |of |that (?:is|are) )?${OVER} (\\d\\d)(?: mmhg)?(?: (${WHEN}))?`, (m) => (lastThen(m) ? null : { above: Number(m[2]), ...(m[3] ? { when: when(m[3]) } : /\b(?:had|was|were)\b/.test(m[1]) && { when: "1 year" }) })],
  [`(${HAD})(?:with )?${PRESSURE}(?:is |are |was |were |of )?(\\d\\d)(?: mmhg)? (?:or|and) (?:above|higher|more|over)(?: (${WHEN}))?`, (m) => (lastThen(m) ? null : { above: Number(m[2]) - 1, ...(m[3] ? { when: when(m[3]) } : /\b(?:had|was|were)\b/.test(m[1]) && { when: "1 year" }) })],
  // the lists
  [`${NOW}(?:an? )?allerg(?:ic|y) to (${NAME}|${ALLERGEN})`, (m) => allergy(m[1])], [`${NOW}(?:with )?(?:an? |the )?(${NAME}|${ALLERGEN}) allerg(?:y|ies)`, (m) => allergy(m[1])],
  [`${NOW}(?:on|taking|using|take|takes|use|uses) (${NAME})( (?:eye )?(?:drops?|tablets?|pills?))?(?: now| currently| right now| at the moment)?`, (m) => (isDrug(m[1]) && !(m[2] && /^(?:steroid|beta|sulfa)/.test(m[1])) ? { drug: m[1] } : null)],
  [`${NOW}(?:with )?(${NAME}) on (?:the|their) (?:medication |medicine |med |drug )?lists?`, (m) => (isDrug(m[1]) ? { drug: m[1] } : null)],
  [`${NOW}(?:with |my )?(?:an? )?(${DISEASE}|${PERSON})(?: patients?)?`, (m) => ({ problem: whole(PROBLEMS, m[1]) ?? whole(PERSONS, m[1]) })],
  // what was done
  // "has surgery this week" is still to come: only what surely lies behind
  [`(?:has |have )?(?:had|got|gotten|received|been given|(?:was|were) given) (${GIVEN})(?: (${WHEN}))?`, (m) => ({ ...given(m[1]), ...(m[2] && { when: when(m[2]) }) })],
  [`(?:did i |have i |i have |i )(?:give|given|gave|do|did|done) (${GIVEN})(?: (?:to|on|for))?(?: (${WHEN}))?`, (m) => ({ ...given(m[1]), ...(m[2] && { when: when(m[2]) }) })],
  [`(?:did i |have i |i have |i )(inject|injected|laser|lasered|operate on|operated on|operate|operated)(?: (${WHEN}))?`, (m) => ({ given: m[1].startsWith("inj") ? "injection" : m[1].startsWith("las") ? "laser" : "surgery", ...(m[2] && { when: when(m[2]) }) })],
  [`(?:did i |have i |i have |i )(?:see|seen|saw|examine|examined) (${WHEN})`, (m) => ({ seen: true, when: when(m[1]) })],
  // "is here today", "has a visit this week": not over yet
  [`(?:(?:(?:has|have) )?(?:had a visit|been (?:seen|here|in)|come in)|(?:was|were) (?:seen|here|in)|came(?: in)?|seen)(?: here)? (${WHEN})`, (m) => ({ seen: true, when: when(m[1]) })],
  // what is not there
  [`(?:do |does |is |are |has |have |with )*${NO_VISIT}`, () => ({ unbooked: true })], ["(?:is |are |has |have )*not (?:been )?(?:booked|scheduled)(?: (?:again|back|yet|for anything))*", () => ({ unbooked: true })], ["(?:is |are |has |have |with )*nothing (?:booked|scheduled|ahead)", () => ({ unbooked: true })],
  // "who have I not seen": a colleague may have
  [`(?:has |have |is |are |was |were |did )*not (?:been )?(?:back|seen|here|come|come back|come in|returned|visited|had a visit|been back|been here|been in|been seen)(?: (?:here|in the clinic|to the clinic))? (${SINCE})`, (m) => ({ away: true, when: when(m[1]) })],
  [`(?:has |have |had |with )*(?:no|not any|without an?|without any) visits?(?: here)? (?!this )(${SINCE})`, (m) => ({ away: true, when: when(m[1]) })],
  [`(?:is |are |was |were )*last (?:seen|here)(?: here)? (?:over|more than) (${K} ${UNIT}s?) ago`, (m) => ({ away: true, when: when(m[1]) })],
  ["(?:has |have )?stopped coming(?: back| in| here)?", () => ({ away: true, unbooked: true })],
  [`(?:has |have |had |is |are |was |were |did |do )*(?:not (?:yet )?|never |no |without |with no |missing )(?:have |get |had )?(${TEST})(?: (?:on file|here|stored|recorded|done|taken|ever))*(?: (${SINCE}))?`, (m) => { const untested = whole(TESTS, m[1]); return m[2] ? { untested, when: when(m[2]) } : untested === "dilated" && !/\bnever\b/.test(m[0]) ? null : { untested }; }],      // "who is not dilated?" is asked about today
  // what is open
  ["(?:(?:is |are |still )*waiting (?:for|on) (?:an? )?|(?:has |have |with )*no |without (?:an? |any )?)(?:referral )?reports?(?: back| yet)*(?: (?:from|on|for) (?:an? |the |their )?referrals?)?", () => ({ referrals: true })], ["(?:has |have |with )*(?:an? )?open referrals?", () => ({ referrals: true })],
  [`(?:is |are |still )*(?:needs?|waiting (?:for|on)|to have|has an order for|have an order for|with an order for) (${PLAN})`, (m) => ({ planned: whole(DONE, m[1].replace(/^(?:an?|their|the) /, "")) })],
];
const FORM = FORMS.flatMap(([form, make]) => [form, ...(form.includes(NAME) ? [form.replace(NAME, ONE_WORD)] : [])].map((f): [RegExp, (m: string[]) => Made] => [new RegExp(`^${f}(?= |$)`), make]));
const allergy = (s: string): Made => (isDrug(s) || new RegExp(`^${ALLERGEN}$`).test(s) ? { allergy: s } : null);

const MY = "(?:(?:my|our|the|other) )*", TAIL = "(?: (?:do i have|are there|have i got|do we have))?";
const SUBJECTS = [
  new RegExp(`^(?:(?:are there|is there|do i have|do we have|have i got) )?(?:(?:how many|which|what|any|all|every|everybody|list|find|count|name)(?: all)?(?: of)? )?${MY}(?:(${DISEASE}) )?(?:patients|people|(${PERSON}))(?: of mine| in the clinic| here)?${TAIL}(?= |$)`),
  new RegExp(`^(?:which|what|any|every|is there an?|is there any) (?:(${DISEASE}) )?patient(?= )()`), /^(?:who(?: all| else)?|(?:is |has |does )?any(?:body|one)(?: else)?|(?:(?:list|find|pull|pull up|count|name|get) )?every(?:body|one)|whose(?= (?:last |eye )?(?:pressures?|iops?) ))(?= )()()/,
];
// "Eylea patients of the last 3 months", "my Plaquenil patients"
const TAKERS = new RegExp(`^(?:(?:are there|do i have|do we have) )?(?:(?:how many|which|what|any|all|list|find|count)(?: all)?(?: of)? )?${MY}(${SHOTS}|${ONE_WORD}) (?:patients|people)${TAIL}(?: (?:of|from|in|over|during) ((?:the )?(?:last|past) (?:${K} )?${UNIT}s?|(?:this|last) (?:week|month|year)))?(?= |$)`);
const takers = (name: string, time?: string): Made => (new RegExp(`^${SHOTS}$`).test(name) ? { ...given(name), ...(time && { when: when(time) }) } : isDrug(name) && !time ? { drug: name } : null);
// whole questions that do not speak of patients. mine: in a visit "any referrals without a report?" is asked about the patient on the screen
const PLANS = DONE.filter(([k]) => k !== "injection").map((p) => p[1]).join("|"), UNDONE = "(?:not|never) (?:been )?(?:done|recorded|happened)(?: yet)?";
const ALSO: [RegExp, (m: string[]) => { ask: AllAsk; mine: boolean }][] = [
  [new RegExp(`^(?:which|what|any|all|how many|(?:do i have|are there)(?: any)?)(?: of)? ${MY}referrals (?:(?:that )?(?:have|has|are|is|with) )?(?:not (?:come back|back|answered)|never (?:came|come) back|did not come back|no report|without a report|waiting for (?:a |the )?report|still waiting)(?: back| yet)*$`), (m) => ({ ask: { referrals: true }, mine: /\b(?:my|our|do i)\b|^which referrals (?:have not come|never came|did not come) back$/.test(m[0]) })],
  [new RegExp(`^(?:which|what|any|all|how many) ${MY}(${PLANS}) (?:that )?(?:(?:i have|have i|i|were|are|did i) )?(?:ordered|order|planned|plan) (?:and |that |but )?(?:have |has |are |were |is )?${UNDONE}$`), (m) => ({ ask: { planned: whole(DONE, m[1]) }, mine: /\b(?:i|my|our)\b/.test(m[0]) })],
  [new RegExp(`^(?:which|what|any|all|how many) ${MY}(?:planned|ordered) (${PLANS}) (?:that )?(?:have |has |are |were |is )?${UNDONE}$`), (m) => ({ ask: { planned: whole(DONE, m[1]) }, mine: /\b(?:my|our|never)\b/.test(m[0]) })],
];
const SHORT = /^(?:today|yesterday|(?:this|last) (?:week|month))$/;      // one patient has no several injections in a month
// "How many ... did I ...": the treatments or visits are counted. Injections of a whole year, and what "we" did in one, may be those of the patient on the screen: `mine` = surely all patients.
const COUNTS: [RegExp, (m: string[]) => { ask: AllAsk; mine: boolean }][] = [
  [new RegExp(`^how many (${THING}|${SHOTS}(?: injections?| shots?)?) (did i (?:give|do|perform)|have i (?:given|done|performed)|i gave|i did)(?: (${WHEN}))?$`), (m) => ({ ask: { ...given(m[1]), count: true, ...(m[3] && { when: when(m[3]) }) }, mine: !!m[3] && (!/inj|shot/.test(m[1] + m[2]) && !new RegExp(SHOTS).test(m[1]) || SHORT.test(m[3])) })],
  [new RegExp(`^how many (${THING}|${SHOTS}(?: injections?| shots?)?)(?: (?:did we (?:do|give)|have we (?:done|given)|were (?:done|given)|do i have|have i had))?(?: (${WHEN}))$`), (m) => ({ ask: { ...given(m[1]), count: true, when: when(m[2]) }, mine: SHORT.test(m[2]) })],
  [new RegExp(`^how many (?:patients|people) (?:did i|have i|do i) (?:see|seen|sign|signed) (${WHEN})$`), (m) => ({ ask: { seen: true, count: true, when: when(m[1]) }, mine: true })],
  [new RegExp(`^how many (?:visits|patient visits) (?:did i|have i) (?:do|done|have|had|sign|signed) (${WHEN})$`), (m) => ({ ask: { seen: true, count: true, when: when(m[1]) }, mine: true })],
];

/** The words of a question (clinic.ts, flat). Null: no such question, or one this list cannot answer. alone: no patient's record is open. */
export function allAsk(words: string, alone = false): AllAsk | null {
  for (const [form, make] of COUNTS) { const m = form.exec(words); if (m) { const { ask, mine } = make(m); return mine || alone ? ask : null; } }
  for (const [form, make] of ALSO) { const m = form.exec(words); if (m) { const { ask, mine } = make(m); return mine || alone ? ask : null; } }
  const t = TAKERS.exec(words), of = t && takers(t[1], t[2]); if (of) { const got = rest(words.slice(t[0].length), of, 0); if (got && allowed(got, words)) return got; }
  for (const subject of SUBJECTS) {
    const m = subject.exec(words); if (!m) continue;
    const first: AllAsk = m[1] ? { problem: whole(PROBLEMS, m[1]) } : m[2] ? { problem: whole(PERSONS, m[2]) } : {}, got = rest(words.slice(m[0].length), first, 0); if (!got) continue;
    return allowed(got, words) ? got : null;
  }
  return null;
}
const TIMED = ["given", "seen", "above", "untested", "away"] as const;
const NOT_BOOKED = /\bnot (?:been |yet )*(?:booked|scheduled)\b/;      // "needs surgery and is not scheduled": the surgery, not a visit
const allowed = (a: AllAsk, words: string) => !(a.above! > 80) && !(a.planned && a.unbooked && NOT_BOOKED.test(words)) && Object.keys(a).length > 0 && TIMED.filter((k) => a[k]).length < 2 && !(a.when && !TIMED.some((k) => a[k]));
/** Condition after condition, until no word is left. The same thing asked twice ("on timolol and on Xalatan") is no question of ours. */
function rest(words: string, a: AllAsk, deep: number): AllAsk | null {
  const s = words.trim(); if (!s) return a; if (deep > 4) return null;
  const t = s.replace(/^(?:(?:and|but|who|that|which|whose|also|then) )+/, "");
  for (const [form, make] of FORM) {
    const m = form.exec(t), one = m && make(m); if (!one || Object.keys(one).some((k) => k in a)) continue;
    const got = rest(t.slice(m[0].length), { ...a, ...one }, deep + 1); if (got) return got;
  }
  return null;
}

// "Order an OCT of the nerve, both eyes": an instruction to the assistant. It is never carried out here. It becomes one plain sentence without "Chart", which the doctor
// puts into the dictated text or adds to the note with one press; from there the ordinary way of every dictated sentence begins (drug check, eye question, order, task, letter).
// Pure (e2e/assistant_unit.mjs). Whole known openings only: whatever is in doubt is no instruction, and its words stay where they are.
import { PARTS } from "../speech/names.ts";
import { bare, freely, hangs, questions, WAKE } from "./ask.ts";
import { OF_A_NOTE, aboutNext, goesOn, mixed, nextTime, nextTimeLast, opens, takenBack } from "./next.ts";
import { reminder } from "./remind.ts";
import { heard, holdsFinding, sentences } from "./press.ts";

/** `say`: the sentence for the note. `eye`: "ask" = an eye is needed and none was said. Whether the one that was said is the order's own is judged on the server (app/scribe.py `_order_eye`), like in every dictation. */
export type Doing = { say: string; eye: "said" | "ask" | "none"; /** a tablet has no eye */ drug?: true; /** kept on the patient for the next visit, in these words, and never added to the note */ next?: string };
export type Side = "OD" | "OS" | "OU";
export const EYES: Record<Side, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };

const PT = "(?:(?:the |this )?patient|pt|her|him|them)";
export const LEAD = /^(?:(?:please|also|and|then|now|so|ok|okay|yes|go ahead and|(?:can|could|would|will) you|(?:can|could) we|i (?:want|need) (?:you )?to|i(?:'|\u2019)?d like (?:you )?to|i would like (?:you )?to|we need to|let(?:'|\u2019)?s)\b[\s,]*)+/i;
const NUM = "(?:\\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|sixteen|eighteen)", UNIT = "(?:day|week|month|year)s?", TIME = `(?:in |for )?(?:about |around )?${NUM}(?:(?: to | or |\\s?-\\s?)${NUM})?[ -]${UNIT}|in (?:a couple(?: of)?|a few) ${UNIT}|tomorrow|next (?:week|month|year)`;
const TEST = "(?:octs?|octa|(?:humphrey |goldmann |automated )?visual fields?(?: tests?)?|hvfs?|fields?|(?:fundus |disc |color |colour |optic nerve |anterior segment |external )?photos?|photographs?|autofluorescence|faf|b[ -]?scans?|a[ -]?scans?|ultrasounds?|ubm|topograph(?:y|ies)|tomography|pentacam|pachymetr(?:y|ies)|gonioscopy|biometr(?:y|ies)|iol ?master|specular microscopy|endothelial cell count|icg|(?:fluorescein |indocyanine green )?angiogra(?:m|phy)s?|erg|schirmer(?:'s)?(?: tests?)?)";
const CARE = "(?:surger(?:y|ies)|operation|phaco|lasers?|slt|yag|lpi|prp|iridotomy|capsulotomy|trabeculoplasty|trabeculectomy|vitrectomy|blepharoplasty|injections?|cataract extraction)";
const BODY = "(?:mris?|mras?|ct|cta|cat scans?|x-?rays?|blood (?:work|tests?)|bloods?|labs?|lab work|esr|crp|cbc|a1c|hba1c|hemoglobin a1c|tsh|ace level|rpr|biopsy|cultures?|carotid (?:doppler|duplex|ultrasound)|echo(?:cardiogram)?|sleep study|refraction)";
const word = (w: string) => new RegExp(`\\b${w}\\b`, "i"), ANY = word(`(?:${TEST}|${CARE}|${BODY})`), EYED = word(`(?:${TEST}|${CARE})`), OLD = /\b(?:last|latest|previous|prior|old|older|earlier|recent|first|past)\b/i;
const NO_ORDER = /^order(?:s|ed|ing)?\s+(?:history|status|results?|reviewed|review|pending|placed|was|is|were|are|has|had|have|of|number|set|entry|list|in|to|from|by|for|on|that|this|it|them|something|anything)\b/i;
const STAFF = "(?:the )?(?:front desk|front office|reception(?:ist)?|staff|office|desk|technicians?|techs?|nurse|scheduler|billers?|assistant)";
const START = /^(?:give (?:(?:the |this )?patient|pt|her|him|them)|put (?:(?:the |this )?patient|pt|her|him|them) on|refill|renew|prescribe|start|restart|begin|continue|resume|stop|discontinue|hold|increase|decrease|reduce|taper|add|switch|change)\b(?! (?:of|in|to|date|time)\b)/i, TABLET = /\b(?:by mouth|orally|oral|po|tablets?|tabs?|pills?|capsules?|mg|milligrams?|diamox|acetazolamide|methazolamide|valacyclovir|valtrex|acyclovir|prednisone|doxycycline|azithromycin|areds|vitamins?)\b/i;
const DAY = new RegExp(`^(?:see|bring|have|get|book|schedule) ${PT}(?: come)?(?: back)?(?: in)?,? (?:on |next |this )?(?:mon|tues|wednes|thurs|fri|satur)day(?: (?:morning|afternoon))?$`, "i"), DILATE = new RegExp(`^dilate ${PT}(?: now| today| again)?$`, "i"), SET_UP = new RegExp(`^set ${PT} up (?:for|with) \\S`, "i");
const CONSULT = /^(?:get|order|obtain|request|arrange|schedule|book) (?:an? )?(?:[\w-]+ ){1,3}(?:consult(?:ation)?|evaluation|second opinion)(?: for \S.*)?$/i, WRITE_TO = /^write (?:back )?to (?=(?:(?:the|her|his|their) )?(?:dr\.? [\w-]+|pcp|gp|(?:[\w-]+ ){0,2}(?:doctor|physician|provider|optometrist|surgeon|specialist|\w+ologist))\b)/i;
// typed or asked by press only: in a dictation "timolol twice a day" is as often what the patient uses already
const DOSED = /^(?:[a-z][\w./%-]* ){1,4}(?:(?:once|twice|three times|four times|six times|\d times) (?:a|per) day|(?:once|twice) daily|daily|hourly|every (?:\w+ )?hours?|bid|tid|qid|qhs|at (?:bedtime|night)|nightly)(?:,? (?:in |to )?(?:the )?(?:right|left|both) eyes?)?(?: for (?:\w+ ){1,2}(?:days?|weeks?|months?))?(?:,? (?:in |to )?(?:the )?(?:right|left|both) eyes?)?$/i;
const NOT_THERE = /^(?:(?:the|her|his|my|our|this|that) )?(?:last|latest|previous|prior|old|note|notes|chart|image|picture|photo|scan|oct|report|above|below|visit|exam|(?:outside )?(?:records?|imaging|images?)|fundus|photos?|figure|table|page|it)\b/i;

// about the record, or taken back in the same breath: "referral to retina status", "stop timolol 2022 because of asthma", "start timolol but she refuses". Only in the words before a reason: "refer to retina, she had a tear last year"
const PAST = /\b(?:was|were|did|had|has been|stopped|started|missed|(?:19|20)\d\d)\b|\b(?:status|results?|reports?|when|why|sent|kept|done|yet|already|pending|open|scheduled|requests?|requested|called in|expired|booked|history|notes?|last (?:visit|time|week|month|year)|because of what)$/i;
// said right behind the thing itself: "repeat OCT stable", "refer to retina is not needed", "stop timolol 2 weeks ago". Not in "letter to PCP about stable glaucoma"
const RESULT = /\b(?:shows?|showed|showing|stable|unchanged|improved|normal|ago|cancell?ed|completed|not needed|by (?:her|his|dr|an? outside|outside|another)|from (?:january|february|march|april|may|june|july|august|september|october|november|december))\b/i;
const thing = (s: string) => head(s).replace(/^refer(?:ral)?(?: \w+)?(?: back)? to /i, "").split(/\b(?:to|about|saying|as|with|if|when|after|until|unless)\b/i)[0];
const NOT_SO = /\b(?:but|refus\w*|declin\w*|(?:does not|doesn['\u2019]t) want|should (?:i|we)|whether)\b|['\u2019]s (?:notes?|letter|report)\b/i, REASON = /[,;]|\b(?:because(?! of what)|since|that|for)\b/i;
const head = (s: string) => s.split(REASON)[0].trim();
// a test of another part of the body: "CT angiogram", "carotid ultrasound". Not "OCT of the optic nerve head"
const ELSEWHERE = /\b(?:ct|mr|cerebral|coronary|cardiac|carotid|temporal artery|neck|thyroid|renal|abdominal|chest)\W+(?:\w+ )?(?:angiogra\w+|ultrasounds?|scans?|photos?)|\b(?:angiogra\w+|ultrasounds?|scans?) of (?:the |her |his )?(?:head|neck|brain|carotid\w*|temporal arter\w+|chest|abdomen|thyroid|kidneys?)\b/gi;
const OFFICE = /\b(?:(?:prior )?auth(?:ori[sz]ation)?|approval|records)\b/i;      // paperwork has no eye
const eyed = (s: string) => !OFFICE.test(s) && (EYED.test(s.replace(ELSEWHERE, "")) || (drugIn(s) && !word(BODY).test(s)));
const drugIn = (s: string) => s.toLowerCase().split(/[\s,]+/).some((w) => PARTS.has(w)) || /\bartificial tears\b/i.test(s);
const SIDES = /\b(?:right|left(?! (?:it|them|over|behind)\b)|both(?= (?:the |her |his |of )?(?:\w+ )?(?:eyes?|sides?)\b|\W*$)|bilateral|either|(?:other|second|fellow) eye|od|os|ou)\b/i, SIDE_WORD = { test: (s: string) => SIDES.test(s.replace(/\bright (?:away|now|after|before)\b|\ball right\b|\b(?:\d+|one|two|three|bottles?|drops?|refills?|any|nothing|none|some|few|much|many|weeks?|days?) left\b(?! eye)/gi, "")) };
const upper = (s: string) => drugIn(s) ? s : s.replace(/\b(?:od|os|ou)(?=\s*$)/, (x) => x.toUpperCase());      // typed "oct macula od"; behind a drug it is "once a day"
const end = (s: string) => { const t = s.trim(); return `${t[0].toUpperCase()}${t.slice(1)}${/[.!?]$/.test(t) ? "" : "."}`; };
const whole = (s: string) => { const t = s.replace(/[\s,;:.!]+$/, ""); return `${t[0].toUpperCase()}${t.slice(1)}.`; };
export const withEye = (say: string, eye: Side) => `${say.replace(/[\s.]+$/, "")}, ${EYES[eye]}.`;
/** "Both eyes." by itself, behind an instruction that needs an eye. */
export const onlyEye = (s: string): Side | null => { const m = /^\s*(?:(?:in|for|on|of) )?(?:the )?(?:(right|left)(?: eye)?|(both)(?: eyes)?|(OD|OS|OU))(?:,? (?:only|please|again|too|as well))*\s*[.!]*\s*$/i.exec(s), w = (m?.[1] ?? m?.[2] ?? m?.[3] ?? "").toLowerCase(); return !w ? null : w === "right" || w === "od" ? "OD" : w === "left" || w === "os" ? "OS" : "OU"; };
// "Refill all drops", "same plan as last time": the line only brings the words into the note; the question there shows the exact rows (app/same_again.py). "Same plan" alone may be about anything, so whole wordings only
const AGAIN = /^(?:(?:refill|renew) (?:all (?:of )?(?:the |her |his |their |my )?(?:current |usual |same )?(?:eye ?)?(?:drops|meds|medications|medicines)|everything)|(?:(?:do|order|repeat) )?(?:the )?same (?:plan|tests|testing|orders|drops|follow[ -]?up|interval|return(?: visit)?)(?: as)? (?:last (?:time|visit)|before)|repeat (?:the )?(?:plan|tests|orders) (?:of|from) (?:the )?last (?:time|visit))$/i;
const PART_OF = "(?:(?:optic )?nerves?|macula|disc|retina|rnfl|cornea|angle)";
const ALSO = new RegExp(`^\\W*(?:and |also |plus )*(?:an? |the )?(?:${PART_OF} )?(?:${TEST}|injections?|laser)(?:,? (?:of the )?${PART_OF})?(?:,? (?:for |of |in )?(?:the )?(?:right eye|left eye|both eyes))?(?:,? please)?\\W*$`, "i");      // "Order an OCT, both eyes. And a visual field.": the second test belongs to it
const FILLER = /^\s*(?:right|both)\W*$/i;      // "Right. See her in 2 weeks.", "An OCT or a field. Both.": no eye for sure

// something else in the same breath, "book her in 2 weeks and order an OCT": two sentences, or the note maker files only one of them
const MORE = /^(.*?)(?:[,;]\s*(?:and |then |also )*|\s+(?:and|then|also)\s+(?:then |also )*)(\S.*)$/i;
// A note for work or school, and the sheet of facts for the insurer: signing writes them (backend/app/paper_words.py knows the days, limits, drug and eye; what it does not know is asked before signing).
const PLACE = "(?:work|employers?|job|boss|office|school|teachers?|class|college|university|day ?care|gym(?: class)?|p\\.?e\\.?|sports?|practice|coach|swimming)", HERS = "(?:her|him|them|(?:the )?(?:patient|pt|child|boy|girl|kid|student))", SHE = "(?:she|he|they|(?:the )?(?:patient|pt|child|kid))";
const MAKE = `(?:(?:write|give|make|do|print|prepare|draft|provide|get|issue|start|submit|request|complete|fill out|type|create|dictate)(?: up| out)?(?: ${HERS})? |(?:${SHE} (?:also )?)?(?:needs?|will need|requires?|wants?) )?(?:(?:an?|the|her|his|their|another) )?`, SLIP = "(?:excuse|note|letter|slip)(?: (?:note|letter|slip))?";
const WORK_NOTE = new RegExp(`^(?:${MAKE}(?:(?:return(?:ing)?|back|go(?:ing)? back)[ -]to[ -]${PLACE}(?:(?: and | or |/)${PLACE})? ${SLIP}|(?:doctor['\u2019]?s? )?(?:off )?${PLACE}(?:(?: and | or |/)${PLACE})? (?:absence )?${SLIP}|(?:doctor['\u2019]?s? |absence |sick )?${SLIP} (?:for|to) (?:the |her |his |their )?${PLACE})|excuse ${HERS} (?:from|for) (?:the |her |his )?${PLACE})(?=$|[\\s,;:])`, "i");
const INSURER = "(?:insurance(?: company| carrier| plan)?|insurers?|payers?|payors?|health plan)";
const AUTH = new RegExp(`^(?:${MAKE}(?:(?:prior|pre)[ -]?auth(?:ori[sz]ation)?s?|preauth(?:ori[sz]ation)?s?|pre-?cert(?:ification)?)(?: (?:request|letter|paperwork|papers|form|sheet))?(?: (?:to|with) (?:the |her |his )?${INSURER})? (?:for|of)|${MAKE}(?:letter|note|facts?|(?:facts? )?sheet|information|summary|justification|paperwork) (?:to|for) (?:the |her |his )?${INSURER} (?:for|about|regarding|on|why ${SHE} needs?)|(?:write|tell|show)(?: to)? (?:the |her |his )?${INSURER} why ${SHE} needs?) (?=\\S)`, "i");
const NEEDS = new RegExp(`^what (?:does|do|will|would) (?:the |her |his )?${INSURER} (?:need|want|ask for|require)(?: to (?:know|see|have))? (?:for|about) (?:the |her |his )?(\\S.*)$`, "i");
const NO_PAPER = /\b(?:no|not|never|already|last|previous|was|were|had|has|did|gave|given|sent|received|declin\w*|refus\w*|husband|wife|spouse|mother|father|mom|dad|parents?|son|daughter|family|dmv|disability|jury|court|approved|denied|pending|status|printed|done|completed|reviewed|handed|faxed|mailed|says|said|states|in place|on file)\b(?! (?:heavy |any |strenuous )?(?:lifting|bending|straining|swimming|sports?|gym|driving|exercise|running|jumping|exertion))/i;
function paper(s: string, asked: boolean): Doing | null {
  const m = NEEDS.exec(s), eye = (say: string): Doing => ({ say: whole(say), eye: SIDE_WORD.test(say.replace(/\bod\b/g, "OD")) ? "said" : "ask" });
  if (m && !NO_PAPER.test(m[1])) return eye(`Facts for the insurer about ${m[1]}`);
  if (asked || NO_PAPER.test(s)) return null;
  return WORK_NOTE.test(s) ? { say: whole(s), eye: "none" } : AUTH.test(s) ? eye(s) : null;
}
/** One sentence, without "Chart". Null: no instruction that is known. */
export function doing(sentence: string): Doing | null {
  const next = (text: string | null): Doing | null => (text && !holdsFinding(sentence) ? { say: end(sentence), eye: "none", next: text } : null);
  return next(nextTime(sentence)) ?? order(sentence) ?? next(nextTimeLast(sentence));
}
function order(sentence: string): Doing | null {
  const asked = /\?\s*$/.test(sentence), t = sentence.trim().replace(/[\s?.!]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, ""), polite = /^(?:please |ok(?:ay)?,? )?(?:(?:can|could|would|will) you|(?:can|could) we)\b/i.test(t), s = t.replace(LEAD, "").replace(/^(get|order|book) (?:me|us) (?=an?\b)/i, "$1 ");
  if (!asked && new RegExp(`^(?:tell|ask|remind) ${STAFF} (?:to|not to|that|about|she|he|they) \\S|^have ${STAFF} (?!(?:been|sent|done|left|told|seen|gone|got|gotten|made|any|already|not|questions?|\\w+ed)\\b)\\w|^let ${STAFF} know(?: that| about)? \\S`, "i").test(s)) return { say: whole(s), eye: "none" };
  const sheet = paper(s, asked && !polite); if (sheet) return sheet;
  if ((!asked || polite) && AGAIN.test(s)) return { say: whole(s), eye: "none" };
  if (!s || (asked && (!polite || (START.test(s) && !/^(?:refill|renew|prescribe)\b/i.test(s)))) || reminder(sentence) || PAST.test(head(s)) || RESULT.test(thing(s)) || /\b(?:when|why|because of what)$/i.test(s) || NOT_SO.test(s) || /^add\b.*\b(?:allerg\w*|list|chart|problems?|medications?|medicines?)\b/i.test(s)) return null;
  const is = (say: string, eye = false): Doing => ({ say: whole(say), eye: !eye ? "none" : SIDE_WORD.test(say.replace(/\bod\b/g, "")) ? "said" : "ask" });
  if (/^(?:refill|renew) all (?:of )?(?:\w+ )?(?:eye ?)?(?:drops|meds|medications|medicines)\b/i.test(s)) return is(s);      // "refill all drops except timolol": the eyes stand on the list
  let m: RegExpExecArray | null;
  // the next visit. "Book him in 7 weeks" is written as the note maker knows it
  if ((m = new RegExp(`^(?:book|schedule|make|set up|arrange)(?: (?:${PT}|an?|the|another|her|his))*(?: (?:back|follow[ -]?up|return|recheck|appointment|visit|check|for|to come back))*,? (${TIME})(?=$|[ ,])(.*)$`, "i").exec(s)) && !/^\s*(?:ago|of)\b/i.test(m[2]) && !ANY.test(s.slice(0, s.length - m[1].length - m[2].length))) {
    if (/^\s*(?:before|prior|from(?! now))\b/i.test(m[2])) return is(s);      // "1 week before surgery" is no "return in 1 week"
    const more = MORE.exec(m[2]), d: Doing | null = more && !/\bwith\b/i.test(more[1]) ? doing(more[2]) : null, tail = d ? more![1] : m[2], visit = `Return ${m[1].replace(/^for /i, "in ").replace(/^(?!in |tomorrow|next )/i, "in ")}`;
    if (!(/\bfor\b/i.test(tail) && (ANY.test(tail) || drugIn(tail)))) return d ? { ...d, say: `${whole(visit + tail)} ${d.say}` } : is(visit + tail);
  }
  if (new RegExp(`^(?:(?:see|bring|have|get|want|recheck) ${PT}(?: come| follow[ -]?up| return)?(?: back)?(?: here)?|(?:return|rtc|follow[ -]?up|recheck|come back)(?: visit)?(?: to (?:the )?clinic)?),? (?:${TIME})(?=$|[ ,])`, "i").test(s)) return is(s);
  if (/^(?:(?:draft|write|send|prepare|do|dictate|make) )?(?:an? |the |another )?(?:(?:short|brief|quick|thank[- ]you|referral|consult|follow[ -]?up) )*letter to \S/i.test(s)) return is(s.replace(/^.*?\bletter to /i, "Letter to "));
  if ((m = new RegExp(`^(?:refer(?: ${PT})?(?: back| out| urgently)*|(?:send|make|place|write) (?:an? |the )?(?:urgent )?referral|referral|send ${PT}(?: back)?(?: urgently)?) to (.+)$`, "i").exec(s)) && !NOT_THERE.test(m[1]) && !new RegExp(`^${STAFF}\\b`, "i").test(m[1])) return is(s);
  if (new RegExp(`^(?:tell|ask|remind|advise|instruct) ${PT} (?:to|not to|that|about) \\S`, "i").test(s)) return is(s);
  if (DAY.test(s) || DILATE.test(s) || (CONSULT.test(s) && !OLD.test(head(s)))) return is(s);
  if (WRITE_TO.test(s)) return is(s.replace(WRITE_TO, "Letter to "));
  if (SET_UP.test(s) && (ANY.test(s) || drugIn(s)) && !OLD.test(head(s))) return is(upper(s), eyed(s));
  if (/^order\s+\S/i.test(s) && !NO_ORDER.test(s) && !OLD.test(head(s))) return is(upper(s), eyed(s));
  if (/^(?:get|obtain|do(?= an?\b| another\b| the\b)|run|repeat|schedule|book)\s+(?!the\b(?!.*\b(?:today|again|next|in|both eyes)\b))/i.test(s) && (ANY.test(s) || (/^(?:schedule|book)\b/i.test(s) && drugIn(s))) && !OLD.test(head(s))) return is(upper(s), eyed(s));
  // a drug: only one whose name is known, and in the first words
  if (START.test(s) && drugIn(s.split(/[\s,]+/).slice(1, 8).join(" "))) return { ...is(s, !/^(?:stop|discontinue|hold)\b/i.test(s) && !OFFICE.test(s) && !TABLET.test(s.split(/,|\band\b/i)[0])), drug: true };
  return null;
}

/** What it cannot do, in one line. Only for words that were typed or asked by press: in a dictation they stay in the text. */
export function cannot(sentence: string): string | null {
  const s = sentence.trim().replace(/[\s?.!]+$/, "").replace(LEAD, "");
  if (OLD.test(s) || /\b(?:when|why|history|numbers?|address)$|^[\w-]+ (?:numbers?|from|date|address)\b/i.test(s)) return null;      // a question about the record
  if (/\b(?:letter|note|form|forms|papers?|paperwork|excuse)\b/i.test(s) && /\b(?:dmv|disability|jury(?: duty)?|court)\b/i.test(s)) return "No paper for the DMV, a court or a disability claim is written here, only notes for work or school and facts for the insurer. “Tell the front desk to ...” is ready to add.";
  if (/^add\b.*\b(?:allerg\w*|list|chart|problems?|medications?|medicines?)\b/i.test(s)) return "The assistant changes no list of the chart. Please add it at the list itself.";
  if (/^(?:sign|finish|close|lock|submit)\b.*\b(?:note|visit|chart|encounter|claim)$/i.test(s)) return "The assistant never signs. That is your press on Review & sign.";
  if (new RegExp(`^(?:(?:send|give|forward)\\b.*\\b${STAFF}|message ${STAFF}|(?:message|note) (?:to|for) ${STAFF})\\b`, "i").test(s)) return "Say it as “Tell the front desk to ...” with what they should do, and it is ready to add.";
  if (new RegExp(`^(?:send|fax|e-?mail|mail|forward)\\s+\\S|^(?:text|call|phone|page) (?:${PT}|(?:the |her |his )?(?:dr|doctor|pharmacy|pcp|family|daughter|son|wife|husband|mother|father)\\b)`, "i").test(s)) return "The assistant sends nothing and calls nobody. “Letter to ...” or “Tell the front desk to ...” is ready to add.";
  if (OF_A_NOTE.test(s)) return "A note for the next visit is ended with “Done” or “Take back” beside it. Then say the new one.";
  if (/^(?:delete|remove|cancel|erase|take off) (?:(?:the|her|his|my|this|that|these|all|both|last|first|second|of) )*reminders?(?: (?:to|about|for|that)\b.*)?$/i.test(s)) return "Press “Done” beside the reminder, then it is gone.";
  if (/^(?:undo|revert)\b/i.test(s)) return "Nothing was undone. “Undo” stands beside a correction until the next change of the note. Everything else is changed at its line in the note.";
  if (/^(?:delete|remove|cancel|erase|take off) (?:the |his |her |this |my )?(?:follow[- ]?up|return|recall)(?: (?:visit|appointment))?\W*$/i.test(s)) return "The return visit was not taken out. Clear its box in the note, or say another time, like “Return in 3 months instead.”";
  if (/^(?:delete|remove|cancel|erase|take off) (?:the|his|her|this|that|it|all|my|an?)\b/i.test(s)) return "Nothing was taken out. In a finished note one thing at a time can be: “Cancel the OCT.”, “Take out the timolol.” What stands on the chart is ended at its own line there.";
  if (/^(?:(?:what|which) (?:codes? )?(?:should|can|do|could) (?:i|we) (?:bill|code|charge)\b.*|bill\b.*|(?:what(?: is|(?:'|\u2019)s) )?(?:the )?(?:diagnosis|icd(?:-?10)?|cpt|billing) codes?\b.*|code (?:for|this)\b.*)$/i.test(s)) return "The assistant chooses no codes. The note itself offers them, for its assessment and for what was done.";
  if (/^(?:translate|print|teach)\b|^explain\b.*\bto (?:her|him|them|the (?:patient|family|daughter|son|wife|husband))\b/i.test(s)) return "The assistant cannot do that. After signing there is a page for the patient to take home, in English.";
  return null;
}

const ASKS = /^\s*(?:and |also |ok(?:ay)?,? )?(?:when|what|which|how|who|why|where|did|does|do|is|are|was|were|has|have|can|could)\b.*\?\s*$/i;
const asks = (s: string) => ASKS.test(s) || !!reminder(s) || !!freely(`Chart, ${bare(s)}`) || questions(`Chart, ${bare(s)}`).some((q) => q.what !== "close" && q.what !== "repeat" && q.what !== "same");      // "Cancel that." and "And the left eye." are said of the instruction
const CALL = new RegExp(`^\\s*${WAKE}\\s*[,.:?]\\s*(?=\\S)`, "i");      // "Chart. Refer to retina.": its name is no part of what is asked
/** Sentences, with a breath behind the opening taken out: "Remind me next visit. To do gonioscopy." */
const said = (text: string) => { const out: { s: string; raw: string; from: number; to: number }[] = []; let at = 0;
  for (const x of sentences(text)) { const from = Math.max(text.indexOf(x.raw, at), at), to = from + x.raw.length, p = out.at(-1); at = to;
    if (p?.s && x.s && opens(bare(p.s))) { const s = `${p.s.replace(/[\s.,:;]+$/, "")}${/^\W*(?:to|that|about)\b/i.test(x.s) ? "" : ","} ${x.s[0].toLowerCase()}${x.s.slice(1)}`; if (doing(bare(s))?.next) { out[out.length - 1] = { s, raw: s, from: p.from, to }; continue; } }
    out.push({ ...x, from, to }); }
  return out; };
/** The sentences of a text that are instructions, and the questions in it. "Order an OCT. Both eyes." is one. Everything else that is said with an instruction stays with it, in its place: "Sorry, right eye.",
 *  "Unless the culture is positive.", "She is allergic to sulfa." Behind several it may mean any of them, so they become one line. Nothing is dropped. A note for the next visit never joins an order, they go to
 *  two places: what is said to change it stands in both.
 *  `aside`: said beside a note for the next visit and surely no part of it, or not surely one ("She needs an MRI."): the page says that nothing was done with it. `off`: a note that was taken back at once ("Never mind."). */
export function instructions(text: string): { does: Doing[]; rest: string; off?: true; aside?: string } {
  const does: Doing[] = [], rest: string[] = [], before: string[] = [], aside: string[] = []; let open = false, asked = false, off = false;
  const all = said(text.replace(CALL, "")), last = all.at(-1);
  const also = (raw: string, s: string) => !!does.length && !/\?/.test(raw) && ALSO.test(s);
  for (const x of all) {
    const { s, raw } = x, lost = /[\ue000-\uf8ff]/.test(raw), eye: Side | null = open && !lost && !(FILLER.test(s) && (x !== last || /\b(?:and|or)\b/i.test(does.at(-1)!.say))) ? onlyEye(s) : null, then = /^\W*(?:and )?then\b/i.test(s) && !!(does.length || before.length),      // "Then start ketorolac.": the order in time stays
      known: Doing | null = s && !eye && !lost ? doing(bare(s)) ?? (!/\?/.test(raw) && DOSED.test(bare(s).replace(/[\s.!]+$/, "")) && drugIn(/^artificial tears|^\S+/i.exec(bare(s))![0]) ? doing(`start ${bare(s)}`) : null) : null, d: Doing | null = known && then && !known.next ? { ...known, say: `Then ${known.say[0].toLowerCase()}${known.say.slice(1)}` } : known;      // words are missing in it: the text shows that, a line to press would not
    if (eye) { const x = does.pop()!; does.push({ ...x, say: withEye(x.say, eye), eye: "said" }); } else if (d) does.push(d);
    else if (does.at(-1)?.next && takenBack(s)) { const more = does.pop()!.next!.split(/(?<=[.!?])\s+/).slice(1).join(" "); if (more) aside.push(more); off = true; }      // "No cell or flare.", said between the two, is not taken back with it
    else if (!s || lost || (asks(s) && !also(raw, s))) { rest.push(raw.trim()); if (!s) continue; }
    else if (asked && /^\W*(?:and )?if (?:so\b|(?:not|yes|no)\s*,|(?:she|he) (?:did|has|had)\b)/i.test(s)) return { does: [], rest: text.trim() };      // "Did she have one last year? If so, skip it."
    else if (!does.length) before.push(end(s));
    else {
      const orders = does.filter((y) => !y.next), at = goesOn(s) ? does.findLastIndex((y) => y.next) : -1, mine = at >= 0 ? does[at] : null; if (!mine && !orders.length) { aside.push(end(s)); open = asked = false; continue; }
      const joined = orders.length ? [{ say: [...orders.map((y) => y.say), end(s)].join(" "), eye: "none" as const }] : [];
      does.splice(0, does.length, ...does.filter((y) => y.next && y !== mine), ...(mine ? [{ ...mine, say: `${mine.say} ${end(s)}`, next: `${whole(mine.next!)} ${end(s)}` }] : []), ...joined);
    }
    open = !!d && d.eye === "ask"; asked = !!s && !d && !eye && asks(s) && !also(raw, s);
  }
  if (!does.length && !off) return { does, rest: text.trim() };
  if (before.length) { const k = does.findIndex((y) => !y.next); if (k < 0) aside.unshift(...before); else does[k] = { ...does[k], say: [...before, does[k].say].join(" ") }; }
  return { does, rest: rest.filter(Boolean).join(" "), ...(off && { off: true as const }), ...(aside.length && { aside: aside.join(" ") }) };
}
/** Asked by a press while somebody dictates: a note for the next visit is one sentence, and what is said behind it to change it. Everything said in that breath is dictated and stays in the text as it was. */
export function noted(text: string): { does: Doing[]; alone: boolean } {
  const all = said(text), does = all.flatMap((x, i) => { const d = x.s ? later(x.s, all.slice(i + 1)) : null; return d ? [d] : []; });
  return { does, alone: all.every((x) => !x.s || !!doing(bare(x.s))?.next || asks(x.s)) };
}
/** Asked by a press, and whatever is said beside a note for the next visit may be a finding or an order of today, or belong to the sentence in front of it: then every word stands in the dictated
 *  text, where it was said. The notes that were heard in it, or null when the text is no such thing. A sentence about the next visit that is no note and no question is dictated as well. */
export function asDictated(text: string, live: boolean): Doing[] | null {
  const { does, alone } = noted(text), x = instructions(text);
  if (x.off || (does.length && (live ? !alone : !!x.aside || does.some((d) => mixed(d.next!))))) return does;
  return live && !x.does.length && heard(text, true).asks.some((q) => (q.what === "free" || q.what === "remind") && aboutNext(q.words)) ? [] : null;
}
const later = (s: string, behind: { s: string }[]): Doing | null => {
  const d = doing(bare(s)); if (!d?.next) return null;
  for (const x of behind) { if (!x.s || takenBack(x.s)) return null; if (!goesOn(x.s) || doing(bare(x.s))) break; d.next = `${whole(d.next!)} ${end(x.s)}`; }
  return d;
};

/** Is the eye of a dictated instruction still missing in the text as it stands now? */
export function stillAsks(text: string, say: string): boolean { const at = text.lastIndexOf(say); return at >= 0 && !sentences(text.slice(at + say.length)).filter((x) => x.s).slice(0, 2).some((x) => onlyEye(x.s)); }

const CALLED = new RegExp(`(^|[.?!\\n]\\s*)(${WAKE})(\\s*[,.:?]\\s*|\\s+[-\\u2013]\\s+|\\s+)`, "gi"), DIRECT = /^\S+\s+(?:an?|the|her|his|him|them|this|to|both|oct|visual|back)\b/i;
/** Said while dictating: the sentence stays in the text, only "Chart" goes. `does` = what was understood, as it stands in the text now. */
export function spokenTo(text: string, before: string): { text: string; does: Doing[] } {
  const does: Doing[] = []; let out = "", from = 0;
  for (const m of text.matchAll(CALLED)) {
    if (m.index < from || (!m.index && hangs(before, text, { start: 0 }))) continue;
    const at = m.index + m[0].length, all = said(text.slice(at)), i = all.findIndex((x) => x.s), first = all[i], paused = /[,.:?\u2013-]/.test(m[3]);
    if (!first || first.from || (!paused && (!/chart$/i.test(m[2]) || !(DIRECT.test(first.s) || doing(first.s)?.next)))) continue;
    const d = /^(?:ask (?:her|him|them|the patient)|(?:start|stop|continue|switch|change|refill|renew|hold|resume|taper)\b)/i.test(first.s) && (/^ask/i.test(first.s) || /:/.test(m[3])) && !doing(first.s)?.next ? null : doing(first.s); if (!d) continue;
    const note = d.next ? later(first.s, all.slice(i + 1)) : d; if (note) does.push(note);
    out += text.slice(from, m.index) + m[1] + d.say; from = at + first.to;
  }
  return { text: out + text.slice(from), does };
}

// "Remind me next visit to do gonioscopy": words for the next visit of this patient (backend/app/next_time.py). They are kept as they were said and never interpreted; one press keeps them.
// Pure (e2e/assistant_unit.mjs). Only whole known openings count, and only for ONE thing: a question about the record ("next visit when?"), a booking ("next visit in 6 weeks"), today's reminders
// ("remind me before she leaves"), and a sentence that also holds something for today ("next time check the angle, and refill latanoprost") are none. What is in doubt stays what it was.

const AWAY = "(?:visit|time|appointment|appt|follow[- ]?up(?: visit)?|exam|check[- ]?up)", WHO = "(?:she|he|they|the patient|this patient|pt)", THE = "(?:the|her|his|their|this patient'?s|the patient'?s|our)";
/** "next time", "at the next visit", "next time she comes in" */
const NEXT = `(?:(?:when ${WHO} comes? back )?next time ${WHO}(?:(?:'s|'re| is| are) (?:back(?: here)?|here|in(?: the (?:clinic|office))?|seen)| comes?(?: back)?(?: in| here)?| returns?)|(?:when ${WHO} comes? back )?(?:(?:at|on|during|for|in) (?:${THE} )?|on )?next ${AWAY}(?: (?:around|here))?|\\bnv\\b)`;
const POLITE = "(?:(?:please|also|and|so|ok(?:ay)?|oh|u+m+|u+h+|well|now|then|hey|can you|could you|will you|would you|you can|i (?:want|need) you to|i(?:'d| would) like you to)[ ,]+)*";
const MIND = "(?:remind (?:me|us)|(?:do(?:n't| not)|never) (?:let (?:me|us) )?forget|(?:set|make|add|create|put)(?: me)? (?:a |another )?reminder|(?:make|leave|take|add|put) (?:me )?(?:a |another )?note|note(?: to (?:self|myself))?|reminder|remember)";
const rx = (s: string, f = "i") => new RegExp(s, f);
const N = "(?:\\d+(?:\\s?(?:-|to|or)\\s?\\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:a )?(?:few|couple(?: of)?)|several)", UNIT = "(?:minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?)";
/** Today, a day or a stretch of time of its own, something to be booked or sent: then the sentence is not (only) about what to do at the next visit. */
const OTHER = rx(`\\b(?:today|tonight|tomorrow|now|right away|immediately|stat|asap|this (?:visit|time|week|month|morning|afternoon|evening)|in the (?:meantime|interim|morning)|meanwhile|(?:until|till) then|for (?:the time being|now)|from (?:here|now) on|(?:to|in) (?:the )?(?:er|emergency(?: room| department)?)|before (?:${WHO}|we|i) (?:leaves?|go(?:es)?|sign|finish)|at the end|(?:until|before|by|till) (?:after )?(?:${THE} )?next ${AWAY}|${N}[ -]${UNIT}\\b(?! (?:ago|old|later|earlier|apart|post))|(?:the end of the|every|next|first) (?:week|month|year)|every (?:visit|time)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:in|on|by|until|for|before|early|late|of) (?:january|february|march|april|may|june|july|august|september|october|november|december)|as needed|if needed|when needed|same interval|first available|waiting|calls? (?:us|the (?:office|clinic))|books?|booked|schedul\\w+|reschedul\\w+|refills?|prescri\\w+|samples|prior auth\\w*|consent form|letter)\\b`);
const DOSE = /\b(?:(?:once|twice|times) (?:a|per) day|daily|hourly|every (?:\w+ )?hours?|at (?:night|bedtime)|nightly|bid|tid|qid|qhs)\b/i;
/** A second thing in the same breath that is done now as often as then. Behind "if ..." it is what the condition is for. */
const SECOND = /(?:[,;]|\band\b|\bthen\b|\bbut\b)\s*(?:(?:and|then|also|please|but)\s+)*(?:order|start|restart|stop|hold|continue|return|refer|call|send|tell|give)\b/i;
/** The same without a comma, as the speech engine often writes it: "check the angle order an MRI", "dilate her there is a retinal tear". Behind "ask her to", "if we", "about" it is part of the one thing. */
const RUN_ON = /(?<=\w)(?<!^)(?<!\b(?:to|if|whether|about|consider|we|i|you|she|he|they|should|can|could|would|will|might|may|must|not|don't|never|or|and|please|before|after|without|maybe|try|then|let's|again|discuss|also|just|the|a|an|her|him|them|patient|when|first|start|stop|per|on|of|next time|next visit)) (?:order|start|restart|stop|refer|refill|discontinue|increase|decrease|begin|prescribe|admit|fax)\b|(?<!\b(?:if|whether|that|when|see|unless|because|since|sure)),? there(?:'s| is| are| was) |(?:(?<!\b(?:the|if|whether|that|her|his|their|when|optic|because|since|sure|unless|right|left|corneal|visual|a|an|,)) |, (?:the |her |his )?)(?:cornea|lens|disc|macula|retina|pressures?|vision|nerve|iris|chamber|vitreous|conjunctiva|hypopyon|hyphema)\b(?: (?:(?:in|on|of) the )?(?:right|left)(?: eye)?)? (?:is|has|looks?|was|are|in the|on the)\b/i;
/** Behind a comma: what somebody does from now on, "…, she can stop the drops", "…, put him on Diamox". */
const ALSO_NOW = /[,;]\s*(?:(?:and|then|also|please|but|so)\s+)*(?:(?:she|he|they|we|patient) (?:can|must|may|goes|needs?|has to|have to|is starting|are starting) |(?:i'm|we're|i am|we are|let's|i'll|we'll) |(?:increase|decrease|taper|discontinue|begin|patch|admit|fax|prescribe|needs?|wear|keep|put (?:him|her|them)|have (?:him|her|them)|get (?:an?|him|her) )\b)/i;
/** What is no thing to do: "next visit plan", "next time slot", "next visit OCT results". */
const THING = /\b(?:results?|status|notes?|plans?|dates?|reasons?|slots?|orders?|due|sheet|policy|systems|confirm|when|with (?:dr|daughter|retina|results)\b.*|if worse)$/i;
const ASKS = rx(`^(?:what|when(?! ${WHO}(?:'s| is| comes?))|which|who|whose|why|how|where|whether|did|does|was|were|has|had|(?:is|are|do|can|should|will|could) (?:${WHO}|we|i|you|there|the|her|his|it)\\b|if (?:we|i|${WHO}) (?:planned|said|did|had|have|has|ever)\\b|(?:of|about) ${THE} (?:plan|next|last)\\b)`);

// what is done or meant for that day
const TESTS = "(?:gonio\\w*|dfe|dilated exam|undilated|hvf|visual field|field|oct|photos?|pachy\\w*|refraction|topography|schirmer\\w*|pressure (?:by|before|with|on)|no dilation|extra)";
const DO = `(?:check|recheck|re-check|double[- ]check|look|dilate|do|redo|don't|do not|never|not|always|please|no|get|take|order|repeat|run|ask|discuss|talk|consider|think|try|start|restart|stop|add|switch|change|increase|decrease|reduce|taper|measure|remeasure|refract|examine|compare|review|remove|pull|inject|treat|offer|see|have|let|let's|tell|show|give|bring|use|skip|avoid|begin|make sure|refer|put|confirm|verify|watch|explain|address|perform|plan (?:for|on)|place|decide|rule out|focus|evaluate|revisit|${TESTS})`;
const MODAL = "(?:should|needs?|has to|have to|must|will|'ll|would|'d|wants?|may|might|can|could|is|are|gets?)", THEY = `(?:i|we|${WHO}|you|it|${THE} [a-z]+(?: [a-z]+)?)`;
const X = rx(`^(?:${DO}\\b(?!:)|if .{8,}|when ${WHO}\\b.{8,}|after the (?:drops|dilation)\\b.{6,}|only (?:the )?(?:right|left)\\b|${THEY} ?${MODAL}\\b|(?:i|we) (?:want|need|plan|do)\\b)`);
/** "next time the pressure is up, add timolol", "next time or the one after": without "next time" it would say something else */
const WHOLE = rx(`^(?:or|and|but|unless)\\b|^(?:${THE} [a-z]+(?: [a-z]+)? (?:is|are|was|looks?|goes)|(?:we|i|you|${WHO}) (?!${MODAL}\\b)[a-z]+)\\b.*(?:, ?|\\bto )${DO}\\b`);
const BAD_FIRST = rx(`^(?:(?:please|also|we|i|${WHO}) )*(?:continue|return|come|see (?:her|him|them|me|you)|refill|cancel|move|call|send|wait|leave|keep|push|extend|make it|change to|order status|review of|test|go|get (?:him|her|them) in|get done|(?:have|bring) (?:him|her|them) (?:back|come(?! fasting))|see (?:retina|cornea|glaucoma|dr|the (?:retina|cornea|glaucoma)|optom\\w+)|bill|no show|always (?!${DO}))\\b|^(?:is|with|should be|will be)\\b`);

const BY_MIND = rx(`^${POLITE}(?:${MIND}|for) ?[,:]? ?(?:to do )?(?=${NEXT})${NEXT}(?![a-z'])(?: ?[-\\u2013,:.])* ?(?:(?:to|that|about)(?= ) ?)?`), BY_NEXT = rx(`^${POLITE}${NEXT}(?![a-z'])(?: ?[-\\u2013,:])* ?(?:${POLITE}${MIND} (?:to |that )?)?${POLITE}`);
const FRONT = rx(`^${POLITE}${MIND} ?[,:]? ?(?:(?:to|that|about) )?`);
const IN_IT = rx(`(?<!\\b(?:book|schedule|make|cancel|move|confirm|the|her|his|their|when|for the|of|about|until|before|after|plan|date|than|not|or|and) )(?<![a-z'])${NEXT}(?=$| ?[,.;]| (?:because|since|if|unless|when|about|to|then|in case)\\b)`), AT_END = rx(`[ ,]+${NEXT}$`);
/** Things done in the chair. "Remind me to tell her / order / book / call ... for next time" is meant for today. */
const CHAIR = rx(`^(?:(?:check|recheck|re-check|double[- ]check|look|dilate|measure|remeasure|refract|discuss|talk|consider|think|try|examine|compare|review|avoid|skip|use|remove|pull|inject|stop|do|redo|repeat|take (?:a )?(?:photos?|pictures?)|show (?:her|him|them)|(?:ask|tell|talk to) (?:(?:her|him|them) )?(?:${NEXT} )?about|ask (?:(?:her|him|them) )?(?:if|whether)|don't(?! (?:let|forget))|do not(?! (?:let|forget))|not to|never to|no|test|${TESTS}|${THE} [a-z]+)\\b)`);
const DRUG = rx(`^${POLITE}(?:add|start|stop|switch|change|increase|tell (?:her|him|them) about)\\b[^,;]*`);
const REMEMBER = rx(`^${POLITE}remember(?: that)?,? (?=(?:${WHO}(?:'s|'re|'ll)?|her|his|their|mom|dad|(?:the|his|her) [a-z]+|(?:we|i) (?:agreed|promised|decided|talked|discussed|told|said|tried)|no|not to|never to)\\b)`);
const SAYS = /\b(?:is|are|was|has|had|have|does|do|did|gets?|needs?|wants?|cannot|can(?:'t)?|will|won't|must|should|refus\w+|declin\w+|lost|fell|came|told|went|broke|threw|felt|\w{2,}ed|\w{3,}s)\b|'(?:s|re|ll|t)\b|^(?:no|not|never)\b/i;
const WAITS = /^the last time\b|\bcalls? us\b|\b(?:still|lab|call|outside|samples|forms?)\b/i;
export const flat = (s: string) => s.replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ").trim();
const CANCELS = /^\W*(?:(?:no|sorry|actually|wait|oh|oops)\b[ ,.]*)*(?:never ?mind(?: that| it)?|cancel (?:it|that)|scratch (?:that|it)|forget (?:about )?(?:it|that)|take that back|delete that|don't keep (?:it|that))\W*$/i;
/** "Never mind." right behind it: nothing is kept. */
export const takenBack = (s: string) => CANCELS.test(flat(s));

/** "Change the note for the next visit to check the pressure": about a note that is there already, no new one. doing.ts says what can be done. */
export const OF_A_NOTE = /^\W*(?:please )?(?:change|edit|correct|update|delete|remove|cancel|erase|take back) (?:(?:the|my|his|her|their|this|that|our) )?(?:notes?|reminders?) (?:for|about|on) (?:(?:the|my|his|her|their) )?next (?:visit|time)\b/i;
/** The words to keep, null when this is none of the known openings. */
export function nextTime(sentence: string): string | null {
  const t = flat(sentence); if (OF_A_NOTE.test(t)) return null;
  if (/\?$/.test(t) && !rx(`^(?:(?:please|also|and|ok(?:ay)?)[ ,]+)*(?:can|could|will|would) you (?:please )?${MIND}\\b`).test(t)) return null;
  const s = t.replace(/[\s.!?,;:]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, ""), rest = s.replace(/,? (?:but )?not (?:today|now|this time)\b/i, "");
  if (OTHER.test(rest.replace(/\b(?:from|of|with|to) today\b|\btoday's\b/gi, "")) || RUN_ON.test(rest) || ((SECOND.test(rest) || ALSO_NOW.test(rest)) && !/\bif\b/i.test(rest))) return null;
  const text = (x: string) => { const r = x.replace(/^[\s,:.\-\u2013]+/, ""); return /[a-z].*[a-z]/i.test(r) && !ASKS.test(r) && !(THING.test(r) && !/\b(?:needs?|is|has|wants?)\b/i.test(r)) && !BAD_FIRST.test(r) ? r : null; }, body = s.replace(rx(`^${POLITE}`), "");
  let m: RegExpExecArray | null;
  if (/^if\b/i.test(body)) return rx(`^if (?:${NEXT} |[^,]{3,}?${IN_IT.source})`).test(body) || (IN_IT.test(body) && AT_END.test(body)) ? (/^(?:[^,]*\b(?:calls?|gets worse)\b)/i.test(body) || DOSE.test(body) ? null : body) : null;      // the whole of it: the condition is part of what is meant
  if ((m = BY_MIND.exec(s))) {
    const r = s.slice(m[0].length); if (/^for\b/i.test(body) && !/[:,]\s*$/.test(m[0]) && !X.test(r)) return null;
    return WHOLE.test(r) && !/(?:[:,]|\b(?:to|that|about)) ?$/i.test(m[0]) ? text(s.slice(rx(NEXT).exec(s)!.index)) : text(r);
  }
  if ((m = BY_NEXT.exec(s))) {
    const r = s.slice(m[0].length); if (DOSE.test(r)) return null;
    if (WHOLE.test(r)) return text(r) && body;
    return (X.test(r) && (/\s/.test(r) || /^(?:dilate|refract|gonio\w*|dfe|pachy\w*|undilated)$/i.test(r))) || /:\s*$/.test(m[0]) || rx(`${MIND} (?:to |that )?$`).test(m[0]) ? text(r) : null;
  }
  const one = !/[,;:]|\b(?:and|then|but)\b/i.test(s.slice(FRONT.exec(s)?.[0].length ?? 0).replace(/, (?:it|that|there|she|he|they) (?:is|was|were|has|had|looks?|looked|seems?|seemed|did|does|gets?|got|cannot|can't)\b[^,;]*$/i, ""));      // one thing: with "and next time" nobody knows what belongs to that day
  if ((m = FRONT.exec(s)) && one) { const r = s.slice(m[0].length); if (IN_IT.test(r) && CHAIR.test(r)) return text(r.replace(AT_END, "")); }
  if ((m = REMEMBER.exec(s)) && !IN_IT.test(s)) { const r = s.slice(m[0].length); return SAYS.test(r) && !WAITS.test(r) ? text(r) : null; }
  if (DRUG.test(s) && one && IN_IT.test(s) && !DOSE.test(s)) return text(/\b(?:if|when)\b/i.test(body) ? body : body.replace(AT_END, ""));
  return null;
}
/** Said the other way round, "check the angle next time": only one thing that is done in the chair, and only when it is no order (doing.ts asks this last). */
export function nextTimeLast(sentence: string): string | null {
  const t = flat(sentence); if (OF_A_NOTE.test(t)) return null;
  if (/\?$/.test(t)) return null;
  const s = t.replace(/[\s.!]+$/, "").replace(rx(`^${POLITE}`), "");
  return !RUN_ON.test(s) && !/^(?:re)?check next\b/i.test(s) && !OTHER.test(s) && !DOSE.test(s) && !/[,;:]|\b(?:and|then|but)\b/i.test(s) && CHAIR.test(s) && !/^(?:the|her|his|their|no|not to|never to)\b/i.test(s) && IN_IT.test(s) && !THING.test(s) ? s.replace(AT_END, "") : null;
}
/** "Remind me next visit." and then, after a breath, "To do gonioscopy.": the opening alone. */
export const opens = (s: string) => { const t = flat(s).replace(/[\s.,:;]+$/, "") + " "; return [BY_MIND, BY_NEXT, rx(`^${POLITE}${MIND} $`)].some((re) => re.exec(t)?.[0].length === t.length); };
const WHAT = "(?:gonio(?:scopy)?|angles?|pressures?|iops?|(?:visual )?fields?|(?:optic )?(?:nerves?|discs?)|cups?|corneas?|(?:corneal )?thickness|pachymetry|lens(?:es)?|maculas?|retinas?|periphery|lids?|pupils?|visions?|refraction|topography|oct|photos?)", EYE = "(?: (?:(?:in|of) )?(?:the )?(?:right|left|both) eyes?)?";
/** One thing to look at or to repeat, every word of it known. With anything else the line says that nothing of it happens today: "check the angle she has a hyphema", "he needs an MRI". A closed list on purpose: the words of a finding or an order never are one. */
export const plain = (words: string) => new RegExp(`^(?:(?:do|redo|repeat|check|recheck|measure|look at|examine|get) (?:(?:the|a|an|another|her|his) )?${WHAT}(?: again)?${EYE}(?: before (?:the )?(?:drops|dilating))?|dilate(?: (?:him|her|them|the patient)|${EYE}))[\\s.!]*$`, "i").test(words);
/** More than one short thing: what was spoken stands in the dictated text as well. */
export const mixed = (words: string) => /[,;.]\s+\S|\s[-\u2013\u2014]\s|\b(?:and|but|then|plus)\b|^(?!if\b).{60,}/i.test(words) && !/^if\b[^,]*,[^,.;]*$/i.test(words);
/** Said right behind it and perhaps about it: "Sorry, left eye.", "Unless the field is stable.", "Both eyes." The line shows it, so that nobody keeps the words without it. */
export const goesOn = (s: string) => /^\W*(?:(?:never ?mind|cancel|scratch|forget|it (?:is|was|looks?|looked|seems?|seemed|did|does|hurts?|hurt)|that (?:is|was)|she (?:was|hates|hated)|he (?:was|hates|hated)|no|not|sorry|actually|wait|oops|correction|i mean|make that|rather|unless|only|if|and|or|but|because)\b|(?:in |for )?(?:the )?(?:right|left|both)(?: eyes?)?\W*$|o[dsu]\W*$)/i.test(flat(s));
/** Speaks of the next visit or of something to remember, and asks for nothing. */
export const aboutNext = (s: string) => /\bnext (?:time|visit|appointment|exam|follow.?up)\b|^\W*remember\b|^\W*when (?:he|she) (?:is|comes) back\b/i.test(s) && !/\?|^\W*(?:when(?! (?:he|she) (?:is|comes)\b)|what|which|who|why|how|is|are|was|were|does|did|do we|has|have|can|show|find|open|list|look up)\b/i.test(s);

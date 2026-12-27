// "Remind me next visit to do gonioscopy": words for the next visit of this patient (backend/app/next_time.py). They are kept as they were said and never interpreted; one press keeps them.
// Pure (e2e/assistant_unit.mjs). Only whole known openings count: a question about the record ("next visit when?", "what did we plan for next time?"), a booking ("next visit in 6 weeks")
// and today's reminders ("remind me before she leaves") are none, and what is in doubt stays what it was.

const AWAY = "(?:visit|time|appointment|appt|follow[- ]?up(?: visit)?|exam|check[- ]?up)", WHO = "(?:she|he|they|the patient|this patient|pt)", THE = "(?:the|her|his|their|this patient'?s|the patient'?s|our)";
/** "next time", "at the next visit", "next time she comes in" */
const NEXT = `(?:next time ${WHO}(?:(?:'s|'re| is| are) (?:back(?: here)?|here|in(?: the (?:clinic|office))?|seen)| comes?(?: back)?(?: in| here)?| returns?)|(?:(?:at|on|during|for|in) (?:${THE} )?|on )?next ${AWAY}(?: (?:around|here))?)`;
const POLITE = "(?:(?:please|also|and|so|ok(?:ay)?|oh|um+|well|now|then|can you|could you|will you|would you|you can|i (?:want|need) you to|i(?:'d| would) like you to)[ ,]+)*";
const MIND = "(?:remind (?:me|us)|(?:do(?:n't| not)|never) (?:let (?:me|us) )?forget|(?:set|make|add|create|put)(?: me)? (?:a |another )?reminder|(?:make|leave|take|add) (?:me )?(?:a |another )?note|note(?: to (?:self|myself))?|reminder|remember)";
// what is done or meant for that day. A thing of the record is none: "next time point", "next visit date", "next visit OCT results"
const DO = "(?:check|recheck|re-check|double[- ]check|look|dilate|undilated|do|redo|don't|do not|never|no|not|always|please|get|take|order|repeat|run|ask|discuss|talk|consider|think|try|start|restart|stop|hold|continue|add|switch|change|increase|decrease|reduce|taper|measure|remeasure|refract|test|retest|examine|compare|review|remove|inject|treat|schedule|offer|see|have|let|tell|show|give|bring|use|skip|avoid|begin|make|set|send|refer|put|confirm|verify|remind|watch|explain|address|perform|plan|print|call|go|keep|leave|place|pull|wait|if|unless|only|first|when|before|after|both)";
const MODAL = "(?:should|needs?|has to|have to|must|will|'ll|would|'d|wants?|may|might|can|could|is|are|was|gets?)", THEY = `(?:i|we|she|he|they|the patient|pt|you|it|${THE} [a-z]+(?: [a-z]+)?)`;
const rx = (s: string) => new RegExp(s, "i");
const X = rx(`^(?:${DO}\\b(?!:)|${THEY} ?${MODAL}\\b|(?:i|we) (?:want|need|plan)\\b)`);
const BY_MIND = rx(`^${POLITE}(?:${MIND}|for) ?[,:]? ?(?:(?:to do |to )?(?=${NEXT}))${NEXT}\\b ?(?:[-\\u2013,:.] ?)*(?:(?:to|that) )?`), BY_NEXT = rx(`^${POLITE}${NEXT}\\b[ ,:-]*(?:${POLITE}${MIND} (?:to |that )?)?`), MIND_X = rx(`^${POLITE}${MIND} ?[,:]? ?(?:(?:to|that) )?(?=[a-z])`);
const IN_IT = rx(`(?<!\\b(?:book|schedule|make|cancel|move|confirm|the|her|his|their|when|for the|of|about|until|before|after|plan|date) )\\b${NEXT}(?=$|[ ]?[,.;]|\\s(?:because|since|if|unless|when|and|but|in case)\\b)`), AT_END = rx(`[ ,]+${NEXT}$`);
const REMEMBER = rx(`^${POLITE}remember(?: that)?,? (?=(?:${WHO}|her|his|their|we|i|mom|dad|(?:the|his|her) [a-z]+)\\b)`), SAYS = /\b(?:is|are|was|has|had|have|does|do|did|gets?|needs?|wants?|hates?|likes?|prefers?|cannot|can(?:'t|not)?|will|won't|must|should|speaks?|hears?|lives?|takes?|uses?|refus(?:es|ed)|declin(?:es|ed)|faint(?:s|ed)?|reacts?|reacted|responds?|responded|doesn't|didn't|isn't|wasn't|hasn't|\w+s)\b/i;
const IF = rx(`^${POLITE}if\\b.{3,}?\\b${NEXT}\\b,? ?(?:then )?\\S.{2,}$`);
const ASKS = rx(`^(?:what|when|which|who|whose|why|how|where|whether|did|does|was|were|has|had|(?:is|are|do|can|should|will|could) (?:${WHO}|we|i|you|there|the|her|his|it)\\b)`);

/** The words to keep, null when this is none of the known openings. */
export function nextTime(sentence: string): string | null {
  const t = sentence.replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ").trim(); if (/\?$/.test(t)) return null;
  const s = t.replace(/[\s.!,;:]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, ""), text = (x: string) => { const r = x.replace(/^[\s,:.\-\u2013]+/, ""); return /[a-z].*[a-z]/i.test(r) && !ASKS.test(r) ? r : null; };
  let m: RegExpExecArray | null;
  if (IF.test(s)) return s.replace(rx(`^${POLITE}`), "");      // the whole of it: the condition is part of what is meant
  if ((m = BY_MIND.exec(s))) return /^for\b/i.test(s.replace(rx(`^${POLITE}`), "")) && !/[:,]\s*$/.test(m[0]) && !X.test(s.slice(m[0].length)) ? null : text(s.slice(m[0].length));
  if ((m = BY_NEXT.exec(s))) { const r = s.slice(m[0].length); return X.test(r) || rx(`${MIND} (?:to |that )?$`).test(m[0]) ? text(r) : null; }
  if ((m = MIND_X.exec(s))) { const r = s.slice(m[0].length); if (IN_IT.test(r) && !/^(?:of|about|what|when|which|who|why|how|where|whether)\b/i.test(r)) return text(r.replace(AT_END, "")); }
  if ((m = REMEMBER.exec(s))) { const r = s.slice(m[0].length); return SAYS.test(r) ? text(r) : null; }
  return null;
}
// said the other way round, "check the angle next time": only what surely is something to do, and only when it is no order (doing.ts asks this last)
const AFTER = rx(`^${POLITE}(?:check|recheck|re-check|double[- ]check|look|dilate|don't|do not|measure|remeasure|refract|ask|discuss|talk|consider|try|examine|compare|avoid|skip|use|do gonio\\w*|remeasure)\\b.*[ ,]${NEXT}$`);
export function nextTimeLast(sentence: string): string | null {
  const s = sentence.replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ").trim(); if (/\?$/.test(s)) return null;
  const t = s.replace(/[\s.!]+$/, ""); return AFTER.test(t) && IN_IT.test(t) ? t.replace(AT_END, "").replace(rx(`^${POLITE}`), "") : null;
}

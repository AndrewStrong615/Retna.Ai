// "Remind me to check the angle again": a thought in the middle of the exam, kept until the patient leaves.
// It is the doctor's own words, word for word: not interpreted, not part of the note. It stands below the dictation and in the signing window, also after the
// doctor has left the visit and come back (useKept.ts), until "Done", the signature or the next day. Nothing here can ring at an hour or on another day, so the answer always says so instead of guessing whether that was meant:
// a first version refused "another day" by its words, and a reviewer got it wrong both ways ("call her on Monday" was kept, "tell her to start the drops tomorrow" refused).

import { nextTime } from "./next.ts";

const MIND = "(?:remind me|do(?:n't| not) (?:let me )?forget|i need (?:a )?reminder|(?:set|make|add|create|put)(?: me)? (?:a |another )?reminder|reminder(?= to\\b|:))";
// "Before she leaves, remind me to ...": the time in front of it belongs to it
const WHEN = "(?:before (?:she|he|they|the patient|i|we) \\w+(?: today)?|at the end(?: of (?:the|this) (?:visit|exam))?|(?:when|once|after|as soon as|in) [a-z' ]{2,30}?|later|tomorrow|today|tonight)";
const LEAD = new RegExp(`^(?:(?:ok(?:ay)?|and|also|so|hey|hi|please|oh|h?um+|hm+|uh+|well|just|then|now|no|yes|right|sorry|wait|actually|one more thing|chart|you can|i(?: would|'d) like you to|i (?:want|need) you to|(?:can|could|would|will) you)\\b[ ,.!]*)*(?:(${WHEN}),? (?:(?:please|can you|could you) )*)?(${MIND})\\b[ ,.]*`, "i");
const SOON = /\b(?:before (?:she|he|they|the patient|we|i) (?:leaves?|goe?s?|signs?|finish(?:es)?|checks? out|am done|are done|is done)|at the end|later|today)\b/i, ONES = "(?:she|he|they|the patient|this patient|we|i|you|it|there|that)";
/** "Remind me what the pressure was", "remind me about the laser" and "remind me of her history" ask for the record. */
const ASKS = new RegExp(`^(?:(?:again|please|quickly|also)[ ,]+)*(?:of\\b|(?:in |to |on |from |for )?(?:what|which|who|whom|whose|why|how|where|whether|if (?=(?:she|he|they|we|i) (?:ever|had|has|have|was|were|did|took|used)\\b))|when(?!.*\\bto [a-z])|when (?:did|was|were|had|has)\\b|that (?!${ONES}\\b)[a-z]+ (?:${ONES}|which|from|for|in|with)\\b|(?:the|her|his|their|last|any|all)\\b(?!.*\\bto [a-z]))`, "i");
const TIMED = /\b(?:tomorrow|tonight|later (?:this|on)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:next|every|each) (?:visit|appointment|time|week|month|year|day)|(?:this|end of the) (?:week|month|year|afternoon|evening|day)|follow[- ]?up|in (?:about |an?other )?(?:an?|half|\d+|one|two|three|four|five|six|ten|fifteen|twenty|thirty|\w+ty)\b(?! eyes?\b)|in the (?:morning|afternoon|evening|spring|summer|fall|autumn|winter)|from now|at (?:\d{1,2}\b(?! (?:mm|feet|degrees|o'clock position))|noon|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half past|quarter)|o'clock|on (?:the )?\d{1,2}(?:st|nd|rd|th)?|(?:in|on|by|until) (?:january|february|march|april|may|june|july|august|september|october|november|december)|when (?:she|he|they|the patient)(?:'s| is| are| comes?| returns?| gets?))\b/i;
const tidy = (s: string) => s.replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ").trim();

/** What is to be remembered, null when these words ask for no reminder. `timed`: they name a time or another day, so the answer says first that nothing will ring. `at`: where it begins in the words. */
export function reminder(s: string): { text: string; timed: boolean; at: number } | null {
  const t = tidy(s), m = LEAD.exec(t); if (!m || nextTime(t)) return null;      // words for the next visit are kept on the patient, not for today (next.ts)
  const mine = !!m[1] || !/^remind me$/i.test(m[2]), said = t.slice(m[0].length), rest = said.replace(/^(?:(?:please|also)[ ,]+)*/i, "");
  if (!mine && !said.startsWith(":") && (ASKS.test(rest) || (/^(?:(?:again|please)[ ,]+)*about\b/i.test(rest) && !SOON.test(rest)))) return null;
  const from = rest.replace(/^[:,\s]*(?:(?:to|about|that(?= ))\b[.,]?\s+)?/i, ""), text = from.replace(/[\s.?!,;:]+$/, "");
  if (!/[a-z]{2}/i.test(text) || /^(?:to|about|that|again|please|it)$/i.test(text)) return null;
  const all = m[1] ? `${m[1].toLowerCase()}, ${text}` : text; return { text: all, timed: TIMED.test(all), at: t.length - from.length };
}

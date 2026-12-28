// "Wrong chart", "wrong patient", "I dictated this in the wrong chart", "move this note to Maria Garcia": told to the assistant, it opens the list of visits the dictated words can go to
// (lib/encounter/useWrongChart.ts). Whole known wordings only, pure (e2e/assistant_unit.mjs); the server knows the same ones in a dictation (backend/app/wrong_chart.py _ASKED, _MOVE).
const WRONG = "(?:the |a )?wrong (?:chart|patient|visit|record|person|file|note|encounter)", ELSE = "(?:another|a different|the other|the next|the previous|someone else.?s|somebody else.?s)(?: (?:patient|person)(?:.?s)?)?(?: (?:chart|visit))?";
const THIS = "(?:this|that|it|these|those|all (?:of )?(?:this|that|it)|everything|my (?:words|dictation|note)|(?:this|that|the|these|those) (?:note|dictation|words|text|visit note))", INTO = "(?:in|into|on|onto|for|to|about|under)", IS = "(?: is| are|'s| was| were)";
const LEAD = "(?:(?:oops|oh|no|wait|sorry|stop|hold on|please|i think|help|my mistake)[\\s,.!]+)*", TAIL = "(?:[\\s,]*(?:sorry|oops|i think|i guess|by mistake|by accident|please))*", WORD = "\\p{L}(?:[\\p{L}.-]|'(?!s\\b))*", NAME = `((?:(?:mr|mrs|ms|miss|mx)\\.? )?${WORD}(?: ${WORD}){0,3}?)`;
const whole = (s: string) => new RegExp(`^${LEAD}(?:${s})${TAIL}$`, "iu");
const ASKED = [whole(WRONG), whole(`(?:${THIS}${IS}|i(?:'m| am| was)(?: in| on)?|we(?:'re| are)(?: in| on)?|i have|i(?:'ve| have) got|i(?:'ve| have)? (?:opened|picked)|you have|(?:you(?:'re| are))(?: in| on)?) ${WRONG}`),
  whole(`i(?:'ve| have| was)? (?:just )?(?:been )?(?:dictated|dictating|said|recorded|wrote|put|entered|talking|typed)(?: ${THIS})? ${INTO} (?:${WRONG}|${ELSE})`),
  whole(`${THIS}${IS}?(?: (?:all|dictated|recorded|meant|written|put|entered|said|went|goes))* ${INTO} (?:${WRONG}|${ELSE})`), whole(`${THIS} belongs? ${INTO} ${ELSE}`),
  whole("(?:this|that|it) ?(?:is|'s)?(?: not|n't) (?:the |my )?(?:right|correct) (?:chart|patient|visit|record|person)"), whole("not (?:the )?(?:right|correct) (?:chart|patient|visit)"),
  whole(`(?:move|transfer|put|copy|send) ${THIS}(?: over)? ${INTO} (?:${ELSE}|the (?:right|correct) (?:chart|patient|visit)|(?:his|her|their|the right person.?s) chart)`), whole(`(?:move|transfer) ${THIS}`), whole("(?:is|am i in|are we in) (?:this )?the (?:right|correct) (?:chart|patient)")];
const TO = new RegExp(`^${LEAD}(?:move|transfer|put|copy|send) ${THIS}(?: over)? (?:in|into|on|onto|to|under) ${NAME}(?:'s (?:chart|visit|record|note))?${TAIL}$`, "iu");
const FOR = new RegExp(`^${LEAD}${THIS} belongs? (?:to|in|on|under) ${NAME}(?:'s (?:chart|visit|record|note))?${TAIL}$`, "iu");
const NOBODY = /\b(?:the|my|a|an|front desk|plan|note|assessment|exam|chart|visit|list|patient|doctor|dr|pharmacy|lab|insurer|insurance|staff|tech(?:nician)?|billing|pcp|primary care|room|eye|today|tomorrow|next|last|her|him|his|them|draft|trash|file|top|bottom|end)\b/i;

/** Does it ask for that? The name of the patient that was said with it, "" without one, null: something else. */
export function wrongChart(text: string): string | null {
  const t = text.replace(/’/g, "'").replace(/\s+/g, " ").trim().replace(/[\s.!?]+$/, "");
  if (!t || t.length > 160) return null;
  if (ASKED.some((r) => r.test(t))) return "";
  const m = TO.exec(t) ?? FOR.exec(t);
  return m && !NOBODY.test(m[1]) && (/\p{Lu}/u.test(m[1]) || /^(?:mr|mrs|ms|miss|mx)\b/i.test(m[1])) ? m[1] : null;
}

// "Wrong chart", "wrong patient", "I dictated this in the wrong chart", "move this note to Maria Garcia": told to the assistant, it opens the list of visits the dictated words can go to
// (lib/encounter/useWrongChart.ts). Whole known wordings only, pure (e2e/assistant_unit.mjs); the server knows the same ones in a dictation (backend/app/wrong_chart.py _ASKED, _MOVE).
// "Put this under Cornea", "Send it to Epic", "Move that to the next visit" are none: only "move" and "transfer" move a visit, and only to a person.
const WRONG = "(?:the |a )?wrong (?:chart|patient|record|person)(?:.?s.? (?:chart|record))?", SOMEBODY = "(?:someone|somebody) else(?:.?s)?", ELSE = `(?:(?:another|a different) (?:patient|person)(?:.?s)?(?: (?:chart|visit))?|(?:another|a different) chart|${SOMEBODY}(?: (?:chart|visit))?)`;
const NOTE = "(?:(?:my|this|that|the|these|those|all my) (?:notes?|dictation|words|text|visit note)|what i (?:just )?(?:said|dictated)|the last part)", THIS = `(?:this|that|it|these|those|all (?:of )?(?:this|that|it)|everything|${NOTE})`, INTO = "(?:in|into|on|onto|for|to|under)", IS = "(?: is| are|'s| was| were| should be| should go| goes| belongs?)";
const LEAD = "(?:(?:oops|oh|ah|no|wait|sorry|stop|hold on|hang on|shoot|darn|damn|please|i think|help|my mistake|(?:scratch|ignore|delete) (?:that|this))[\\s,.!]+)*", TAIL = "(?:[\\s,]*(?:sorry|oops|i think|i guess|by mistake|by accident|please))*";
const CAN = "(?:(?:can|could|would) you (?:please )?|i (?:want|need|have) to |i'd like to |let's |please )?", MOVE = `${CAN}(?:move|transfer) `;
const whole = (s: string) => new RegExp(`^${LEAD}(?:${s})${TAIL}$`, "iu");
const ASKED = [whole(WRONG), whole(`(?:(?:this|that|it)${IS}|i(?:'m| am| was)(?: in| on)?|we(?:'re| are)(?: in| on)?|i have|i(?:'ve| have) got|i(?:'ve| have)? (?:opened|picked|clicked|clicked on|selected)|you have|(?:you(?:'re| are))(?: in| on)?) ${WRONG}`),
  whole(`i(?:'m| am|'ve| have| was)? (?:just )?(?:been )?(?:dictated|dictating|recorded|wrote|put|entered|typed)(?: ${THIS})? ${INTO} (?:${WRONG}|${ELSE})`), whole(`i(?: have|'ve)? (?:just )?(?:said|put) ${THIS} (?:in|into) (?:${WRONG}|${ELSE})`),
  whole(`${THIS} (?:was|were)(?: all| meant)? for the (?:other|previous) patient`), whole(`${THIS}${IS}?(?: (?:all|dictated|recorded|meant|written|put|entered|said|went|goes))* ${INTO} (?:${WRONG}|${ELSE})`), whole(`(?:this|that|it)(?: is|'s) ${SOMEBODY} chart`),
  whole("(?:(?:this|that|it) ?(?:is|'s) not|(?:this|that|it) isn't|it's not) (?:the |my )?(?:right|correct) (?:chart|patient|record)"), whole("(?:this|that|it) (?:isn't|is not) \\p{L}[\\p{L}'-]*(?: \\p{L}[\\p{L}'-]*)?'s (?:chart|visit)"), whole("not (?:the )?(?:right|correct) (?:chart|patient)"),
  whole(`${MOVE}${THIS}(?: over)? ${INTO} (?:${ELSE}|the (?:next|other|previous) patient(?:'?s (?:chart|visit))?|the (?:right|correct) (?:chart|patient|visit)|the right person.?s chart)`), whole(`${MOVE}${NOTE}`)];
const WORD = "\\p{L}(?:[\\p{L}-]|'(?!s\\b))*", TITLE = "(?:(?:mr|mrs|ms|miss|mx)\\.? )", NAME = `(?<name>${TITLE}?(?:\\p{L}\\.? )?${WORD}(?: ${WORD}){0,3}?)`, CHART = "(?<chart>'s (?:chart|visit|record|note))?";
const TO = [whole(`${MOVE}(?:(?<note>${NOTE})|${THIS})(?: over)? (?:in|into|on|onto|to|under) ${NAME}${CHART}`), whole(`(?:(?<note>${NOTE})|${THIS})${IS}(?: (?:all|meant))? (?:to|in|on|under|for) ${NAME}${CHART}`), whole(`${CAN}put ${THIS} (?:in|into) ${NAME}(?<chart>'s (?:chart|visit|record))`)];
// words that are nobody's name: places in a note, days, programs, drugs of the day
const NOBODY = /\b(?:the|my|a|an|and|or|front|desk|plan|notes?|assessment|exam|chart|visit|list|patients?|doctor|dr|pharmacy|labs?|insurers?|insurance|staff|tech(?:nician)?|billing|pcp|primary|care|rooms?|eyes?|today|tomorrow|next|last|her|him|his|them|their|its|draft|trash|files?|top|bottom|end|history|hpi|social|family|past|medical|surgical|review|systems|section|impression|diagnosis|recommendations?|vision|cornea|lens|macula|retina|lids|iris|pupils?|od|os|ou|left|right|both|clinic|hospital|center|street|cross|comp|epic|mychart|clipboard|english|spanish|friday|monday|tuesday|wednesday|thursday|saturday|sunday|january|february|march|april|may|june|july|august|september|october|november|december|now|later|other|different|wrong|correct|this|that|it|somebody|someone|everybody|else|sure|good|fine|okay|ok|surgery|injections?|laser|imaging|pathology|testing|follow|up)\b/iu;

/** One sentence: the name that was said with it, "" without one, null: something else. */
function one(t: string): string | null {
  if (ASKED.some((r) => r.test(t))) return "";
  for (const r of TO) {
    const g = r.exec(t)?.groups;
    if (!g) continue;
    const titled = new RegExp(`^${TITLE}`, "iu").test(g.name), words = g.name.split(" "), proper = words.every((w) => /^\p{Lu}/u.test(w) || /^(?:de|del|la|las|los|van|von|der|den|bin|al|el|da|di|du|dos)$/.test(w));
    if (titled ? words.length > 1 : !NOBODY.test(g.name) && (words.length > 1 && proper || g.chart || g.note && r === TO[0])) return g.name;
  }
  return null;
}

/** Does it ask for that? The name of the patient that was said with it, "" without one, null: something else. Every sentence of it must: "Move this to Mrs. Garcia. Macula flat." holds a finding. */
export function wrongChart(text: string): string | null {
  if (text.length > 400) return null;
  const t = text.replace(/’/g, "'").replace(/\s+/g, " ").trim();
  if (!t || t.length > 160) return null;
  const said = t.split(/(?<!\b(?:mr|mrs|ms|mx|\p{L}))[.!?]+(?:\s|$)|,\s(?=(?:(?:can|could) you )?(?:please )?(?:move|transfer) )/iu).map((x) => x.replace(/[\s.,!?]+$/, "").trim()).filter(Boolean).map(one);
  return !said.length || said.includes(null) ? null : said.find((x) => x) ?? "";
}

// The speech engine writes the right words in an odd form: "nerve point, 3", "OS2 plus", "lensod3", "both eyes, assessment, dry eye". The checks on the server read
// numbers, eyes and headings, so 14 visits that raised 2 questions when typed raised 23 when spoken. This tidies the FORM of one new passage before it is shown.
// It moves signs, spaces and capitals and writes a number the usual way. It never changes, adds or drops a word, a value, an eye or a drug (e2e/speech_unit.mjs holds
// it to that). Every rule lists the places it may touch; anywhere else the words stay as heard: that costs a question, a wrong tidy could cost a finding.
// Tried and taken out: a full stop before every eye structure in a run of commas. "Right eye, cornea clear, macula flat, left eye, ..." then gave a finding to the
// other eye, "order OCT, macula both eyes" lost its eye, "except, macula ..." its exception; it saved 1 question in 20. Do not bring it back. The same for one behind the two pressures: it hid "sorry, 28 right".

const EYE = "O[DSU]\\b|(?:right|left|both) eyes?\\b|right\\b|left\\b|both\\b", DIGIT = "zero one two three four five six seven eight nine".split(" "), ONE = `\\d|${DIGIT.slice(1).join("|")}`;
const num = (s: string) => { const i = DIGIT.indexOf(s.toLowerCase()); return i < 0 ? s : String(i); }, big = (s: string) => s[0].toUpperCase() + s.slice(1), re = (s: string) => new RegExp(s, "gi");

// ---- eyes: "O-D" -> "OD"; "lensod3", "ACOD trace", "NSOU" -> "lens OD 3", "AC OD trace", "NS OU"; "OS2 plus" -> "OS 2 plus"; "OS-0.7 cup" -> "OS 0.7 cup" (any other "-" may be a minus)
const SPELT = /\bO-([DSU])\b/g, GLUED = /\b(corneas?|conjunctiva|iris|lense?|vitreous|macula|retina|periphery|optic nerve)-?(O[DSU])(?=\d|\b)/gi, SHORT = /\b(AC|IOL|NS)-?(O[DSU])(?=\d|\b)/g, TIED = /\b(O[DSU])(?:(?=\d)|-(?=0?\.\d cup))/gi;

// ---- two words run together, both spelled right: "lidsnormal", "conjunctivatrace", "nomacular". None of these pairs is a word of its own
const PAIR = /\b(corneas?|conjunctiva|macula|lens|lids?|iris|retina|vitreous|periphery|nerves?|pupils)(normal|clear|flat|quiet|white|trace|scrubs)\b|\b(no|wet)(guttata|macular|maculopathy|drusen|edema|neovascularization|hemorrhages?|tears?|fluid)\b/gi;

// ---- cups. What may stand behind the number, else it may count something ("point, 2 cotton wool spots", "point three five", "point 3 mm")
const NEXT = `(?=[.,;]?$|[.,;] |-(?:pink|sharp)| (?:(?:${EYE})|cup|pink|sharp|healthy|normal|unchanged|stable|rims?|macula|vessels|with\\b|no\\b|in the|on the|and (?!a\\b|${ONE}\\b)))`;
// "optic nerve point 3", "nerve-point-three", "0.6 right, point 7 left": between the nerve, or the last cup, and the number only words that belong to a cup
const BETWEEN = `(?:[ ,-]+(?:cups?|cupping|to disc|ratio|is|are|and|healthy|normal|pink|sharp|in the|on the|${EYE}))*`;
const CUP = re(`(\\b(?:nerves?|discs?|cups?|ratio)${BETWEEN}|\\b0\\.\\d${BETWEEN}(?=[ ,]))([ ,-]+)(?:zero )?point,?[ -](${ONE})(?!\\d)${NEXT}`);
// "OS.7 cup", "0.8 with inferior notch, OS.5.", "discs.2 both eyes": one digit only ("OD.15" is a pressure), again only cup words in between ("disc edema OD.2" is a grade)
const NOTCH = BETWEEN.replace("cups?|", "cups?|with|inferior|superior|temporal|notch|thinning|rim|pallor|O[DSU]\\.\\d|\\.\\d|0\\.\\d|");
const CUP_DOT = re(`(?<=\\b(?:O[DSU]|d))\\.(?=\\d c[uo]p\\b)|(?<=\\b(?:nerves?|discs?|cups?|0\\.\\d)${NOTCH})\\.(?=\\d(?!\\d)${NEXT})`);

// ---- " .3 both eyes" -> " 0.3 both eyes", never behind a number ("minus 2 .25")
const DOT = re(`(?<=[a-z],? )(?<!\\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|\\w+teen|\\w+ty|hundred|point),? )\\.(?=\\d(?!\\d)${NEXT})`);
// "timolol.5%", "timolol .5 percent" -> "timolol 0.5%". Only drugs never sold at ten times that strength: "dorzolamide.2%" is 2%, "vancomycin.5%" 5%; "latanoprost.50% of doses" ends a sentence
const DOSE = /\b(timolol|timoptic|istalol|betaxolol|levobunolol|latanoprost|xalatan|bimatoprost|lumigan|brimonidine|alphagan|cyclosporine|restasis|loteprednol|lotemax|ketorolac|moxifloxacin|vigamox|atropine|difluprednate|durezol)(?:\.| \.)(?=(?:5|25|05|005|01|03|15) ?(?:%|percent\b)(?! of\b))|\b(brimonidine|alphagan)(?:\.| \.)(?=[12] ?(?:%|percent\b)(?! of\b))/gi;

// ---- ", assessment, dry eye" -> ". Assessment: dry eye". A full stop cuts what stands before it off what follows. So never where that takes the only eye away ("right eye has an ulcer, plan,
// refer to cornea"), in a visit dictated eye by eye, in a correction, a condition or talk, behind a bare eye, time or doubt, or in a piece that goes on mid-sentence
const HEAD = /(^|[.;?!] |, )(assessment|impression|plan)[,.:](?: (?!(?:and|or|assessment|impression|plan|risks?|benefits?|options|alternatives|through)\b)|$)/gi;
const ANY = /\b(?:O[DSU]|right(?! (?:away|now|after|before|at|then)\b)|left(?! (?:over|off|open)\b)|both(?= (?:eyes?|sides?|lids?|upper|lower)\b))\b/i, TALK = new RegExp("\\b(?:if|depending|pending|awaiting|waiting|wait|sorry|actually|correct\\w*|scratch|strike|i mean|meant|make (?:that|it)|rather|instead|mistake|oops|excuse me|low vision|unless|when|whether|until|once|should|were the"
  + "|as (?:long|soon) as|assuming|provided|in case|in the event|with any|only with|per|discuss\\w*|review\\w*|explain\\w*|went over|go over|talk\\w*|agree\\w*|options|risks|refer\\w*|outside|says|said|wrote|told|insurance|dr|\\w+'s|records?|report|chart|copied)\\b"
  + "|, (?:no|not|but|except|only)$|\\b(?:last|previous|prior|old|earlier|next|following) (?:visit|note|exam|time|year|month|week)\\b", "i");
const OWN = /^[^,]*(?:, (?:the )?(?:O[DSU]|(?:right|left|both) eyes?)(?=,|$))?/i;   // "wet macular degeneration, left eye"; not ", left eye normal"
const EXAM = /\b(?:assessment|impression|eyes?|O[DSU]|AC|IOL|OCT|lids?|conjunctiva|corneas?|chambers?|angles?|iris|lens(?:es)?|vitreous|maculas?|nerves?|discs?|cups?|vessels|periphery|retinas?|pressures?)\b/i;
const LOOSE = /(?:^|, )(?:(?:in|at|on|by|for|from|after|before|next|then|now)\b[^,]*|(?:the )?(?:O[DS]|right|left)(?: eye)?|(?:family |past )?history|rule out|possibl[ey]|probabl[ey]|suspect\w*|previously|yesterday)$|^(?:both eyes|OU)$/i;
const BY_EYE = /(?:^|[.;,] )(?:(?:for|in|on|and|now|then) )*(?:the )?(?:O[DS]|(?:right|left) eye),? (?:assessment|impression|plan)[,.:]|\b(assessment|impression|plan)[,.:] .*\b\1[,.:](?= |$)/i;
const heads = (text: string, goesOn = false) => BY_EYE.test(text) ? text : text.replace(HEAD, (all, before: string, h: string, at: number) => {
  const said = text.slice(0, at).replace(/\b(Dr|Mr|Mrs|Ms|vs)\./g, "$1 "), from = said.search(/[^.;?!]*(?:\.\d[^.;?!]*)*$/), sentence = said.slice(from).trim();
  if (before === ", ") {
    const next = text.slice(at + all.length).split(/[.;?!](?!\d)|\b(?:assessment|impression|plan)[,.:]/i)[0].match(OWN)![0];
    // whose eye is it? An eye named in front must be named again with what follows, or it stays one sentence. (Heard as "..., plan. Lid scrubs" the cut is there already.)
    const lost = !/\.\s*$/.test(all) && ANY.test(sentence) && !ANY.test(next);
    if (!EXAM.test(said) || lost || (!from && (goesOn || /^[a-z]/.test(text))) || TALK.test(sentence) || LOOSE.test(sentence) || /(?:assessment|impression|plan)$/i.test(sentence)) return all;
  } else if (!before && /^[a-z]/.test(h)) return all;
  return `${before ? ". " : ""}${big(h)}: `;
}).trimEnd();

const again = (t: string, rule: (t: string) => string): string => { const next = rule(t); return next === t ? t : again(next, rule); };   // one tidied cup or heading shows the next

export const RULES: [string, (t: string, goesOn?: boolean) => string][] = [
  ["pair", (t) => t.replace(PAIR, (_, a, b, c, d) => (a ? `${a} ${b}` : `${c} ${d}`))],
  ["eyes", (t) => t.replace(SPELT, "O$1").replace(GLUED, (_, part, eye) => `${part} ${eye.toUpperCase()}`).replace(SHORT, "$1 $2").replace(TIED, (_, eye) => `${eye.toUpperCase()} `)],
  ["dot", (t) => t.replace(DOSE, (_, a, b) => `${a ?? b} 0.`).replace(CUP_DOT, " 0.").replace(DOT, "0.")],
  ["cup", (t) => again(t, (x) => x.replace(CUP, (_, before, gap, n) => `${before}${gap === "-" ? " " : gap}0.${num(n)}`))],
  ["head", (t, goesOn) => again(t, (x) => heads(x, goesOn))],
];
/** One new passage of dictation, tidied. `goesOn`: the passage before it did not end its sentence, so an eye named there may still count here. */
export const tidy = (text: string, goesOn = false): string => RULES.reduce((t, [, rule]) => rule(t, goesOn), text);

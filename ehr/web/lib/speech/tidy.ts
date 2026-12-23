// The speech engine writes the right words in an odd form: "nerve point, 3", "OS2 plus", "lensod3", "both eyes, assessment, dry eye". The checks on the server read
// numbers, eyes and headings, so 14 visits that raised 2 questions when typed raised 23 when spoken. This tidies the FORM of one new passage before it is shown.
// It moves signs, spaces and capitals and writes a number the usual way. It never changes, adds or drops a word, a value, an eye or a drug (e2e/speech_unit.mjs holds
// it to that). Every rule lists the places it may touch; anywhere else the words stay as heard: that costs a question, a wrong tidy could cost a finding.
// Tried and taken out: a full stop before every eye structure in a run of commas. "Right eye, cornea clear, macula flat, left eye, ..." then gave a finding to the
// other eye, "order OCT, macula both eyes" lost its eye, "except, macula ..." its exception; it saved 1 question in 20. Do not bring it back.
import { DRUGS } from "./names.ts";

const EYE = "O[DSU]\\b|(?:right|left|both) eyes?\\b|right\\b|left\\b|both\\b", DIGIT = "zero one two three four five six seven eight nine".split(" "), ONE = `\\d|${DIGIT.slice(1).join("|")}`;
const num = (s: string) => { const i = DIGIT.indexOf(s.toLowerCase()); return i < 0 ? s : String(i); }, big = (s: string) => s[0].toUpperCase() + s.slice(1), re = (s: string) => new RegExp(s, "gi");

// ---- eyes: "O-D" -> "OD"; "lensod3", "ACOD trace", "NSOU" -> "lens OD 3", "AC OD trace", "NS OU"; "OS2 plus" -> "OS 2 plus"; "OS-0.7 cup" -> "OS 0.7 cup" (any other "-" may be a minus)
const SPELT = /\bO-([DSU])\b/g, GLUED = /\b(corneas?|iris|lense?|vitreous|macula|optic nerve)-?(O[DSU])(?=\d|\b)/gi, SHORT = /\b(AC|IOL|NS)-?(O[DSU])(?=\d|\b)/g, TIED = /\b(O[DSU])(?:(?=\d)|-(?=0?\.\d cup))/gi;

// ---- cups. What may stand behind the number, else it may count something ("point, 2 cotton wool spots", "point three five", "point 3 mm")
const NEXT = `(?=[.,;]?$|[.,;] |-(?:pink|sharp)| (?:(?:${EYE})|cup|pink|sharp|healthy|normal|unchanged|stable|rims?|macula|vessels|with\\b|no\\b|in the|on the|and (?!a\\b|${ONE}\\b)))`;
// "optic nerve point 3", "nerve-point-three", "0.6 right, point 7 left": between the nerve, or the last cup, and the number only words that belong to a cup
const BETWEEN = `(?:[ ,-]+(?:cups?|cupping|to disc|ratio|is|are|and|healthy|normal|pink|sharp|in the|on the|${EYE}))*`;
const CUP = re(`(\\b(?:nerves?|discs?|cups?|ratio)${BETWEEN}|\\b0\\.\\d${BETWEEN}(?=[ ,]))([ ,-]+)(?:zero )?point,?[ -](${ONE})(?!\\d)${NEXT}`);
// "OS.7 cup", "0.8 with inferior notch, OS.5.", "discs.2 both eyes": one digit only ("OD.15" is a pressure), and nothing else spoken of in between
const CUP_DOT = re(`(?<=\\b(?:O[DSU]|d))\\.(?=\\d c[uo]p\\b)|(?<=\\b(?:nerves?|discs?|cups?|\\.\\d)(?:\\b(?:(?!\\b(?:lens|cornea|macula|vitreous|pressures?|vision|return|follow)\\b)[^.;]|\\.\\d){0,40}\\b(?:O[DSU]|d))?)\\.(?=\\d(?!\\d)${NEXT})`);

// ---- " .3 both eyes" -> " 0.3 both eyes", never behind a number ("minus 2 .25"); "timolol.5%" -> "timolol 0.5%", only behind a drug
const DOT = /(?<=[a-z],? )(?<!\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|\w+teen|\w+ty|hundred|point),? )\.(?=\d)(?!\d+ ?(?:plus|\+))/gi, DOSE = /([a-z]+)\.(?=\d+ ?(?:%|percent\b))/gi;
const drug = (w: string) => DRUGS.some((d) => w.toLowerCase().includes(d.toLowerCase()));

// ---- ", assessment, dry eye" -> ". Assessment: dry eye". Not in a list of things talked about, under an "if", in somebody's earlier note, or where a sentence ends ("... the | plan. She agrees")
const HEAD = /(^|[.;?!] |, )(assessment|impression|plan)[,.:](?: (?!(?:and|or|assessment|impression|plan|risks?|benefits?|options|alternatives|through)\b)|$)/gi;
const TALK = /\b(?:if|depending|pending|awaiting|waiting|wait|sorry|actually|low vision|unless|when|whether|until|once|discuss\w*|review\w*|explain\w*|went over|go over|talk\w*|agree\w*|options|risks?|refer\w*|outside|says|said|wrote|insurance)\b|(?:^|, )(?:at |on |in )?(?:the |her |his |their )?(?:last|previous|prior|old|earlier) (?:visit|note|exam|time|year|month|week)\b/i;
const heads = (text: string) => text.replace(HEAD, (all, before: string, h: string, at: number) => {
  const said = text.slice(0, at), sentence = said.slice(said.search(/[^.;?!]*(?:\.\d[^.;?!]*)*$/));
  return (before === ", " && TALK.test(sentence)) || (!before && /^[a-z]+\./.test(all)) ? all : `${before ? ". " : ""}${big(h)}: `;
}).trimEnd();

// ---- "pressure 14 right, 15 left, angles open, ... lens 1 plus": a full stop behind the two pressures, or the 1 is read as a pressure too. Not when something is corrected later.
const PRESSURE = /(\b(?:pressures?|IOP)\b[^.;\d]{0,20}\d{1,2} (?:(?:on|in) the )?(?:right|OD)(?: eye)?,? (?:and )?\d{1,2} (?:(?:on|in) the )?(?:left|OS)(?: eye)?), (?=(?:angles?|gonioscopy|lids?|conjunctiva|cornea|anterior chamber) )(?![^.;]*\b(?:sorry|actually|correction|correct|mean|meant|misspoke|mistake|wait|rather|instead|make that|scratch|strike|other way|swap\w*|revers\w*|last|ago|yesterday)\b)([a-z])/gi;

export const RULES: [string, (t: string) => string][] = [
  ["eyes", (t) => t.replace(SPELT, "O$1").replace(GLUED, (_, part, eye) => `${part} ${eye.toUpperCase()}`).replace(SHORT, "$1 $2").replace(TIED, (_, eye) => `${eye.toUpperCase()} `)],
  ["dot", (t) => t.replace(DOSE, (all, w) => (drug(w) ? `${w} 0.` : all)).replace(CUP_DOT, " 0.").replace(DOT, "0.")],
  ["cup", (t) => { for (let was = ""; was !== t;) { was = t; t = t.replace(CUP, (_, before, gap, n) => `${before}${gap === "-" ? " " : gap}0.${num(n)}`); } return t; }],
  ["head", heads],
  ["pressure", (t) => t.replace(PRESSURE, (_, said, next) => `${said}. ${next.toUpperCase()}`)],
];
/** One new passage of dictation, tidied. */
export const tidy = (text: string): string => RULES.reduce((t, [, rule]) => rule(t), text);

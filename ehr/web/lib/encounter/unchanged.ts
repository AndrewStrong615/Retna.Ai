// "Same as last time", on the screen: the drops of the medication list written out in the plan. What the last exam may give today's note is
// the server's to say (backend/app/unchanged.py); nothing here files anything without a press.
type Med = { name: string; eye?: string | null; sig?: string | null };
// Whole wordings only, nothing in front of "drops" that narrows them: "same glaucoma drops" are not all of them.
const SAME = /\b(?:(?:continue|keep|same|stay on|continue with)(?: (?:using|taking|on|with))?(?: (?:all|her|his|the|their|same|current|present|existing|home))*|(?:current|present|existing)) (?:eye ?)?(drops|medications?|meds|medicines)\b(?! (?:from|by|that|which|except|but|only|in the|for)\b)/i;
// A plan that changes a drug anywhere is written by the physician: a line that lists every drop would speak against it.
const CHANGES = /\b(?:stop\w*|discontinu\w*|d\/?c|hold|held|holding|switch\w*|chang\w+|replac\w+|instead|taper\w*|reduc\w+|increas\w+|decreas\w+|start\w*|add(?:ed|ing)?|restart\w*|resum\w+|no longer|no more)\b/i;
const HEDGED = /\b(?:except\w*|but|only|off|not|don't|unless|if|until|when)\b/i;                  // beside the words themselves
const NO_CHANGE = /\b(?:no|without) (?:\w+ )?changes?\b/gi;
const EYES: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const line = (m: Med) => [m.name.trim(), m.eye && EYES[m.eye] && !new RegExp(EYES[m.eye], "i").test(`${m.name} ${m.sig}`) ? EYES[m.eye] : "", (m.sig ?? "").trim()].filter(Boolean).join(" ").replace(/[.;\s]+$/, "");

/** The drops on file, when the plan says "same drops" and nothing else about them: the words to write behind it, and the plan with them. null = nothing to offer. */
export function sameDrops(plan: string | null | undefined, meds: Med[] | undefined): { list: string[]; plan: string } | null {
  const said = plan ?? "", m = SAME.exec(said);
  if (!m) return null;
  const own = said.slice(said.slice(0, m.index).search(/[^.;\n]*$/)).split(/[.;\n]/)[0];
  if (CHANGES.test(said.replace(NO_CHANGE, " ")) || HEDGED.test(own)) return null;
  const drops = m[1].toLowerCase() === "drops", mine = (meds ?? []).filter((x) => !drops || (x.eye && x.eye !== "NA"));
  if (!mine.length || mine.some((x) => said.toLowerCase().includes(x.name.trim().toLowerCase().split(/\s+/)[0]))) return null;      // named already
  const list = mine.map(line), at = m.index + m[0].length;
  return { list, plan: `${said.slice(0, at)} (${list.join("; ")})${said.slice(at)}` };
}

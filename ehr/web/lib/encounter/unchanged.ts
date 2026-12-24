// "Same as last time", on the screen: the drops of the medication list written out in the plan. What the last exam may give today's note is
// the server's to say (backend/app/unchanged.py); nothing here files anything without a press.
type Med = { name: string; eye?: string | null; sig?: string | null };
// Whole wordings only, in a plan of which every other part is surely about something else. A first version listed what speaks against it, and a reviewer walked
// past that list ("Continue drops right eye", "Allergic to current drops", "Same drops as her sister"): add wordings, never relax this.
const SAME = /^(?:(?:plan|and|then|so|okay|ok|we|she|he|patient|will|to|should|please|i)\b[:,]? ?)*(?:(?:continue|keep|stay on|remain on)(?: (?:with|using|taking|on))?(?: all)?(?: (?:of|the|her|his|their))*(?: (?:same|current|present|existing))?|(?:the |all )?same) (?:eye ?)?(drops|medications?|meds|medicines)(?: (?:as before|unchanged|as is|for now|without changes?|with no changes?))?$/i;
const OTHER = /^(?:(?:and|then|also) )*(?:return|follow|re-?check|rtc|see (?:me|us|her|him)|come back|repeat|(?:macular? |macula |nerve )?oct|visual fields?|fields?|(?:fundus |disc |optic nerve )?photos?|gonioscopy|dilat\w+|no changes?|good control|(?:discussed|reviewed) (?:the )?(?:importance|findings|results|risks)|precautions|call (?:if|with|for)|in \d)\b/i;
const A_DRUG = /\b(?:drops?|gtts?|medic\w*|meds|steroids?|beta|blockers?|agents?|daily|twice|times a day|bedtime|nightly|tablets?|start|stop\w*|switch\w*|add|adding|hold|restart|taper\w*|refills?|off|on|without|instead)\b/i;
const AGAINST = /\b(?:stop\w*|discontinu\w*|switch\w*|intoleran\w*|allerg\w*|side effects?|chang(?:e|ed|ing) (?:drops|medications?|meds|therapy|treatment)|new drops?|hold|off)\b/i;      // in the assessment
const A_COURSE = /\b(?:for|until|then|x ?\d|weeks?|months?|if|recheck|return|call|stop\w*|taper\w*|except)\b/i;      // directions that end or change by themselves are for today's plan to say
const NO_DROP = /\b(?:mg|mcg|tablets?|capsules?|pills?|by mouth|oral(?:ly)?|po|vitamins?|areds\w*|supplements?)\b/i;      // a line without an eye that is surely no drop; any other one may be a drop whose eye nobody wrote down
const EYES: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const line = (m: Med) => [m.name.trim(), m.eye && EYES[m.eye] && !new RegExp(EYES[m.eye], "i").test(`${m.name} ${m.sig}`) ? EYES[m.eye] : "", (m.sig ?? "").trim()].filter(Boolean).join(" ").replace(/[.;\s]+$/, "");

/** The drops on file, when the plan says "same drops" and nothing else about them: the words to write behind it, and the plan with them. null = nothing to offer.
    today: the prescriptions of this note (any: the physician has said it in full); assessment: its words. */
export function sameDrops(plan: string | null | undefined, meds: Med[] | undefined, today: unknown[] = [], assessment: string | null | undefined = ""): { list: string[]; plan: string } | null {
  const said = plan ?? "";
  if (!said || today.length || AGAINST.test(assessment ?? "")) return null;
  let at = 0, end = -1, drops = true;
  for (const part of said.split(/([.;\n]+(?=\s|$)|,)/)) {
    const words = part.trim(), m = SAME.exec(words);
    if (m && end >= 0) return null;                                       // said twice, perhaps corrected
    if (m) { end = at + part.trimEnd().length; drops = m[1].toLowerCase() === "drops"; }
    else if (words && !/^[.,;\n]+$/.test(words) && (!OTHER.test(words) || A_DRUG.test(words.replace(/\bcall (?:if|with|for)\b.*/i, " ")))) return null;
    at += part.length;
  }
  if (end < 0) return null;
  const mine = (meds ?? []).filter((x) => !(drops && x.eye === "NA" && NO_DROP.test(`${x.name} ${x.sig}`)));
  if (!mine.length || mine.some((x) => drops && !(x.eye && EYES[x.eye]) || !(x.sig ?? "").trim() || A_COURSE.test(x.sig ?? ""))) return null;      // which eye or how often is not on file, or it ends by itself
  const list = mine.map(line);
  return { list, plan: `${said.slice(0, end)} (${list.join("; ")})${said.slice(end)}` };
}

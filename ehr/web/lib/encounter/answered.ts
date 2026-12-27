// Which question of the review the press on a correction has answered. The change itself may raise one ("the dictation never says 3 months"): the press answers it, but only a
// question that was not there before, or the one about words that stand in no note and were now taken out on purpose. No imports that run, so e2e/assistant_unit.mjs reads it as it is.
import type { Fix } from "./adapter";
import type { ServerReview } from "./drafts";
type Item = ServerReview["items"][number];

/** The eyes a text names: "OD", "OS", "OU" or "". */
const eyesOf = (t: string) => {
  const both = /\b(?:both|OU|bilateral)\b/i.test(t), od = both || /\b(?:right|OD)\b/i.test(t), os = both || /\b(?:left|OS)\b/i.test(t);
  return od && os ? "OU" : od ? "OD" : os ? "OS" : "";
};

export function answered(f: Pick<Fix, "settles" | "was">, i: Item, was: Item[]): boolean {
  if (!i.blocking || i.kind === "alert" || !i.field || !i.actions.includes("correct") || i.code === "exam_vs_assessment" || /: a stopped |to be replaced was/.test(i.message)) return false;
  // "field" is the question about that field; 'orders[|OCT macula' the one that quotes this title
  const about = f.settles.some((s) => { const [p, must] = s.split("|"); return must ? i.field!.startsWith(p) && i.message.includes(`"${must}"`) : i.field === p || i.field === `${p}]` || i.field!.startsWith(`${p}#`); });
  if (!about) return false;
  const lost = /does not say (.*?) as dictated/.exec(i.message)?.[1];
  if (lost && !f.settles.includes(lost)) return false;
  // Dictated words the note lacks: only if they speak of this very line. Words about the other eye, or two sentences at once, stay the physician's, whether the question is new or not
  const eyes = eyesOf(i.message), mine = (i.message.match(/"[^"]+"/g) ?? []).length < 2 && (!eyes || eyes === eyesOf(f.was));
  if (i.code === "not_in_draft" && !mine) return false;
  if (!was.some((x) => x.item_id === i.item_id || x.message === i.message)) return true;
  return i.code === "not_in_draft" && i.field !== "follow_up";      // it was there before the press; one about a return visit stays as well
}

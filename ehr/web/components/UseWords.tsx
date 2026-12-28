import { dateWords } from "@/lib/time";

/** The patient's own words on a line of the medication list (migration 062): not used now, or used differently. Stands wherever the line stands; the same words as told_meds.used() on the server. */
export function UseWords({ m }: { m: { use_kind?: string | null; use_words?: string | null; use_on?: string | null } }) {
  return m.use_kind ? <span className="warn small" data-testid="use-words"> · {m.use_kind === "not using" ? "Not used now" : "Used differently"}, said {dateWords(m.use_on)}: “{m.use_words}”</span> : null;
}

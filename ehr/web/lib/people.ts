// Finding a patient: what the search box and the registration form share.
export type Patient = { patient_id: string; first_name: string; last_name: string; dob: string; sex?: string | null; phone?: string | null; language?: string | null;
  needs_interpreter?: boolean | null; former_names?: string[]; provider_id?: string | null; due_on?: string | null; late_after?: string | null; why?: string;
  loose?: boolean };   // loose: something typed is not on this chart, so it is only opened by pressing it

/** A birthday the way it is said at the desk: 01/22/1960. */
export const born = (dob?: string | null) => (/^\d{4}-\d{2}-\d{2}/.test(dob ?? "") ? `${dob!.slice(5, 7)}/${dob!.slice(8, 10)}/${dob!.slice(0, 4)}` : dob ?? "");

const cap = (w: string) => (w === w.toLowerCase() ? w.charAt(0).toUpperCase() + w.slice(1) : w);

/** What was typed into the search, as the start of a new patient's form: nothing is typed twice. Everything stays visible in the form. */
export function startForm(q: string): { first_name: string; last_name: string; dob: string; phone: string } {
  let dob = "", phone = "";
  const MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec", MONTH = `(${MONTHS})[a-z]*\\.?`, nth = (m: string) => String(MONTHS.split("|").indexOf(m.toLowerCase()) + 1);
  const date = (y: string, m: string, d: string) => {   // 22/1/1960: the first number is the day; 1/22/12 can be 1912 or 2012 and is left to be typed
    const Y = y.length === 4 ? +y : 2000 + +y > new Date().getFullYear() ? 1900 + +y : 0, [M, D] = +m > 12 ? [+d, +m] : [+m, +d], day = new Date(Date.UTC(Y, M - 1, D));
    if (Y >= 1900 && day.getUTCMonth() === M - 1 && day.getUTCDate() === D) dob = day.toISOString().slice(0, 10);
    return " ";
  };
  let jr = "";      // it belongs to the last name: Robert Tabbert Jr. and Tabbert, Robert Jr. are the same
  const rest = q
    .replace(new RegExp(`(?<!\\p{L})(?:dob|born|birthday|tel|phone|cell)[.:]?\\s*(?=[\\d(+]|${MONTH} \\d)`, "giu"), " ")
    .replace(/(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)/, (_, y, m, d) => date(y, m, d))
    .replace(/(?<!\d)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4}|\d{2})(?!\d)/, (_, m, d, y) => date(y, m, d))
    .replace(/(?<!\d)(\d{2})(\d{2})((?:19|20)\d{2})(?!\d)|(?<!\d[ -]?)(\d{1,2}) (\d{1,2}) ((?:19|20)\d{2})(?!\d)/, (_, m, d, y, m2, d2, y2) => date(y ?? y2, m ?? m2, d ?? d2))
    .replace(new RegExp(`(?<!\\p{L})${MONTH} (\\d{1,2})(?:st|nd|rd|th)?,? (\\d{4})(?!\\d)`, "iu"), (_, m, d, y) => date(y, nth(m), d))
    .replace(new RegExp(`(?<!\\d)(\\d{1,2})(?:st|nd|rd|th)? ${MONTH},? (\\d{4})(?!\\d)`, "iu"), (_, d, m, y) => date(y, nth(m), d))
    .replace(/(?<=\d)\s*,?\s*(?:ext\.?|x)\s*\d+/i, " ")
    .replace(/\+?[\d(][\d\s().+/-]*/g, (n) => { if (n.replace(/\D/g, "").length >= 7) phone = n.trim(); return " "; })
    .replace(/(?<!\p{L})(?:mrs?|ms|miss|dr|dob)(?!\p{L})[.:]?/giu, " ")
    .trim().replace(/(?<=\p{L}.*[\s,])(jr|sr|ii|iii|iv)(?!\p{L})\.?/iu, (w) => { jr = " " + w; return " "; })
    .trim().replace(/,$/, "");
  const comma = rest.split(",").map((x) => x.trim()), words = rest.split(/\s+/).filter(Boolean);
  const [first, last] = rest.includes(",") ? [comma.slice(1).join(" "), comma[0]] : words.length > 1 ? [words.slice(0, -1).join(" "), words.at(-1)!] : ["", words[0] ?? ""];
  const name = (s: string) => s.split(/\s+/).filter(Boolean).map(cap).join(" ");
  return { first_name: name(first), last_name: name(last + jr), dob, phone };
}

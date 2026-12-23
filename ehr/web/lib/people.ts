// Finding a patient: what the search box and the registration form share.
export type Patient = { patient_id: string; first_name: string; last_name: string; dob: string; sex?: string | null; phone?: string | null; language?: string | null;
  needs_interpreter?: boolean | null; former_names?: string[]; provider_id?: string | null; why?: string };

/** A birthday the way it is said at the desk: 01/22/1960. */
export const born = (dob?: string | null) => (/^\d{4}-\d{2}-\d{2}/.test(dob ?? "") ? `${dob!.slice(5, 7)}/${dob!.slice(8, 10)}/${dob!.slice(0, 4)}` : dob ?? "");

const cap = (w: string) => (w === w.toLowerCase() ? w.charAt(0).toUpperCase() + w.slice(1) : w);

/** What was typed into the search, as the start of a new patient's form: nothing is typed twice. Everything stays visible in the form. */
export function startForm(q: string): { first_name: string; last_name: string; dob: string; phone: string } {
  let dob = "", phone = "";
  const rest = q
    .replace(/(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)|(?<!\d)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})(?!\d)/, (_all, y, m, d, m2, d2, y2) => {
      const [Y, M, D] = [y ?? y2, m ?? m2, d ?? d2].map(Number), day = new Date(Date.UTC(Y, M - 1, D));
      if (day.getUTCMonth() === M - 1 && day.getUTCDate() === D && Y >= 1900) dob = day.toISOString().slice(0, 10);
      return " ";
    })
    .replace(/\+?[\d(][\d\s().+/-]*/g, (n) => { if (n.replace(/\D/g, "").length >= 7) phone = n.trim(); return " "; })
    .trim();
  const comma = rest.split(",").map((x) => x.trim()), words = rest.split(/\s+/).filter(Boolean);
  const [first, last] = rest.includes(",") ? [comma.slice(1).join(" "), comma[0]] : words.length > 1 ? [words.slice(0, -1).join(" "), words.at(-1)!] : ["", words[0] ?? ""];
  const name = (s: string) => s.split(/\s+/).filter(Boolean).map(cap).join(" ");
  return { first_name: name(first), last_name: name(last), dob, phone };
}

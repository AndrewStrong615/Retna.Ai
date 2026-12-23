// The demo's short version of backend/app/patients.py: finding a patient, near matches, corrections. Fewer wordings, the same behaviour.
import { startForm } from "./people";
type Row = Record<string, any>;
const plain = (s: string) => (s ?? "").normalize("NFD").replace(/[^\p{L}\p{N}]/gu, "").toLowerCase();
const digits = (s?: string | null) => (s ?? "").replace(/\D/g, "").replace(/^1(?=\d{10}$)/, "");
const former = (p: Row): string[] => [...new Set<string>((p.corrections ?? []).map((c: Row) => `${c.first_name} ${c.last_name}`))].filter((n) => n !== `${p.first_name} ${p.last_name}`);

export function find(patients: Row[], q: string, doctorOf: (id: string) => string | null): Row[] {
  const { dob, phone } = startForm(q);
  const number = !dob && digits(phone || q.replace(/\p{L}/gu, "")), words = q.replace(/[\d/.()+]+|-(?=\d)|(?<=\d)-/g, " ").split(/[\s,;]+/).map(plain).filter((w) => w && !["mr", "mrs", "ms", "dr"].includes(w));
  if (q.trim() && !dob && !words.length && (!number || number.length < 3)) return [];
  const names = (p: Row) => [`${plain(p.first_name)} ${plain(p.last_name)}`, ...(p.corrections ?? []).map((c: Row) => `${plain(c.first_name)} ${plain(c.last_name)}`)];
  return patients.filter((p) => (!dob || p.dob === dob) && (!number || digits(p.phone).includes(number)) && words.every((w) => names(p).some((n) => n.includes(w))))
    .sort((a, b) => `${a.last_name} ${a.first_name}`.localeCompare(`${b.last_name} ${b.first_name}`)).slice(0, 50)
    .map(({ corrections: _c, ...p }) => ({ ...p, former_names: former({ ...p, corrections: _c }), provider_id: doctorOf(p.patient_id) }));
}

const typo = (a: string, b: string) => {   // one letter wrong, missing, extra or swapped
  if (a === b) return true;
  let i = 0, j = 0;
  while (i < a.length && a[i] === b[i]) i++;
  while (j < Math.min(a.length, b.length) - i && a.at(-1 - j) === b.at(-1 - j)) j++;
  const x = a.slice(i, a.length - j), y = b.slice(i, b.length - j);
  return Math.min(a.length, b.length) > 2 && ((x.length < 2 && y.length < 2) || (x.length === 2 && x === [...y].reverse().join("")));
};
/** The charts that can already be this person, and why. */
export function near(patients: Row[], who: Row): Row[] {
  return patients.flatMap((p) => { for (const x of [p, ...(p.corrections ?? []).map((c: Row) => ({ ...p, ...c }))]) { const [r] = one(x, who); if (r) return [{ ...p, why: r.why }]; } return []; });
}
function one(p: Row, who: Row): Row[] {
  const first = typo(plain(p.first_name), plain(who.first_name)), last = typo(plain(p.last_name), plain(who.last_name));
  const day = p.dob === who.dob, slip = !day && [...p.dob].filter((c: string, i: number) => c !== who.dob[i]).length === 1, phone = digits(who.phone).length > 6 && digits(p.phone) === digits(who.phone);
  if (!((day && (first || last || phone)) || (slip && ((first && last) || phone)) || (phone && first) || plain(`${p.first_name} ${p.last_name}`) === plain(`${who.first_name} ${who.last_name}`))) return [];
  return [{ ...p, why: [first && last ? "nearly the same name" : first ? "same first name" : last ? "same last name" : "", day ? "same birthday" : slip ? "birthday almost the same" : "", phone ? "same phone" : ""].filter(Boolean).join(", ") }];
}

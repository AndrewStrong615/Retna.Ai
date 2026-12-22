// One clock format for the whole app (2026-12-18: the sidebar dropped AM/PM while the worklist used a 24-hour clock).
// The user's locale decides 12- or 24-hour, and a 12-hour clock always keeps AM/PM: "9:05 AM" or "09:05", never "9:05".
export const clock = (s?: string | number | Date | null) =>
  s == null || s === "" ? "" : new Date(s).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
// Minutes since a moment, never negative.
export const minsSince = (s?: string | null) => (s ? Math.max(0, Math.round((Date.now() - new Date(s).getTime()) / 60000)) : null);
// "4 min", "1 h 05 min"
export const span = (m: number | null) => (m == null ? "" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`);
// Whole years of age from a YYYY-MM-DD birth date.
export const ageOf = (dob?: string | null) => {
  if (!dob) return null;
  const b = new Date(dob + "T12:00:00"), n = new Date();
  return n.getFullYear() - b.getFullYear() - (n < new Date(n.getFullYear(), b.getMonth(), b.getDate()) ? 1 : 0);
};
// A calendar date in words, from YYYY-MM-DD or a timestamp: "Nov 10", with the year when it is not this year's.
export const dateWords = (s?: string | null) => {
  if (!s) return "";
  const d = new Date(String(s).slice(0, 10) + "T12:00:00");
  return isNaN(+d) ? String(s) : d.toLocaleDateString([], { month: "short", day: "numeric", ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) });
};
// An open follow-up in words, and whether it was missed. Overdue is the server's to say (its alert "cds:recall:…", by the clinic's own
// day), and only one with a live appointment is "booked": after a visit is signed without ticking it, it is due again, not "this visit".
export const dueWords = (r: { recall_id: string; due_on: string; status: string; booked_for_this_visit?: boolean }, alerts?: { id: string }[]) => {
  const late = (alerts ?? []).some((a) => a.id === "cds:recall:" + r.recall_id);
  return { late, say: `${late ? "was due" : "due"} ${dateWords(r.due_on)}${r.status !== "scheduled" ? "" : r.booked_for_this_visit ? ", this visit" : ", booked"}` };
};

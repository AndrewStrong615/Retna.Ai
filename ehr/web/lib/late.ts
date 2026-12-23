// GET /tasks/overlooked as the Tasks page shows it: one row per patient, however many returns they missed. The page and the sidebar's number
// both use it. Nothing is dropped: sameWords keeps every item, so each date stands on the row.
const groups = (rows: any[], key: (t: any) => string): any[][] => {
  const out = new Map<string, any[]>();
  for (const t of rows) out.set(key(t), [...(out.get(key(t)) ?? []), t]);
  return [...out.values()];
};
export const byPatient = (rows: any[]) => groups(rows, (t) => t.patient_id);
/** One patient's items; those that say the same are one line with several dates. */
export const sameWords = (rows: any[]) => groups(rows, (t) => JSON.stringify([t.kind, t.title, t.eye, t.role, t.urgent, t.detail]));

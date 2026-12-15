// "What is different from the last visit?", computed from the same state the screen shows (so a physician edit or a
// manually entered IOP changes it immediately). Pure and typed; no clinical judgement here, only before -> after.
import { EXAM_ROWS } from "./fixtures";
import { patientOf } from "./selectors";
import type { State } from "./types";

export interface ChangeSummary { since: string; changed: string[]; unchanged: string[]; notes: string[] }

const sign = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : "0");

export function changesSinceLast(s: State): ChangeSummary {
  const f = patientOf(s);
  const last = f.profile.lastVisit;
  const changed: string[] = [], unchanged: string[] = [], notes: string[] = [];

  // Pressure: technician value, or what the physician typed when intake is missing. Missing is never treated as "same".
  const iop = (eye: "od" | "os"): number | null => {
    if (!s.scenarios.missingIntake) return f.measurements.iop[eye];
    const typed = eye === "od" ? s.manual.iopOd : s.manual.iopOs;
    return /^\d{1,2}$/.test(typed.trim()) ? Number(typed) : null;
  };
  const parts: string[] = [], same: string[] = [];
  for (const eye of ["od", "os"] as const) {
    const now = iop(eye), then = last.iop[eye];
    if (now === null) notes.push(`IOP ${eye.toUpperCase()} not recorded today`);
    else if (now !== then) parts.push(`${eye.toUpperCase()} ${then} → ${now} (${sign(now - then)})`);
    else same.push(eye.toUpperCase());
  }
  if (parts.length) changed.push(`IOP ${parts.join(", ")} mmHg`);
  if (same.length) unchanged.push(`IOP ${same.join("/")}`);

  if (!s.scenarios.missingIntake) {
    const va: string[] = [], vaSame: string[] = [];
    for (const eye of ["od", "os"] as const) (f.measurements.va[eye] !== last.va[eye] ? va.push(`${eye.toUpperCase()} ${last.va[eye]} → ${f.measurements.va[eye]}`) : vaSame.push(eye.toUpperCase()));
    if (va.length) changed.push(`VA ${va.join(", ")}`);
    if (vaSame.length) unchanged.push(`VA ${vaSame.join("/")}`);
  } else notes.push("VA not recorded today");

  if (s.draft) {
    for (const row of EXAM_ROWS) {
      const diffs: string[] = [];
      let compared = 0, equal = 0;
      for (const eye of ["od", "os"] as const) {
        const key = `${row.key}_${eye}`, prior = last.exam[key], now = s.draft.fields[key]?.value ?? null;
        if (prior === undefined || now === null) continue;
        compared++;
        if (prior === now) equal++; else diffs.push(`${eye.toUpperCase()} ${prior} → ${now}`);
      }
      if (diffs.length) changed.push(`${row.label} ${diffs.join(", ")}`);
      else if (compared > 0 && equal === compared) unchanged.push(row.label);
    }
  }
  return { since: last.date, changed, unchanged, notes };
}

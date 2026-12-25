// Which scans "open the last OCT, left eye" means: per kind and eye the newest two that have a picture, by the eye of each PICTURE. Pure (e2e/assistant_unit.mjs).
import type { Show } from "./answer.ts";
type Pic = { status: string; laterality: string; instance_id: string };
export type Study = { study_id: string; kind: string; eye: string; study_at: string | null; study_local: string | null; created_at: string; instances: Pic[] };
export type Scan = { s: Study; eye: string; imgs: Pic[]; newest: boolean };
const KINDS: Partial<Record<NonNullable<Show>, string[]>> = { oct: ["oct_macula", "oct_nerve"], photo: ["fundus_photo"], field: ["visual_field"], report: ["outside_report"] };
const taken = (s: Study) => +new Date(s.study_at ?? (s.study_local ? s.study_local + "Z" : s.created_at));
const dated = (s: Study) => !!(s.study_at || s.study_local);       // an old scan without a date, filed today, is not the newest
export function scansFor(studies: Study[], show: NonNullable<Show>, eye: "OD" | "OS" | null): Scan[] {
  const out: Scan[] = [];
  for (const kind of KINDS[show] ?? []) for (const side of ["OD", "OS", "OU", "NA"]) {
    // a picture of both eyes, or one whose eye nobody recorded, is shown under its own name, never as the eye that was asked for
    if (eye && (side === "OD" || side === "OS") && side !== eye) continue;
    const rows = studies.filter((s) => s.kind === kind).map((s) => ({ s, imgs: s.instances.filter((i) => i.status === "stored" && (side === "NA" ? !["OD", "OS", "OU"].includes(i.laterality) : i.laterality === side)) }))
      .filter((r) => r.imgs.length).sort((a, b) => Number(dated(b.s)) - Number(dated(a.s)) || taken(b.s) - taken(a.s));
    out.push(...rows.slice(0, 2).map((r, i) => ({ ...r, eye: side, newest: i === 0 })));
  }
  return out;
}

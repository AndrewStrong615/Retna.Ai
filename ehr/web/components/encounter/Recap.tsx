"use client";
// The visit assistant at the door (backend/app/recap.py): what is different since this patient was last here, as dated facts, above the last visit. Only while
// there is no note yet, and only for who has switched the assistant on. No lines = no box: it never says that nothing has changed.
import { useEffect, useRef, useState } from "react";
import { TryAgain } from "@/components/TryAgain";
import { errText } from "@/lib/api";
import { recap, type RecapLine } from "@/lib/encounter/adapter";
import { dateWords } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { EyeB } from "./Header";

const SHOWN = 5;
const Line = ({ x }: { x: RecapLine }) => <li data-testid="recap-line" data-kind={x.kind}>{x.eye && <><EyeB eye={x.eye} /> </>}{x.text}{x.quote && <> <b>“{x.quote}”</b></>}</li>;

export function Recap({ enc }: { enc: any }) {
  const id = enc.encounter_id, f = enc.findings ?? {}, c = enc.context;
  // looked up again when the technician's numbers or the lists have changed: a line about older numbers does not stay
  const basis = JSON.stringify([id, f.iop_od ?? null, f.iop_os ?? null, c.allergies.map((x: any) => x.allergy_id), c.medications.map((x: any) => x.med_id), c.problems.map((x: any) => x.problem_id), c.treatments, c.pressure]);
  const [got, setGot] = useState<{ id: string; basis: string; since: string | null; lines: RecapLine[]; err: string } | null>(null), seq = useRef(0);
  const load = async () => {
    const mine = ++seq.current, r = await recap(id).then((d) => ({ ...d, err: "" }), (x) => ({ since: null, lines: [], err: errText(x) }));
    if (mine === seq.current) whenFree(() => { if (mine === seq.current) setGot({ id, basis, ...r }); });      // it pushes the page down: never under a finger
  };
  // the old lines go at once, but never under a finger; the new ones come with the answer
  useEffect(() => { void load(); const mine = seq.current; whenFree(() => { if (mine === seq.current) setGot((g) => (g?.basis === basis ? g : null)); }); return () => { seq.current++; }; }, [basis, enc]);   // eslint-disable-line react-hooks/exhaustive-deps
  const now = got?.id === id ? got : null;
  if (!now?.lines.length && !now?.err) return null;
  const watch = now.lines.filter((x) => x.kind === "watch"), lines = now.lines.filter((x) => x.kind !== "watch");      // of years, not of the time since the last visit
  return (
    <section aria-label="Before you begin" className="recap" data-testid="recap">{(lines.length > 0 || now.err) && <h3 id="ctx-recap">Since the last visit{now.since && <span className="when">{dateWords(now.since)}</span>}</h3>}
      <TryAgain what="What has changed since then could not be looked up." err={now.err} again={load} />
      {lines.length > 0 && <ul>{lines.slice(0, SHOWN).map((x, i) => <Line key={i} x={x} />)}</ul>}
      {lines.length > SHOWN && <details><summary>{lines.length - SHOWN} more</summary><ul>{lines.slice(SHOWN).map((x, i) => <Line key={i} x={x} />)}</ul></details>}
      {watch.length > 0 && <><h3>Over the years</h3><ul>{watch.map((x, i) => <Line key={i} x={x} />)}</ul></>}
    </section>);
}

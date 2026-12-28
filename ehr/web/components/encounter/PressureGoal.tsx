"use client";
// Only for glaucoma (backend/app/pressure.py): the target pressure of each eye, typed once by a physician, and the highest pressure measured here. The one judgement on
// the card is "above target". Their newest signed words about a target stand below the cards: words only, never a number the app read out of them.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { dateWords } from "@/lib/time";

type Eye = "OD" | "OS";
type Goal = { target: { mmhg: number; on: string; by: string } | null; highest: { mmhg: number; on: string; amended: boolean } | null };
type Said = { said: string; on: string; amended: boolean };
export type Pressure = Record<Eye, Goal> & { words: Said[]; tests?: Said[] };
export type Edit = { pid: string; done: () => unknown } | undefined;
const NAME = { OD: "right eye", OS: "left eye" };

export const above = (g: Goal | undefined, v: unknown) => v != null && v !== "" && !!g?.target && Number(v) > g.target.mmhg;

export function PressureGoal({ goals, v, eye, before, edit }: { goals: Pressure; v: unknown; eye: Eye; before: boolean; edit: Edit }) {
  const { target: t, highest: h } = goals[eye], over = above(goals[eye], v);
  const [typed, setTyped] = useState<string | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState(""), [saved, setSaved] = useState("");
  const last = useRef(edit); if (edit) last.current = edit;                      // a number typed when the visit was signed can still be saved
  useEffect(() => setSaved(""), [goals]);                                        // the page shows it itself now
  useEffect(() => askBeforeLeaving(() => typed?.trim() ? `The target pressure typed for the ${NAME[eye]} is not saved. Leave and lose it?` : ""), [typed, eye]);
  // "Target 18" told to the assistant opens this box, empty: the number is never filled in
  const can = !!edit; useEffect(() => { const open = (e: Event) => { if (!can || (e as CustomEvent).detail !== eye) return; setErr(""); setTyped((t) => t ?? ""); setTimeout(() => document.querySelector<HTMLInputElement>(`input[aria-label="Target pressure in mmHg, ${NAME[eye]}"]`)?.focus()); }; addEventListener("aetheris:target", open); return () => removeEventListener("aetheris:target", open); }, [can, eye]);
  const n = /^\d{1,2}$/.test((typed ?? "").trim()) ? Number(typed) : 0, ok = n >= 5 && n <= 30;
  const put = async (targets: Partial<Record<Eye, number | null>>, words: string) => {
    if (busy || !last.current) return;
    setBusy(true); setErr(""); setSaved("");
    let bad = "";
    try { await api(`/patients/${last.current.pid}/iop-target`, { method: "POST", body: { targets, was: { OD: goals.OD.target?.mmhg ?? null, OS: goals.OS.target?.mmhg ?? null } } }); }
    catch (e) { bad = errText(e); }
    if (!bad) { setTyped(null); setSaved(words); }
    try { await last.current.done(); } catch { /* the line "Saved" stands until the page has read the chart again */ }        // also after a refusal: somebody else's newer target is shown
    setErr(bad); setBusy(false);
  };
  if (!t && !h && !edit && typed === null && !saved) return null;
  return <div className="goal" data-testid={"goal-" + eye.toLowerCase()}>
    {before && (t || h) && <span>Before this visit:</span>}
    {t && <span className={over ? "over" : undefined} title={`Set by ${t.by}`}>{over ? "Pressure above target" : "Target pressure"} {t.mmhg}, set {dateWords(t.on)}</span>}
    {h && <span>Highest here {h.mmhg}{h.amended && " (note amended later)"} · {dateWords(h.on)}</span>}
    {saved && <span role="status">Saved: {saved}</span>}
    {edit && typed === null && <button className="link" aria-label={`${t ? "Change" : "Set"} target pressure, ${NAME[eye]}`} onClick={() => { setErr(""); setTyped(""); }}>{t ? "Change target" : "Set target"}</button>}
    {typed !== null && <form onSubmit={(e) => { e.preventDefault(); if (ok) put({ [eye]: n }, `target ${n}, ${NAME[eye]}`); }}>
      <label>Target, 5 to 30{" "}<input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" maxLength={2} autoFocus aria-label={`Target pressure in mmHg, ${NAME[eye]}`} /></label>
      <button disabled={!ok || busy}>Save for {NAME[eye]}</button>
      <button type="button" disabled={!ok || busy} onClick={() => put({ OD: n, OS: n }, `target ${n}, both eyes`)}>Both eyes</button>
      {t && <button type="button" className="link" disabled={busy} onClick={() => put({ [eye]: null }, `no target, ${NAME[eye]}`)}>No target</button>}
      <button type="button" className="link" onClick={() => { setErr(""); setTyped(null); }}>Cancel</button></form>}
    {err && <span className="err" role="alert">{err}</span>}</div>;
}

export function TargetWords({ goals }: { goals: Pressure }) {
  const list = (id: string, said: Said[] = []) => said.length > 0 && <div className="goalwords" data-testid={id}>{said.map((w) => <p key={w.on + w.said}>Note of {dateWords(w.on)}{w.amended && " (amended later)"}: “{w.said}”</p>)}</div>;
  return <>{list("target-words", goals.words)}{list("kept-tests", goals.tests)}</>;       // tests: corneal thickness and the angle, which hold for years
}

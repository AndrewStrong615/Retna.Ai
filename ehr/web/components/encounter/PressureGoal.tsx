"use client";
// Only for glaucoma (backend/app/pressure.py): the target pressure of each eye, set by a physician, and the highest pressure measured here. The one judgement on the
// card is "above target", and the target is the physician's own. Their newest signed words about a target stand below, with a button when they are plain.
import { useState } from "react";
import { api, errText } from "@/lib/api";
import { dateWords } from "@/lib/time";

type Eye = "OD" | "OS";
type Goal = { target: { mmhg: number; on: string; by: string } | null; highest: { mmhg: number; on: string; amended: boolean } | null };
export type Pressure = Record<Eye, Goal> & { words: { said: string; on: string; offer: Partial<Record<Eye, number>> | null } | null };
export type Edit = { pid: string; done: () => unknown } | undefined;
const NAME = { OD: "right eye", OS: "left eye" };

export const above = (g: Goal | undefined, v: unknown) => v != null && v !== "" && !!g?.target && Number(v) > g.target.mmhg;

function useTarget(goals: Pressure, edit: Edit) {
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const save = async (targets: Partial<Record<Eye, number | null>>) => {
    if (busy || !edit) return false;
    setBusy(true); setErr("");
    let bad = "";
    try { await api(`/patients/${edit.pid}/iop-target`, { method: "POST", body: { targets, was: { OD: goals.OD.target?.mmhg ?? null, OS: goals.OS.target?.mmhg ?? null } } }); }
    catch (e) { bad = errText(e); }
    try { await edit.done(); } catch { /* the page says itself that it cannot read the chart */ }        // also after a refusal: somebody else's newer target is shown
    setErr(bad); setBusy(false);
    return !bad;
  };
  return { busy, err, save };
}

export function PressureGoal({ goals, v, eye, before, edit }: { goals: Pressure; v: unknown; eye: Eye; before: boolean; edit: Edit }) {
  const { target: t, highest: h } = goals[eye], over = above(goals[eye], v), [typed, setTyped] = useState<string | null>(null), { busy, err, save } = useTarget(goals, edit);
  const n = /^\d{1,2}$/.test((typed ?? "").trim()) ? Number(typed) : 0, ok = n >= 5 && n <= 30;
  const put = async (targets: Partial<Record<Eye, number | null>>) => { if (await save(targets)) setTyped(null); };
  if (!t && !h && !edit) return null;
  return <div className="goal" data-testid={"goal-" + eye.toLowerCase()}>
    {before && (t || h) && <span>Before this visit:</span>}
    {t && <span className={over ? "over" : undefined} title={`Set by ${t.by}`}>{over ? "Pressure above target" : "Target pressure"} {t.mmhg}, set {dateWords(t.on)}</span>}
    {h && <span>Highest here {h.mmhg}{h.amended && " (note amended later)"} · {dateWords(h.on)}</span>}
    {edit && typed === null && <button className="link" aria-label={`${t ? "Change" : "Set"} the target pressure, ${NAME[eye]}`} onClick={() => setTyped("")}>{t ? "Change target" : "Set target"}</button>}
    {edit && typed !== null && <form onSubmit={(e) => { e.preventDefault(); if (ok) put({ [eye]: n }); }}>
      <label>Target, 5 to 30{" "}<input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" maxLength={2} autoFocus aria-label={`Target pressure in mmHg, ${NAME[eye]}`} /></label>
      <button disabled={!ok || busy}>Save for {NAME[eye]}</button>
      <button type="button" disabled={!ok || busy} onClick={() => put({ OD: n, OS: n })}>Both eyes</button>
      {t && <button type="button" className="link" disabled={busy} onClick={() => put({ [eye]: null })}>No target</button>}
      <button type="button" className="link" onClick={() => setTyped(null)}>Cancel</button></form>}
    {err && <span className="err" role="alert">{err}</span>}</div>;
}

export function TargetWords({ goals, edit }: { goals: Pressure; edit: Edit }) {
  const w = goals.words!, o = w.offer, { busy, err, save } = useTarget(goals, edit);
  const label = o && (o.OD === o.OS ? `${o.OD}, both eyes` : (["OD", "OS"] as const).filter((e) => o[e] !== undefined).map((e) => `${o[e]} ${NAME[e]}`).join(", "));
  return <p className="goalwords" data-testid="target-words">Signed on {dateWords(w.on)}: “{w.said}”
    {edit && o && <> <button disabled={busy} onClick={(e) => { if (e.detail < 2) save(o); }}>Set target {label}</button></>}
    {err && <span className="err" role="alert"> {err}</span>}</p>;
}

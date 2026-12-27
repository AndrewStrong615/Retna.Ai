"use client";
// The doctor's own plans on the visit page: one card at a time, below the dictated words like every ready line (Ready.tsx). What is ticked is what one press saves or files, in exactly
// these words (lib/assistant/useOwnPlans.ts, backend/app/own_plans.py). Nothing stands here before the doctor asks for a plan by name or wants to save one.
import { useEffect, useRef, useState } from "react";
import { EYES, type Side } from "@/lib/assistant/doing";
import { kept, type useOwnPlans } from "@/lib/assistant/useOwnPlans";
import type { Plan } from "@/lib/assistant/ownPlans";
import { TryAgain } from "../TryAgain";

type Own = ReturnType<typeof useOwnPlans>;
const lines = (n: number) => `${n} ${n === 1 ? "line" : "lines"}`;
const Rows = ({ own, rows, off }: { own: Own; rows: { key: object; label: string; tick: boolean; more?: React.ReactNode }[]; off: boolean }) => <ul className="xlines ticks" data-testid="plan-rows">{rows.map((r) => <li key={JSON.stringify(r.key)}><label>
  <input type="checkbox" checked={own.ticked(r.key, r.tick)} disabled={off} onChange={(e) => own.tick(r.key, e.target.checked)} /><span className="what">{r.label}{r.more}</span></label></li>)}</ul>;
const Out = ({ title, rows }: { title: string; rows: { label: string; why: string }[] }) => rows.length === 0 ? null : <div className="small" data-testid="plan-out">{title} {rows.map((o, i) => <div key={i}><b>{o.label}</b> <span className="muted">{o.why}</span></div>)}</div>;

export function MyPlans({ own, made, off }: { own: Own; made: boolean; off: boolean }) {
  const c = own.card, name = useRef<HTMLInputElement>(null), root = useRef<HTMLElement>(null);
  useEffect(() => { if (c?.kind === "save" && !c.name) name.current?.focus(); else if (c) root.current?.scrollIntoView({ block: "nearest" }); }, [c?.n]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the buttons of the card go away with their press: the cursor goes on in the card, and to the ask box when it closes (else the next letter would be a shortcut: K is the next patient)
  const inside = useRef(false);
  useEffect(() => { if (!inside.current || (document.activeElement && document.activeElement !== document.body)) return;
    if (c) return root.current?.focus({ preventScroll: true });
    inside.current = false; if (!matchMedia("(pointer: coarse)").matches) document.querySelector<HTMLElement>("[data-testid=ask-box]")?.focus({ preventScroll: true }); });
  if (!c) return null;
  const once = (f: () => unknown) => (e: React.MouseEvent) => { if (e.detail < 2) void f(); };      // the second click of a double click must not press what stands there next
  const never = <button className="mini" onClick={once(own.close)} data-testid="plan-never">{c.kind === "list" ? "Close" : "Never mind"}</button>;
  const frame = (title: string, body: React.ReactNode) => <section className="asst myplan" ref={root} tabIndex={-1} onFocus={() => { inside.current = true; }} onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) inside.current = false; }} aria-label={title} data-testid="my-plan" data-kind={c.kind}><h3>{title}</h3>{c.note && <p className="warn small" role="status" data-testid="plan-note">{c.note}</p>}{body}</section>;
  if (c.kind === "list") return frame("My plans", <PlanList own={own} missing={c.missing} err={c.err} busy={!!c.busy} close={never} once={once} />);
  if (c.kind === "save") {
    if (!made) return frame("Keep this plan", <p>There is no note yet. Make the note first, then save its plan. {never}</p>);
    const n = c.v?.rows.filter((r) => own.ticked(kept(r), r.tick)).length ?? 0;
    return frame("Keep this plan as your own", <>
      <TryAgain what="What would be kept could not be worked out:" err={c.v ? "" : c.err ?? ""} again={own.again} />
      {!c.v && !c.err && <p className="muted">Loading…</p>}
      {c.v && (c.v.rows.length === 0 ? <p data-testid="plan-nothing">Nothing in this plan can be kept for other patients.</p> : <>
        <p className="small">Only you can see it. No eye is kept: you choose it each time. Read the words: they will stand in other patients’ notes.</p>
        {c.also && <p className="warn small" data-testid="plan-also">You also said: “{c.also}”. That is not done and not kept.</p>}
        <Rows own={own} rows={c.v.rows.map((r) => ({ key: kept(r), label: r.label, tick: r.tick, more: r.new?.length ? <span className="warn said">Read it first: {r.new.map((w) => `“${w}”`).join(", ")} may be about this patient only.</span> : null }))} off={!!c.busy} /></>)}
      {c.v && <Out title="Left out:" rows={c.v.left} />}
      {c.v && c.v.rows.length > 0 && <form className="which" onSubmit={(e) => { e.preventDefault(); void own.save(); }}><label className="pname">Name <input ref={name} value={c.name} maxLength={60} placeholder="dry eye" autoComplete="off" onChange={(e) => own.patch({ name: e.target.value, taken: undefined, err: "" })} data-testid="plan-name" /></label>
        {c.taken ? <><span className="warn" role="alert">You have a plan called “{c.taken.name}” already.</span><button type="button" onClick={once(() => own.save(c.taken!.plan_id))} disabled={!!c.busy || !n} data-testid="plan-replace">Replace it with these {lines(n)}</button></>
          : <button className="primary" disabled={!!c.busy || !n || !c.name.trim()} data-testid="plan-save">{n ? `Save ${lines(n)}` : "Nothing is ticked"}</button>}{never}</form>}
      {c.v && c.v.rows.length === 0 && <p>{never}</p>}
      {c.v && c.err && <p className="bad" role="alert">{c.err}</p>}</>);
  }
  const v = c.v, n = v?.rows.filter((r) => own.ticked(r.row, r.tick)).length ?? 0, needs = !!v?.eyed && !c.eye;
  return frame(`Your plan “${v?.name ?? c.plan.name}”`, <>
    <TryAgain what="This plan could not be looked up:" err={v ? "" : c.err ?? ""} again={own.again} />
    {!v && !c.err && <p className="muted">Loading…</p>}
    {c.also && <p className="warn small" data-testid="plan-also">You also said: “{c.also}”. This card does not know that: please change the ticks, or add it yourself.</p>}
    {v?.eyed && <div className="which" role="group" aria-label="Which eye?"><b>Which eye?</b><span className="eyes">{(Object.keys(EYES) as Side[]).map((eye) => <button key={eye} type="button" aria-pressed={c.eye === eye} disabled={!!c.busy || off} onClick={once(() => own.patch({ eye, changed: false }))} aria-label={EYES[eye]}>{{ OD: "Right", OS: "Left", OU: "Both" }[eye]}</button>)}</span></div>}
    {v && (v.rows.length ? <Rows own={own} off={!!c.busy} rows={v.rows.map((r) => ({ key: r.row, label: r.label, tick: r.tick, more: <>{r.said && <span className="warn said">Said today: “{r.said}”</span>}{r.tips.map((t) => <span key={t} className="muted said">{t}</span>)}</> }))} /> : <p data-testid="plan-nothing">Nothing of it is left to add for this patient.</p>)}
    {v && v.also.length > 0 && <p className="small" data-testid="plan-beside">Also said today: {v.also.map((s) => `“${s}”`).join(" ")}</p>}
    {v && <Out title="Not offered:" rows={v.out} />}
    {c.changed && <p className="warn" role="alert" data-testid="plan-changed">Something has changed since this was shown. Please look once more, then press again.</p>}
    {v && c.err && <p className="bad" role="alert">{c.err}</p>}
    <p className="acts">{v && v.rows.length > 0 && (made ? <button className="primary" onClick={once(own.file)} disabled={off || !!c.busy || needs || !n} data-testid="plan-file">{needs ? "Choose the eye first" : n ? `Put ${lines(n)} in the note` : "Nothing is ticked"}</button> : <span className="muted small" data-testid="plan-waits">It can go in once the note is made.</span>)} {never}</p></>);
}

function PlanList({ own, missing, err, busy, close, once }: { own: Own; missing?: string; err?: string; busy: boolean; close: React.ReactNode; once: (f: () => unknown) => (e: React.MouseEvent) => void }) {
  const [at, setAt] = useState<{ id: string; what: "rename" | "delete"; name: string } | null>(null);
  const line = (p: Plan) => { const here = at?.id === p.plan_id ? at : null; return <li key={p.plan_id} data-testid="plan-line"><details><summary><b>{p.name}</b> <span className="muted small">{lines(p.rows.length)}</span></summary><ul>{p.rows.map((r) => <li key={r}>{r}</li>)}</ul></details>
    {here?.what === "rename" ? <form className="which" onSubmit={async (e) => { e.preventDefault(); if (await own.rename(p, here.name)) setAt(null); }}><input aria-label={`New name for ${p.name}`} autoFocus value={here.name} maxLength={60} onChange={(e) => setAt({ ...here, name: e.target.value })} data-testid="plan-newname" /><button disabled={busy || !here.name.trim()}>Rename</button><button type="button" className="mini" onClick={() => setAt(null)}>Never mind</button></form>
      : here ? <span className="which"><span>Delete “{p.name}”? Notes it was used in stay as they are.</span><button onClick={once(async () => { if (await own.remove(p)) setAt(null); })} disabled={busy} data-testid="plan-delete-yes">Delete</button><button className="mini" onClick={() => setAt(null)}>Keep it</button></span>
      : <span className="acts"><button className="mini" onClick={once(() => own.use(p))} data-testid="plan-use">Use</button><button className="mini" onClick={() => setAt({ id: p.plan_id, what: "rename", name: p.name })} data-testid="plan-rename">Rename</button><button className="mini" onClick={() => setAt({ id: p.plan_id, what: "delete", name: "" })} data-testid="plan-delete">Delete</button></span>}</li>; };
  return <>{missing && <p data-testid="plan-missing">You have no plan called “{missing}”.</p>}
    {err && <p className="bad" role="alert">{err}</p>}
    {own.plans.length > 0 ? <ul className="planlist">{own.plans.map(line)}</ul> : !busy && !err && <p>You have saved no plan yet.</p>}
    <p className="muted small">To keep one: when a note is finished, say “Chart, save this plan as my {missing || "dry eye"} plan”, or type it. {close}</p></>;
}

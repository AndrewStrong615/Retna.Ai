"use client";
// Two charts of one person become one: side by side, which one stays, why, one press (backend/app/join_charts.py). What speaks against one person needs its own yes.
import { UseWords } from "@/components/UseWords";
import { useEffect, useRef, useState } from "react";
import { api, errText, go, link, qs } from "@/lib/api";
import { askBeforeLeaving, leaveAnyway } from "@/lib/keys";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { plan, SHOWN, words } from "@/components/Insurance";
import { mayJoin, SEX, speaks } from "@/components/JoinCharts";
import { CONTACT } from "@/components/PatientDetails";
import { PatientPicker } from "@/components/PatientPicker";
import { EYE, Msg, Shell } from "@/components/Shell";
import "./join.css";
import { TryAgain } from "@/components/TryAgain";

const INSURER = ["insurance_payer_id", "insurance_member_id", ...SHOWN.map(([k]) => k)];
const when = (t: string) => `${dateWords(t)}, ${new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;

export default function JoinPage() {
  const [ids, setIds] = useState<[string, string] | null>(null);
  const [x, setX] = useState<any>(null);                                   // both charts, `kept` first
  const [yes, setYes] = useState<string[]>([]), [insurer, setInsurer] = useState<"" | "kept" | "other">("");
  const [reason, setReason] = useState(""), [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState<{ why: string; kept: string; other: string } | null>(null);   // the two charts could not be loaded
  const chosen = useRef(false);                                            // the person has said which one to keep (also in the address, for a reload)
  useEffect(() => { const a = qs("a"), b = qs("b"); setIds([a, b]); chosen.current = !!qs("chosen"); if (a && b) void load(a, b); }, []);
  useEffect(() => askBeforeLeaving(() => (reason.trim() ? "The charts are not joined yet. Leave anyway?" : "")), [reason]);

  const open = (id: string) => { leaveAnyway(); go(`/patient?id=${id}`); };
  function keep(kept: string, other: string) { history.replaceState(null, "", link(`/join?a=${kept}&b=${other}&chosen=1`)); chosen.current = true; void load(kept, other); }
  async function load(kept: string, other: string): Promise<void> {
    setBusy(true);
    try {
      const r = await api<any>(`/patients/${kept}/join/${other}`);
      // proposed: the one with more on it stays, else the older one; a chart that took in another one can only stay
      const [k, o] = [r.kept, r.other], more = (c: any) => c.visits.length * 100 + c.allergies.length + c.medications.length + (c.problems?.length ?? 0);
      if (!chosen.current && (o.joined > 0 || (k.joined === 0 && (more(o) - more(k) || (o.created_at < k.created_at ? 1 : -1)) > 0))) { chosen.current = true; return load(other, kept); }
      setLost(null); chosen.current = true; setX(r); setYes([]); setInsurer("");
    } catch (e: any) {      // joined already (Back, a reload, a colleague): with each other = done, open it; with a third one = compare with that
      if (e.detail?.code === "joined") {
        const [a, b] = [kept, other].map((i) => (i === e.detail.was ? e.detail.joined_into : i));
        if (a === b) { leaveAnyway(); location.replace(link(`/patient?id=${a}`)); return; }
        setMsg({ text: "One of these two charts was joined with a third chart meanwhile. You now see the chart that stayed: look again.", cls: "warn" });
        history.replaceState(null, "", link(`/join?a=${a}&b=${b}`)); chosen.current = false; setIds([a, b]);
        return load(a, b);
      }
      setLost({ why: errText(e), kept, other });
    }
    setBusy(false);
  }
  async function join() {
    setBusy(true); setMsg(null);
    try {
      await api(`/patients/${x.kept.patient_id}/join`, { body: { other: x.other.patient_id, reason, shown: x.shown, confirmed: yes, ...(insurer && { insurer }) } });
      open(x.kept.patient_id);
    } catch (e: any) {
      if (!e.status || e.status >= 500) {        // no answer: was it done?
        const now = await api(`/patients/${x.kept.patient_id}/join/${x.other.patient_id}`).then(() => false, (z: any) => (z.detail?.joined_into === x.kept.patient_id ? true : null));
        if (now) return open(x.kept.patient_id);
        setMsg({ text: now === false ? `${errText(e)} The charts are not joined: try again.` : "No answer from the server. It is not known whether the charts were joined: open the patient to see.", cls: "bad" });
      } else { setMsg({ text: errText(e), cls: "bad" }); if (e.detail?.code) { setBusy(false); return void load(x.kept.patient_id, x.other.patient_id); } }
      setBusy(false);
    }
  }
  async function apart() {
    if (!confirm(`${x.kept.first_name} ${x.kept.last_name}, born ${born(x.kept.dob)}, and ${x.other.first_name} ${x.other.last_name}, born ${born(x.other.dob)}, are two different people? The physician and the technician are then not told about the other chart any more, nor about its allergies. Both charts will say that you decided this.`)) return;
    setBusy(true);
    try { await api(`/patients/${x.kept.patient_id}/apart`, { body: { other: x.other.patient_id } }); leaveAnyway(); go("/patients"); }
    catch (e: any) { if (e.detail?.code === "joined") return void load(x.kept.patient_id, x.other.patient_id); setMsg({ text: errText(e), cls: "bad" }); setBusy(false); }
  }

  const crumb = <><a href={link("/patients")}>Patients</a><span aria-hidden="true">›</span><b>Join two charts</b></>;
  if (ids && !mayJoin()) return <Shell crumb={crumb}><p>The front desk or an administrator joins charts.</p></Shell>;
  if (ids && !(ids[0] && ids[1])) return <Shell crumb={crumb}><h1>Which other chart is the same person&apos;s?</h1><p className="muted">Nothing is changed yet: you see both side by side first.</p>
    <PatientPicker find action="Compare" onPick={(p) => (p.patient_id === ids[0] ? setMsg({ text: "That is the chart you came from. Pick the other one.", cls: "warn" }) : go(ids[0] ? `/join?a=${ids[0]}&b=${p.patient_id}` : `/join?a=${p.patient_id}`))} /><Msg m={msg} /></Shell>;
  const again = <TryAgain what="The two charts could not be loaded." err={lost?.why ?? ""} again={() => lost && load(lost.kept, lost.other)} />;
  if (!x) return <Shell crumb={crumb}>{msg ? <Msg m={msg} /> : !lost && <p className="muted">Loading...</p>}{again}</Shell>;

  const sides = [x.kept, x.other], differ = (a: any, b: any) => String(words(a) ?? "").trim().toLowerCase() !== String(words(b) ?? "").trim().toLowerCase();
  const list = (rows: any[], one: (r: any) => React.ReactNode) => rows.length ? <ul>{rows.map((r, i) => <li key={i}>{one(r)}</li>)}</ul> : <span className="muted">none recorded</span>;
  const row = (label: string, cell: (c: any) => React.ReactNode, values?: (c: any) => unknown) => {
    const [a, b] = sides.map(values ?? (() => null));
    return <tr key={label} className={values && a && b && differ(a, b) ? "differs" : undefined}><th scope="row">{label}</th>{sides.map((c, i) => <td key={i}>{cell(c)}</td>)}</tr>; };
  // what will stand on the kept chart: its own word, or, where it says nothing, the other one's
  const filled = { ...x.filled, ...(insurer === "other" && Object.fromEntries(INSURER.filter((k) => differ(x.kept[k], x.other[k])).map((k) => [k, x.other[k]]))) };
  const contact = (k: string) => (c: any) => c === x.kept && k in filled ? <><span className="muted">{c[k] ? `${words(c[k])}, then ` : ""}will be </span>{words(filled[k]) ?? "empty"}</> : words(c[k]) ?? <span className="muted">none</span>;
  const later = "language" in filled || "needs_interpreter" in filled ? { ...x.kept, ...filled } : null;
  const ready = reason.trim().length >= 3 && x.questions.every((q: any) => yes.includes(q.code)) && (!x.two_insurers || insurer);
  return (
    <Shell wide crumb={crumb}>
      <h1>Are these one person?</h1>
      <p className="muted">Everything from both charts then stands on the one that stays: visits, allergies, medicines, images, letters, claims, payments. Nothing is dropped. Signed notes, and letters and claims that have gone out, do not change. It can be taken back.</p>
      <Msg m={msg} />{again}
      <fieldset disabled={busy} aria-busy={busy} className="join">
        <table data-testid="side-by-side"><thead><tr><th aria-label="Detail" />{sides.map((c, i) => <th key={c.patient_id} scope="col" className={i ? "" : "stays"}>
          {i ? c.joined ? <span className="muted">joined into the other one</span> : <button className="mini" disabled={x.kept.joined > 0} title={x.kept.joined > 0 ? "The other chart has taken in a chart before: that one stays" : undefined} onClick={() => keep(c.patient_id, x.kept.patient_id)}>Keep this one instead</button> : <span className="pill ok">This one stays</span>}</th>)}</tr></thead>
          <tbody>
            {row("Name", (c) => <a href={link(`/patient?id=${c.patient_id}`)} target="_blank" rel="noreferrer"><b>{c.last_name}, {c.first_name}</b></a>, (c) => `${c.last_name}, ${c.first_name}`)}
            {row("Born", (c) => born(c.dob), (c) => c.dob)}
            {row("Sex", (c) => c === x.kept && x.filled.sex ? <><span className="muted">will be </span>{SEX[x.filled.sex]}</> : SEX[c.sex ?? "U"], (c) => ((c.sex ?? "U") === "U" ? null : c.sex))}
            {row("Allergies", (c) => list(c.allergies, (a) => <><b>{a.substance}</b>{a.reaction ? ` (${a.reaction})` : ""}</>))}
            {row("Medicines", (c) => list(c.medications, (m) => <>{m.name} {EYE(m.eye)} {m.sig}<UseWords m={m} /></>))}
            {x.kept.problems && row("Problems", (c) => list(c.problems, (p) => <>{p.description} {p.eye !== "NA" && EYE(p.eye)}</>))}
            {row("Visits", (c) => list(c.visits.slice(0, 6), (v) => <>{dateWords(v.date_of_service)} · {v.provider} <span className="pill">{v.status}</span></>))}
            {sides.some((c) => c.visits.length > 6) && row("", (c) => c.visits.length > 6 ? <span className="muted">and {c.visits.length - 6} more</span> : null)}
            {sides.some((c) => c.appointments.length) && row("Booked", (c) => list(c.appointments, (a) => when(a.starts_at)))}
            {[...CONTACT, ...SHOWN].filter(([k]) => sides.some((c) => c[k])).map(([k, l]) => row(l, contact(k), (c) => c[k]))}
            {sides.some(speaks) && row("Language", (c) => c === x.kept && later ? <><span className="muted">{speaks(c) && `${speaks(c)}, then `}will be </span>{speaks(later)}</> : speaks(c) || <span className="muted">not asked</span>, speaks)}
            {row("Chart since", (c) => dateWords(c.created_at))}
          </tbody></table>
        {x.two_insurers && <div className="callout" data-testid="which-insurer"><b>Which insurance is right now?</b>
          {(["kept", "other"] as const).map((k) => <label key={k} className="check"><input type="radio" name="insurer" checked={insurer === k} onChange={() => setInsurer(k)} />{plan(x[k], "insurance")}{x[k].second_payer_id && `; second: ${plan(x[k], "second")}`}</label>)}
          <span className="muted sm">Claims already sent keep the insurer they went to. One that is not sent yet and would change its insurer waits for the biller. Does this person have both? Choose the one that comes first, and enter the other one as the second insurer on the chart afterwards.</span></div>}
        {x.questions.map((q: any) => <label key={q.code} className="check callout" data-testid={`ask-${q.code}`}><input type="checkbox" checked={yes.includes(q.code)} onChange={(e) => setYes(e.target.checked ? [...yes, q.code] : yes.filter((c) => c !== q.code))} />
          <span><b>{q.text}</b> {q.code === "open_visits" ? "I will see to it." : "It is one person all the same."}</span></label>)}
        <label>How do you know they are one person?<input list="why-joined" maxLength={300} value={reason} placeholder="e.g. registered twice, asked the patient" onChange={(e) => setReason(e.target.value)} />
          <datalist id="why-joined">{["Registered twice, asked the patient", "Same person, read from the ID", "Name changed (marriage)", "Birthday typed wrong on one chart"].map((r) => <option key={r} value={r} />)}</datalist></label>
        <div className="row" style={{ marginTop: 12 }}><button className="primary" disabled={!ready} onClick={() => void join()}>Join the two charts</button>
          <button onClick={() => void apart()}>These are two people</button></div>
      </fieldset>
    </Shell>
  );
}

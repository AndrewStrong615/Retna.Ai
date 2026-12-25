"use client";
// Technician intake: measurements once, each tied to its eye; allergies and medications reconciled.
// A value that differs from one already on file is not overwritten silently: both are shown.
import { useEffect, useRef, useState } from "react";
import { api, errText, go, link, qs, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { CancelledView, CLOSED } from "@/components/CancelVisit";
import { ChartLists } from "@/components/ChartLists";
import { OtherChart } from "@/components/JoinCharts";
import { ImagingPanel } from "@/components/Imaging";
import { LanguageChip } from "@/components/Language";
import { measured, say, whenFree } from "@/lib/urgent";
import { Told } from "@/components/UrgentLine";
import { TryAgain } from "@/components/TryAgain";

const FIELDS: [string, string, string][] = [
  ["va_sc", "VA uncorrected", "20/25-2, CF 3 ft, HM, LP"], ["va_cc", "VA corrected", "20/20-1 ..."],
  ["iop", "IOP (mmHg)", "e.g. 16"], ["pupils", "Pupils", "e.g. PERRL, no APD"],
  ["visual_fields", "Fields (confrontation)", "e.g. full"],
  ["refraction", "Glasses (refraction)", "-2.25 -0.50 x 090 add +2.00 20/20"],
];
const KEYS = FIELDS.flatMap(([k]) => [`${k}_od`, `${k}_os`]);
const MEASURED = KEYS.filter((k) => k.startsWith("va_") || k.startsWith("iop"));
// as typed: the server reads the number or refuses it by name (Number("16 ta") became null here and erased the pressure)
const asTyped = (k: string, val: string) => (k.startsWith("iop") ? val.replace(/mm\s*hg/i, "") : val).trim() || null;
const about = (field: string, k: string) => field.slice(0, 2) === k.slice(0, 2) && field.slice(-2) === k.slice(-2);   // the same measurement of the same eye
const UNKNOWN = "\0";   // never equal to what a box holds
const EXTRA = ["eom", "chief_complaint", "dilation_time", "drops_last_used"];
const clock = (s: string) => new Date(s.replace(" ", "T")).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const shown = (k: string, x: string) => (x && k === "dilation_time" ? clock(x) : x);
const labelOf = (k: string) => { if (k === "chief_complaint") return "Reason for visit"; if (k === "dilation_time") return "Dilating drops"; if (k === "drops_last_used") return "Pressure drops last used"; const f = FIELDS.find(([n]) => k.startsWith(n)); return f ? `${f[1]} ${k.slice(-2).toUpperCase()}` : k.toUpperCase(); };

export default function Intake() {
  const [id, setId] = useState("");
  const [enc, setEnc] = useState<any>(null);
  const [v, setV] = useState<Record<string, string>>({});
  const [conflicts, setConflicts] = useState<Record<string, { on_file: string; new: string }> | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  useEffect(() => setId(qs("id")), []);
  // What the boxes held when they last matched the server. A box that differs from it holds something typed and not saved yet:
  // a reload (after a save, or after an allergy was added below) never touches it.
  const saved = useRef<Record<string, string>>({});
  const sent = useRef(0);   // only the newest answer counts: an older one arriving late would blank what was just saved
  const vNow = useRef(v); vNow.current = v;
  const reasonSeen = useRef("");   // the reason on file as this box last showed it; one set by someone else since was never seen
  const askNow = useRef(() => {});
  const load = (n = ++sent.current) => api(`/encounters/${id}`).then((e) => {
    if (n !== sent.current) return;
    setLost("");
    const was = saved.current;
    const now = Object.fromEntries([...KEYS, ...EXTRA].map((k) => [k, (k === "chief_complaint" ? e : e.findings)?.[k]?.toString() ?? ""]));
    saved.current = Object.fromEntries(Object.entries(now).map(([k, x]) => [k, was[k] === UNKNOWN ? UNKNOWN : x]));   // only a save settles those
    if ((vNow.current.chief_complaint ?? "") === (was.chief_complaint ?? "")) reasonSeen.current = now.chief_complaint;   // the box takes it below
    const nums = measured(e.urgent); setEnc(e); setFiled(say({ reasons: nums }));
    if (MEASURED.every((k) => (vNow.current[k] ?? "") === (was[k] ?? ""))) { heard(nums); setDrops(e.context.pressure_change?.ask ?? []); }   // nothing typed and unsaved: what is on file
    else { askedFor.current = ""; setTimeout(() => askNow.current(), 0); }   // some boxes are typed, others may have changed on file: judged together
    setV((cur) => Object.fromEntries(Object.entries(now).map(([k, x]) => [k, (cur[k] ?? "") === (was[k] ?? "") ? x : cur[k]])));
  }).catch((x) => { if (n === sent.current) setLost(errText(x)); });
  useEffect(() => void (id && load()), [id]);
  useEffect(() => { if (enc && location.hash === "#images") document.getElementById("images")?.scrollIntoView(); }, [!!enc]);   // "Add scans" on the visit

  // Urgent measurements (the server decides, app/urgent.py), told while the patient still sits here: asked when a box is left, before anything is saved.
  const [hot, setHot] = useState<{ reasons: any[]; at: number }>({ reasons: [], at: 0 });
  const [drops, setDrops] = useState<string[]>([]);   // the pressure is clearly up (app/pressure_change.py) and these drops against it are on the list: one question
  const asked = useRef(0), askedFor = useRef("{}");
  const [filed, setFiled] = useState("");   // the urgent reasons of what is on file, as the server last said them
  const heard = (reasons: any[] = []) => setHot((h) => (say(h) === say({ reasons }) ? h : { reasons, at: Date.now() }));
  const ask = () => {
    const body = Object.fromEntries(MEASURED.filter((k) => (vNow.current[k] ?? "").trim() !== (saved.current[k] ?? "")).map((k) => [k, asTyped(k, vNow.current[k] ?? "")]));
    if (JSON.stringify(body) === askedFor.current) return;   // a box was only passed through
    askedFor.current = JSON.stringify(body);
    const n = ++asked.current, then = { ...vNow.current };   // a late answer still counts for every number that was not typed over meanwhile
    const current = (r: any) => !MEASURED.some((k) => about(r.field, k) && (vNow.current[k] ?? "") !== (then[k] ?? ""));
    api(`/encounters/${id}/urgent-check`, { body }).then((r) => whenFree(() => { if (n === asked.current) { heard(r.urgent.filter(current)); setDrops(r.ask_drops); } })).catch(() => { askedFor.current = ""; });   // no answer: saving says it
  };
  askNow.current = ask;
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);   // the "Add images" form is open
  const [adding, setAdding] = useState(false);   // an allergy, medication or problem typed below and not saved yet
  const unsaved = adding || Object.entries(v).some(([k, x]) => x.trim() !== (saved.current[k] ?? ""));
  useEffect(() => {   // leaving (J / K, a link, closing the tab) with something typed and not saved asks first
    return askBeforeLeaving(() => unsaved ? "What you typed is not saved yet. Leave and lose it?" : uploading ? "The form for new images is still open. Leave without adding them?" : "");
  }, [unsaved, uploading]);

  // No answer from the server: the values may be on file or not, so those boxes count as unsaved until a save says so.
  const unsure = (x: any, keys: object) => { if (!(x?.status < 500)) for (const k in keys) saved.current[k] = UNKNOWN; };

  const onFile = useRef<any[] | null>(null);   // urgent reasons in the answer to the last save
  async function save(v0 = v): Promise<boolean> {
    const body: Record<string, string | null> = {};
    setMsg(null); setConflicts(null);
    for (const [k, val] of Object.entries(v0)) {
      if (val.trim() === (saved.current[k] ?? "")) continue;   // send only what changed
      body[k] = asTyped(k, val);
    }
    if (!Object.keys(body).length) return true;
    try {
      // the reason is edited knowing the old one, which stood in the box: asked only if someone else changed it meanwhile
      const was = reasonSeen.current;
      const r = await api(`/encounters/${id}/findings`, { method: "PUT", body: "chief_complaint" in body && was ? { ...body, replaces: { chief_complaint: was } } : body });
      for (const k in body) saved.current[k] = v0[k];   // these boxes are saved; one typed into meanwhile is not
      if (r?.urgent) { asked.current++; heard(r.urgent); setDrops(r.ask_drops); setFiled(say({ reasons: r.urgent })); askedFor.current = "{}"; onFile.current = r.urgent; }
      setMsg({ text: "Saved", cls: "ok" }); await load();
      return true;
    } catch (x: any) {
      unsure(x, body);
      if (x.detail?.conflicts) setConflicts(x.detail.conflicts);
      else if (Array.isArray(x.detail)) setMsg({ cls: "bad", text: "Not saved yet. " + x.detail.map((d: any) =>
        `${labelOf(d.loc?.[1] ?? "")} "${d.input}": ${String(d.msg).replace(/^Value error, /, "")}`).join(" · ") });
      else setMsg({ text: errText(x), cls: "bad" });
      return false;
    }
  }
  // The answer to a conflict covers exactly the values shown, never what was typed since; the rest is then saved as usual.
  async function answer(replace: boolean) {
    const c = conflicts!, next = { ...v };
    if (replace) {
      try { await api(`/encounters/${id}/findings`, { method: "PUT", body: { ...Object.fromEntries(Object.entries(c).map(([k, x]) => [k, x.new || null])),
        replaces: Object.fromEntries(Object.entries(c).map(([k, x]) => [k, x.on_file])) } }); }
      catch (x: any) { unsure(x, c);
        return x.detail?.conflicts ? setConflicts(x.detail.conflicts)   // changed again meanwhile: ask again
          : setMsg({ text: errText(x), cls: "bad" }); }
    } else for (const k in c) { next[k] = c[k].on_file; saved.current[k] = UNKNOWN; }   // sent back: if it changed meanwhile, that is asked
    setV(next);
    if (await save(next)) setMsg({ text: "Saved", cls: "ok" });
  }
  async function done() {
    try { await api(`/encounters/${id}/intake-done`, { method: "POST" }); go("/worklist"); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  const again = <TryAgain what={enc ? "What others have entered may be missing here." : "The visit could not be loaded."} err={lost} again={() => load()} />;
  if (!enc) return <Shell>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const locked = CLOSED.includes(enc.status);
  const orders = (enc.context.open_tasks ?? []).filter((t: any) => t.kind === "order");
  const counted = KEYS.filter((k) => !k.startsWith("refraction"));   // not every visit needs glasses measured
  const filled = counted.filter((k) => (v[k] ?? "").trim()).length;
  const ini = `${enc.first_name?.[0] ?? ""}${enc.last_name?.[0] ?? ""}`;
  const age = enc.dob ? Math.floor((Date.now() - new Date(enc.dob).getTime()) / 3.15576e10) : null;
  const lock = async (f: () => Promise<unknown>) => { setBusy(true); try { await f(); } finally { setBusy(false); } };   // nothing can be typed while saving
  const send = async () => {
    const known = Date.now() - hot.at > 1500 ? hot.reasons.map((r) => r.text) : [];   // what stood here long enough to be read
    onFile.current = null;
    if (await save()) {
      const news = (onFile.current ?? hot.reasons).filter((r: any) => !known.includes(r.text));
      if (news.length) return setMsg({ text: `Saved, not sent yet. Urgent: ${say({ reasons: news })}. Not sure? Measure again. If it is right, tell the doctor now and press "Save and send to doctor" again.`, cls: "bad" });
      if (adding) setMsg({ text: "Not sent yet: something typed under allergies, medications or problems below is not saved. Save or cancel it first.", cls: "bad" });
      else if (uploading) setMsg({ text: "Not sent yet: images below are not uploaded. Upload them or cancel the upload first.", cls: "bad" });
      else await done();
    }
  };
  const type = (k: string, x: string) => {
    setV((cur) => ({ ...cur, [k]: x }));
    if (MEASURED.includes(k)) {   // what was said about the old number goes at once; leaving the box asks again
      askedFor.current = "";
      setMsg((m) => (m?.text.startsWith("Saved, not sent yet") ? null : m));
      setHot((h) => (h.reasons.some((r) => about(r.field, k)) ? { ...h, reasons: h.reasons.filter((r) => !about(r.field, k)) } : h));
    }
    if (conflicts?.[k]) setConflicts(null);   // the question was about the value before: the next save asks again
  };
  // one box per eye, the same four measurements in each (2 x 2), so the technician fills OD then OS without crossing
  const eyeBox = (e: "od" | "os") => (
    <div className="box"><h3><span className={e}>{e.toUpperCase()}</span> {e === "od" ? "Right eye" : "Left eye"}</h3>
      <div className="grid2s">
        {FIELDS.map(([k, label, ph]) => (
          <label key={k} className="fld" style={k === "refraction" ? { gridColumn: "1 / -1" } : undefined}>{label.replace("VA ", "Vision ").replace(" (mmHg)", "")}
            <span className="inw"><input value={v[`${k}_${e}`] ?? ""} placeholder={ph} disabled={locked} aria-label={`${label} ${e.toUpperCase()}`}
              inputMode={k === "iop" ? "numeric" : "text"} onChange={(ev) => type(`${k}_${e}`, ev.target.value)} onBlur={MEASURED.includes(`${k}_${e}`) ? ask : undefined} />{k === "iop" && <span className="u">mmHg</span>}</span>
            {k === "refraction" && enc.context.last_refraction?.[e] && <span className="src">Last time: {enc.context.last_refraction[e]} · {day(enc.context.last_refraction.on)}{enc.context.last_refraction.corrected ? `, ${enc.context.last_refraction.corrected}` : ""}{enc.context.last_refraction.amended ? ", note amended later" : ""}</span>}</label>))}
      </div></div>);
  const onFileNow = filed === say(hot);
  const words = (enc.urgent?.reasons ?? []).filter((r: any) => !measured(enc.urgent).includes(r));   // what they came with
  // said before the drops, never refused; after them the pressure can no longer be taken first
  const noDrops = [...hot.reasons.filter((r) => r.field.startsWith("iop")).map((r) => r.text), ...(enc.context.before_drops ?? [])];
  const noIop = !v.dilation_time && !(v.iop_od ?? "").trim() && !(v.iop_os ?? "").trim();
  return (
    <Shell crumb={<><span>Intake</span><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}
      right={enc.intake_done_at ? <span className="chipl"><i />intake complete</span> : undefined}>
      <div className="ph"><div className="who2p"><span className="pav" aria-hidden="true">{ini}</span>
        <div><h1 className="nm">{enc.last_name}, {enc.first_name}</h1>
          <div className="meta">{age != null && `${age} y · `}DOB {enc.dob} <a href={link(`/patient?id=${enc.patient_id}`)}><LanguageChip p={enc} ask /></a></div></div></div>
        <div className="r"><button onClick={() => lock(() => save())} disabled={locked || busy}>Save</button>
          <button className="primary" onClick={() => lock(send)} disabled={locked || busy}>Save and send to doctor</button></div></div>
      <div className="bar" role="progressbar" aria-label="Measurements filled" aria-valuemin={0} aria-valuemax={counted.length} aria-valuenow={filled} style={{ margin: "4px 0 22px" }}><i style={{ width: `${(100 * filled) / counted.length}%` }} /></div>
      {enc.status === "cancelled" && <CancelledView enc={enc} />}
      <Msg m={msg} />
      {orders.length > 0 && (
        <div className="callout" style={{ marginBottom: 14 }}><b>Orders still open from earlier visits. Check them while the patient is here.</b>
          {orders.map((t: any) => <div key={t.task_id}>{t.title} {EYE(t.eye)} <span className="src">ordered {day(t.created_at)}{t.due_on ? ` · look again ${t.due_on}` : ""}{t.detail ? ` · ${t.detail}` : ""}</span></div>)}
          <a className="btn" style={{ marginTop: 8 }} href={link("/tasks")}>Mark it done on the Tasks page</a>
        </div>)}
      <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      {!locked && words.length > 0 && <div className="urgline" style={{ margin: "0 0 14px" }} data-testid="urgent-words"><b>Urgent: {say({ reasons: words })}</b><span>{enc.urgent.noted_by ? `${enc.urgent.noted_by} has seen this.` : "On top of the doctor's list until they begin."}</span></div>}
      {!locked && <Told e={enc} />}
      <label className="fld" style={{ marginBottom: 14 }}>Reason for visit
        <input value={v.chief_complaint ?? ""} maxLength={1000} placeholder="Ask the patient: what brings you in today?" disabled={locked} aria-label="Reason for visit" onChange={(ev) => type("chief_complaint", ev.target.value)} /></label>
      <div className="grid2c">{eyeBox("od")}{eyeBox("os")}</div>
      {!locked && hot.reasons.length > 0 && (
        <div className="callout r urgnow" role="alert" data-testid="urgent">
          <b>Urgent: {say(hot)}</b>
          <div>{!onFileNow ? <>Not sure? Measure again. If it is right, tell the doctor now.<span className="more"> Once saved, this patient stands on top of the doctor's list.</span></>
            : enc.urgent?.noted_by && say({ reasons: measured(enc.urgent) }) === filed ? `${enc.urgent.noted_by} has seen this.` : <>Tell the doctor now.<span className="more"> This patient stands on top of the doctor's list.</span></>}</div>
          {!onFileNow && <div className="row" style={{ marginTop: 8 }}><button className="primary mini" onClick={() => lock(() => save())}>Save now</button></div>}
        </div>)}
      {(drops.length > 0 || v.drops_last_used || saved.current.drops_last_used) && (
        <div style={{ marginTop: 14 }} data-testid="ask-drops">
          <label className="fld">{drops.length > 0 ? `The pressure is up. Ask the patient: when did you last use ${drops.join(" and ")}?` : "Pressure drops last used"}
            <input value={v.drops_last_used ?? ""} maxLength={200} placeholder="In the patient's words, e.g. ran out 2 weeks ago" disabled={locked} aria-label="Pressure drops last used" onChange={(ev) => type("drops_last_used", ev.target.value)} /></label>
          {!locked && !v.drops_last_used && <div className="row" style={{ marginTop: 6, gap: 8 }}>{["This morning", "Last night"].map((x) => <button key={x} className="mini" onClick={() => type("drops_last_used", x)}>{x}</button>)}</div>}
        </div>)}
      <label className="fld" style={{ marginTop: 14 }}>Motility (EOM), both eyes
        <input value={v.eom ?? ""} placeholder="e.g. full OU" disabled={locked} aria-label="EOM" onChange={(ev) => type("eom", ev.target.value)} /></label>
      <div className="row" style={{ marginTop: 14, gap: 8 }}>
        {v.dilation_time ? <><span role="status">Dilating drops given <b>{clock(v.dilation_time)}</b></span>
          {!locked && <button className="link" aria-label="Dilating drops not given" onClick={() => type("dilation_time", "")}>Not given</button>}</>
          : !locked && <button className="mini" onClick={() => type("dilation_time", new Date().toISOString())}>Dilating drops given now</button>}{!locked && noIop && <span className="src">Pressure first: not measured yet</span>}</div>
      {!locked && noDrops.length > 0 && <p className="warn" style={{ margin: "6px 0 0" }} data-testid="before-drops">
        {v.dilation_time ? "Drops were given. Tell the doctor: " : "Ask the doctor before dilating drops: "}<b>{noDrops.join(" · ")}</b></p>}
      {conflicts && (
        <div className="callout" role="alert" style={{ marginTop: 16 }}>
          <b>Different from what is already on file:</b>
          {Object.entries(conflicts).map(([k, c]) => <div key={k}>{labelOf(k)}: on file <b>{shown(k, c.on_file)}</b>, you entered <b>{shown(k, c.new) || "nothing (emptied)"}</b></div>)}
          <div className="row" style={{ marginTop: 10, gap: 8 }}>
            <button className="primary mini" disabled={busy} onClick={() => lock(() => answer(false))}>Keep what is on file</button>
            <button className="mini" disabled={busy} onClick={() => lock(() => answer(true))}>Replace with my values (both kept in the audit log)</button>
          </div>
        </div>
      )}
      <div className="box" style={{ marginTop: 16 }}>
        <h3>Reconcile with the patient <span className="r">allergies, medications, problems</span></h3>
        <OtherChart pid={enc.patient_id} rows={enc.context.other_charts} mixed={enc.context.mixed_up} />
        <ChartLists pid={enc.patient_id} lists={enc.context} onChange={() => load()} onTyping={setAdding} />
      </div>
      </fieldset>
      <div className="box" id="images" style={{ marginTop: 16 }}><ImagingPanel pid={enc.patient_id} encounterId={enc.encounter_id} visitDay={String(enc.date_of_service).slice(0, 10)} compact canUpload={!locked && role() !== "admin"} onForm={setUploading} /></div>
    </Shell>
  );
}

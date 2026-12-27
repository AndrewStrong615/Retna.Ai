"use client";
// Today's encounters. Technicians open the intake screen, physicians the one-screen visit.
// 2026-12-18 refinement (Focus + Paper, after PR 82): one place for each fact. The page answers, in this order:
//   who is next and why (the "Next" card, with intake values, allergies and how long they have waited), then the rest
//   of the day as one aligned list (arrival time, name and age, reason, one status). Counts live in the title line and
//   the tabs only; the sidebar keeps the compact day timeline. Patterns: Linear's grouped list with one selected row,
//   Apple Health / Oura's "one number, one comparison", Airbnb's empty states that offer the next step.
// The list is the clinic's whole day: GET /encounters has no assigned-provider filter, so nothing here says "my".
// Urgent patients (a measurement, or the words they came with) stand above everybody else for the physician, also while the technician still has them; for the technician those with urgent words (lib/urgent.ts).
// Above it, for a physician only: their own visits from earlier days that were never signed, and those of a physician who no longer can (GET /encounters/unsigned).
import { useCallback, useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, role, type Role } from "@/lib/api";
import dynamic from "next/dynamic";
import { AssistantHint, LEFT_OUT } from "@/components/Demo";
import { DemoReset, Shell } from "@/components/Shell";
import { saidNone } from "@/components/ChartLists";
import { LanguageChip } from "@/components/Language";
import { PatientPicker } from "@/components/PatientPicker";
import { shortcutBlocked } from "@/lib/keys";
import { ageOf, clock, minsSince, span } from "@/lib/time";
import { nextUrgent, say, waitsFirst, whenFree } from "@/lib/urgent";
import { Reason } from "@/components/UrgentLine";
import { TryAgain } from "@/components/TryAgain";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";

const ClinicBox = dynamic(() => import("@/components/encounter/Clinic").then((m) => m.ClinicBox), { ssr: false });
const done = (e: any) => e.status === "signed" || e.status === "billed";
const stage = (e: any) => done(e) ? e.status : e.left_unseen ? "left unseen" : e.intake_done_at ? "ready for doctor" : "waiting for intake";
// one status vocabulary everywhere (same words and dots as the sidebar): ready / in intake / signed
const DOT: Record<string, string> = { "ready for doctor": "ready", "waiting for intake": "intake", signed: "done", billed: "done", "left unseen": "done" };
const LONG_WAIT = 30;   // minutes: from here a wait is shown in amber

/** "Remind me ..." of the doctor whose list this is, kept with the visit until "Done": a patient whose drops are working is not forgotten. */
const Told = ({ e }: { e: any }) => (ASSISTANT_ENABLED && e.reminders > 0 ? <span className="told" data-testid="wl-reminders"> · {e.reminders === 1 ? "1 reminder" : `${e.reminders} reminders`}</span> : null);

export default function Worklist() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [me, setMe] = useState<Role | null>(null);
  const [name, setName] = useState("");
  const [uid, setUid] = useState<string | null>(null);
  const [walkIn, setWalkIn] = useState(false);
  const [tab, setTab] = useState(0);
  const [err, setErr] = useState("");
  const [late, setLate] = useState<any[] | null>(null);   // earlier days' visits still to sign; null = not known yet
  const [lateErr, setLateErr] = useState(false), [lost, setLost] = useState("");   // lost: why today could not be loaded
  const [, tick] = useState(0);
  const now = useRef<() => unknown>(() => {});   // reads the day again
  const [loads, setLoads] = useState(0);   // bumped by every list refresh: the Next card re-fetches its details with it
  useEffect(() => {
    const known = role(); setMe(known);
    api<{ user_id: string; full_name?: string | null }>("/auth/me", { background: true }).then((r) => { if (!known) { setMe(role()); load(true); } /* a new tab: the role is known only now */ setName(r.full_name ?? ""); setUid(r.user_id); }).catch(() => {});   // for the greeting, and whose urgent patient it is
    // Latest request wins (PR 83 review round 4): the timer, focus and the first load can overlap, and an OLDER answer that
    // arrives last (data or error) would put back a stale day, e.g. a signed patient as "next" for N to open. Each request
    // is numbered; an answer is used only if no newer request has been sent since.
    // The timer waits while a request is under way: on a silent connection each poll would overtake the one before, and nobody would be told.
    let sent = 0, running = 0;
    const load = (background = false) => {
      const n = ++sent; setLoads((k) => k + 1);
      running++;
      const old = role() === "provider" && api<any[]>("/encounters/unsigned", { background })
        .then((r) => { if (n === sent) { setLate(r); setLateErr(false); } })
        .catch(() => { if (n === sent) setLateErr(true); });
      const day = api<any[]>("/encounters", { background })
        .then((r) => whenFree(() => { if (n === sent) { setRows(r); setLost(""); } }))
        .catch((x) => { if (n === sent) setLost(errText(x)); });
      return Promise.all([day, old]).finally(() => running--);
    };
    now.current = load; load();
    const t = setInterval(() => running || load(true), 10000);   // picks up check-ins and finished intakes without a reload
    const m = setInterval(() => tick((n) => n + 1), 30000);   // waits keep counting between loads
    // back on this tab or window (another tab may have changed the day): refresh at once instead of waiting for the timer
    const back = () => { if (document.visibilityState === "visible") load(true); };
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    return () => { sent++; clearInterval(t); clearInterval(m); window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); };
  }, []);
  const tech = me === "technician";
  const order = tech ? ["waiting for intake", "ready for doctor", "left unseen", "signed", "billed"] : ["ready for doctor", "waiting for intake", "left unseen", "signed", "billed"];
  // within a group: who has waited longest first (intake done for the doctor, arrival for intake), signed by time signed
  const since = (e: any) => (done(e) ? e.signed_at : e.intake_done_at && !tech ? e.intake_done_at : e.created_at) ?? "";
  const top = (e: any) => waitsFirst(e, tech) && !(tech && e.left_unseen);
  const sorted = [...(rows ?? [])].sort((a, b) => Number(top(b)) - Number(top(a)) || order.indexOf(stage(a)) - order.indexOf(stage(b)) || String(since(a)).localeCompare(String(since(b))));
  const open = (e: any) => go((tech && !done(e) ? "/intake?id=" : "/visit?id=") + e.encounter_id);

  async function startWalkIn(pid: string) {
    try {
      const [now, who] = await Promise.all([api<any[]>("/encounters"), api("/auth/me")]);
      const mine = now.find((e) => e.patient_id === pid && e.provider_id === who.user_id && !done(e));
      if (mine) return void open(mine);   // already checked in: that visit, never a second one beside it
      const e = await api("/encounters", { body: { patient_id: pid } }); go((tech ? "/intake?id=" : "/visit?id=") + e.encounter_id); }
    catch (x) { setErr(errText(x)); }
  }

  const mine = tech ? "waiting for intake" : "ready for doctor";
  const TABS: [string, string[]][] = [
    ["All today", order],
    [tech ? "Needs intake" : "Ready", [mine]],
    [tech ? "Sent to doctor" : "In intake", [tech ? "ready for doctor" : "waiting for intake"]],
    ["Signed", ["signed", "billed"]],
  ];
  const shown = sorted.filter((e) => TABS[tab][1].includes(stage(e)));
  const ready = sorted.filter((e) => stage(e) === mine);
  const next = tech ? nextUrgent(ready, uid, tech) ?? ready[0] : me === "provider" ? nextUrgent(sorted, uid) ?? ready.find((e) => !waitsFirst(e)) ?? ready[0] : undefined;
  const n = (st: string) => sorted.filter((e) => stage(e) === st || (st === "signed" && stage(e) === "billed")).length;
  const hour = new Date().getHours();
  const title = tech ? "Intake queue" : me === "provider" ? (hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening") + (name ? `, ${name}` : "") : "Today's encounters";
  const toSee = n("ready for doctor") + n("waiting for intake");
  const GROUP: Record<string, string> = { "ready for doctor": me === "provider" ? "Ready for you" : "Ready for doctor", "waiting for intake": "In intake", signed: "Signed", billed: "Billed", "left unseen": "Left before being seen: finish or cancel the visit" };
  useEffect(() => {
    const key = (ev: KeyboardEvent) => { if (ev.key === "n" && next && !shortcutBlocked(ev)) { ev.preventDefault(); open(next); } };
    addEventListener("keydown", key); return () => removeEventListener("keydown", key);
  });

  const loading = rows === null && !lost;
  return (
    <Shell crumb={<b>Today</b>} right={<span className="chipl"><i />Live · updates every 10 s</span>}>
      <div className="ph"><div><h1>{title}</h1>
        <div className="sub" data-testid="day-line">{new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
          {rows && <> · {rows.length} visit{rows.length === 1 ? "" : "s"} · <b>{toSee}</b> still to see · {n("signed")} signed</>}</div></div>
        <div className="r">
          {me === "provider" && <button onClick={() => setWalkIn(!walkIn)} aria-expanded={walkIn}>{walkIn ? "Close" : "+ Walk-in"}</button>}
        </div></div>
      {walkIn && <div className="card"><PatientPicker action="Start visit" onPick={(p) => startWalkIn(p.patient_id)} /></div>}
      {ASSISTANT_ENABLED && me === "provider" && <ClinicBox />}
      {DEMO && me === "provider" && <AssistantHint />}
      {err && <p className="bad" role="alert">{err}</p>}
      <TryAgain what={rows ? "Today's list may be out of date." : "Today's visits could not be loaded."} err={lost} again={() => now.current()} />
      <TryAgain what="Could not check for unsigned visits from earlier days." err={lateErr ? "Trying again." : ""} again={() => now.current()} />
      {late && late.length > 0 && (
        <div className="qlist wl" aria-label="Unsigned visits from earlier days" data-testid="unsigned-earlier" style={{ marginBottom: 16 }}>
          <div className="grp"><i className="sdot intake" aria-hidden="true" />Not signed, from earlier days <em>{late.length}</em></div>
          {late.map((e) => (
            <button key={e.encounter_id} className="li" onClick={() => open(e)} data-testid="unsigned-row">
              <span className="tm" title="Visit date">{new Date(String(e.date_of_service).slice(0, 10) + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" })}</span>
              <span className="who"><b>{e.last_name}, {e.first_name}</b>{ageOf(e.dob) != null && <span className="m"> {ageOf(e.dob)}</span>}</span>
              <span className="why m"><LanguageChip p={e} /> {e.physician_gone && <span className="warn" data-testid="physician-gone">{e.physician_gone} can no longer sign: you can only cancel it · </span>}<Why e={e} /><Reason e={e} none="no reason given" /><Told e={e} /></span>
              <span className="st"><span className="pill info">{e.note_started ? "note not signed" : e.left_unseen ? "left before being seen" : "no note yet"}</span></span>
              <span className="go" aria-hidden="true">›</span>
            </button>))}
        </div>)}
      {loading && <div className="nextcard skel" aria-busy="true"><span /><span /><span /></div>}
      {next && <NextCard key={next.encounter_id} e={next} tech={tech} refresh={loads} onOpen={() => open(next)} />}
      {rows && !next && (me === "provider" || tech) && rows.length > 0 && (
        <div className="nextcard calm" data-testid="caught-up"><div><small>{tech ? "Intake" : "Up next"}</small>
          <b>{n("waiting for intake") && !tech ? `Nobody ready yet. ${n("waiting for intake")} in intake with the technician.` : me === "provider" && (lateErr || !late || late.length) ? "Nobody left to see today." : "All caught up."}</b>
          <span className="m">{n("signed")} of {rows.length} visits signed today.</span></div></div>)}
      {rows && rows.length > 0 && (
        <div className="tabs" role="tablist" aria-label="Filter today's visits">
          {TABS.map(([label, st], k) => (
            <button key={label} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
              {label}<b>{sorted.filter((e) => st.includes(stage(e))).length}</b></button>))}
        </div>)}
      {rows && (
        <div className="qlist wl" aria-label="Today's visits">
          {rows.length === 0 && (
            <div className="empty big" data-testid="empty-day"><b>No patients checked in yet today.</b>
              <span>{me === "provider" ? "Start a walk-in, or patients appear here as soon as the front desk checks them in." : "Patients appear here as soon as the front desk checks them in."}</span>
              <span className="row">{me === "provider" && <button className="primary" onClick={() => setWalkIn(true)}>Start a walk-in</button>}
                {DEMO && <DemoReset className="" />}</span></div>)}
          {rows.length > 0 && shown.length === 0 && (
            <div className="empty big"><b>{tab === 1 ? (tech ? "Nobody waiting for intake." : "Nobody ready right now.") : tab === 3 ? "Nothing signed yet today." : "Nobody here right now."}</b>
              <span className="row"><button onClick={() => setTab(0)}>Show all today</button></span></div>)}
          {shown.map((e, k) => {
            const st = stage(e), grp = (x: any) => (top(x) ? "urgent" : stage(x)), g = grp(e), head = k === 0 || grp(shown[k - 1]) !== g, a = ageOf(e.dob);
            const w = done(e) || e.left_unseen ? null : minsSince(tech || !e.intake_done_at ? e.created_at : e.intake_done_at);
            return (
              <div key={e.encounter_id} style={{ display: "contents" }}>
                {head && <div className={"grp" + (g === "urgent" ? " urg" : "")}><i className={"sdot " + (g === "urgent" ? "urg" : DOT[st])} aria-hidden="true" />{g === "urgent" ? "Urgent" : GROUP[st]} <em>{shown.filter((x) => grp(x) === g).length}</em></div>}
                <button className={"li" + (e === next ? " sel" : "") + (done(e) ? " dim" : "")} onClick={() => open(e)} data-testid="wl-row">
                  <span className="tm" title="Checked in">{clock(e.created_at)}</span>
                  <span className="who"><b>{e.last_name}, {e.first_name}</b>{a != null && <span className="m"> {a}</span>}</span>
                  <span className="why m"><LanguageChip p={e} /> <Why e={e} other={!tech && top(e) && uid && e.provider_id !== uid ? e.provider : null} /><Reason e={e} none="no reason given" /><Told e={e} /></span>
                  <span className="st">
                    <span className={"pill " + (st === "ready for doctor" ? "ok" : st === "waiting for intake" ? "info" : "")}>{st}</span>
                    <span className={"w" + (w != null && w >= LONG_WAIT ? " long" : "")}>
                      {done(e) ? (e.signed_at ? clock(e.signed_at) : "") : w != null ? span(w) : ""}</span>
                  </span>
                  <span className="go" aria-hidden="true">{e === next ? <kbd>N</kbd> : "›"}</span>
                </button>
              </div>);
          })}
        </div>)}
      {rows && rows.length > 0 && <p className="wlfoot">{(me === "provider" || tech) && <span className="kh"><kbd>N</kbd> opens the next patient · <kbd>J</kbd> <kbd>K</kbd> move between visits</span>}
        {DEMO && <><span style={{ marginLeft: "auto" }}>Demo data lives only in this browser.</span><button className="link" onClick={() => alert(LEFT_OUT)}>What the demo leaves out…</button><DemoReset className="link" /></>}</p>}
    </Shell>
  );
}

// The urgent measurement or words in front of the visit's reason; once a physician has noted it, it stays readable but no longer shouts.
function Why({ e, other }: { e: any; other?: string | null }) {
  return !e.urgent ? null : <><span className={e.urgent.first ? "urgt" : "warn"} data-testid="urgent-why">{say(e.urgent)}</span>{e.urgent.noted_by && ` · noted by ${e.urgent.noted_by}`}{other && ` · ${other}`} · </>;
}

// The one patient to see (or take to intake) next: identity, reason, wait, intake values and anything that needs care.
// Values come from the encounter itself (GET /encounters/{id}), the same answer the visit screen opens with.
// Safety rules (PR 83 review round 3):
//  - clinical details are BOUND to the encounter id: they are stored with the id they were fetched for, and drawn only when
//    that id is the visit on the card (the card is also keyed by the id, so a new patient starts empty). No render can show
//    one patient's VA / IOP / allergies under another patient's name, even for a frame.
//  - they are re-fetched with every worklist refresh (10 s, and at once when the tab comes back), not only when the patient
//    changes; each request is numbered and only the newest one's answer is used, so a slow older answer never replaces a
//    newer one.
//  - a failed refresh is said on the card: before any details, "Could not load"; after, the last details stay with
//    "Not updated since <time>", in amber, with Retry.
function NextCard({ e, tech, refresh, onOpen }: { e: any; tech: boolean; refresh: number; onOpen: () => void }) {
  const id = e.encounter_id;
  const [got, setGot] = useState<{ id: string; data: any; at: number } | null>(null);
  const [fail, setFail] = useState<{ id: string; at: number } | null>(null);
  const seq = useRef(0);
  const fetchNow = useCallback(() => {
    const n = ++seq.current;
    api<any>("/encounters/" + id, { background: true }).then((r) => {
      if (n !== seq.current || (r?.encounter_id && r.encounter_id !== id)) return;   // superseded, or not this visit
      setGot({ id, data: r, at: Date.now() }); setFail(null);
    }).catch(() => { if (n === seq.current) setFail({ id, at: Date.now() }); });
  }, [id]);
  useEffect(() => { fetchNow(); }, [fetchNow, refresh]);
  useEffect(() => () => { seq.current++; }, []);   // unmounted: any answer still on its way is ignored
  const d = got && got.id === id ? got.data : null;
  const failed = fail && fail.id === id ? fail : null;
  const stale = d && failed && failed.at >= (got?.at ?? 0);
  const f = d?.findings ?? {}, ctx = d?.context ?? {};
  const w = minsSince(tech || !e.intake_done_at ? e.created_at : e.intake_done_at), a = ageOf(e.dob);
  const pair = (od: any, os: any) => (od == null && os == null ? null : <><b>{od ?? "—"}</b><i className="od">OD</i><b>{os ?? "—"}</b><i className="os">OS</i></>);
  const va = pair(f.va_sc_od ?? f.va_cc_od, f.va_sc_os ?? f.va_cc_os), iop = pair(f.iop_od, f.iop_os);
  const prev = (ctx.previous ?? [])[0];
  const stops = (ctx.alerts ?? []).filter((x: any) => x.severity === "stop" || x.severity === "warn");
  const urgent = waitsFirst(e, tech);
  return (
    <section className={"nextcard" + (urgent ? " urg" : "")} aria-label={tech ? "Next for intake" : "Next patient"} data-testid="next-card">
      <div className="nc-main">
        <small>{urgent && <span className="urgt">Urgent</span>}{tech ? `${urgent ? " · " : ""}Next for intake` : !urgent && "Next"}{w != null && <> · <span className={w >= LONG_WAIT ? "long" : ""}>{e.intake_done_at && !tech ? "ready" : "arrived"} {span(w)} ago</span></>}{!tech && !e.intake_done_at && " · still with the technician"}</small>
        <h2><button className="nc-name" onClick={onOpen}>{e.last_name}, {e.first_name}</button>{a != null && <span className="m">{a} y</span>}</h2>
        {urgent && <p className="nc-urg" data-testid="nc-urgent">{say(e.urgent)}</p>}
        <p className="nc-why"><LanguageChip p={e} /> <Reason e={e} none="No reason given" /><Told e={e} />{prev && <span className="m"> · last visit {new Date(String(prev.date_of_service).slice(0, 10) + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}{prev.assessment_text ? `: ${prev.assessment_text}` : ""}</span>}</p>
        {!tech && <div className="nc-facts" aria-live="polite" data-encounter={d ? id : undefined}>
          {!d ? (failed ? <span className="fact miss" data-testid="nc-error">Could not load intake details. <button className="link" onClick={fetchNow}>Retry</button></span>
            : <span className="m">Loading intake…</span>) : <>
            {va ? <span className="fact"><span className="k">VA</span>{va}</span> : <span className="fact miss">VA not measured</span>}
            {iop ? <span className="fact"><span className="k">IOP</span>{iop}</span> : <span className="fact miss">IOP not measured</span>}
            {(ctx.allergies ?? []).length > 0 ? <span className="fact al">Allergy · {(ctx.allergies ?? []).map((x: any) => x.substance).join(", ")}</span> : <span className="fact m">{saidNone(ctx, "allergies") ? `No known allergies · asked ${saidNone(ctx, "allergies").asked_on}` : "No allergies recorded"}</span>}
            {stops.length > 0 && <span className="fact al" title={stops.map((x: any) => x.message).join("\n")}>{stops.length} alert{stops.length > 1 ? "s" : ""}</span>}
            {stale && <span className="fact miss" data-testid="nc-stale">Not updated since {clock(new Date(got!.at).toISOString())}. <button className="link" onClick={fetchNow}>Retry</button></span>}
          </>}
        </div>}
      </div>
      <button className="primary big nc-open" onClick={onOpen}>{tech ? "Start intake" : "Open visit"} <kbd>N</kbd></button>
    </section>
  );
}

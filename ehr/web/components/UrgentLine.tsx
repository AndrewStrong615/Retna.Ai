"use client";
// On an open visit: a measurement or words that must not wait (the server decides, app/urgent.py). "Noted" puts the patient back in the usual order for these values
// or better ones; the reason stays. Only the visit's own doctor can note it. The sidebar reads today's list every 20 s; when that list says something else
// about this patient than this page does, the page reads its chart again (one more look at the chart only when there is news).
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { clock } from "@/lib/time";
import { say, VISITS } from "@/lib/urgent";

// The visit's reason on a list. Worrying words that move nobody (`worry`) stand out: the reason itself, or before it what was said on the phone.
export function Reason({ e, none }: { e: any; none: string }) {
  const worry: string[] = e.worry ?? [], own = e.chief_complaint;
  return <>{worry.filter((w) => w !== own).map((w) => <span key={w} className="warn" data-testid="worry">{w} · </span>)}{worry.includes(own) ? <span className="warn" data-testid="worry">{own}</span> : own || none}</>;
}

// On an open visit: the words from the phone or the booking that move nobody. The visit's own reason stands on the page already.
export function Told({ e }: { e: any }) {
  const told = (e.worry ?? []).filter((w: string) => w !== e.chief_complaint);
  return told.length ? <p className="warn" data-testid="told">Before the visit, {told.join(" · ")}</p> : null;
}

const state = (e: any) => `${say(e.urgent)}|${e.urgent?.first ?? ""}|${(e.worry ?? []).join("|")}`;
export function UrgentLine({ enc, provider, refresh }: { enc: any; provider: boolean; refresh: (background?: boolean) => unknown }) {
  const text = say(enc.urgent), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const now = useRef({ enc, refresh }); now.current = { enc, refresh };
  useEffect(() => {
    const news = (ev: Event) => {
      const row = (ev as CustomEvent).detail.find((e: any) => e.encounter_id === now.current.enc.encounter_id);
      // (signed or cancelled in another window: not news of this kind)
      if (row && ["queued", "in-progress"].includes(row.status) && state(row) !== state(now.current.enc)) now.current.refresh(true);
    };
    addEventListener(VISITS, news);
    return () => removeEventListener(VISITS, news);
  }, []);
  useEffect(() => setErr(""), [text]);
  if (!text) return <Told e={enc} />;
  const { first, noted_by, noted_at, for: other } = enc.urgent;
  const note = async () => {
    setBusy(true);
    try { await api(`/encounters/${enc.encounter_id}/urgent-noted`, { body: { seen: enc.urgent.reasons.map((r: any) => r.text) } }); setErr(""); }
    catch (x) { setErr(errText(x)); }
    await refresh();   // noted, or measured again meanwhile: either way the page shows what is on file now
    setBusy(false);
  };
  return (<>
    <div className={"urgline" + (first ? "" : " noted")} role={first ? "alert" : undefined} data-testid="urgent">
      <b>{first && "Urgent: "}{text}</b>
      {!first ? <span>noted by {noted_by}, {clock(noted_at)}</span>
        : other ? <span>{other}&apos;s patient</span>
        : provider && <button onClick={note} disabled={busy} title="Takes the patient off the top of your list. The reason stays visible, and a worse value puts them back.">Noted</button>}
      {err && <span className="bad">{err}</span>}
    </div><Told e={enc} /></>);
}

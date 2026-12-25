"use client";
// The statement of one patient: what is left to pay, on paper (backend/app/statements.py). It writes itself. Usually nobody comes here: Balances prints everybody's at once.
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { LanguageChip } from "@/components/Language";
import { longDay, Missing, notPrinted, Statement, usd, usePaper } from "@/components/Paper";
import { Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { clock } from "@/lib/time";

export default function StatementPage() {
  const [s, setS] = useState<any>(null);
  const [old, setOld] = useState("");      // an earlier page that is shown
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const id = useRef(""), number = useRef(""), asked = useRef(0);
  const { print, paper } = usePaper();
  const load = async () => {
    const n = ++asked.current;
    try { const x = await api(`/patients/${id.current}/statement`); if (n === asked.current) { id.current = x.patient_id; setS(x); setLost(""); } } catch (x) { if (n === asked.current) setLost(errText(x)); }
  };
  useEffect(() => { id.current = new URLSearchParams(location.search).get("id") ?? ""; void load(); }, []);
  const go = async (again?: string) => {      // again: the one printed today once more (a paper jam), so that it is on file once
    if (busy) return;
    setBusy(true); setMsg(null); number.current ||= again ?? crypto.randomUUID();      // the same number until it is printed: pressing again after a lost answer is not a second statement
    try { const x = await api(`/patients/${id.current}/statement`, { body: { statement_id: number.current, version: s.page?.version ?? "", last: s.printed[0]?.statement_id ?? null } }); number.current = ""; setMsg({ text: "Ready for the printer.", cls: "ok" }); print(<Statement s={x} />); await load(); }
    catch (x: any) { setMsg({ text: notPrinted(x), cls: "bad" }); if (x?.status === 409) { number.current = ""; await load(); } }
    setBusy(false);
  };
  const again = <TryAgain what={s ? "This page could not be refreshed." : "The statement could not be loaded."} err={lost} again={load} />;
  if (!s) return <Shell crumb={<b>Statement</b>}>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const last = s.printed[0], again1 = s.again ?? undefined;      // printed in the last days and still right, word for word: the same page once more, not a second one
  return (
    <Shell crumb={<><a href={link("/balances")}>Balances</a><span aria-hidden="true">›</span><a href={link(`/patient?id=${s.patient_id}`)}>{s.first_name} {s.last_name}</a><span aria-hidden="true">›</span><b>Statement</b></>}>
      <div className="preview">
        <h1>Statement for {s.first_name} {s.last_name} <LanguageChip p={s} /></h1>
        <Msg m={msg} />{again}
        {s.last?.too_much && <p className="warn" data-testid="too-much"><b>The statement of {longDay(s.last.day)} asks for too much now.</b> Send this one: it tells the patient not to pay the old amount.</p>}
        {Number(s.on_hold) > 0 && <p className="muted" data-testid="on-hold">{usd(s.on_hold)} of the balance is not asked for yet, because an insurer has not decided or a claim is being corrected.</p>}
        {s.page && s.no_address && <p className="warn">No complete address on file. Hand this page over, or add the address on the <a href={link(`/patient?id=${s.patient_id}`)}>patient&apos;s page</a>.</p>}
        {s.page && s.missing.length > 0 && <Missing keys={s.missing} />}
        {!s.page && <p data-testid="nothing">{s.unknown.length ? "Nothing to ask for yet: no bill of this patient is certain." : "Nothing left to pay."}</p>}
        {(s.page || again1) && <div className="row" style={{ margin: "14px 0 6px", gap: 12, alignItems: "center" }}><button className={again1 ? "" : "primary"} disabled={busy} onClick={() => void go(again1)}>{again1 ? "Print it again" : "Print"}</button>
          <span className="muted" data-testid="printed">{last ? `Last printed on ${longDay(last.day)}, ${clock(last.printed_at)}, by ${last.printed_by}.` : "Not printed yet."} Nothing is sent from here.</span></div>}
        {(s.page || again1) && <Statement s={again1 ? last.content : s.page} />}
        {s.printed.length > 0 && <div className="box" style={{ maxWidth: 760 }} data-testid="earlier"><h2>Printed before</h2>
          {s.printed.map((t: any) => <div key={t.statement_id}><div className="kv2"><span>{longDay(t.day)}, {clock(t.printed_at)}</span><span>{usd(t.amount)} · {t.printed_by} <button className="mini" onClick={() => setOld(old === t.statement_id ? "" : t.statement_id)}>{old === t.statement_id ? "Hide" : "Show"}</button></span></div>
            {old === t.statement_id && <Statement s={t.content} />}</div>)}</div>}
      </div>
      <p className="onlypaper">Nothing was printed. Press the Print button on the page: it checks that the amounts are still right.</p>
      {paper}
    </Shell>
  );
}

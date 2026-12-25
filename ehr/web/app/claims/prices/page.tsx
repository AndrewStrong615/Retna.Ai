"use client";
// The clinic's price list (backend/app/charges.py): one price per code, or per unit for a drug. A claim with a code that has no price waits here.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { usd } from "@/components/Account";
import { Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";

export default function Prices() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const [kept, setKept] = useState<any>(null);   // waiting claims of earlier visits, still at the price before
  const [busy, setBusy] = useState(false);
  const admin = role() === "admin";
  const load = () => api("/clinic/prices").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { const c = new URLSearchParams(location.search).get("code") ?? ""; setQ(c); setOpen(c); void load(); }, []);
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (rows ?? []).filter((r) => words.every((w) => `${r.code} ${r.words}`.toLowerCase().includes(w)));
  const code = q.trim().toUpperCase();
  const fresh = admin && rows && /^(\d{4}[\dA-Z]|[A-Z]\d{4})$/.test(code) && code !== "99024" && !rows.some((r) => r.code === code);   // a code nobody has used yet
  const missing = (rows ?? []).filter((r) => r.waiting);
  const now = useRef(open); now.current = open;
  const save = async (body: any, further = false) => {
    const x = await api("/clinic/prices", { method: "PUT", body }).catch((e) => { if (now.current !== body.code) setMsg({ text: `${body.code}: ${errText(e)}`, cls: "bad" }); throw e; });      // its form may be closed by now
    const text = `${body.code}: ${Number(body.price) ? usd(body.price) : "never charged for"}${x.from ? ` from ${x.from}` : ""}.${x.claims ? ` ${x.claims} waiting claim${x.claims === 1 ? "" : "s"} updated.` : ""}`;
    await load(); setOpen((o) => (o === body.code ? "" : o)); setMsg({ text, cls: "ok" }); const left = further ? x.kept ?? x.later : x.kept;   // after "use it for those too": is there one that a later price still holds?
    setKept(left ? { ...body, effective_from: left.from, n: left.n } : null);
  };
  return (
    <Shell crumb={<b>Prices</b>}>
      <div className="ph"><div><h1>Prices</h1><div className="sub">What the clinic charges for each code. {admin ? "" : "Set by your administrator."}</div></div><a className="r btn" href={link("/claims")}>Back to claims</a></div>
      <Msg m={msg} />
      <TryAgain what="The prices could not be loaded." err={lost} again={load} />
      {kept && <div className="callout" data-testid="kept" style={{ marginBottom: 12 }}>{kept.n} waiting claim{kept.n === 1 ? "" : "s"} for earlier visits {kept.n === 1 ? "keeps" : "keep"} the price before. <button className="mini" disabled={busy} onClick={async () => { const { n, ...b } = kept; setBusy(true); await save(b, true).catch((x) => setMsg({ text: errText(x), cls: "bad" })); setBusy(false); }}>Use {usd(kept.price)} from {kept.effective_from} on</button></div>}
      {missing.length > 0 && <div className="callout" style={{ marginBottom: 12 }}>Claims wait for a price: {missing.map((r, k) => <span key={r.code}>{k > 0 && ", "}<button className="mini" onClick={() => { setQ(r.code); setOpen(r.code); }}>{r.code}</button> ({r.waiting})</span>)}</div>}
      <label style={{ maxWidth: 360, display: "block", marginBottom: 12 }}>Find a code<input value={q} placeholder="e.g. 92083 or visual field" onChange={(e) => { setQ(e.target.value); setOpen(""); }} /></label>
      <table>
        <thead><tr><th>Code</th><th>What</th><th>Price</th><th /></tr></thead>
        <tbody>
          {[...(fresh ? [{ code, words: "", price: null, waiting: 0 }] : []), ...shown].map((r) => open === r.code && admin
            ? <tr key={r.code} className="sel"><td className="mono">{r.code}</td><td colSpan={3}><Edit r={r} onSave={(b) => save(b)} onClose={() => setOpen("")} /></td></tr>
            : <tr key={r.code}><td className="mono">{r.code}</td>
              <td>{r.words || "New code"}{r.unit && <div className="muted sm">one unit is {r.unit}</div>}</td>
              <td>{r.price == null ? <span className={r.waiting ? "warn" : "muted"}>no price</span> : Number(r.price) ? <><span className="mono">{usd(r.price)}</span>{r.unit && " per unit"}</> : "never charged"}
                <span className="muted sm">{r.source === "sample" && " · sample price"}{r.from && ` · since ${r.from}`}{r.next && ` · ${usd(r.next.price)} from ${r.next.from}`}</span></td>
              <td style={{ textAlign: "right" }}>{admin && <button className="mini" aria-label={`${r.price == null ? "Enter a price" : "Change the price"} for ${r.code}`} onClick={() => setOpen(r.code)}>{r.price == null ? "Enter price" : "Change"}</button>}</td></tr>)}
        </tbody>
      </table>
      {rows && !shown.length && !fresh && <p className="muted" style={{ padding: "12px 10px" }}>Nothing found. {code === "99024" ? "99024 is a visit inside the surgery's fee: it is never charged for." : admin && "Type the full code to add it."}</p>}
    </Shell>
  );
}

function Edit({ r, onSave, onClose }: { r: any; onSave: (body: any) => Promise<void>; onClose: () => void }) {
  const [f, setF] = useState({ words: r.words, price: r.price == null ? "" : String(r.price), from: "", free: false });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const zero = f.price !== "" && Number(f.price) === 0;
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await onSave({ code: r.code, words: f.words, price: f.price.replace(",", ""), free: zero && f.free, effective_from: f.from || null }); } catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="price-form" style={{ display: "grid", gap: 8 }}>
      <div className="row">
        <label style={{ flex: "1 1 240px" }}>What it is<input required minLength={2} maxLength={200} value={f.words} onChange={(e) => setF({ ...f, words: e.target.value })} /></label>
        <label>Price{r.unit ? ` for one unit (${r.unit})` : ""} ($)<input autoFocus inputMode="decimal" required pattern="\d{1,6}([.]\d{1,2})?|\d{1,3}(,\d{3})([.]\d{1,2})?" title="A number such as 64.50" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} /></label>
        {(r.source === "clinic" || r.next) && <label>From (empty: today)<input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></label>}
        <button className="primary mini" disabled={busy}>Save</button><button type="button" className="mini" disabled={busy} onClick={onClose}>Cancel</button></div>
      {/^6[5-8]\d{3}$/.test(r.code) && <div className="muted">For one eye. Both eyes on one line (modifier 50) are charged twice this.</div>}
      {r.dose && Number(f.price) > 0 && <div className="muted">{r.dose.words} is {r.dose.units} units: <b>{usd(r.dose.units * Number(f.price))}</b> for one eye.</div>}
      {zero && <label className="row"><input type="checkbox" required checked={f.free} onChange={(e) => setF({ ...f, free: e.target.checked })} /> $0 is right: this is never charged for.</label>}
      {err && <div className="alert bad" role="alert">{err}</div>}
    </form>
  );
}

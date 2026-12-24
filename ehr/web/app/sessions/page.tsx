"use client";
// The signed-in user's own sessions (devices), from the server: end one, or sign out everywhere. And one's own password.
// Everything here is enforced by the server (POST /auth/sessions/{id}/revoke, /auth/logout-all); a revoked session
// cannot make another request or refresh, whatever the other device still holds.
import { useEffect, useState } from "react";
import { api, DEMO, errText, go, signOut } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { Modal } from "@/components/encounter/Modal";
import { NewPassword, passwordHint } from "@/components/Authenticator";
import "@/components/encounter/encounter.css";
import { TryAgain } from "@/components/TryAgain";

const when = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

export default function Sessions() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const [pw, setPw] = useState(false);
  // The list is the server's, re-read after every change and whenever the tab comes back into view (another device
  // may have ended a session meanwhile). If it cannot be read, the old list is hidden rather than shown as current.
  const load = () => api<any[]>("/auth/sessions").then((x) => { setRows(x); setLost(""); }).catch((x) => { setRows(null); setLost(errText(x)); });
  useEffect(() => {
    void load();
    const again = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", again);
    return () => document.removeEventListener("visibilitychange", again);
  }, []);
  const end = async (s: any) => {
    if (s.current) return signOut();
    try { await api(`/auth/sessions/${s.session_id}/revoke`, { method: "POST" }); setMsg({ text: "Session ended.", cls: "ok" }); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); load(); }   // e.g. already ended elsewhere: show the real list
  };
  return (
    <Shell crumb={<><span>Settings</span><span aria-hidden="true">›</span><b>Sessions</b></>}>
      <div style={{ maxWidth: 860 }}>
      <div className="ph"><div><h1>Where you're signed in</h1><div className="sub">A session ends after a period without activity, or at the end time shown, whichever comes first. Ending one signs that device out at once.</div></div>
        <div className="r"><button onClick={() => { setMsg(null); void load(); }}>Refresh list</button>
          {!DEMO && <button onClick={() => setPw(true)}>Change password</button>}
          <button onClick={() => confirm("Sign out of every device, including this one?") && signOut(true)}>Sign out everywhere</button></div></div>
      <Msg m={msg} />
      <TryAgain what="Could not load your sessions." err={lost} again={load} />
      <div className="qlist">
        {rows === null && !lost && <p className="empty">Loading…</p>}
        {rows?.length === 0 && <p className="empty">No open sessions.</p>}
        {rows?.map((s) => (
          <div key={s.session_id} className="li">
            <span className="devico" aria-hidden="true">{/iPad|iPhone|Android|Mobile/.test(s.user_agent ?? "") ? "▯" : "▭"}</span>
            <div style={{ flex: 1, minWidth: 0 }}><b>{s.user_agent || "Unknown browser"}</b> {s.current && <span className="pill ok">this device</span>}
              <div className="m">Signed in {when(s.created_at)} · last active {when(s.last_activity_at)} · ends by {when(s.absolute_expires_at)}</div></div>
            <div className="r"><button className="mini" onClick={() => end(s)}>{s.current ? "Sign out" : "End session"}</button></div>
          </div>))}
      </div>
      <div className="callout bl" style={{ marginTop: 18 }}>Two-factor sign-in is on for every account. Changing your password signs out all your devices. New or lost phone? Your clinic&apos;s administrator resets your sign-in and gives you a one-time code.</div>
      </div>
      {pw && <ChangePassword onClose={() => setPw(false)} />}
    </Shell>
  );
}

function ChangePassword({ onClose }: { onClose: () => void }) {
  const [now, setNow] = useState(""), [a, setA] = useState(""), [b, setB] = useState("");
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (passwordHint(a, b)) return setErr(passwordHint(a, b));
    setBusy(true); setErr("");
    try { await api("/auth/password", { body: { current: now, new: a } }); sessionStorage.removeItem("token"); go("/?changed=1"); }
    catch (x: any) { setErr(x.status === 429 ? "Too many wrong passwords. Wait 15 minutes."
      : !x.status || x.status >= 500 ? "The server did not answer, so your password may or may not have been changed. Sign out and sign in with the new one; if that does not work, the old one still counts." : errText(x)); setBusy(false); }
  };
  return (
    <Modal label="Change your password" narrow onClose={() => !busy && onClose()} testId="change-password">
      <form onSubmit={save}>
        <h2>Change your password</h2>
        <label>The password you have now<input data-autofocus type="password" required value={now} onChange={(e) => setNow(e.target.value)} autoComplete="current-password" /></label>
        <div style={{ marginTop: 12 }}><NewPassword a={a} b={b} set={(x, y) => { setA(x); setB(y); }} /></div>
        <p className="muted sm">Every device is signed out, this one too. Then you sign in with the new password.</p>
        {err && <p className="bad" role="alert">{err}</p>}
        <div className="row"><button className="primary" disabled={busy}>{busy ? "Saving…" : "Change password"}</button><button type="button" onClick={onClose} disabled={busy}>Cancel</button></div>
      </form>
    </Modal>);
}

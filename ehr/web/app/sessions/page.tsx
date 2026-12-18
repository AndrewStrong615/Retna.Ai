"use client";
// The signed-in user's own sessions (devices), from the server: end one, or sign out everywhere.
// Everything here is enforced by the server (POST /auth/sessions/{id}/revoke, /auth/logout-all); a revoked session
// cannot make another request or refresh, whatever the other device still holds.
import { useEffect, useState } from "react";
import { api, errText, signOut } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";

const when = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

export default function Sessions() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  // The list is the server's, re-read after every change and whenever the tab comes back into view (another device
  // may have ended a session meanwhile). If it cannot be read, the old list is hidden rather than shown as current.
  const load = () => api<any[]>("/auth/sessions").then(setRows).catch((x) => {
    setRows(null);
    setMsg({ text: `Could not load your sessions: ${errText(x)}`, cls: "bad" });
  });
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
          <button onClick={() => confirm("Sign out of every device, including this one?") && signOut(true)}>Sign out everywhere</button></div></div>
      <Msg m={msg} />
      <div className="qlist">
        {rows === null && !msg && <p className="empty">Loading…</p>}
        {rows?.length === 0 && <p className="empty">No open sessions.</p>}
        {rows?.map((s) => (
          <div key={s.session_id} className="li">
            <span className="devico" aria-hidden="true">{/iPad|iPhone|Android|Mobile/.test(s.user_agent ?? "") ? "▯" : "▭"}</span>
            <div style={{ flex: 1, minWidth: 0 }}><b>{s.user_agent || "Unknown browser"}</b> {s.current && <span className="pill ok">this device</span>}
              <div className="m">Signed in {when(s.created_at)} · last active {when(s.last_activity_at)} · ends by {when(s.absolute_expires_at)}</div></div>
            <div className="r"><button className="mini" onClick={() => end(s)}>{s.current ? "Sign out" : "End session"}</button></div>
          </div>))}
      </div>
      <div className="callout bl" style={{ marginTop: 18 }}>Two-factor sign-in is on for every account. Changing your password or authenticator signs out all your devices.</div>
      </div>
    </Shell>
  );
}
